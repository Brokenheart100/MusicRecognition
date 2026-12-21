"""Isolated P1 tool adapter. All pitch/numbering business rules live in C#.

Tools must be provisioned before worker startup; never downloads or installs at runtime.
Each attempt uses a fresh directory. Only validated output is atomically published.
This entry point only parses CLI arguments and dispatches to the operation modules.
"""
import argparse
import sys
import time
from pathlib import Path


def build_parser():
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
    parser.add_argument("--engine", choices=["audiveris", "copisteria"], default="audiveris")
    parser.add_argument("--music-family", choices=["auto", "bravura", "leland", "primus"], default="auto")
    # 本机运行时把引擎和预编译适配器装在仓库外；未传时保持 .tools 下的开发布局。
    parser.add_argument("--audiveris-root", type=Path)
    parser.add_argument("--adapter-classes", type=Path)
    # 区域重识别把整页 OCR 强制跑到临时 raw，避免覆盖 canonical raw；普通识别不传。
    parser.add_argument("--raw", type=Path)
    # 区域重识别替换掉的旧 raw 符头编号，渲染时跳过它们。
    parser.add_argument("--removed", type=Path)
    return parser


def dispatch(args):
    """按 operation 分派；模块导入延迟到这里，保证本模块可安全导入。"""
    sys.path.insert(0, str(args.root / "scripts" / "runtime"))
    local_runtime = Path(__file__).resolve().parent
    if str(local_runtime) not in sys.path:
        sys.path.append(str(local_runtime))
    from operations.common import write_error
    from operations.recompute import recompute
    from operations.recognize import recognize
    from operations.render import render

    error_path = args.job / "error.json"
    error_path.unlink(missing_ok=True)
    # 计时起点；最终耗时写进 manifest，便于观察识别性能。
    started = time.monotonic()
    # 整个流程包在 try 里：任何失败都先写 error.json 再原样抛出。
    # error.json 是 C# 侧读取失败原因的约定文件。
    try:
        if args.operation == "recognize":
            recognize(args, started)
        elif args.operation == "render":
            render(args)
        else:
            recompute(args)
    # 统一兜底：把异常翻译成稳定的错误码，写进任务目录的 error.json。
    except Exception as error:
        write_error(error_path, error)
        # 重新抛出，让进程以非 0 退出码结束，Worker 才能感知失败。
        raise


def main(argv=None):
    args = build_parser().parse_args(argv)
    dispatch(args)


def __getattr__(name):
    """兼容旧入口的模块级辅助函数导入，不在导入时加载工具依赖。"""
    targets = {
        "PipelineError": ("operations.common", "PipelineError"),
        "validate": ("operations.common", "validate"),
        "run": ("operations.common", "run"),
        "rebuild_engine_musicxml": ("operations.recompute", "rebuild_engine_musicxml"),
    }
    target = targets.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    runtime = Path(__file__).resolve().parent
    if str(runtime) not in sys.path:
        sys.path.insert(0, str(runtime))
    module = __import__(target[0], fromlist=[target[1]])
    return getattr(module, target[1])


if __name__ == "__main__":
    main()
