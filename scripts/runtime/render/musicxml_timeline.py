"""把 ClefTimeline 的音高和行中谱号同步进 MusicXML 预览。"""
import copy
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from recognition.pitch_validation import musicxml_root, validate_pitches

MUSICXML_TIMELINE_VERSION = 2
CLEF_SIGNS = {
    "treble": ("G", "2"),
    "bass": ("F", "4"),
    "alto": ("C", "3"),
    "tenor": ("C", "4"),
}
ACCIDENTALS = {2: "double-sharp", 1: "sharp", 0: "natural", -1: "flat", -2: "flat-flat"}


def _write_musicxml(path, root):
    with zipfile.ZipFile(path) as archive:
        container = ET.fromstring(archive.read("META-INF/container.xml"))
        rootfile = next(element.attrib["full-path"] for element in container.iter() if element.tag.endswith("rootfile"))
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
    payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    temporary = Path(str(path) + ".tmp")
    with zipfile.ZipFile(temporary, "w") as archive:
        for info, content in entries:
            archive.writestr(info, payload if info.filename == rootfile else content)
    temporary.replace(path)


def _set_pitch(xml_note, step, alter, octave):
    pitch = xml_note.find("pitch")
    if pitch is None:
        return False
    for child in list(pitch):
        pitch.remove(child)
    ET.SubElement(pitch, "step").text = str(step)
    if int(alter):
        ET.SubElement(pitch, "alter").text = str(int(alter))
    ET.SubElement(pitch, "octave").text = str(int(octave))
    accidental = xml_note.find("accidental")
    if accidental is not None:
        label = ACCIDENTALS.get(int(alter))
        if label is None:
            xml_note.remove(accidental)
        else:
            accidental.text = label
    return True


def _artifact_note_entries(data):
    """取出谱号字形伪和弦的原始音符快照；没有清理记录时返回空列表。"""
    records = data.get("glyphArtifacts")
    if not isinstance(records, list):
        return []
    entries = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for note in record.get("notes") or []:
            if isinstance(note, dict):
                entries.append(note)
    return entries


def _artifact_occurrences(data):
    """把伪符头按 xmlExportOccurrences 展开成应存在于 MusicXML 的出现次数。"""
    expected = []
    for note in _artifact_note_entries(data):
        raw_count = note.get("xmlExportOccurrences", 1)
        try:
            count = int(raw_count) if raw_count is not None else 1
        except (TypeError, ValueError):
            count = 1
        for _ in range(max(0, count)):
            expected.append(note)
    return expected


def _matches_artifact_xml(note, key, step, alter, octave, voice):
    """按对账锚点与引擎原音高判断是否命中伪和弦的某次 MusicXML 导出。"""
    try:
        expected_key = (int(note["part"]), str(note["xmlMeasure"]),
                        int(note["staffInPart"]), int(round(float(note["xmlX"]))))
    except (KeyError, TypeError, ValueError):
        return False
    if key != expected_key:
        return False
    if str(note.get("step") or "").upper() != step:
        return False
    try:
        if int(note.get("engineAlter", note.get("alter", 0)) or 0) != alter:
            return False
        written = int(note.get("writtenOctave", note.get("octave")))
        note_voice = int(note.get("voice", 0) or 0)
    except (TypeError, ValueError):
        return False
    allowed_octaves = {written}
    for value in (note.get("octaveShift", 0), note.get("nativeOctaveShift", 0)):
        try:
            allowed_octaves.add(written + int(value or 0))
        except (TypeError, ValueError):
            continue
    if octave not in allowed_octaves:
        return False
    return note_voice in (0, voice)


def _artifact_rest(xml_note):
    """把伪和弦的根音改成同时值休止符，保留时值、声部与谱表。"""
    rest = ET.Element("note", dict(xml_note.attrib))
    ET.SubElement(rest, "rest")
    for tag in ("duration", "voice", "type", "dot", "time-modification", "staff"):
        for child in xml_note.findall(tag):
            rest.append(copy.deepcopy(child))
    if rest.find("duration") is None:
        raise ValueError("Clef glyph artifact MusicXML note has no duration")
    return rest


