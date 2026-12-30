"""可选的谱号模型抽查：只产出复核警告/证据，不改音高，也不决定接受或放行。

识别阶段由 pipeline.py 调用；默认关闭，只有 MUSICRECOGNITION_CLEF_REVIEW=1 时才联网。
使用官方 openai SDK；未安装时功能自动跳过。网络失败、模型答非所问都只跳过，绝不让整页识别失败。
"""
import base64
import io
import json
import os
import sys
import time
import uuid

from PIL import Image

try:
    from openai import OpenAI
except ImportError:  # Optional feature; enabled only when the review switch is on.
    OpenAI = None

# 警告前缀和阈值都固定下来，前端按前缀分组、按字段显示。
PREFIX = "clef-review:"
LOW_GRADE = 0.6
MID_PAGE_RATIO = 0.18
MIN_CONFIDENCE = 0.75
MAX_CALLS = 6
TIMEOUT_SECONDS = 20
# 推理模型会先把 token 用在 reasoning_content 上；800 会被长度截断导致 content 为空。
MAX_TOKENS = 4096
# The official SDK retries transient gateway failures; 2 retries means at most 3 requests per crop.
RETRIES = 2
# Optional review must never dominate the page timeout when the gateway is down.
REVIEW_BUDGET_SECONDS = 60

# 引擎的谱号形状（shape）转成统一的英文标识；未知形状（打击乐等）不抽查。
ENGINE_KINDS = {
    "TREBLE": "treble",
    "BASS": "bass",
    "ALTO": "alto",
    "TENOR": "tenor",
    "BARITONE": "baritone",
}
MODEL_KINDS = {"treble", "bass", "alto", "tenor", "none", "unknown"}

# 提示词只问两件事：有没有谱号、是哪一种；要求固定 JSON，方便程序解析。
PROMPT = (
    "这是一张钢琴五线谱的局部截图，裁剪范围大约是该谱表上下各 6 个行距。\n"
    "请只判断截图中是否画着一个谱号（clef），以及它是哪一种。\n"
    "treble=高音谱号（G 谱号），bass=低音谱号（F 谱号），"
    "alto=中音谱号（C 谱号在第三线），tenor=次中音谱号（C 谱号在第四线）。\n"
    "只输出一行 JSON，不要解释："
    '{"present":true或false,"clef":"treble|bass|alto|tenor|none","confidence":0到1的小数}'
)


def engine_kind(shape):
    """把引擎的 shape 文本（如 BASS F_CLEF_SMALL）归一成谱号种类。"""
    text = str(shape or "").upper()
    for prefix, kind in ENGINE_KINDS.items():
        if text.startswith(prefix):
            return kind
    return None


def candidates(data):
    """挑出值得问模型的谱号：引擎把握低，或位置不在每行行首（行中换谱号）。"""
    width = float(data.get("width") or 0)
    chosen = []
    for clef in data.get("clefs") or []:
        if engine_kind(clef.get("shape")) is None:
            continue
        try:
            grade = float(clef.get("grade"))
            x = float(clef.get("x") or 0)
        except (TypeError, ValueError):
            continue
        midline = bool(width) and x > width * MID_PAGE_RATIO
        if grade >= LOW_GRADE and not midline:
            continue
        chosen.append(clef)
    # 把握最低的先问；同一页最多问 MAX_CALLS 次，控制费用和时间。
    chosen.sort(key=lambda clef: (float(clef.get("grade", 1)), float(clef.get("x", 0))))
    return chosen[:MAX_CALLS]


def _json_objects(text):
    """Yield JSON objects embedded in prose or code fences, including nested objects."""
    decoder = json.JSONDecoder()
    index = 0
    while True:
        start = text.find("{", index)
        if start < 0:
            return
        try:
            value, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(value, dict):
            yield value
        index = max(end, start + 1)


def _normalize_reply(value):
    """Validate one decoded object; return None when it is not a clef verdict."""
    if not isinstance(value, dict):
        return None
    present = value.get("present")
    if isinstance(present, str):
        present = present.strip().lower() in {"true", "yes", "1"}
    if not isinstance(present, bool):
        return None
    clef = str(value.get("clef", "unknown")).strip().lower().replace("_", " ").replace("-", " ")
    aliases = {
        "g": "treble", "g clef": "treble", "treble clef": "treble",
        "f": "bass", "f clef": "bass", "bass clef": "bass",
        "c": "alto", "c clef": "alto", "alto clef": "alto",
        "tenor clef": "tenor", "none": "none", "no": "none", "": "unknown",
    }
    clef = aliases.get(clef, clef)
    if clef not in MODEL_KINDS:
        clef = "unknown"
    confidence = value.get("confidence")
    if isinstance(confidence, bool) or confidence is None:
        return None
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        return None
    if not 0.0 <= confidence <= 1.0:
        return None
    return {"present": present, "clef": clef, "confidence": confidence}


def parse_reply(text):
    """从模型回复里取出 JSON；带代码围栏、解释文字或嵌套对象也能解析。"""
    if not isinstance(text, str) or not text.strip():
        return None
    for value in _json_objects(text):
        reply = _normalize_reply(value)
        if reply is not None:
            return reply
    return None


