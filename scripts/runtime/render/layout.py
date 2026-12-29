"""Automatic annotation placement and chord stacking layout."""
from __future__ import annotations

from collections import Counter, defaultdict
import math
from pathlib import Path
from typing import Any

import numpy as np

from render.labels import label_geometry

# 按优先级生成候选位置：先谱表下方、再上方、再左右。
# 每个方向从近到远，再左右微移，共五档偏移。
# 生成器逐个产出，调用方找到合适的就停。
def layout_candidates(bounds, width, height, interline, staff=None, reach=7, side_reach=2, spread=2):
    """Bounded, tiered search: below, above, right, left, for one measured size."""
    left, top, right, bottom = bounds
    cx, cy = (left+right)/2, (top+bottom)/2
    # 步长取 0.2 倍行距、最少 2 像素，避免候选点密到重复。
    gap, step = max(2, round(interline*.2)), max(2, round(interline*.2))
    # 同一距离再左右错开 0/±1/±2 步；fallback 可以扩大搜索宽度。
    shifts = [0] + [sign * step * level for level in range(1, spread + 1) for sign in (-1, 1)]
    # 知道谱表边界时从谱表外缘往外找，避免候选压到谱线。
    below = max(bottom, staff['bottom']) if staff else bottom
    above = min(top, staff['top']) if staff else top
    # 默认下方/上方最远找 7 倍行距；fallback 传更大的 reach 扩大范围。
    for direction in ('below', 'above'):
        for distance in range(0, math.ceil(interline*reach)+1, step):
            y = below+gap+distance if direction == 'below' else above-gap-height-distance
            for dx in shifts:
                yield direction, round(cx-width/2+dx), round(y)
    # 默认左右最远 2 倍行距；fallback 可以扩大横向范围。
    for direction in ('right', 'left'):
        for distance in range(0, math.ceil(interline*side_reach)+1, step):
            x = right+gap+distance if direction == 'right' else left-gap-width-distance
            for dy in shifts:
                yield direction, round(x), round(cy-height/2+dy)


# 同一竖列的音越多字号越小：每多一个缩 8%，否则一列数字会挤出谱表。
def chord_font_scale(count: int) -> float:
    """Relative preferred size for the visible notes in a chord."""
    return 1 / (1 + .08 * (max(1, count)-1))