def _replace_artifact_chords_with_rests(root, data):
    """从 MusicXML 根节点移除谱号字形伪音，并返回 (移除音高数, 写入休止符数)。

    Audiveris 把整枚伪和弦导出为一个根 <note> 加若干个带 <chord/> 的成员。
    匹配必须使用音高对账的锚点 (part, xmlMeasure, staffInPart, xmlX) 与引擎原音高；
    chordX/default-x 在别的声部和小节会重复，不能单独作为删除依据。根音原位替换为
    同时值休止符，其余成员删除，保证该声部的时值与小节长度不被破坏。
    """
    expected = _artifact_occurrences(data)
    if not expected:
        return 0, 0
    used = [False] * len(expected)
    matched = []
    for part_number, part in enumerate(root.findall("part"), 1):
        for measure in part.findall("measure"):
            for xml_note in measure.findall("note"):
                pitch = xml_note.find("pitch")
                if pitch is None:
                    continue
                try:
                    key = (part_number, measure.attrib["number"], int(xml_note.findtext("staff", "1")) - 1,
                           round(float(xml_note.attrib["default-x"])))
                    step = pitch.findtext("step") or ""
                    alter = int(pitch.findtext("alter", "0"))
                    octave = int(pitch.findtext("octave"))
                    voice = int(xml_note.findtext("voice", "0"))
                except (KeyError, TypeError, ValueError) as error:
                    raise ValueError("Clef glyph artifact MusicXML note is missing its pitch anchor") from error
                for index, note in enumerate(expected):
                    if used[index] or not _matches_artifact_xml(note, key, step, alter, octave, voice):
                        continue
                    used[index] = True
                    matched.append((measure, xml_note))
                    break
    missing = [note for note, seen in zip(expected, used) if not seen]
    if missing:
        details = [{field: note.get(field) for field in ("interId", "chordId", "part", "xmlMeasure", "staffInPart", "xmlX", "voice", "step", "writtenOctave")} for note in missing[:8]]
        raise ValueError(f"Clef glyph artifact is missing from MusicXML: expected {len(expected)} occurrences, matched {len(matched)}; missing={details}")
    by_measure = {}
    for measure, xml_note in matched:
        by_measure.setdefault(id(measure), (measure, set()))[1].add(id(xml_note))
    removed_pitches = 0
    inserted_rests = 0
    for measure, matched_ids in by_measure.values():
        children = list(measure)
        for index in range(len(children) - 1, -1, -1):
            child = children[index]
            if id(child) not in matched_ids:
                continue
            if child.find("chord") is not None:
                measure.remove(child)
                removed_pitches += 1
                continue
            rest = _artifact_rest(child)
            measure.remove(child)
            measure.insert(index, rest)
            removed_pitches += 1
            inserted_rests += 1
    return removed_pitches, inserted_rests


def _active_visual_events(timeline):
    result = []
    for entry in timeline.get("staves") or []:
        for event in entry.get("events") or []:
            if not event.get("active", True) or event.get("courtesy"):
                continue
            if event.get("source") not in ("visual", "manual"):
                continue
            if event.get("kind") not in CLEF_SIGNS:
                continue
            result.append((entry, event))
    return result


