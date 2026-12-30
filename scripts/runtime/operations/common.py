"""流水线公共部分：错误类型、外部命令、请求校验与错误码映射。

这里只放各操作共享的基础设施；识谱、渲染和人工重算分别在 pipeline_*.py。
"""
import hashlib
import json
import subprocess
from PIL import Image

from recognition.octaves import OctaveConflictError, OctaveEvidenceError, OctaveRecoveryUnavailable
from recognition.pdf_geometry import PdfInputError
from recognition.pitch_validation import validate_pitches
from recognition.preprocess import IDENTITY, PreprocessingUnavailable
from recognition.recognition_validation import blocking_unsupported, drop_heads, record_unrecognized

Image.MAX_IMAGE_PIXELS = 20_000_000

# 带错误码的异常：code 给 C# 侧区分失败类型，message 给人看。
# 流水线只主动抛这一类，或少数已知的输入异常。
class PipelineError(Exception):
    # 把错误码和说明分别保存，上层写 error.json 时直接取用。
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)

# 执行一条外部命令，非 0 退出码直接抛异常。
# 超时和取消由 .NET 侧控制，这里只保证子进程失败能被看见。
def run(command, on_line=None):
    # .NET owns timeout/cancellation and kills only this process tree.
    argv = [str(c) for c in command]
    if on_line is None:
        subprocess.run(argv, check=True)
        return
    # 需要读取中间步骤（例如 Audiveris 的 StepMonitoring 进度）时流式转发标准输出；
    # 标准错误继续继承给 Worker，保持原有失败诊断的末尾摘要不变。
    process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=None, text=True, encoding="utf-8", errors="replace")
    try:
        if process.stdout is not None:
            while True:
                line = process.stdout.readline()
                if not line:
                    break
                text = line.rstrip("\r\n")
                try:
                    on_line(text)
                except Exception:
                    # 进度展示不能影响识谱本身。
                    pass
                print(text, flush=True)
    finally:
        if process.stdout is not None:
            process.stdout.close()
        code = process.wait()
    if code != 0:
        raise subprocess.CalledProcessError(code, argv)

# 校验一次识别的产物是否可信：结构完整、音高自洽、坐标尺寸没被改。
# raw 是放 notes-1.json、score.mxl、recognition.png 的目录。
# 任何一条不满足都抛错——宁可失败，也不能拿错数据去标简谱。
def validate(raw, write=True):
    # Copisteria 产物按引擎专用规则校验；Audiveris 保持原有 xmlX/谱号路径不变。
    manifest_path = raw / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest = {}
        if isinstance(manifest, dict) and manifest.get("engineKind") == "copisteria":
            from recognition.copisteria_validation import validate_copisteria
            return validate_copisteria(raw, write=write)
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

def prepare_request(args):
    """解析 raw 目录、校验扩展名并定位源文件。"""
    # 识别产物默认放 raw/ 下；区域重识别通过 --raw 指向临时目录。
    raw = args.raw if args.raw is not None else args.job / "raw"
    if args.operation in ("recognize", "render") and not args.extension:
        raise PipelineError("invalid-" + args.operation + "-request", "--extension is required for " + args.operation)
    source = args.job / ("source" + args.extension) if args.extension else None
    return raw, source


def error_code(error):
    """把异常翻译成与旧流水线一致的稳定错误码。"""
    if isinstance(error, (PipelineError, PdfInputError, OctaveRecoveryUnavailable, OctaveEvidenceError, OctaveConflictError)):
        return error.code
    if isinstance(error, PreprocessingUnavailable):
        return "preprocessing-unavailable"
    if isinstance(error, (ValueError, Image.DecompressionBombError)):
        return "invalid-source"
    return "tool-failed"


def write_error(error_path, error):
    """把失败原因写入任务目录的 error.json。"""
    error_path.write_text(json.dumps({"code": error_code(error), "message": str(error)}, ensure_ascii=False), encoding="utf-8")
