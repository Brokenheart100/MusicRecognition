"""PDF/SVG drawing and preview helpers for rendered annotations."""
from __future__ import annotations

import base64
import html
import json
import mimetypes
from pathlib import Path
from typing import Any, cast

# 取出 PDF 页的内容流指令；导出后用它比对原谱指令有没有被改动。
def page_operations(page) -> list[Any]:
    stream = page.get_contents()
    assert stream is not None
    return stream.operations


# 统一用 UTF-8、保留中文、缩进 2 格写 JSON，产物方便人直接看。
def save_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

# 把已放置的标注画到 PDF 叠层上：先换算成 PDF 坐标，再画文字和八度点。
# page_height 用来翻转 y 轴：图片 y 向下，PDF y 向上。
def draw_pdf_labels(document, annotations, factor, page_height, color="#000000"):
    current = None
    for item in annotations:
        if item["status"] != "placed":
            continue
        item_color = item.get("color") or color
        # 颜色相同时不重复设置，减少 PDF 指令数量。
        if item_color != current:
            document.setFillColorRGB(*(int(item_color[i:i+2], 16) / 255 for i in (1, 3, 5)))
            current = item_color
        # labelBounds 是图片像素坐标，乘以 factor 变成 PDF 点。
        x, y, _, _ = item["labelBounds"]
        bx, by = item["baselineOffset"]
        # 字号同样按 factor 换算成 PDF 点。
        document.setFont("PocFont", item["fontSize"] * factor)
        document.drawString((x+bx)*factor, page_height-(y+by)*factor, item["text"])
        # 八度点是实心小圆，坐标是相对标注框的像素偏移。
        for dx, dy, radius in item["dots"]:
            document.circle((x+dx)*factor, page_height-(y+dy)*factor, radius*factor, stroke=0, fill=1)


# 把字体里用到的字符导出成 SVG 路径，浏览器不装字体也能正确显示。
# 这样网页预览和 PDF 的排版完全一致。
def web_glyphs(font_path: Path, annotations: list[dict[str, Any]]) -> dict[str, Any]:
    # Document outlines keep browser SVG and PDF geometry independent of installed client fonts.
    from fontTools.ttLib import TTFont as OutlineFont
    from fontTools.pens.svgPathPen import SVGPathPen
    with OutlineFont(str(font_path)) as font:
        tables = cast(Any, font)
        # 0x0002 是字体的“禁止嵌入”许可位；不允许嵌入就直接拒绝。
        if tables["OS/2"].fsType & 0x0002:
            raise ValueError("This font does not permit document embedding")
        glyph_set, cmap = font.getGlyphSet(), font.getBestCmap()
        assert cmap is not None
        # 逐个字符取出轮廓路径和前进宽度，前端按同样宽度排版。
        characters = {}
        for char in sorted(set("".join(n["text"] for n in annotations))):
            name = cmap[ord(char)]
            pen = SVGPathPen(glyph_set)
            glyph_set[name].draw(pen)
            characters[char] = {"path":pen.getCommands(),"advance":tables["hmtx"].metrics[name][0]}
        return {"unitsPerEm":tables["head"].unitsPerEm,"characters":characters}


# 生成一个自包含的 HTML 预览：原图转 base64 内嵌，标注用 SVG 画在上面。
# 不依赖本地服务或字体，双击就能打开检查。
def svg_preview(image_path, font_path, annotations, width, height, color="#000000"):
    # 图片和字体都转成 base64 塞进 HTML，单个文件就能发给别人看。
    source = base64.b64encode(image_path.read_bytes()).decode()
    source_mime = mimetypes.guess_type(image_path.name)[0] or "application/octet-stream"
    font = base64.b64encode(font_path.read_bytes()).decode()
    elements, anchors = [], []
    for item in annotations:
        hx, hy, hw, hh = item["bounds"]
        # 橙色框是识别出的符头位置；标注没放上也画，方便对位置。
        anchors.append(f'<rect x="{hx}" y="{hy}" width="{hw}" height="{hh}" fill="none" stroke="#e56b12" stroke-width="1"/>')
        if item["status"] != "placed":
            continue
        x, y, _, _ = item["labelBounds"]
        bx, by = item["baselineOffset"]
        # 悬停提示带符头 id、音高和谱表，排错时一眼能对上。
        title = html.escape(f"Inter {item['interId']} | {item['step']} alter={item['alter']} octave={item['octave']} | staff {item['staff']}")
        item_color = item.get("color") or color
        elements.append(f'<g fill="{item_color}"><title>{title}</title><text x="{x+bx}" y="{y+by}" font-size="{item["fontSize"]}">{html.escape(item["text"])}</text>')
        for dx, dy, radius in item["dots"]:
            elements.append(f'<circle cx="{x+dx}" cy="{y+dy}" r="{radius}"/>')
        elements.append('</g>')
    # 预览页顶部汇总：检测到多少符头、自动放置多少、多少要人工。
    pending = [n for n in annotations if n["status"] != "placed"]
    summary = f"检测到 {len(annotations)} 个符头；已自动放置 {len(annotations)-len(pending)} 个标注；{len(pending)} 个需要人工放置。"
    pending_text = "；".join(f"谱表 {n['staff']}，音高 {n['step']}{n['octave']}，原图位置 {n['bounds'][0]}, {n['bounds'][1]}" for n in pending)
    # 整页 HTML 一次拼出来，样式和交互都很轻。
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>原谱标注 P0</title><link rel="icon" href="data:,">
<style>@font-face{{font-family:PocFont;src:url(data:font/ttf;base64,{font})}}body{{margin:0;background:#edf1f5;font:14px system-ui;color:#182b42}}header{{position:sticky;top:0;background:#fff;padding:14px 24px;z-index:2;box-shadow:0 1px 8px #bbc4ce}}h1{{font-size:20px;margin:0 0 8px}}button,input{{margin-right:12px}}main{{padding:20px;overflow:auto}}svg{{background:white;box-shadow:0 5px 24px #bcc5cd}}#labels{{font-family:PocFont;fill:{color}}}#anchors{{display:none}}a{{color:#1252a3;margin-right:18px}}</style>
<header><h1>原谱音高辅助标注 · P0 诊断视图</h1>
<p>固定 C 对照：C4=1；高低点表示八度。附加数字是音高提示，不是指法。识别结果尚待校对。PDF 输入在此显示临时正向识别视图，导出保留原页旋转与裁剪。</p>
<p role="status">{summary}</p><details><summary>待放置的音符</summary><p>{html.escape(pending_text) or '无'}</p></details>
<label><input type="checkbox" checked onchange="document.querySelector('#labels').style.display=this.checked?'':'none'">显示标注</label>
<label><input type="checkbox" onchange="document.querySelector('#anchors').style.display=this.checked?'block':'none'">显示识别符头框</label>
<label>缩放 <input id="zoom" type="range" min="50" max="200" value="75" step="25" oninput="document.querySelector('svg').style.width=this.value+'%';document.querySelector('#scale').textContent=this.value+'%' "><span id="scale">75%</span></label>
<a href="original.pdf">底图 PDF</a><a href="annotated.pdf">标注 PDF</a><a href="annotations.json">坐标 JSON</a>
</header><main><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" style="width:75%">
<image href="data:{source_mime};base64,{source}" width="{width}" height="{height}"/>
<g id="anchors">{''.join(anchors)}</g><g id="labels">{''.join(elements)}</g></svg></main></html>'''
