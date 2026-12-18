"""在同一注解集上比较多个谱号预测适配器。"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clef_adapters
import clef_benchmark


def compare_pages(pages, adapters):
    clef_benchmark.require_reviewed_pages(pages)
    reports = []
    for adapter in adapters:
        results = []
        metadata = {}
        errors = []
        for page in pages:
            started = time.perf_counter()
            try:
                events, status, notes, info = clef_adapters.predict_page(page, adapter)
                result = clef_benchmark.evaluate_page(page, events, status, notes)
                result["elapsedMs"] = round((time.perf_counter() - started) * 1000.0, 3)
                result["adapter"] = adapter
                results.append(result)
                if not metadata:
                    metadata = dict(info)
            except Exception as error:
                errors.append({"id": page.get("id"), "error": str(error)})
        reports.append({
            "name": adapter,
            "meta": metadata,
            "aggregate": clef_benchmark.aggregate(results),
            "pages": results,
            "errors": errors,
        })
    return {"schemaVersion": 1, "adapters": reports}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare clef prediction adapters on one annotation set.")
    parser.add_argument("--annotations", required=True)
    parser.add_argument("--adapters", default="audiveris,font-detector,product")
    parser.add_argument("--output")
    args = parser.parse_args(argv)
    pages = clef_benchmark.load_annotation(args.annotations)
    adapters = [item.strip() for item in args.adapters.split(",") if item.strip()]
    report = compare_pages(pages, adapters)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
