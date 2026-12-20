"""找漏认的印刷谱号：模板匹配只产候选，模型抽查只补确认证据。

现有 clef_review 只能复核“引擎已经认出来的谱号”；如果行中的换谱号整个漏认，
它就没有候选可查。这里反过来，从识别图里找所有像谱号的位置，再和引擎结果对账：
- 同一位置已有谱号：正常，交给 clef_review 继续抽查。
- 同一位置引擎没有谱号：作为候选交给 clef_gate；接受、待确认和跳过音符都由门禁决定。
- 模板匹配是图像证据，不是乐理推断；本模块不决定音高或页面放行。
"""
import io
import sys

from PIL import Image

from clef.gate import AUTO_ACCEPT_SCORE
from clef.review import _ask, _client, _settings, engine_kind
from clef.scan_geometry import (
    CLEF_CENTER_TOLERANCE,
    CONFIRM_CONFIDENCE,
    KIND_NAMES,
    MAX_CANDIDATES,
    MAX_CLEF_HEIGHT,
    MAX_PER_TEMPLATE,
    MIN_CLEF_HEIGHT,
    NOTEHEAD_OVERLAP,
    SCALES,
    SCORE_MIN,
    TEMPLATE_GRADE,
    TEMPLATE_GRADE_MARGIN,
    VERSION,
    _append_candidate,
    _crop_candidate,
    _dedupe,
    _diagnostic,
    _has_notes_after,
    _measure_at,
    _near_known,
    _near_notehead,
    _next_system_has_clef,
    _number,
    _staff_map,
    staff_bands,
)
from clef.scan_templates import _match, available, cv2, np, templates

def needs_model(candidate):
    """只有本地证据不足、尚未达到自动接受线的候选才需要模型补充证据。

    已达接受线的候选由 clef_gate 直接接受，再问模型既多一次请求，也可能被
    模型误否；低于 SCORE_MIN 的候选连候选资格都没有，同样不交给模型。
    """
    score = _number(candidate.get("score"))
    return SCORE_MIN <= score < AUTO_ACCEPT_SCORE


def confirm(candidates, data, image, ask):
    """让模型复核灰区候选；模型只能补充确认证据，不能抹掉候选。

    模型否决、种类不符、置信度不足或裁图失败时，候选仍以未确认状态保留，
    由 clef_gate 按待确认处理；否则候选一消失，页面就会拿错谱号静默导出。
    """
    kept = []
    for candidate in candidates:
        if not needs_model(candidate):
            kept.append(candidate)
            continue
        box = _crop_candidate(data, image, candidate)
        if box is None:
            kept.append(candidate)
            continue
        buffer = io.BytesIO()
        image.crop(box).save(buffer, format="PNG")
        try:
            reply = ask(buffer.getvalue())
        except Exception as error:  # 网络失败不能拖垮识别；保留未确认候选交给阈值判断。
            print(f"clef-scan confirm skipped: {error}", file=sys.stderr)
            kept.append(candidate)
            continue
        if not reply:
            kept.append(candidate)
            continue
        if not reply.get("present") or reply.get("clef") != candidate["kind"]:
            kept.append(candidate)
            continue
        confidence = _number(reply.get("confidence"))
        if confidence < CONFIRM_CONFIDENCE:
            kept.append(candidate)
            continue
        candidate["confirmed"] = True
        candidate["confidence"] = round(confidence, 3)
        kept.append(candidate)
    return kept


def scan(data, image, ask=None, confirm_candidates=True, diagnostics=None):
    """扫描一页识别图，返回引擎漏认的谱号候选（不改 data、不改音高）。

    diagnostics 为可选列表；传入时记录每个模板/尺度峰值的接受或拒绝原因。
    """
    if not available():
        return []
    if cv2 is None or np is None:
        return []
    gray = np.asarray(image.convert("L"))
    found = _match(gray, data, diagnostics)
    if not found:
        return []
    client = None
    if confirm_candidates and ask is None:
        settings = _settings()
        if settings is not None:
            try:
                client = _client(settings)
                ask = lambda png: _ask(client, settings[2], png)
            except Exception as error:  # SDK 缺失或配置错误时，仍保留本地视觉候选。
                print(f"clef-scan confirm disabled: {error}", file=sys.stderr)
    try:
        if confirm_candidates and ask is not None:
            found = confirm(found, data, image, ask)
    finally:
        if client is not None:
            client.close()
    return found


def scan_file(data, path, ask=None, diagnostics=None):
    """pipeline 入口：从识别图读图并扫描；OpenCV 缺失时返回空列表。"""
    if not available():
        return []
    try:
        with Image.open(path) as image:
            return scan(data, image, ask, diagnostics=diagnostics)
    except Exception as error:  # 扫描是保护性检查，读图失败至少不要让异常伪装成识别错误。
        print(f"clef-scan skipped: {error}", file=sys.stderr)
        return []



def describe(candidates):
    """给失败卡片用的人话：点出小节、谱表、谱号种类和证据强度。"""
    if not candidates:
        return "引擎漏认了印刷谱号，但证据不足，无法自动定位"
    parts = []
    for item in candidates[:2]:
        name = KIND_NAMES.get(item["kind"], item["kind"])
        evidence = f"模板匹配 {item['score']:.2f}"
        if item.get("confirmed"):
            evidence += f"，模型确认 {item['confidence']:.2f}"
        parts.append(f"第{item['measure']}小节第{item['staffInPart'] + 1}谱表 {name}（{evidence}）")
    tail = "；".join(parts)
    if len(candidates) > 2:
        tail += f"等 {len(candidates)} 处"
    return f"引擎漏认了印刷谱号：{tail}。这些位置前后的音高可能整段不对，本页暂不生成简谱。"