def _settings():
    """读取开关和接口参数；缺开关或密钥就返回 None，功能静默关闭。"""
    flag = os.environ.get("MUSICRECOGNITION_CLEF_REVIEW", "").strip().lower()
    if flag not in {"1", "true", "yes", "on"}:
        return None
    base = os.environ.get("MUSICRECOGNITION_CLEF_REVIEW_BASE_URL", "").strip().rstrip("/")
    key = os.environ.get("MUSICRECOGNITION_CLEF_REVIEW_API_KEY", "").strip()
    model = os.environ.get("MUSICRECOGNITION_CLEF_REVIEW_MODEL", "deepseek-v4.1-flash").strip() or "deepseek-v4.1-flash"
    if not base or not key:
        print("clef-review disabled: base URL or API key is missing", file=sys.stderr)
        return None
    # 有些 OpenAI 兼容网关要求稳定的会话头；没配置时每次运行用一个随机值。
    session = os.environ.get("MUSICRECOGNITION_CLEF_REVIEW_SESSION", "").strip() or uuid.uuid4().hex
    return base, key, model, session


def _client(settings, timeout=TIMEOUT_SECONDS, max_retries=RETRIES):
    """Build one official SDK client for this page; 漏认扫描可传更长的推理超时."""
    if OpenAI is None:
        raise RuntimeError("clef-review requires the openai package")
    base, key, _, session = settings
    return OpenAI(
        base_url=base,
        api_key=key,
        timeout=timeout,
        max_retries=max_retries,
        default_headers={
            "Accept": "application/json",
            "User-Agent": "MusicRecognition/1.0",
            "x-opencode-session": session,
        },
    )


def _ask(client, model, png):
    """把一张 PNG 发给 OpenAI 兼容接口，返回解析好的字典。"""
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        max_tokens=MAX_TOKENS,
        messages=[
            {"role": "system", "content": "你是乐谱校对助手，只回答 JSON。"},
            {"role": "user", "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}},
            ]},
        ],
    )
    content = response.choices[0].message.content if response.choices else None
    return parse_reply(content)


def _crop_box(clef, data, size):
    """按行距裁出谱号周围的小图；坐标是谱号包围框中心（Java 侧导出的）。"""
    interline = float(data.get("interline") or 20)
    x = float(clef.get("x") or 0)
    y = float(clef.get("y") or 0)
    half_width = max(float(clef.get("w") or 0) * 2, interline * 5)
    half_height = max(float(clef.get("h") or 0) * 2, interline * 6)
    left = int(max(0, x - half_width))
    top = int(max(0, y - half_height))
    right = int(min(size[0], x + half_width))
    bottom = int(min(size[1], y + half_height))
    if right - left < 8 or bottom - top < 8:
        return None
    return left, top, right, bottom


def _warning(clef, reply):
    """把模型结论和引擎结论对照，只有足以让人复核时才生成一条提示。"""
    engine = engine_kind(clef.get("shape"))
    if engine is None:
        return None
    if not reply["present"]:
        if reply["confidence"] < MIN_CONFIDENCE:
            return None
        verdict, model = "missing", None
    else:
        model = reply["clef"]
        if model in {"none", "unknown"} or model == engine:
            return None
        # 上低音谱号少见，模型很可能统一说成低音谱号，不据此报“认错”。
        if engine == "baritone" or reply["confidence"] < MIN_CONFIDENCE:
            return None
        verdict = "mismatch"
    try:
        measure = int(clef.get("measure"))
        staff = int(clef.get("staffInPart"))
        grade = float(clef.get("grade") or 0)
    except (TypeError, ValueError):
        return None
    fields = [
        f"measure={measure}", f"staff={staff}", f"engine={engine}",
        f"verdict={verdict}", f"grade={grade:.3f}", f"confidence={reply['confidence']:.3f}",
    ]
    if model:
        fields.append(f"model={model}")
    return PREFIX + ";".join(fields)


def review(data, image, ask=None, on_progress=None):
    """对候选谱号逐个抽查。image 是已打开的 PIL 图像，ask 可注入（测试用）。"""
    spots = candidates(data)
    if not spots:
        return []
    # 向调用方报告本阶段内 0–100 的完成比例；可选抽查的进度不能影响主流程。
    def emit_progress(completed):
        if on_progress is None:
            return
        try:
            on_progress(min(100, int(round(100 * completed / max(1, len(spots))))), "clef-review")
        except Exception:
            pass
    client = None
    if ask is None:
        settings = _settings()
        if settings is None:
            return []
        client = _client(settings)
        model = settings[2]
        ask = lambda png: _ask(client, model, png)
    warnings = []
    calls = 0
    deadline = time.monotonic() + REVIEW_BUDGET_SECONDS
    try:
        for clef in spots:
            if time.monotonic() >= deadline:
                print("clef-review skipped: time budget exhausted", file=sys.stderr)
                break
            box = _crop_box(clef, data, image.size)
            if box is None:
                continue
            buffer = io.BytesIO()
            image.crop(box).save(buffer, format="PNG")
            calls += 1
            try:
                reply = ask(buffer.getvalue())
            except Exception as error:  # 网络/网关错误只跳过，不拖垮识别。
                emit_progress(calls)
                print(f"clef-review skipped: {error}", file=sys.stderr)
                continue
            emit_progress(calls)
            warning = _warning(clef, reply) if reply else None
            if warning:
                warnings.append(warning)
    finally:
        if client is not None:
            client.close()
    if calls:
        print(f"CLEF_REVIEW calls={calls} warnings={len(warnings)}", flush=True)
    return warnings


def review_file(data, path, ask=None, on_progress=None):
    """pipeline 的入口：从识别图读图，返回要追加的警告。"""
    if not candidates(data):
        return []
    if ask is None and _settings() is None:
        return []
    try:
        with Image.open(path) as image:
            return review(data, image, ask, on_progress=on_progress)
    except Exception as error:  # 抽查是可选功能，读图失败也不能影响识别。
        print(f"clef-review skipped: {error}", file=sys.stderr)
        return []