# 布局主函数：给一批符头找到互不重叠、不压符头和谱线的标注矩形，
# 返回每个音最终的位置、字号、颜色和状态。
# notes 来自识别结果，labels 是 C# 标注（可为 None），staves 是谱表边界。
# point_scale 是“每个 PDF 点对应几个图片像素”，用于换算字号。
def layout(notes: list[dict[str, Any]], mask: Any, interline: float, font_path: Path,
           labels: dict[str, Any] | None = None, font_size: int | None = None,
           label_sizes: dict[int, int | None] | None = None, default_color: str = "#000000",
           staves: list[dict[str, Any]] | None = None, point_scale: float = 1/3) -> list[dict[str, Any] | None]:
    # 用积分图（前缀和）实现任意矩形内墨迹数量的 O(1) 查询。
    integral = np.pad(mask.astype(np.int64), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    height, width = mask.shape
    # occupied 记录已被标注占用的像素，防止两个标注叠在一起。
    occupied = np.zeros_like(mask, dtype=bool)
    placed: dict[int, list[int]] = {}
    result: list[dict[str, Any] | None] = [None] * len(notes)
    # 先算每个符头中心点；和弦排序和左右避让都靠它。
    centers = np.array([[n["bounds"][0]+n["bounds"][2]/2,
                         n["bounds"][1]+n["bounds"][3]/2] for n in notes])
    # Use physical PDF points for both the preferred size and the crowded fallbacks.
    # 备选字号 4.5/4/3.5/3 点换算成像素；挤不下时逐级缩小。
    reserve_sizes = tuple(dict.fromkeys(math.ceil(points / point_scale) for points in (4.5, 4, 3.5, 3)))
    # 首选字号在 7~10 点之间，并与行距挂钩：行距大就允许大一点。
    preferred_size = max(math.ceil(7 / point_scale), min(round(10 / point_scale), round(interline * 1.55)))
    sizes = label_sizes or {}
    # 每个音可以单独指定字号；没指定的才用自适应字号。
    requested_sizes = {i: sizes.get(n['interId'], font_size) for i, n in enumerate(notes)}
    # 同一谱表上同时发声的音要共用一列、从上到下排列：同一和弦 id 的音
    # 本来是原子组，不同声部或缺少和弦 id 的音若起音位置只差几个像素，
    # 也合并进同一竖列。否则先放低音声部时它会占近槽/抢到上方，导致
    # 低音标注排在高音标注上面。
    column_for: dict[int, tuple[str, int]] = {}
    # 同一和弦（或单个音）先作为不可拆分的原子组；组内位移的符头由
    # chordX 保持共同锚点，缺字段的旧数据/手工补录退回平均中心 x。
    chord_groups: dict[tuple[Any, ...], list[int]] = {}
    for index, note in enumerate(notes):
        raw_key = (note.get('system', 0), note.get('staff', 0), note.get('chordId') or ('single', index))
        chord_groups.setdefault(raw_key, []).append(index)
    entries = []
    for members in chord_groups.values():
        anchors = [float(notes[i]['chordX']) for i in members if notes[i].get('chordX') is not None]
        anchor = sum(anchors)/len(anchors) if anchors else float(np.mean(centers[members, 0]))
        first = notes[members[0]]
        entries.append((first.get('system', 0), first.get('staff', 0), str(first.get('measure', first.get('xmlMeasure', ''))), anchor, members[0], members))
    # 起音位置容差取 0.2 倍行距（至少 3px）：跨声部同时音通常差 0–2px，
    # 相邻节奏位置则远大于此，不会被误并成一列。
    column_tolerance = max(3.0, interline * .2)
    column_index = -1
    column_group: tuple[Any, ...] | None = None
    column_anchor = 0.0
    for system, staff, measure, anchor, _, members in sorted(entries, key=lambda e: e[:5]):
        group = (system, staff, measure)
        if group != column_group or anchor - column_anchor > column_tolerance:
            column_index += 1
            column_group, column_anchor = group, anchor
        for index in members:
            column_for[index] = ('column', column_index)
    # 取 C# 给的人工标注位置/隐藏设置；没有标注时返回空字典。
    def placement_for(note: dict[str, Any]) -> dict[str, Any]:
        return (labels.get(str(note["interId"]), {}).get("placement") or {}) if labels else {}
    # Count displayed notes per vertical column, including fixed/manual members.
    # Hidden labels take no stack space. Determine sizes before manual placements.
    # 统计每个竖列里“要显示”的音数（含人工固定项）；隐藏的标注不占位置。
    column_counts = Counter(column_for[i] for i, n in enumerate(notes) if not placement_for(n).get('hidden', False))
    # 竖列越长字号越小，但不会小于最小备选字号。
    preferred_sizes = {i: max(reserve_sizes[0], round(preferred_size * chord_font_scale(column_counts[column_for[i]]))) for i in range(len(notes))}
    # 显式指定了字号的优先，其余用刚才算的自适应字号。
    chosen_sizes: dict[int, int] = {}
    for i in range(len(notes)):
        requested = requested_sizes[i]
        chosen_sizes[i] = preferred_sizes[i] if requested is None else requested
    # 按系统和谱表给音符分组，判断“左右邻音”时用。
    staff_members = defaultdict(list)
    for i, note in enumerate(notes):
        staff_members[note.get('system', 0), note.get('staff', 0)].append(i)
    # 缓存“某个音在某个字号下的几何”，避免重复计算几十次。
    geometries: dict[tuple[int, int], dict[str, Any]] = {}
    # 取（或算）某个音在指定字号下的文字几何。
    def geometry_for(index: int, size: int) -> dict[str, Any]:
        key = (index, size)
        if key not in geometries:
            note = notes[index]
            label = labels[str(note["interId"])] if labels is not None else None
            geometries[key] = label_geometry(note, font_path, size, label)
        return geometries[key]
    # 找一个音所属谱表在 x 处的上下边界，
    # 以及它和上下相邻谱表之间还能用多少空间。
    def staff_at(note, x):
        own = next((s for s in (staves or []) if s['id'] == note.get('staff') and s['system'] == note.get('system')), None)
        if own is None: return None
        # 谱表边界可能是斜的，按 x 在左右端点之间线性插值。
        def lines(s):
            fraction = min(1, max(0, (x-s['left'])/max(1, s['right']-s['left'])))
            return tuple(s[key][0]+fraction*(s[key][1]-s[key][0]) for key in ('top', 'bottom'))
        top, bottom = lines(own)
        # 找同 x 范围内上下相邻的谱表，确定标注不能越过的边界。
        neighbors = [lines(s) for s in (staves or []) if s is not own and s['left']-interline <= x <= s['right']+interline]
        previous = max((b for t, b in neighbors if b < top), default=None)
        following = min((t for t, b in neighbors if t > bottom), default=None)
        # A label may use the whole inter-staff gap, but keep a small safety
        # margin from the neighboring staff. The old midpoint boundary halved
        # the usable height and forced large chords to half size even when the
        # gap was empty.
        margin = max(2, math.ceil(interline*.25))
        # 返回自身边界和允许活动的最小/最大 y。
        return {'top': top, 'bottom': bottom,
                'min': previous+margin if previous is not None else 2,
                'max': following-margin if following is not None else height-2}
    # 判断候选矩形是否可用：不能出图、不能压墨迹、不能压已占位置。
    def suits(rects):
        for x, y, x2, y2 in rects:
            if min(x, y) < 2 or x2 >= width-2 or y2 >= height-2:
                return False
            # 积分图一次算出矩形内墨迹数量；非 0 说明会盖住符头或谱线。
            if integral[y2, x2]-integral[y, x2]-integral[y2, x]+integral[y, x]:
                return False
            if occupied[y:y2, x:x2].any():
                return False
        return True
    # 批量占用/释放矩形区域，自动布局靠它维护“已占位”。
    def reserve(rectangles, value=True):
        for x, y, x2, y2 in rectangles.values():
            occupied[y:y2, x:x2] = value
    # 给一个和弦（一组竖排的音）找位置：先试候选点和候选字号，
    # 整组一起放得下才算成功，否则返回 pending 交给人工。
    def place_group(members, font_sizes, *, reach=7, side_reach=2, spread=2,
                    compact_gap=2, relax_x=False):
        # A chord is one layout unit: the stack shares a column and follows pitch order.
        # 和弦内的音按音高从上到下排序，高的音标在上面。
        ordered = sorted(members, key=lambda i: (centers[i][1], centers[i][0]))
        # 整组的包围盒：所有符头合起来的外框。
        bounds = [min(notes[i]['bounds'][0] for i in ordered), min(notes[i]['bounds'][1] for i in ordered),
                  max(notes[i]['bounds'][0]+notes[i]['bounds'][2] for i in ordered),
                  max(notes[i]['bounds'][1]+notes[i]['bounds'][3] for i in ordered)]
        owner = notes[ordered[0]]
        staff = staff_at(owner, (bounds[0]+bounds[2])/2)
        # A column must stay closer to its own heads than to adjacent heads
        # on the same staff. Measure the two boundaries once for all candidates.
        # 这一列必须靠近自己的符头、不能跑到隔壁符头那边。
        own_x = float(np.mean(centers[ordered, 0]))
        # 取左右最近邻符头的中点作为这一列允许的横向范围。
        neighbors = [centers[i, 0] for i in staff_members[owner.get('system', 0), owner.get('staff', 0)] if i not in ordered]
        left_head = max((x for x in neighbors if x < own_x-1), default=-math.inf)
        right_head = min((x for x in neighbors if x > own_x+1), default=math.inf)
        min_x, max_x = (left_head+own_x-1)/2, (right_head+own_x+1)/2
        # fallback 允许比正常排版更宽的水平搜索范围。
        if relax_x:
            margin = interline * 2
            min_x, max_x = min_x - margin, max_x + margin
        # 按候选字号从大到小试，先试大的，排不下再缩。
        for size in font_sizes:
            sizes: list[int] = []
            for i in ordered:
                requested = requested_sizes[i]
                sizes.append(size if requested is None else requested)
            boxes = [geometry_for(i, member_size) for i, member_size in zip(ordered, sizes)]
            widths, heights = [b['width'] for b in boxes], [b['height'] for b in boxes]
            # 组内竖向间距默认 2 像素，避免上下两个数字粘住；fallback 用 1 像素节省空间。
            gap = compact_gap
            # 整组高度是各字高加间距，宽度取最宽的那个。
            total, maximum = sum(heights)+gap*(len(ordered)-1), max(widths)
            for direction, x, y in layout_candidates(bounds, maximum, total, interline, staff,
                                                       reach=reach, side_reach=side_reach, spread=spread):
                # 超出谱表允许范围就直接换下一个候选，绝不跨到另一只手。
                if staff and (y < staff['min'] or math.ceil(y+total) > staff['max']):
                    continue
                # 从上往下依次叠放每个音，算出整组矩形。
                rects, cursor = [], y
                for width, measured in zip(widths, heights):
                    left = round(x+(maximum-width)/2)
                    rects.append([left, round(cursor), math.ceil(left+width), math.ceil(cursor+measured)])
                    cursor += measured+gap
                # 横向范围合格且不压任何东西，才算找到位置。
                if all(min_x <= (x+x2)/2 <= max_x for x, _, x2, _ in rects) and suits(rects):
                    chosen_sizes.update(zip(ordered, sizes))
                    return direction, dict(zip(ordered, rects))
        # 一个字号都放不下就返回 pending，交给人工放置。
        return 'pending', {}
    # 单个音的颜色覆盖修订默认色。
    def color_for(index: int) -> str:
        # Per-note overrides win; the revision-wide style is the fallback.
        label = labels[str(notes[index]["interId"])] if labels is not None else None
        style = (label or {}).get("style") or {}
        return (style.get("color") or default_color).upper()
    # 把一个音的识别信息、文字几何、颜色和放置状态合成最终输出条目。
    # status 有四种：placed、hidden、待人工放置、锚点待复核。
    def entry(index: int, chosen: list[float] | list[int] | None, direction='pending') -> dict[str, Any]:
        note = notes[index]
        label = labels[str(note["interId"])] if labels is not None else None
        return {**note, **geometry_for(index, chosen_sizes[index]),
                **({"sourcePitch": {k:note[k] for k in ("step","alter","octave")}, "pitch":label["pitch"]} if label and "pitch" in label else {}),
                "noteId": label["noteId"] if label else f"sheet1-inter{note['interId']}",
                "color": color_for(index),
                "status": "hidden" if placement_for(note).get("hidden", False) else "placed" if chosen else "needs-manual-placement",
                "placementSource": "manual" if placement_for(note).get("x") is not None else "automatic",
                "placementDirection": direction,
                "labelBounds": chosen}
    # Reserve saved manual placements before automatic candidates, irrespective of
    # source-note order. Chords stay one unit in both normal layout and fallback.
    # 先处理隐藏和人工位置，剩下的音进入自动布局。
    groups = {}
    for index, note in enumerate(notes):
        placement = placement_for(note)
        if placement.get('hidden', False): result[index] = entry(index, None, 'hidden')
        # 人工位置优先：按保存坐标试放，放不下就缩小字号再试。
        elif placement.get('x') is not None:
            x, y = round(placement['x']), round(placement['y'])
            preferred = chosen_sizes[index]
            # 指定了字号就只试这个；否则从首选字号逐级缩到最小。
            sizes = (preferred,) if requested_sizes[index] is not None else range(preferred, reserve_sizes[-1]-1, -1)
            chosen = None
            for size in sizes:
                geometry = geometry_for(index, size)
                rectangle = [x, y, math.ceil(x+geometry['width']), math.ceil(y+geometry['height'])]
                # 放得下就登记占用，避免后面的自动标注压上来。
                if suits([rectangle]):
                    chosen_sizes[index] = size
                    placed[index] = chosen = rectangle
                    reserve({index: rectangle})
                    break
            result[index] = entry(index, chosen, 'manual')
        # 近似锚点无法保证音高，不自动放，留给用户确认。
        elif note.get('anchorStatus') == 'approximate':
            result[index] = entry(index, None, 'anchor-review')
        else:
            groups.setdefault(column_for[index], []).append(index)
    # 自动布局按“先系统、再谱表、再从左到右”的顺序处理，结果稳定。
    ordered_groups = sorted(groups.values(), key=lambda members: (notes[members[0]].get('system', 0),
                            notes[members[0]].get('staff', 0), min(centers[i][0] for i in members), min(centers[i][1] for i in members)))
    directions = {}
    # Reserve room for complete groups before growing any of them. In crowded
    # passages a stack that cannot fit at 4.5 pt still gets a compact trial.
    # 第一轮只求放得下：用最小字号给整组占位。
    for members in ordered_groups:
        direction, rectangles = place_group(members, reserve_sizes if any(requested_sizes[i] is None for i in members) else (None,))
        for member in members:
            directions[member] = direction
        placed.update(rectangles)
        reserve(rectangles)
    # Grow larger chords first. Releasing only this group's reservation keeps a
    # larger trial from taking space already committed to any other label.
    # 第二轮给大和弦争取更大字号：先释放自己占的位，试大一号，
    # 失败就还原，不会抢走别的标注已经占好的空间。
    for members in sorted(ordered_groups, key=lambda group: -len(group)):
        auto = next((i for i in members if requested_sizes[i] is None), None)
        if auto is None or auto not in placed:
            continue
        sizes = range(preferred_sizes[auto], chosen_sizes[auto], -1)
        if not sizes:
            continue
        # 先记住自己的占位，试大字号失败时原样恢复。
        previous = {i: placed[i] for i in members}
        reserve(previous, False)
        direction, rectangles = place_group(members, sizes)
        if rectangles:
            for member in members:
                directions[member] = direction
            placed.update(rectangles)
        reserve(rectangles or previous)
    # 正常排版仍放不下的音，再在同一谱表允许的空白范围内补一次；已放好的标注保持不动。
    # 扩大上下/左右搜索距离并允许更宽的水平错位，但仍不跨到相邻谱表，也不拆散和弦。
    pending_groups = [members for members in ordered_groups if not any(i in placed for i in members)]
    for members in pending_groups:
        sizes = reserve_sizes if any(requested_sizes[i] is None for i in members) else (None,)
        direction, rectangles = place_group(members, sizes, reach=14, side_reach=6,
                                            spread=4, compact_gap=1, relax_x=True)
        if rectangles:
            for member in members:
                directions[member] = 'fallback'
            placed.update(rectangles)
            reserve(rectangles)
    # 把每个音的最终位置和方向写回结果。
    for members in ordered_groups:
        for member in members:
            result[member] = entry(member, placed.get(member), directions.get(member, 'pending'))
    return result
