"""Isolated P1 tool adapter. All pitch/numbering business rules live in C#.

Tools must be provisioned before worker startup; never downloads or installs at runtime.
Each attempt uses a fresh directory. Only validated output is atomically published.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

parser = argparse.ArgumentParser()
parser.add_argument("operation", choices=["recognize", "render", "recompute"])
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--job", type=Path, required=True)
parser.add_argument("--extension", choices=[".pdf", ".jpg", ".png"])
parser.add_argument("--version", type=int)
parser.add_argument("--labels", type=Path)
# 人工谱号重算：读权威时间轴 JSON，把新的 notes JSON 写到 --output，不改 canonical raw。
parser.add_argument("--timeline", type=Path)
parser.add_argument("--output", type=Path)
parser.add_argument("--style", type=Path)
parser.add_argument("--font", type=Path)
parser.add_argument("--preprocess", choices=["none", "adaptive"], default="none")
parser.add_argument("--engine", choices=["audiveris"], default="audiveris")
parser.add_argument("--music-family", choices=["auto", "bravura", "leland", "primus"], default="auto")
# 本机运行时把引擎和预编译适配器装在仓库外；未传时保持 .tools 下的开发布局。
parser.add_argument("--audiveris-root", type=Path)
parser.add_argument("--adapter-classes", type=Path)
# 区域重识别把整页 OCR 强制跑到临时 raw，避免覆盖 canonical raw；普通识别不传。
parser.add_argument("--raw", type=Path)
# 区域重识别替换掉的旧 raw 符头编号，渲染时跳过它们。
parser.add_argument("--removed", type=Path)
args = parser.parse_args()
sys.path.insert(0, str(args.root / "scripts" / "runtime"))
from PIL import Image
from pdf_geometry import prepare_pdf, read_page, PdfInputError
from pitch_validation import validate_pitches
from recognition_validation import blocking_unsupported, drop_heads, record_unrecognized
from preprocess import prepare as preprocess, PreprocessingUnavailable, IDENTITY
from octaves import recover as recover_octaves, apply_to_notes, OctaveRecoveryUnavailable, OctaveEvidenceError
from clef_review import review_file as review_clefs
from clef_scan import scan_file as scan_clefs, VERSION as CLEF_SCAN_VERSION
from clef_timeline import build_clef_timeline, CLEF_TIMELINE_SCHEMA_VERSION
from pitch_resolver import resolve_note_pitches, PITCH_RULE_VERSION
from clef_gate import (apply_candidate_policy, evaluate_clef_review, review_warnings,
                       suppress_uncertain_notes, warnings as clef_warnings)
from clef_manual import apply_manual_timeline
from clef_font_detector import detect_clefs as detect_font_clefs, compare_with_engine as compare_font_clefs, merge_candidates as merge_clef_candidates, CLEF_FONT_DETECTOR_VERSION
from musicxml_timeline import apply_timeline_to_musicxml, MUSICXML_TIMELINE_VERSION
from music_font import resolve_font as resolve_music_font, AUDIVERIS_MUSIC_FAMILY_QNAME
# 这个文件是 Worker 调用的流水线（pipeline）入口：一次任务要么识谱，要么按修订渲染标注。
# 它只负责跑外部工具、搬运和校验文件；音高、简谱等乐理判断全在 C# 领域层。
# 生活类比：后厨传菜窗口——按单取菜、装盘、验菜，自己不发明菜谱。
# 工具必须在 Worker 启动前装好，这里绝不在运行时下载或安装依赖。
# 每次尝试先写临时目录，只有校验通过才改名成正式目录，失败不污染旧产物。

Image.MAX_IMAGE_PIXELS = 20_000_000
error_path = args.job / "error.json"
error_path.unlink(missing_ok=True)

# 带错误码的异常：code 给 C# 侧区分失败类型，message 给人看。
# 流水线只主动抛这一类，或少数已知的输入异常。
class PipelineError(Exception):
    # 把错误码和说明分别保存，上层写 error.json 时直接取用。
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)

# 执行一条外部命令，非 0 退出码直接抛异常。
# 超时和取消由 .NET 侧控制，这里只保证子进程失败能被看见。
def run(command):
    # .NET owns timeout/cancellation and kills only this process tree.
    subprocess.run([str(c) for c in command], check=True)

# 重建“已做兼容性修复、但尚未套用谱号时间轴”的引擎 MusicXML 基线。
# 旧任务的 raw 没有 timeline-base-score.mxl，但保留 export-work.omr；
# 只对临时副本重跑 ExportNotes，不修改 canonical raw。
def rebuild_engine_musicxml(raw, target):
    export_dir = raw.parent / ("recompute-base-" + uuid.uuid4().hex)
    export_dir.mkdir(parents=True, exist_ok=True)
    try:
        work = export_dir / "export-work.omr"
        shutil.copyfile(raw / "export-work.omr", work)
        app = args.audiveris_root or args.root / ".tools" / "audiveris" / "Audiveris"
        classes = args.adapter_classes or args.root / ".tools" / "poc-classes"
        java = app / "runtime" / "bin" / ("java.exe" if os.name == "nt" else "java")
        common = [java, "-Djava.awt.headless=true", "-Dfile.encoding=UTF-8", "-Djpackage.app-version=5.11.0",
                  f"-Dmusicrecognition.output={export_dir}",
                  "--add-exports=java.desktop/sun.awt.image=ALL-UNNAMED", "--enable-native-access=ALL-UNNAMED",
                  "-cp", str(classes) + os.pathsep + str(app / "app" / "*"), "Audiveris", "-batch"]
        run(common + ["-run", "musicrecognition.poc.ExportNotes", "--", work])
        corrected = export_dir / "score.mxl"
        if not corrected.is_file():
            raise PipelineError("musicxml-timeline-failed", "Engine compatibility export did not produce score.mxl")
        shutil.copyfile(corrected, target)
    except PipelineError:
        raise
    except Exception as error:
        raise PipelineError("musicxml-timeline-failed", "Cannot rebuild engine MusicXML baseline: " + str(error)) from error
    finally:
        shutil.rmtree(export_dir, ignore_errors=True)

# 校验一次识别的产物是否可信：结构完整、音高自洽、坐标尺寸没被改。
# raw 是放 notes-1.json、score.mxl、recognition.png 的目录。
# 任何一条不满足都抛错——宁可失败，也不能拿错数据去标简谱。
def validate(raw, write=True):
    data = json.loads((raw / "notes-1.json").read_text(encoding="utf-8"))
    # 未挂接小节或单线谱的符头可以缺失，其余“音高不确定”的结构仍然拦下。
    blocking = blocking_unsupported(data.get("unsupported"))
    if blocking:
        raise PipelineError("unsupported-notation", str(blocking))
    # 允许部分识别：至少保留一个音，已识别数不能超过符头总数，interId 也不能重复。
    if data["sheet"] != 1 or not data["notes"] or len(data["notes"]) > data["headCount"] or len({n["interId"] for n in data["notes"]}) != len(data["notes"]):
        raise PipelineError("invalid-note-count", "Missing, extra, or duplicated note anchors")
    # 缺掉的符头按总数差值记一条黄色警告；写回 JSON，C# 和检查器才能读到。
    if record_unrecognized(data) and write:
        (raw / "notes-1.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    # 有 allowed unsupported 的页面允许把无法写入 MusicXML 的有节奏符头降级为警告；
    # 整页没有任何结构缺口时仍按原来的严格策略。
    partial = bool(data.get("unsupported"))
    try:
        # 拿引擎导出的 MusicXML 逐个核对音高，确认两套数据不矛盾。
        validation = validate_pitches(data, raw / "score.mxl", allow_missing_assigned=partial)
    except ValueError as error:
        raise PipelineError("pitch-consistency-failed", str(error)) from error
    # 被 MusicXML 漏导出的音不能留在 notes 里，否则标注与 score.mxl 不一致。
    missing_assigned = validation.get("missingAssignedHeadIds") or []
    if missing_assigned:
        drop_heads(data, missing_assigned)
        if not data["notes"]:
            raise PipelineError("invalid-note-count", "No notes remain after partial validation")
        record_unrecognized(data)
        if write:
            (raw / "notes-1.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    # 识别图的实际宽高必须等于上报值，否则所有坐标都会整体偏移。
    with Image.open(raw / "recognition.png") as image:
        if image.size != (data["width"], data["height"]):
            raise PipelineError("geometry-mismatch", "Engine resized the source raster")
    # 有预处理记录时要确认它只改了颜色，没改几何（缩放/旋转/裁剪）。
    # 记录里的源图尺寸和哈希也必须还对得上，防止旧图配新元数据。
    if (raw / "preprocessing.json").exists():
        metadata = json.loads((raw / "preprocessing.json").read_text(encoding="utf-8"))
        if metadata["geometryChanged"] or metadata["sourceToRecognition"] != IDENTITY or metadata["recognitionToSource"] != IDENTITY:
            raise PipelineError("geometry-mismatch", "Only identity photometric preprocessing is validated")
        if metadata["sourceSize"] != [data["width"], data["height"]] or metadata["sourceRasterSha256"] != hashlib.sha256((raw / "recognition.png").read_bytes()).hexdigest():
            raise PipelineError("geometry-mismatch", "Preprocessing metadata no longer matches the original raster")
    return data

# 计时起点；最终耗时写进 manifest，便于观察识别性能。
started = time.monotonic()
# 整个流程包在 try 里：任何失败都先写 error.json 再原样抛出。
# error.json 是 C# 侧读取失败原因的约定文件。
try:
    # 识别产物默认放 raw/ 下；区域重识别通过 --raw 指向临时目录。
    raw = args.raw if args.raw is not None else args.job / "raw"
    if args.operation in ("recognize", "render") and not args.extension:
        raise PipelineError("invalid-" + args.operation + "-request", "--extension is required for " + args.operation)
    source = args.job / ("source" + args.extension) if args.extension else None
    if args.operation == "recognize":
        # 已有 raw 目录说明这个源识别成功过：先校验，能复用就不重跑。
        if raw.exists():
            # 强制识别目录必须为空：调用方要的是一次全新的区域识别。
            if args.raw is not None:
                raise PipelineError("raw-target-exists", "Forced recognition target already exists")
            validate(raw)
            manifest = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
            # 引擎、预处理方式或源文件哈希变了就不能复用，否则产物口径不一致。
            if manifest.get("engineKind", "audiveris") != args.engine or manifest.get("preprocessing", "none") != args.preprocess or manifest.get("musicFamilyRequested", "bravura") != args.music_family or manifest.get("clefTimelineVersion") != CLEF_TIMELINE_SCHEMA_VERSION or manifest.get("pitchRuleVersion") != PITCH_RULE_VERSION or manifest.get("clefScanVersion") != CLEF_SCAN_VERSION or manifest.get("fontDetectorVersion") != CLEF_FONT_DETECTOR_VERSION or manifest.get("musicxmlTimelineVersion") != MUSICXML_TIMELINE_VERSION or manifest["sourceSha256"] != hashlib.sha256(source.read_bytes()).hexdigest():
                raise PipelineError("recognition-settings-mismatch", "Cannot reuse recognition with a different source, preprocessing mode, music font, or clef pipeline")
            # 复用也打一行日志，方便排查这次任务为什么这么快。
            print("Reusing previously validated recognition for this immutable source")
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
                    if image.width * image.height > Image.MAX_IMAGE_PIXELS or getattr(image,"n_frames",1) != 1:
                        raise PipelineError("unsupported-image", "Only one image frame up to 20 million pixels is supported")
                    image.convert("RGB").save(attempt / "recognition.png")
            # 可选预处理只改颜色（如去底色），不改几何；none 表示原样输入。
            preprocess(attempt / "recognition.png", attempt / "engine-input.png", args.preprocess)
            # Audiveris 是当前唯一引擎；本机运行时装在仓库外，开发布局仍在 .tools 下。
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
            # 第一步：跑 Audiveris 识别并导出 MusicXML，产物落在 omr/ 目录。
            run(common + ["-constant", font_constant, "-transcribe","-export","-save","-output",omr,"--",attempt / "engine-input.png"])
            # 把引擎产物复制成项目固定文件名，后续步骤不必关心引擎命名。
            shutil.copyfile(omr / "engine-input.omr",attempt / "score.omr")
            shutil.copyfile(omr / "engine-input.mxl",attempt / "score.mxl")
            # The official CLI may auto-save a modified graph, even without -save.
            # Compatibility changes therefore run on a separate OMR working copy.
            # 导出步骤在单独副本上跑，避免官方 CLI 意外改写识别结果。
            shutil.copyfile(attempt / "score.omr", attempt / "export-work.omr")
            # 第二步：跑 Java 适配器，把音符与符头坐标导出成 notes-1.json。
            run(common + ["-run","musicrecognition.poc.ExportNotes","--",attempt / "export-work.omr"])
            # 兼容性导出可能已经修复并重写 score.mxl；套用谱号时间轴前保留干净基线，
            # 供后续人工谱号重算复用，避免把旧的谱号补丁重复应用。
            shutil.copyfile(attempt / "score.mxl", attempt / "timeline-base-score.mxl")
            # 保留一份引擎原始音符 JSON，后面恢复八度时对照用。
            notes_path = attempt / "notes-1.json"
            shutil.copyfile(notes_path, attempt / "engine-notes-1.json")
            # 视觉补检：Audiveris 会漏掉行中间的小号换谱号，漏掉后整段音高都会错。
            # 证据够的候选自动修正；证据不足的候选不拦整页，只跳过它影响段落的标注。
            notes_data = json.loads(notes_path.read_text(encoding="utf-8"))
            clef_diagnostics = []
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
            # 候选接受/待确认由门禁统一决定，时间轴只读取显式 active 标志。
            apply_candidate_policy(clef_candidates)
            # 统一谱号时间轴：引擎谱号、视觉候选和人工事件合成后，音高由 PitchResolver 精算。
            clef_timeline = build_clef_timeline(notes_data, clef_candidates)
            resolution = resolve_note_pitches(notes_data, clef_timeline)
            notes_data["clefTimeline"] = clef_timeline
            notes_path.write_text(json.dumps(notes_data, ensure_ascii=False), encoding="utf-8")
            # 从图像里找八度虚线证据，恢复 Audiveris 漏掉的高低八度。
            evidence = recover_octaves(notes_path, attempt / "recognition.png", attempt / "octave-repairs.json")
            # 把有证据的八度修复写回音符；没证据的音保持不变。
            notes = apply_to_notes(json.loads(notes_path.read_text(encoding="utf-8")), evidence)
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
            notes["warnings"] = list(notes.get("warnings", [])) + clef_notices + review_clefs(notes, attempt / "recognition.png")
            (attempt / "clef-diagnostics.json").write_text(json.dumps({"schemaVersion": 1, "timeline": clef_timeline, "review": review, "resolution": resolution, "diagnostics": clef_diagnostics, "fontDetections": font_detections, "fontConflicts": font_conflicts}, ensure_ascii=False), encoding="utf-8")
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
            notes_path.write_text(json.dumps(notes, ensure_ascii=False), encoding="utf-8")
            # 修复后再整体校验一次，确认数据仍然自洽。
            validate(attempt)
            # 记录 Audiveris 版本、预处理方式和耗时，写进 manifest。
            (attempt / "manifest.json").write_text(json.dumps({"sourceSha256":hashlib.sha256(source.read_bytes()).hexdigest(),"engine":"Audiveris 5.11.0","preprocessing":args.preprocess,"musicFamily":music["family"],"musicFamilyRequested":args.music_family,"musicFamilySource":music["source"],"adapterRevision":6,"clefTimelineVersion":CLEF_TIMELINE_SCHEMA_VERSION,"pitchRuleVersion":PITCH_RULE_VERSION,"clefScanVersion":CLEF_SCAN_VERSION,"fontDetectorVersion":CLEF_FONT_DETECTOR_VERSION,"musicxmlTimelineVersion":MUSICXML_TIMELINE_VERSION,"elapsedSeconds":time.monotonic()-started}),encoding="utf-8")
            attempt.rename(raw)
    elif args.operation == "render":
        # 渲染模式：必须有修订号（version）、C# 算好的简谱标注（label）和字体。
        # 缺任何一项都无法保证画出来的数字可信，直接报错。
        if not args.version or not args.labels or not args.font:
            raise PipelineError("invalid-render-request", "Version, labels and font are required")
        # 先确认原始识别结果仍完整，避免在坏数据上叠标注。
        validate(raw)
        # 每个修订号一个目录；已存在说明渲染过，直接跳过。
        target = args.job / "revisions" / str(args.version)
        if not target.exists():
            target.parent.mkdir(exist_ok=True)
            # 先渲染到临时目录，成功后再改名为正式修订目录。
            attempt = args.job / ("render-" + uuid.uuid4().hex)
            # 调 annotate.py：输入原图、识别结果、标注和字体，输出到临时目录。
            command = [sys.executable,args.root / "scripts" / "runtime" / "annotate.py","--image",raw / "recognition.png",
                       "--mxl",raw / "score.mxl","--notes",raw / "notes-1.json","--output",attempt,"--labels",args.labels,"--font",args.font]
            # 优先用引擎导出的二值遮罩找留白；没有遮罩就从 OMR 包里取。
            command += ['--mask', raw / 'binary.png'] if (raw / 'binary.png').exists() else ['--omr', raw / 'score.omr']
            # 样式文件（颜色、字号）由 C# 传进来。
            if args.style: command += ["--style", args.style]
            # 区域重识别替换掉的旧符头编号，交给标注脚本跳过。
            if args.removed: command += ["--removed", args.removed]
            # 预处理记录用于在指标里说明图片是否处理过。
            if (raw / "preprocessing.json").exists(): command += ["--preprocessing", raw / "preprocessing.json"]
            # PDF 输入还要把原始 PDF 和栅格 DPI 传给标注脚本，坐标换算才准。
            if args.extension == ".pdf":
                geometry = json.loads((raw / "pdf-geometry.json").read_text())
                command += ["--pdf-source",source,"--dpi",str(geometry["rasterDpi"])]
            # 真正执行标注脚本；失败会抛异常并写 error.json。
            run(command)
            # P0 preview assumes fixed C. P1 exposes only neutral JSON/PDF artifacts via API.
            # P1 不把 P0 诊断预览当正式产物，删掉以免误导前端。
            (attempt / "preview.html").unlink(missing_ok=True)
            # 成功后才发布为 revisions/<修订号> 目录。
            attempt.rename(target)
    else:
        # 人工谱号重算：读取 canonical raw，把新 notes 写到 --output，不改 raw 中任何文件。
        if not args.version or args.timeline is None or args.output is None:
            raise PipelineError("invalid-recompute-request", "Version, timeline and output are required")
        if args.version < 1:
            raise PipelineError("invalid-recompute-request", "Version must be positive")
        raw = args.job / "raw"
        notes_path = raw / "notes-1.json"
        score_path = raw / "score.mxl"
        if not notes_path.is_file():
            raise PipelineError("invalid-recompute-request", "Canonical raw/notes-1.json is missing")
        if not score_path.is_file():
            raise PipelineError("invalid-recompute-request", "Canonical raw/score.mxl is missing")
        try:
            timeline = json.loads(args.timeline.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise PipelineError("invalid-recompute-request", "Clef timeline file not found: " + str(args.timeline)) from error
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise PipelineError("invalid-recompute-request", "Cannot read clef timeline: " + str(error)) from error
        # 校验 canonical raw，但禁止校验过程回写 raw（写回只发生在正式识别路径）。
        data = validate(raw, write=False)
        try:
            updated = apply_manual_timeline(data, timeline)
        except ValueError as error:
            raise PipelineError("invalid-timeline", str(error)) from error
        output_path = args.output
        # 输出不得写进 canonical raw 目录，避免重算修改原始识别产物。
        if output_path.resolve().is_relative_to(raw.resolve()):
            raise PipelineError("invalid-recompute-request", "Output path must be outside canonical raw")
        target_score = args.job / ("score-" + str(args.version) + ".mxl")
        target_score.parent.mkdir(parents=True, exist_ok=True)
        temp_score = target_score.with_name(target_score.name + ".tmp-" + uuid.uuid4().hex)
        # 若 raw/score.mxl 已含识别阶段谱号补丁，重新应用权威时间轴前必须改用未套用时间轴的干净基线；
        # 新任务优先用识别时留存的 timeline-base-score.mxl；旧任务缺少该文件时，用 export-work.omr
        # 在临时目录重建兼容性修复后的引擎 MusicXML，最后由 validate 确认仍与 canonical raw 对账。
        baseline_score = raw / "timeline-base-score.mxl"
        if baseline_score.is_file():
            shutil.copyfile(baseline_score, temp_score)
        elif data.get("musicxmlTimelineVersion") == MUSICXML_TIMELINE_VERSION:
            if (raw / "export-work.omr").is_file():
                rebuild_engine_musicxml(raw, temp_score)
            elif (raw / "omr" / "engine-input.mxl").is_file():
                shutil.copyfile(raw / "omr" / "engine-input.mxl", temp_score)
            else:
                raise PipelineError("musicxml-timeline-failed", "No unpatched engine MusicXML baseline is available")
        else:
            shutil.copyfile(score_path, temp_score)
        # 新时间轴与上次 MusicXML 补丁标记无关，必须在副本上重新应用并校验。
        updated.pop("musicxmlTimelineVersion", None)
        try:
            report = apply_timeline_to_musicxml(
                temp_score,
                updated,
                updated["clefTimeline"],
                allow_missing_assigned=bool(updated.get("unsupported")),
            )
        except (KeyError, OSError, TypeError, ValueError) as error:
            temp_score.unlink(missing_ok=True)
            raise PipelineError("musicxml-timeline-failed", str(error)) from error
        os.replace(temp_score, target_score)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_output = output_path.with_name(output_path.name + ".tmp-" + uuid.uuid4().hex)
        temp_output.write_text(json.dumps(updated, ensure_ascii=False), encoding="utf-8")
        os.replace(temp_output, output_path)
        print(
            "clef recompute: version=" + str(args.version)
            + " review=" + str(updated["clefReview"]["status"])
            + " changedPitches=" + str(report.get("changedPitches", 0))
            + " insertedClefs=" + str(report.get("insertedClefs", 0)),
            flush=True,
        )
# 统一兜底：把异常翻译成稳定的错误码，写进任务目录的 error.json。
# 有 code 的已知异常用自带码；其余按类型归为预处理不可用/源无效/工具失败。
except Exception as error:
    code = error.code if isinstance(error, (PipelineError, PdfInputError, OctaveRecoveryUnavailable, OctaveEvidenceError)) else "preprocessing-unavailable" if isinstance(error, PreprocessingUnavailable) else "invalid-source" if isinstance(error, (ValueError, Image.DecompressionBombError)) else "tool-failed"
    # C# 侧读 error.json 得到失败原因，展示给用户或决定是否重试。
    error_path.write_text(json.dumps({"code":code,"message":str(error)},ensure_ascii=False),encoding="utf-8")
    # 重新抛出，让进程以非 0 退出码结束，Worker 才能感知失败。
    raise
