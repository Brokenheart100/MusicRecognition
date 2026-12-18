"""从当前谱号时间轴生成待人工复核的基准注解，并输出本地查看页。"""
import argparse
import base64
import html
import io
import json
from pathlib import Path
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from clef_timeline import build_engine_clef_timeline

ANNOTATION_SCHEMA_VERSION = 1


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _staff_geometry(data):
    result = {}
    for staff in data.get("staves") or []:
        staff_id = staff.get("id")
        if staff_id is None:
            continue
        top = staff.get("top") or []
        bottom = staff.get("bottom") or []
        if not top or not bottom:
            continue
        top_y = sum(_number(value) for value in top) / len(top)
        bottom_y = sum(_number(value) for value in bottom) / len(bottom)
        result[int(staff_id)] = {
            "left": _number(staff.get("left"), 0.0),
            "centerY": (top_y + bottom_y) / 2.0,
        }
    return result


def _event_y(event, geometry):
    bbox = event.get("bbox") or []
    if len(bbox) == 4:
        return round(_number(bbox[1]) + _number(bbox[3]) / 2.0, 1)
    geometry = geometry or {}
    return round(_number(geometry.get("centerY"), 0.0), 1)


def _role(event, geometry, interline):
    if event.get("courtesy"):
        return "courtesy"
    left = _number((geometry or {}).get("left"), 0.0)
    x = _number(event.get("x"), 0.0)
    return "system_start" if left > 0 and x <= left + 3.0 * interline else "inline"


def build_page(data, task_dir, font_family="unknown"):
    """从 notes-1.json 的 clefTimeline 或引擎 clefs 生成单页待复核注解。"""
    timeline = data.get("clefTimeline") or build_engine_clef_timeline(data)
    interline = _number(data.get("interline"), 20.0) or 20.0
    geometry = _staff_geometry(data)
    events = []
    for entry in timeline.get("staves") or []:
        staff_id = int(entry.get("staff", -1))
        staff_geometry = geometry.get(staff_id)
        for event in entry.get("events") or []:
            events.append({
                "system": entry.get("system"),
                "staff": staff_id,
                "staffInPart": entry.get("staffInPart"),
                "x": event.get("x"),
                "y": _event_y(event, staff_geometry),
                "kind": event.get("kind"),
                "size": event.get("size", "normal"),
                "courtesy": bool(event.get("courtesy")),
                "role": _role(event, staff_geometry, interline),
                "provenance": event.get("source", "timeline"),
                "score": event.get("confidence"),
            })
    events.sort(key=lambda item: (item.get("system") if item.get("system") is not None else 0, item.get("staff"), _number(item.get("x"))))
    return {
        "id": Path(task_dir).name,
        "taskDir": str(Path(task_dir)),
        "fontFamily": str(font_family or "unknown"),
        "interline": interline,
        "reviewed": False,
        "clefs": events,
        "notes": [],
    }


def merge_annotations(documents):
    """合并多份注解文档，保留每页 reviewed 和注解 schemaVersion，并拒绝重复页。"""
    if not documents:
        raise ValueError("merge requires at least one annotation document")
    pages = []
    seen = set()
    for index, document in enumerate(documents, 1):
        if not isinstance(document, dict):
            raise ValueError(f"annotation #{index} must be a JSON object")
        version = document.get("schemaVersion")
        if version != ANNOTATION_SCHEMA_VERSION:
            raise ValueError(f"annotation #{index} has unsupported schemaVersion: {version!r}")
        items = document.get("pages")
        if not isinstance(items, list):
            raise ValueError(f"annotation #{index} requires pages list")
        for page in items:
            if not isinstance(page, dict):
                raise ValueError("each annotation page must be an object")
            page_id = page.get("id")
            if not page_id:
                raise ValueError("each annotation page requires id")
            if page_id in seen:
                raise ValueError("duplicate annotation page id: " + str(page_id))
            seen.add(page_id)
            pages.append(page)
    if not pages:
        raise ValueError("merge requires at least one page")
    return {"schemaVersion": ANNOTATION_SCHEMA_VERSION, "pages": pages}


