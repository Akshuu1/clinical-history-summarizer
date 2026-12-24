#!/usr/bin/env python3
"""
How often does extraction miss facts, or state facts the note does not contain?

  python scripts/benchmark_extraction.py --run     call the model for new notes
  python scripts/benchmark_extraction.py           re-score saved replies (seconds)

Model replies are saved under reports/predictions/<model>/, so a change to the
verifier or scorer can be measured again without calling the model. Delete that
folder, or use --fresh, after changing the prompt.

Two views of the same replies are scored:
  model     - everything the model extracted
  verified  - only what the verifier marked as backed by the note
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ml import ollama, scoring  # noqa: E402
from app.services import extractor  # noqa: E402

PROMPT_VERSION = "compact"
GOLD = ROOT / "data" / "benchmarks" / "extraction_gold.jsonl"


def _as_predictions(data: dict, keep) -> dict:
    """Flatten a summary dict into the benchmark's fields. keep(key) filters items."""
    def items(name):
        return [x for i, x in enumerate(data.get(name) or []) if keep(f"{name}[{i}]")]

    findings = items("clinical_findings")
    measured = [f for f in findings if scoring.numbers(str(f.get("value") or ""))]
    measurements = [f"{l.get('test_name', '')} {l.get('value') or ''}" for l in items("recent_labs")]
    measurements += [f"{f.get('finding', '')} {f.get('value') or ''}" for f in measured]
    return {
        "symptoms": items("symptoms"),
        "negatives": items("pertinent_negatives"),
        "medications": [m for m in items("current_medications")
                        if (m.get("status") or "").lower() != "discontinued"],
        "allergies": [a.get("allergen") or "" for a in items("allergies")],
        "measurements": measurements,
        "conditions": items("documented_conditions"),
        "plan": data.get("doctor_recommendations") or [],
    }


def replay(reply: str, note: str, case_id: str) -> dict:
    """Run a saved reply through the real pipeline and return both views."""
    try:
        raw = extractor._normalize_summary_data(extractor._parse_json(reply, case_id))
    except Exception:
        raw = {}
    original = extractor._call_llm
    extractor._call_llm = lambda *a, **k: (reply, "replay")
    try:
        summary, _ = extractor.extract_summary_with_sources(note, case_id)
    finally:
        extractor._call_llm = original
    checked = summary.model_dump(mode="json")
    verdicts = checked["verification"]

    def backed(key: str) -> bool:
        status = verdicts.get(key, {}).get("status")
        # For findings, "inference" means the value is in the note and "low" is the AI's word.
        return status == "supported" or (status == "inference" and key.startswith("clinical_findings"))

    return {"model": _as_predictions(raw, lambda key: True), "verified": _as_predictions(checked, backed)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="store_true", help="call the model for notes with no saved reply")
    parser.add_argument("--fresh", action="store_true", help="with --run, call the model for every note")
    parser.add_argument("--errors", action="store_true", help="list missed and wrong facts")
    parser.add_argument("--only", nargs="+", metavar="ID", help="limit to these note ids, e.g. n15 n16")
    args = parser.parse_args()

    os.environ.setdefault("LLM_PROVIDER", "ollama")
    os.environ["VERIFIER_JUDGE"] = ""
    if ollama.is_selected():
        model = ollama.model_name()
    else:
        model = os.environ.get("LLM_MODEL") or "cloud-default"
    folder = ROOT / "reports" / "predictions" / model.replace("/", "_").replace(":", "_").replace(",", "+")[:80]
    # Replies depend on the prompt, so each prompt version has its own folder.
    current = folder.with_name(f"{folder.name}-{PROMPT_VERSION}")
    if args.run or any(current.glob("*.json")):
        folder = current
    folder.mkdir(parents=True, exist_ok=True)
    print(f"Replies from {folder.relative_to(ROOT)}")
    cases = [json.loads(line) for line in GOLD.read_text().splitlines() if line.strip()]

    if args.only:
        cases = [c for c in cases if c["id"] in args.only]

    scores = {"model": [], "verified": []}
    failed, skipped, seconds, errors = [], [], [], []
    for case in cases:
        saved = folder / f"{case['id']}.json"
        if args.run and (args.fresh or not saved.exists()):
            prompt = extractor.build_prompt(case["note"], case["id"])
            start = time.time()
            try:
                reply, used = extractor._call_llm(extractor._get_client(), prompt, max_tokens=3500)
            except extractor.ExtractionError as exc:
                print(f"{case['id']}: model call failed: {exc}", flush=True)
            else:
                elapsed = round(time.time() - start, 1)
                saved.write_text(json.dumps({"model": used, "seconds": elapsed, "reply": reply}, indent=1))
                print(f"{case['id']}: {elapsed}s", flush=True)
        if not saved.exists():
            skipped.append(case["id"])
            continue
        record = json.loads(saved.read_text())
        seconds.append(record["seconds"])
        try:
            views = replay(record["reply"], case["note"], case["id"])
        except Exception as exc:  # unusable reply: every labelled fact counts as missed
            failed.append(f"{case['id']}: {type(exc).__name__}")
            views = {"model": {}, "verified": {}}
        for view, predicted in views.items():
            result = scoring.score_note(case["gold"], predicted)
            scores[view].append(result)
            for field, row in result.items():
                for kind in ("missed", "wrong"):
                    errors += [f"{case['id']} {view:8} {kind:6} {field}: {x}" for x in row[kind]]

    if not seconds:
        sys.exit("No saved replies. Run with --run (needs `ollama serve`).")

    report = {
        "model": model,
        "notes_scored": len(seconds),
        "notes_without_reply": skipped,
        "unusable_replies": failed,
        "mean_seconds_per_note": round(sum(seconds) / len(seconds), 1),
        **{view: scoring.totals(rows) for view, rows in scores.items()},
    }
    (ROOT / "reports" / "extraction_benchmark.json").write_text(json.dumps(report, indent=2) + "\n")

    print(f"\n{model}: {len(seconds)}/{len(cases)} notes, {len(failed)} unusable replies, "
          f"{report['mean_seconds_per_note']}s per note")
    pct = lambda v: "  -  " if v is None else f"{v:5.0%}"
    for view in ("model", "verified"):
        print(f"\n{view:14}{'labelled':>9}{'missed':>8}{'output':>8}{'wrong':>7}{'recall':>8}{'precision':>11}{'F1':>7}")
        for field, r in report[view].items():
            print(f"{field:14}{r['labelled']:9}{r['missed']:8}{r['predicted']:8}{r['wrong']:7}"
                  f"{pct(r['recall']):>8}{pct(r['precision']):>11}{r['f1']:7.2f}")
    if args.errors:
        print("\n" + "\n".join(errors))


if __name__ == "__main__":
    main()
