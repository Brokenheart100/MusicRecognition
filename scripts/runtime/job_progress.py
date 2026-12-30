"""识别/排版阶段进度：向宿主 Worker 输出机器可读的进度标记。

进度只在 Worker 显式开启（MUSICRECOGNITION_PROGRESS=1）时输出，手动运行脚本不会
多出标记行。百分比表示已完成的阶段进度（按阶段权重估算的里程碑），不是耗时预测，
也不是识别准确率；运行中的进度最多到 99，由 C# 在任务真正就绪后落成 100。
"""
import json
import os
import re
import sys

PREFIX = "@@musicrecognition/progress "
ENV = "MUSICRECOGNITION_PROGRESS"
MAX_RUNNING_PERCENT = 99

# Audiveris 5.11 的批处理步骤顺序（来自 StepMonitoring 日志行）。
# 只用于把引擎内部的真实步骤映射到识别进度，不依赖每一步的耗时。
AUDIVERIS_STEPS = (
    "LOAD", "BINARY", "SCALE", "GRID", "HEADERS", "STEM_SEEDS", "BEAMS",
    "LEDGERS", "HEADS", "STEMS", "REDUCTION", "CUE_BEAMS", "TEXTS",
    "MEASURES", "CHORDS", "CURVES", "SYMBOLS", "LINKS", "RHYTHMS", "PAGE",
)
_AUDIVERIS_STEP = re.compile(r"StepMonitoring\s+\d+\s*\|\s*([A-Z_]+)")
_last_percent = -1


def enabled():
    """Worker 启动脚本时通过环境变量显式开启进度标记。"""
    return os.environ.get(ENV) == "1"


def reset():
    """测试或同一进程内复用多个阶段时清空单调进度。"""
    global _last_percent
    _last_percent = -1


def report(percent, stage):
    """输出一条进度标记；未开启、非法值或倒退都会被安全处理。"""
    global _last_percent
    if not enabled():
        return
    try:
        value = int(round(float(percent)))
    except (TypeError, ValueError):
        return
    value = max(0, min(MAX_RUNNING_PERCENT, value))
    # 同一进程里只前进不后退；重复值、倒退或阶段切换的旧报告直接忽略。
    if value <= _last_percent:
        return
    _last_percent = value
    payload = json.dumps({"percent": value, "stage": str(stage or "")[:64]}, ensure_ascii=False, separators=(",", ":"))
    print(PREFIX + payload, file=sys.stdout, flush=True)


def audiveris_step_percent(line, start, end):
    """把一行 Audiveris 输出解析成阶段内进度；不是步骤行就返回 None。"""
    match = _AUDIVERIS_STEP.search(line or "")
    if not match:
        return None
    step = match.group(1)
    if step not in AUDIVERIS_STEPS:
        return None
    index = AUDIVERIS_STEPS.index(step)
    fraction = (index + 1) / len(AUDIVERIS_STEPS)
    return int(round(start + (end - start) * fraction)), step.lower()