def _crop_data_uri(image, event, interline):
    x = _number(event.get("x"), 0.0)
    y = _number(event.get("y"), 0.0)
    half_w = max(60, int(round(4.5 * interline)))
    half_h = max(50, int(round(3.5 * interline)))
    left = max(0, int(round(x - half_w)))
    top = max(0, int(round(y - half_h)))
    right = min(image.width, int(round(x + half_w)))
    bottom = min(image.height, int(round(y + half_h)))
    if right - left < 4 or bottom - top < 4:
        return ""
    buffer = io.BytesIO()
    image.crop((left, top, right, bottom)).save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def render_html(page, task_dir):
    """生成只读浏览 + JSON 文本编辑的本地复核页。"""
    source = Path(task_dir) / "raw" / "recognition.png"
    image = Image.open(source) if source.exists() else None
    rows = []
    for index, event in enumerate(page.get("clefs") or [], 1):
        data_uri = _crop_data_uri(image, event, _number(page.get("interline"), 18.0)) if image else ""
        image_html = "<img src=\"" + data_uri + "\" width=\"180\">" if data_uri else "无裁剪图"
        rows.append(
            "<tr><td>" + str(index) + "</td><td>" + image_html + "</td>"
            + "<td>" + html.escape(str(event.get("system"))) + "</td>"
            + "<td>" + html.escape(str(event.get("staff"))) + "</td>"
            + "<td>" + html.escape(str(event.get("x"))) + "</td>"
            + "<td>" + html.escape(str(event.get("kind"))) + "</td>"
            + "<td>" + html.escape(str(event.get("size"))) + "</td>"
            + "<td>" + html.escape(str(event.get("courtesy"))) + "</td>"
            + "<td>" + html.escape(str(event.get("role"))) + "</td>"
            + "<td>" + html.escape(str(event.get("provenance"))) + "</td>"
            + "<td>" + html.escape(str(event.get("score"))) + "</td></tr>"
        )
    text = html.escape(json.dumps(page, ensure_ascii=False, indent=2))
    template = "\n".join([
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">",
        "<title>谱号注解复核</title><style>body{font-family:sans-serif;margin:20px}table{border-collapse:collapse}td,th{border:1px solid #888;padding:4px 8px;font-size:12px}img{display:block}#json{width:100%;height:500px;font-family:monospace}</style></head><body>",
        "<h1>谱号注解复核</h1><p>页面 ID：<b>__PAGE_ID__</b>。请对照裁剪图，在下方 JSON 中直接修改 kind/size/courtesy/role 或增删 clefs；完成后下载 JSON 并人工复核。</p>",
        "<table><thead><tr><th>#</th><th>裁剪</th><th>system</th><th>staff</th><th>x</th><th>kind</th><th>size</th><th>courtesy</th><th>role</th><th>provenance</th><th>score</th></tr></thead><tbody>",
        "__ROWS__",
        "</tbody></table><h2>可编辑 JSON</h2><textarea id=\"json\">__JSON__</textarea><p><button id=\"download\">下载修改后的 JSON</button></p>",
        "<script>document.getElementById(\"download\").addEventListener(\"click\", function(){",
        "var text=document.getElementById(\"json\").value;",
        "var blob=new Blob([text],{type:\"application/json\"});",
        "var link=document.createElement(\"a\");",
        "link.href=URL.createObjectURL(blob);link.download=\"clef-annotation.json\";link.click();",
        "});</script></body></html>",
    ])
    return template.replace("__PAGE_ID__", html.escape(str(page.get("id")))).replace("__ROWS__", "".join(rows)).replace("__JSON__", text)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate or merge clef benchmark annotation drafts.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--task-dir")
    source.add_argument("--merge", nargs="+", metavar="ANNOTATION", help="merge annotation JSON files into one multi-page annotation")
    parser.add_argument("--output", required=True)
    parser.add_argument("--html")
    parser.add_argument("--font-family")
    args = parser.parse_args(argv)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.merge:
        if args.html:
            parser.error("--html requires --task-dir")
        documents = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.merge]
        annotation = merge_annotations(documents)
        output.write_text(json.dumps(annotation, ensure_ascii=False, indent=2), encoding="utf-8")
        reviewed = sum(1 for page in annotation["pages"] if page.get("reviewed") is True)
        print("annotation:", output)
        print("pages:", len(annotation["pages"]), "reviewed:", reviewed)
        return
    task_dir = Path(args.task_dir)
    raw = task_dir / "raw"
    data = json.loads((raw / "notes-1.json").read_text(encoding="utf-8"))
    manifest_path = raw / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    family = args.font_family or manifest.get("musicFamily") or "unknown"
    page = build_page(data, task_dir, family)
    annotation = {"schemaVersion": ANNOTATION_SCHEMA_VERSION, "pages": [page]}
    output.write_text(json.dumps(annotation, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.html:
        html_path = Path(args.html)
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(render_html(page, task_dir), encoding="utf-8")
    print("annotation:", output)
    print("clefs:", len(page["clefs"]), "reviewed:", page["reviewed"])


if __name__ == "__main__":
    main()
