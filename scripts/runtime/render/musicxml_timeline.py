"""把 ClefTimeline 的音高和行中谱号同步进 MusicXML 预览。"""
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from recognition.pitch_validation import musicxml_root, validate_pitches

MUSICXML_TIMELINE_VERSION = 1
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
        return {"changed": False, "alreadyPatched": True, "changedPitches": 0, "insertedClefs": 0, "skippedEvents": []}
    notes = data.get("notes") or []
    active_events = _active_visual_events(timeline)
    overridden = [note for note in notes if note.get("clefOverride") == 1]
    if not active_events and not overridden:
        return {"changed": False, "changedPitches": 0, "insertedClefs": 0, "skippedEvents": []}
    root = musicxml_root(path)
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
    changed = bool(changed_pitches or inserted_clefs)
    if changed:
        _write_musicxml(path, root)
        data["musicxmlTimelineVersion"] = MUSICXML_TIMELINE_VERSION
    return {"changed": changed, "changedPitches": changed_pitches, "insertedClefs": inserted_clefs, "skippedEvents": skipped}