def apply_timeline_to_musicxml(path, data, timeline, allow_missing_assigned=False):
    """重写 MXL 中 clefOverride 音符的 pitch，并插入 active visual/manual 谱号。"""
    if data.get("musicxmlTimelineVersion") == MUSICXML_TIMELINE_VERSION:
        return {"changed": False, "alreadyPatched": True, "changedPitches": 0, "insertedClefs": 0, "skippedEvents": [], "removedArtifactPitches": 0, "insertedArtifactRests": 0}
    notes = data.get("notes") or []
    active_events = _active_visual_events(timeline)
    overridden = [note for note in notes if note.get("clefOverride") == 1]
    artifact_notes = _artifact_note_entries(data)
    if not active_events and not overridden and not artifact_notes:
        return {"changed": False, "changedPitches": 0, "insertedClefs": 0, "skippedEvents": [], "removedArtifactPitches": 0, "insertedArtifactRests": 0}
    root = musicxml_root(path)
    # 先清掉 MusicXML 中的伪和弦，再做音高对账和谱号/音高补丁；否则清理后的 notes
    # 会与仍含伪音的 XML 对不上而误报 pitch-consistency-failed。
    removed_artifact_pitches, inserted_artifact_rests = _replace_artifact_chords_with_rests(root, data)
    bindings = []
    validate_pitches(data, path, bindings=bindings, xml_root=root, allow_missing_assigned=allow_missing_assigned)
    xml_by_inter = {}
    for xml_note, note in bindings:
        xml_by_inter.setdefault(note["interId"], xml_note)
    measure_of = {}
    for part in root.findall("part"):
        for measure in part.findall("measure"):
            for child in list(measure):
                measure_of[id(child)] = measure
    changed_pitches = 0
    for xml_note, note in bindings:
        if note.get("clefOverride") != 1:
            continue
        pitch = xml_note.find("pitch")
        if pitch is None:
            continue
        old_octave = int(pitch.findtext("octave"))
        source_octave = int(note.get("sourceOctave", note.get("writtenOctave", note.get("octave", old_octave))))
        delta = old_octave - source_octave
        new_octave = int(note["writtenOctave"]) + delta
        if _set_pitch(xml_note, note["step"], int(note["alter"]), new_octave):
            changed_pitches += 1
    interline = float(data.get("interline") or 20.0)
    grouped = {}
    skipped = []
    for entry, event in active_events:
        staff_id = int(entry["staff"])
        event_x = float(event.get("x", 0.0) or 0.0)
        after = [note for note in notes if int(note.get("staff", -1)) == staff_id and float(note.get("chordX", 0.0) or 0.0) > event_x + 0.25 * interline]
        if not after:
            skipped.append({"staff": staff_id, "x": event_x, "reason": "no_following_note"})
            continue
        note = min(after, key=lambda item: (float(item.get("chordX", 0.0) or 0.0), int(item.get("interId", 0))))
        xml_note = xml_by_inter.get(note.get("interId"))
        if xml_note is None:
            skipped.append({"staff": staff_id, "x": event_x, "reason": "unbound_note"})
            continue
        measure = measure_of.get(id(xml_note))
        if measure is None:
            skipped.append({"staff": staff_id, "x": event_x, "reason": "missing_measure"})
            continue
        insertion_event = dict(event)
        insertion_event["staffInPart"] = entry.get("staffInPart", event.get("staffInPart", 0))
        grouped.setdefault(id(measure), {"measure": measure, "items": []})["items"].append((xml_note, insertion_event))
    inserted_clefs = 0
    for group in grouped.values():
        measure = group["measure"]
        children = list(measure)
        positions = {id(child): index for index, child in enumerate(children)}
        by_target = {}
        for xml_note, event in group["items"]:
            by_target.setdefault(id(xml_note), (xml_note, []))[1].append(event)
        for target_id, (target, events) in sorted(by_target.items(), key=lambda pair: positions.get(pair[0], -1), reverse=True):
            index = positions.get(target_id)
            if index is None:
                skipped.append({"staff": events[0].get("staff"), "x": events[0].get("x"), "reason": "target_missing"})
                continue
            for event in sorted(events, key=lambda item: float(item.get("x", 0.0) or 0.0), reverse=True):
                sign, line = CLEF_SIGNS[event["kind"]]
                attributes = ET.Element("attributes")
                clef = ET.SubElement(attributes, "clef")
                clef.set("number", str(int(event.get("staffInPart", 0) or 0) + 1))
                ET.SubElement(clef, "sign").text = sign
                ET.SubElement(clef, "line").text = line
                measure.insert(index, attributes)
                inserted_clefs += 1
    changed = bool(changed_pitches or inserted_clefs or removed_artifact_pitches)
    if changed:
        _write_musicxml(path, root)
        data["musicxmlTimelineVersion"] = MUSICXML_TIMELINE_VERSION
    return {"changed": changed, "changedPitches": changed_pitches, "insertedClefs": inserted_clefs, "skippedEvents": skipped,
            "removedArtifactPitches": removed_artifact_pitches, "insertedArtifactRests": inserted_artifact_rests}
