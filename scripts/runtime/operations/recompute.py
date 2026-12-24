"""人工谱号重算操作：在不修改 canonical raw 的前提下重算音高和 MusicXML。"""
import json
import os
import shutil
import uuid

from clef.manual import apply_manual_timeline
from render.musicxml_timeline import apply_timeline_to_musicxml
from operations.common import PipelineError, run, validate
from recognition.pitch_validation import validate_pitches


# 重建“已做兼容性修复、但尚未套用谱号时间轴”的引擎 MusicXML 基线。
# 旧任务的 raw 没有 timeline-base-score.mxl，但保留 export-work.omr；
# 只对临时副本重跑 ExportNotes，不修改 canonical raw。
def rebuild_engine_musicxml(raw, target, args):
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


def recompute(args):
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
    elif data.get("musicxmlTimelineVersion"):
        if (raw / "export-work.omr").is_file():
            rebuild_engine_musicxml(raw, temp_score, args)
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
        # 写出前对补丁后的 notes 与临时 MXL 再做一次整体对账，防止半清理状态发布。
        validate_pitches(updated, temp_score, allow_missing_assigned=bool(updated.get("unsupported")))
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
