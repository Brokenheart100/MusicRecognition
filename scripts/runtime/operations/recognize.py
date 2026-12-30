"""识谱操作：调用 Audiveris、合并谱号证据并产出校验通过的 raw 目录。"""
import hashlib
import json
import os
import shutil
import time
import uuid

from PIL import Image

from clef.artifacts import remove_accepted_glyph_artifacts
from clef.font_detector import (
    CLEF_FONT_DETECTOR_VERSION,
    compare_with_engine as compare_font_clefs,
    detect_clefs as detect_font_clefs,
    merge_candidates as merge_clef_candidates,
)
from clef.gate import (
    apply_candidate_policy,
    evaluate_clef_review,
    review_warnings,
    suppress_uncertain_notes,
    warnings as clef_warnings,
)
from clef.model_scan import (
    PROMPT_VERSION as CLEF_MODEL_SCAN_PROMPT_VERSION,
    VERSION as CLEF_MODEL_SCAN_VERSION,
    manifest_version as clef_model_scan_manifest_version,
    scan_file as scan_model_clefs,
)
from clef.review import review_file as review_clefs
from clef.scan import VERSION as CLEF_SCAN_VERSION, scan_file as scan_clefs
from clef.timeline_evidence import build_clef_timeline
from clef.timeline_model import CLEF_TIMELINE_SCHEMA_VERSION
from recognition.music_font import AUDIVERIS_MUSIC_FAMILY_QNAME, resolve_font as resolve_music_font
from render.musicxml_timeline import MUSICXML_TIMELINE_VERSION, apply_timeline_to_musicxml
from recognition import auxiliary_notes
from recognition.octaves import OCTAVE_RECOVERY_VERSION, OctaveConflictError, OctaveEvidenceError, apply_to_notes, ignore_octave_conflicts, recover as recover_octaves
from recognition.pdf_geometry import prepare_pdf, read_page
from clef.pitch_resolver import PITCH_RULE_VERSION, resolve_note_pitches
from operations.common import PipelineError, prepare_request, run, validate
from job_progress import audiveris_step_percent, report as report_progress
from recognition.preprocess import prepare as preprocess


def _audiveris_cache_action(manifest, args, source_sha256):
    """Return ('reuse'|'refresh', changed_versions) for an existing Audiveris raw.

    Source/settings mismatches still reject reuse explicitly. Pipeline version
    changes only invalidate the cache: retries of an old raw must run the current
    pipeline and replace that cache after the new attempt passes validation.
    """
    if manifest.get("preprocessing", "none") != args.preprocess or manifest.get("musicFamilyRequested", "bravura") != args.music_family or manifest.get("sourceSha256") != source_sha256:
        raise PipelineError("recognition-settings-mismatch", "Cannot reuse recognition with a different source, preprocessing mode, music font, or clef pipeline")
    versions = {
        "clefTimelineVersion": CLEF_TIMELINE_SCHEMA_VERSION,
        "pitchRuleVersion": PITCH_RULE_VERSION,
        "clefScanVersion": CLEF_SCAN_VERSION,
        "fontDetectorVersion": CLEF_FONT_DETECTOR_VERSION,
        "octaveRecoveryVersion": OCTAVE_RECOVERY_VERSION,
        "musicxmlTimelineVersion": MUSICXML_TIMELINE_VERSION,
    }
    changed = [name for name, expected in versions.items() if manifest.get(name) != expected]
    # 模型漏认扫描只在显式开启时写入版本指纹；关闭时旧 raw 缺这个字段仍按 0 复用。
    scan_actual = manifest.get("clefModelScanVersion")
    if scan_actual is None:
        scan_actual = 0
    scan_expected = clef_model_scan_manifest_version()
    if scan_actual != scan_expected:
        changed.append("clefModelScanVersion")
    # 辅助漏音扫描只在显式开启时写入版本指纹；关闭时旧 raw 缺这个字段仍按 0 复用。
    auxiliary_actual = manifest.get("auxiliaryNoteScanVersion") or 0
    auxiliary_expected = auxiliary_notes.manifest_version()
    if auxiliary_actual != auxiliary_expected:
        changed.append("auxiliaryNoteScanVersion")
    return ("refresh" if changed else "reuse"), changed


