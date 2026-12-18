"""谱号识别基准评估：比较注解真值和引擎/产品谱号事件。"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from clef_timeline import build_engine_clef_timeline

SCHEMA_VERSION = 1


def load_annotation(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("unsupported annotation schemaVersion")
    pages = data.get("pages")
    if not isinstance(pages, list):
        raise ValueError("annotations require pages list")
    for page in pages:
        if not page.get("id") or not isinstance(page.get("clefs"), list):
            raise ValueError("each page requires id and clefs")
    return pages


def require_reviewed_pages(pages):
    """公开注解级入口只接受已完成人工复核的页面，防止预填草稿进入报告。"""
    unreviewed = []
    for page in pages:
        if not isinstance(page, dict):
            raise ValueError("each annotation page must be an object")
        if page.get("reviewed") is not True:
            unreviewed.append(str(page.get("id") or "<missing-id>"))
    if unreviewed:
        raise ValueError(
            "annotations require reviewed=true before evaluation; unreviewed pages: "
            + ", ".join(unreviewed)
        )
    return pages


def _timeline_events(timeline):
    result = []
    for entry in timeline.get("staves") or []:
        for event in entry.get("events") or []:
            result.append({
                "system": entry.get("system"),
                "staff": entry.get("staff"),
                "staffInPart": entry.get("staffInPart"),
                "x": event.get("x"),
                "kind": event.get("kind"),
                "size": event.get("size", "normal"),
                "courtesy": bool(event.get("courtesy")),
                "active": bool(event.get("active", True)),
                "source": event.get("source", "unknown"),
            })
    return result


def load_prediction(page, mode):
    raw = Path(page.get("taskDir") or "") / "raw"
    product = raw / "notes-1.json"
    if mode == "engine":
        source = raw / "engine-notes-1.json"
        if not source.exists():
            source = product
    elif mode == "product":
        source = product
    else:
        raise ValueError("mode must be engine or product")
    if not source.exists():
        raise FileNotFoundError(str(source))
    data = json.loads(source.read_text(encoding="utf-8"))
    if mode == "product":
        if data.get("clefTimeline") is not None:
            timeline = data["clefTimeline"]
        else:
            timeline = build_engine_clef_timeline(data)
        status = (data.get("clefReview") or {}).get("status", "pass")
    else:
        timeline = build_engine_clef_timeline(data)
        status = "pass"
    notes = {int(item["interId"]): item for item in data.get("notes") or [] if "interId" in item}
    return _timeline_events(timeline), status, notes


def _category(event):
    if event.get("role"):
        return str(event["role"])
    if event.get("courtesy"):
        return "courtesy"
    if str(event.get("size", "normal")).lower() == "small":
        return "small"
    return "inline"


def evaluate_page(page, predicted, status, notes):
    interline = float(page.get("interline") or 18.0)
    tolerance = 0.8 * interline
    expected = page.get("clefs") or []
    used = set()
    matched = 0
    kind_correct = 0
    missing = 0
    categories = {}
    for item in expected:
        category = _category(item)
        bucket = categories.setdefault(category, {"expected": 0, "matched": 0, "kindCorrect": 0})
        bucket["expected"] += 1
        best = None
        for index, prediction in enumerate(predicted):
            if index in used or prediction.get("staff") != item.get("staff"):
                continue
            distance = abs(float(prediction.get("x", 0.0) or 0.0) - float(item.get("x", 0.0) or 0.0))
            if distance > tolerance:
                continue
            if best is None or distance < best[0]:
                best = (distance, index)
        if best is None:
            missing += 1
            continue
        index = best[1]
        used.add(index)
        matched += 1
        bucket["matched"] += 1
        if str(predicted[index].get("kind")) == str(item.get("kind")):
            kind_correct += 1
            bucket["kindCorrect"] += 1
    false_positives = max(0, len(predicted) - matched)
    expected_clefs = len(expected)
    expected_notes = page.get("notes") or []
    pitch_total = len(expected_notes)
    pitch_correct = 0
    for item in expected_notes:
        actual = notes.get(int(item.get("interId", -1)))
        if actual and actual.get("step") == item.get("step") and int(actual.get("alter", 0)) == int(item.get("alter", 0)) and int(actual.get("octave", 0)) == int(item.get("octave", 0)):
            pitch_correct += 1
    clef_error = missing > 0 or kind_correct < matched
    return {
        "id": page.get("id"),
        "fontFamily": page.get("fontFamily"),
        "expectedClefs": expected_clefs,
        "predictedClefs": len(predicted),
        "matched": matched,
        "missing": missing,
        "kindCorrect": kind_correct,
        "falsePositives": false_positives,
        "categories": categories,
        "pitchCorrect": pitch_correct,
        "pitchTotal": pitch_total,
        "status": status,
        "silentClefError": bool(clef_error and status == "pass"),
    }


def aggregate(page_results):
    expected = sum(item["expectedClefs"] for item in page_results)
    matched = sum(item["matched"] for item in page_results)
    kind_correct = sum(item["kindCorrect"] for item in page_results)
    predicted = sum(item["predictedClefs"] for item in page_results)
    pitch_total = sum(item["pitchTotal"] for item in page_results)
    pitch_correct = sum(item["pitchCorrect"] for item in page_results)
    pages = len(page_results)
    elapsed_total = sum(float(item.get("elapsedMs", 0.0) or 0.0) for item in page_results)
    categories = {}
    for item in page_results:
        for name, values in item.get("categories", {}).items():
            bucket = categories.setdefault(name, {"expected": 0, "matched": 0, "kindCorrect": 0})
            for key in bucket:
                bucket[key] += values.get(key, 0)
    return {
        "pages": pages,
        "expectedClefs": expected,
        "matched": matched,
        "recall": matched / expected if expected else None,
        "precision": matched / (matched + max(0, predicted - matched)) if matched else 0.0,
        "kindAccuracy": kind_correct / matched if matched else None,
        "categories": categories,
        "pitchAccuracy": pitch_correct / pitch_total if pitch_total else None,
        "needsReviewRate": sum(1 for item in page_results if item.get("status") != "pass") / pages if pages else 0.0,
        "silentErrorRate": sum(1 for item in page_results if item.get("silentClefError")) / pages if pages else 0.0,
        "meanPageElapsedMs": elapsed_total / pages if pages else 0.0,
    }


def evaluate_annotation(pages, mode="product"):
    require_reviewed_pages(pages)
    results = []
    for page in pages:
        started = time.perf_counter()
        predicted, status, notes = load_prediction(page, mode)
        result = evaluate_page(page, predicted, status, notes)
        result["elapsedMs"] = round((time.perf_counter() - started) * 1000.0, 3)
        results.append(result)
    return {"schemaVersion": SCHEMA_VERSION, "mode": mode, "aggregate": aggregate(results), "pages": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate clef recognition against an annotation file.")
    parser.add_argument("--annotations", required=True)
    parser.add_argument("--mode", choices=("engine", "product"), default="product")
    parser.add_argument("--output")
    args = parser.parse_args(argv)
    report = evaluate_annotation(load_annotation(args.annotations), args.mode)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