def _publish_attempt(attempt, raw, replace_existing):
    """Atomically publish a validated attempt, optionally replacing a stale raw."""
    if not replace_existing:
        attempt.rename(raw)
        return
    # Keep the old cache intact while the new attempt is still running; only move
    # the validated directory into place, and restore the backup if the swap fails.
    backup = raw.with_name(raw.name + ".replaced-" + uuid.uuid4().hex)
    raw.rename(backup)
    try:
        attempt.rename(raw)
    except OSError:
        if not raw.exists() and backup.exists():
            backup.rename(raw)
        raise
    shutil.rmtree(backup, ignore_errors=True)


def recognize(args, started):
    report_progress(1, "prepare")
    raw, source = prepare_request(args)
    if source is None:
        raise PipelineError("invalid-recognize-request", "--extension is required for recognize")
    reuse = False
    replace_existing = False
    # 已有 raw 目录说明这个源识别成功过：设置一致且流水线版本未变时直接复用。
    if raw.exists():
        # 强制识别目录必须为空：调用方要的是一次全新的区域识别。
        if args.raw is not None:
            raise PipelineError("raw-target-exists", "Forced recognition target already exists")
        manifest = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
        # 不同引擎的 raw 不能互相复用：先核对 manifest 的引擎种类，再按引擎校验产物。
        if manifest.get("engineKind", "audiveris") != args.engine:
            raise PipelineError("recognition-settings-mismatch", "Cannot reuse recognition with a different recognition engine")
        source_sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
        if args.engine == "copisteria":
            from recognition.copisteria_adapter import ENGINE_NAME, detector_name
            from recognition.copisteria_validation import validate_copisteria
            validate_copisteria(raw)
            # 引擎、预处理方式或源文件哈希变了就不能复用，否则产物口径不一致。
            if manifest.get("preprocessing", "none") != args.preprocess or manifest.get("sourceSha256") != source_sha256 or manifest.get("engine") != ENGINE_NAME or manifest.get("copisteriaDetector") != detector_name():
                raise PipelineError("recognition-settings-mismatch", "Cannot reuse recognition with a different source, preprocessing mode, or Copisteria engine settings")
            reuse = True
        else:
            action, changed_versions = _audiveris_cache_action(manifest, args, source_sha256)
            if action == "refresh":
                replace_existing = True
                print("Recognition pipeline changed (" + ", ".join(changed_versions) + "); re-running instead of reusing cached raw", flush=True)
            else:
                validate(raw)
                reuse = True
    if reuse:
        # 复用也打一行日志，方便排查这次任务为什么这么快。
        print("Reusing previously validated recognition for this immutable source")
        report_progress(99, "reuse")
        return
    else:
        # 临时目录名带随机串，避免并发或重试时互相覆盖；区域识别放在目标 raw 的父目录。
        attempt = raw.parent / ("recognize-" + uuid.uuid4().hex)
        # 先建临时目录，写完并校验通过后才改名 raw。
        attempt.parent.mkdir(parents=True, exist_ok=True)
        attempt.mkdir()
        # PDF 输入：先检查页数、加密、旋转等边界，再栅格化成统一 DPI 的图片。
        if args.extension == ".pdf":
            # read_page 顺带做支持范围检查：单页、未加密、默认 UserUnit。
            _, page = read_page(source)
            # prepare_pdf 渲染识别用图片，并返回坐标换算所需的页面几何信息。
            _, geometry = prepare_pdf(source, attempt)
            (attempt / "pdf-geometry.json").write_text(json.dumps(geometry), encoding="utf-8")
        else:
            # 图片输入：限制 2000 万像素、只允许一帧，防止超大图拖垮内存。
            with Image.open(source) as image:
                max_pixels = Image.MAX_IMAGE_PIXELS
                if (max_pixels is not None and image.width * image.height > max_pixels) or getattr(image,"n_frames",1) != 1:
                    raise PipelineError("unsupported-image", "Only one image frame up to 20 million pixels is supported")
                image.convert("RGB").save(attempt / "recognition.png")
        # 可选预处理只改颜色（如去底色），不改几何；none 表示原样输入。
        preprocess(attempt / "recognition.png", attempt / "engine-input.png", args.preprocess)
        report_progress(3, "preprocess")
        # Copisteria 是可选引擎：复用源图准备、页几何与预处理，只替换识别/导出步骤。
        if args.engine == "copisteria":
            from recognition.copisteria_adapter import recognize_page
            from recognition.copisteria_validation import validate_copisteria
            # Copisteria 内部阶段占 3%–96%，之后校验、发布和完成收尾。
            recognize_page(args, attempt, source, started,
                           on_progress=lambda fraction, stage: report_progress(3 + 0.93 * fraction, stage))
            report_progress(97, "validate")
            validate_copisteria(attempt)
            report_progress(98, "publish")
            _publish_attempt(attempt, raw, replace_existing)
            report_progress(99, "complete")
            return
        # Audiveris 是默认引擎；本机运行时装在仓库外，开发布局仍在 .tools 下。
        app = args.audiveris_root or args.root / ".tools" / "audiveris" / "Audiveris"
        classes = args.adapter_classes or args.root / ".tools" / "poc-classes"
        compiled = classes / "musicrecognition" / "poc" / "ExportNotes.class"
        # 适配器在安装阶段已用固定压缩包校验过；这里只确认 class 存在，不拿仓库源码时间误判。
        if not compiled.exists():
            raise PipelineError("adapter-not-provisioned", "Install the Audiveris adapter via scripts/setup/bootstrap-local-runtime.ps1 before running the worker")
        java = app / "runtime" / "bin" / ("java.exe" if os.name == "nt" else "java")
        # 一组固定的 JVM 参数：无图形界面、UTF-8、开放 Audiveris 所需模块。
        common = [java,"-Djava.awt.headless=true","-Dfile.encoding=UTF-8","-Djpackage.app-version=5.11.0",f"-Dmusicrecognition.output={attempt}",
                  "--add-exports=java.desktop/sun.awt.image=ALL-UNNAMED","--enable-native-access=ALL-UNNAMED","-cp",str(classes)+os.pathsep+str(app / "app" / "*"),"Audiveris","-batch"]
        omr = attempt / "omr"
        # 字体族按 PDF 内嵌字体或谱面图像判断，低置信时回落 Bravura，不阻断识别。
        music = resolve_music_font(source, attempt / "recognition.png", app, args.music_family)
        print(f"music family: {music['family']} ({music['source']})", flush=True)
        font_constant = f"{AUDIVERIS_MUSIC_FAMILY_QNAME}={music['family']}"
        # Audiveris 内部步骤占 4%–23%：按真实的 StepMonitoring 行逐步推进，不按耗时猜测。
        def on_audiveris_line(line):
            parsed = audiveris_step_percent(line, 4.0, 23.0)
            if parsed is not None:
                percent, step = parsed
                report_progress(percent, "audiveris:" + step)

        report_progress(4, "audiveris")
        # 第一步：跑 Audiveris 识别并导出 MusicXML，产物落在 omr/ 目录。
        run(common + ["-constant", font_constant, "-transcribe","-export","-save","-output",omr,"--",attempt / "engine-input.png"], on_line=on_audiveris_line)
        report_progress(23, "audiveris-done")
        # 把引擎产物复制成项目固定文件名，后续步骤不必关心引擎命名。
        shutil.copyfile(omr / "engine-input.omr",attempt / "score.omr")
        shutil.copyfile(omr / "engine-input.mxl",attempt / "score.mxl")
        # The official CLI may auto-save a modified graph, even without -save.
        # Compatibility changes therefore run on a separate OMR working copy.
        # 导出步骤在单独副本上跑，避免官方 CLI 意外改写识别结果。
        shutil.copyfile(attempt / "score.omr", attempt / "export-work.omr")
        # 第二步：跑 Java 适配器，把音符与符头坐标导出成 notes-1.json。
        report_progress(24, "export-notes")
        run(common + ["-run","musicrecognition.poc.ExportNotes","--",attempt / "export-work.omr"])
        # 兼容性导出可能已经修复并重写 score.mxl；套用谱号时间轴前保留干净基线，
        # 供后续人工谱号重算复用，避免把旧的谱号补丁重复应用。
        shutil.copyfile(attempt / "score.mxl", attempt / "timeline-base-score.mxl")
        # 保留一份引擎原始音符 JSON，后面恢复八度时对照用。
        notes_path = attempt / "notes-1.json"
        shutil.copyfile(notes_path, attempt / "engine-notes-1.json")
        report_progress(27, "engine-exported")
        # 视觉补检：Audiveris 会漏掉行中间的小号换谱号，漏掉后整段音高都会错。
        # 证据够的候选自动修正；证据不足的候选不拦整页，只跳过它影响段落的标注。
        notes_data = json.loads(notes_path.read_text(encoding="utf-8"))
        clef_diagnostics = []
        report_progress(28, "clef-scan")
        clef_candidates = scan_clefs(notes_data, attempt / "recognition.png", diagnostics=clef_diagnostics)
        if not clef_candidates and clef_diagnostics:
            best = max(clef_diagnostics, key=lambda item: float(item.get("score", 0.0)))
            print(
                f"clef scan: no candidate; best {best.get('kind')} score={best.get('score')} "
                f"x={best.get('x')} result={best.get('result')}",
                flush=True,
            )
        # 独立字体字形谱号检测：不依赖本页引擎谱号做模板，与引擎证据对账。
        font_detections = []
        font_conflicts = []
        try:
            font_detections = detect_font_clefs(notes_data, attempt / "recognition.png", app, music["family"])
            font_check = compare_font_clefs(notes_data, font_detections)
            font_conflicts = font_check["conflicts"]
            clef_candidates = merge_clef_candidates(
                clef_candidates,
                font_check["missingCandidates"] + font_check["conflictCandidates"],
                float(notes_data.get("interline") or 20.0),
            )
        except Exception as error:
            print(f"font clef detector skipped: {error}", flush=True)
        report_progress(31, "clef-visual-done")
        # 可选的大模型漏认扫描：先按系统条带找所有谱号，再对候选裁紧图确认；
        # 它只产候选/证据，模型单独发现的位置默认 force_review 进入待确认。
        model_scan_diagnostics = []
        model_scan_stats = {}
        model_scan_candidates = []
        model_scan_manifest = clef_model_scan_manifest_version()
        if model_scan_manifest:
            try:
                model_scan_candidates = scan_model_clefs(
                    notes_data,
                    attempt / "recognition.png",
                    existing=clef_candidates,
                    diagnostics=model_scan_diagnostics,
                    stats=model_scan_stats,
                    local_peaks=clef_diagnostics,
                    on_progress=lambda fraction, stage: report_progress(31 + 0.30 * fraction, stage),
                )
            except Exception as error:
                print(f"clef-model-scan skipped: {error}", flush=True)
            if model_scan_candidates:
                clef_candidates = merge_clef_candidates(
                    clef_candidates, model_scan_candidates, float(notes_data.get("interline") or 20.0)
                )
            # 扫描失败或预算耗尽时不要把半成品当作可复用缓存；下一次识别会重新尝试。
            if model_scan_stats.get("failed") or model_scan_stats.get("budgetExhausted"):
                model_scan_manifest = 0
            print(
                "CLEF_MODEL_SCAN model=" + str(model_scan_stats.get("model", ""))
                + " calls=" + str(model_scan_stats.get("scanCalls", 0))
                + " confirmCalls=" + str(model_scan_stats.get("confirmCalls", 0))
                + " candidates=" + str(len(model_scan_candidates))
                + " confirmedExisting=" + str(model_scan_stats.get("confirmedExisting", 0)),
                flush=True,
            )
        report_progress(61, "clef-model-done")
        # 候选接受/待确认由门禁统一决定，时间轴只读取显式 active 标志。
        apply_candidate_policy(clef_candidates)
        # 被已接受强谱号候选取代的伪和弦必须先从派生 notes 原子移除，再建时间轴、
        # 重算音高和写入校对快照；只带 supersedes 证据的 accepted 候选参与，
        # 原始 engine-notes-1.json 与 OMR 保持不变，清理记录写入 data["glyphArtifacts"]。
        glyph_artifacts = remove_accepted_glyph_artifacts(notes_data, clef_candidates)
        if glyph_artifacts:
            print(
                "clef glyph artifacts removed: chords=" + str([item["chordId"] for item in glyph_artifacts])
                + " heads=" + str(sorted(inter_id for item in glyph_artifacts for inter_id in item["interIds"])),
                flush=True,
            )
        # 统一谱号时间轴：引擎谱号、视觉候选和人工事件合成后，音高由 PitchResolver 精算。
        report_progress(62, "clef-timeline")
        clef_timeline = build_clef_timeline(notes_data, clef_candidates)
        resolution = resolve_note_pitches(notes_data, clef_timeline)
        notes_data["clefTimeline"] = clef_timeline
        notes_path.write_text(json.dumps(notes_data, ensure_ascii=False), encoding="utf-8")
        report_progress(63, "octave-recovery")
        # 从图像里找八度虚线证据，恢复 Audiveris 漏掉的高低八度。
        # 临时降级：Audiveris 已报 conflicting-octave-shift，或恢复流程无法判定时，不拦整页。
        # 恢复成功则保留已应用的物理结果；恢复失败则退回引擎原生八度。冲突改写为警告，后续再修八度算法。
        engine_conflicts = [item for item in notes_data.get("unsupported", []) if str(item).startswith("conflicting-octave-shift:")]
        try:
            evidence = recover_octaves(notes_path, attempt / "recognition.png", attempt / "octave-repairs.json")
            # 把有证据的八度修复写回音符；没证据的音保持不变。
            notes = apply_to_notes(json.loads(notes_path.read_text(encoding="utf-8")), evidence)
            auto_spans = [item for item in evidence.get("repairs") or [] if item.get("detectedBy")]
            if auto_spans:
                print(
                    "octave auto-recovered: " + ", ".join(
                        f"staff={item.get('staff')} {item.get('kind')} x={item.get('x1')}-{item.get('x2')}"
                        for item in auto_spans
                    ),
                    flush=True,
                )
        except (OctaveConflictError, OctaveEvidenceError) as error:
            reason = "recovery-conflict" if isinstance(error, OctaveConflictError) else "evidence-ambiguous"
            notes = ignore_octave_conflicts(json.loads(notes_path.read_text(encoding="utf-8")), reason, applied=False)
            print(f"octave recovery ignored ({reason}): {error}", flush=True)
        else:
            if engine_conflicts:
                notes = ignore_octave_conflicts(notes, "engine-conflict", applied=True)
                print(f"octave conflicts tolerated after recovery: {engine_conflicts}", flush=True)
        report_progress(65, "octave-done")
        # 证据不足的谱号候选：给其后、到下一个已知谱号前的音符打 skipLabel；
        # C# 不把这些音放进校对快照，PDF 和界面都不标注它们，其余音符照常标注。
        skipped = suppress_uncertain_notes(notes, clef_candidates)
        if skipped:
            print(f"clef uncertain notes skipped: {skipped}", flush=True)
        review = evaluate_clef_review(notes, clef_timeline, clef_candidates, resolution=resolution, diagnostics=clef_diagnostics, suspicious=font_conflicts)
        notes["clefTimeline"] = clef_timeline
        notes["clefReview"] = review
        clef_notices = clef_warnings(clef_candidates) + review_warnings(review)
        # 可选的大模型谱号抽查：只往 warnings 里加提示，不改音高；默认关闭。
        notes["warnings"] = list(notes.get("warnings", [])) + clef_notices + review_clefs(
            notes, attempt / "recognition.png",
            on_progress=lambda fraction, stage: report_progress(65 + 0.09 * fraction, stage),
        )
        report_progress(74, "clef-review-done")
        (attempt / "clef-diagnostics.json").write_text(json.dumps({"schemaVersion": 1, "timeline": clef_timeline, "review": review, "resolution": resolution, "diagnostics": clef_diagnostics, "fontDetections": font_detections, "fontConflicts": font_conflicts, "modelScan": {"enabled": bool(model_scan_manifest), "version": CLEF_MODEL_SCAN_VERSION, "promptVersion": CLEF_MODEL_SCAN_PROMPT_VERSION, "model": model_scan_stats.get("model", ""), "stats": model_scan_stats, "diagnostics": model_scan_diagnostics, "candidates": model_scan_candidates}, "glyphArtifacts": notes.get("glyphArtifacts", [])}, ensure_ascii=False), encoding="utf-8")
        # 用统一 ClefTimeline 同步 MusicXML 预览：重写 clefOverride 音高并插入行中谱号。
        musicxml_report = apply_timeline_to_musicxml(
            attempt / "score.mxl",
            notes,
            clef_timeline,
            allow_missing_assigned=bool(notes.get("unsupported")),
        )
        if musicxml_report.get("changed"):
            (attempt / "musicxml-timeline.json").write_text(
                json.dumps({"schemaVersion": MUSICXML_TIMELINE_VERSION, **musicxml_report}, ensure_ascii=False),
                encoding="utf-8",
            )
        report_progress(76, "musicxml-done")
        # 可选辅助漏音扫描：Copisteria 产出候选（warnings + 审计 JSON），Python 侧不改 notes；
        # 高置信候选由 C# 识别解析阶段并入快照并自动排版，低置信候选留待人工确认。
        # 任何失败都只记日志并降级，不影响已经校验过的 Audiveris 主结果。
        auxiliary_manifest = auxiliary_notes.manifest_version()
        if auxiliary_manifest:
            try:
                auxiliary_payload = auxiliary_notes.scan(
                    notes, attempt, source, args.root,
                    on_progress=lambda fraction, stage: report_progress(76 + 0.19 * fraction, stage),
                )
            except Exception as error:
                print(f"auxiliary note scan skipped: {type(error).__name__}: {str(error)[:240]}", flush=True)
                auxiliary_payload = auxiliary_notes.failure_payload(error)
                auxiliary_manifest = 0
            else:
                notes["warnings"] = list(notes.get("warnings") or []) + [
                    auxiliary_notes.warning_line(candidate) for candidate in auxiliary_payload.get("candidates") or []
                ]
                print(
                    "auxiliary note scan: engine=" + str(auxiliary_payload.get("engine", ""))
                    + " candidates=" + str(len(auxiliary_payload.get("candidates") or []))
                    + " auto=" + str(auxiliary_payload.get("autoAdoptedCount", 0))
                    + " review=" + str(auxiliary_payload.get("reviewCount", 0))
                    + " matched=" + str(auxiliary_payload.get("matchedCount", 0))
                    + " elapsed=" + str(auxiliary_payload.get("elapsedSeconds", 0)) + "s",
                    flush=True,
                )
            (attempt / "auxiliary-note-candidates.json").write_text(json.dumps(auxiliary_payload, ensure_ascii=False), encoding="utf-8")
        report_progress(95, "auxiliary-done")
        notes_path.write_text(json.dumps(notes, ensure_ascii=False), encoding="utf-8")
        # 修复后再整体校验一次，确认数据仍然自洽。
        report_progress(96, "validate")
        validate(attempt)
        report_progress(97, "manifest")
        # 记录 Audiveris 版本、预处理方式和耗时，写进 manifest。
        (attempt / "manifest.json").write_text(json.dumps({"sourceSha256":hashlib.sha256(source.read_bytes()).hexdigest(),"engine":"Audiveris 5.11.0","preprocessing":args.preprocess,"musicFamily":music["family"],"musicFamilyRequested":args.music_family,"musicFamilySource":music["source"],"adapterRevision":6,"octaveRecoveryVersion":OCTAVE_RECOVERY_VERSION,"clefTimelineVersion":CLEF_TIMELINE_SCHEMA_VERSION,"pitchRuleVersion":PITCH_RULE_VERSION,"clefScanVersion":CLEF_SCAN_VERSION,"fontDetectorVersion":CLEF_FONT_DETECTOR_VERSION,"clefModelScanVersion":model_scan_manifest,"auxiliaryNoteScanVersion":auxiliary_manifest,"musicxmlTimelineVersion":MUSICXML_TIMELINE_VERSION,"elapsedSeconds":time.monotonic()-started}),encoding="utf-8")
        report_progress(98, "publish")
        _publish_attempt(attempt, raw, replace_existing)
        report_progress(99, "complete")
