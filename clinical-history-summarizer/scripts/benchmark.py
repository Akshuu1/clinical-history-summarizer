#!/usr/bin/env python3
"""
Offline benchmark for the two ML components. No API key or network needed.

  python scripts/benchmark.py            print the scores
  python scripts/benchmark.py --errors   also list every miss

The sentences in data/benchmarks/ are hand written and not generated from the
training templates. They are small and were written by the same author as the
templates, so treat the scores as a regression check, not as clinical validation.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ml.assertion import LABELS, assertion_status  # noqa: E402
from app.ml.verifier import verify_claim  # noqa: E402

BENCH = ROOT / "data" / "benchmarks"


def _rows(name: str):
    for line in (BENCH / name).read_text().splitlines():
        if line.strip():
            yield line.split("\t")


def assertion_scores(name: str) -> dict:
    pairs, misses = [], []
    for gold, sentence in _rows(name):
        term = re.search(r"\[(.+?)\]", sentence).group(1)
        text = sentence.replace("[", "").replace("]", "")
        pred, _ = assertion_status(text, term)
        pairs.append((gold, pred))
        if pred != gold:
            misses.append(f"expected {gold}, got {pred}: {sentence}")
    f1 = []
    for label in LABELS:
        tp = sum(g == p == label for g, p in pairs)
        wrong = sum((g == label) != (p == label) for g, p in pairs)
        f1.append(2 * tp / (2 * tp + wrong) if tp + wrong else 1.0)
    return {
        "n": len(pairs),
        "accuracy": sum(g == p for g, p in pairs) / len(pairs),
        "macro_f1": sum(f1) / len(f1),
        "misses": misses,
    }


def claim_scores() -> dict:
    """Compare the verifier with the previous rule: 'the quote is in the line'."""
    rows = list(_rows("claims.tsv"))
    misses, correct, accepted_wrong, old_accepted_wrong, good_kept = [], 0, 0, 0, 0
    bad = sum(gold != "supported" for gold, *_ in rows)
    for gold, kind, claim, line in rows:
        pred = verify_claim(claim, line, kind=kind).status
        correct += pred == gold
        accepted_wrong += gold != "supported" and pred == "supported"
        good_kept += gold == "supported" and pred == "supported"
        old_accepted_wrong += gold != "supported"  # a real quote always passed
        if pred != gold:
            misses.append(f"expected {gold}, got {pred}: {claim!r} <- {line!r}")
    return {
        "n": len(rows),
        "accuracy": correct / len(rows),
        "wrong_claims": bad,
        "wrong_claims_accepted": accepted_wrong,
        "wrong_claims_accepted_by_quote_match": old_accepted_wrong,
        "correct_claims_accepted": good_kept / (len(rows) - bad),
        "misses": misses,
    }


def main() -> None:
    results = {
        "assertion_dev": assertion_scores("assertion_dev.tsv"),
        "assertion_test": assertion_scores("assertion_test.tsv"),
        "claim_verification": claim_scores(),
    }
    for name, scores in results.items():
        print(f"\n{name}")
        for key, value in scores.items():
            if key != "misses":
                print(f"  {key}: {value:.3f}" if isinstance(value, float) else f"  {key}: {value}")
        if "--errors" in sys.argv:
            for miss in scores["misses"]:
                print("   -", miss)
    report = ROOT / "reports" / "ml_benchmark.json"
    report.write_text(json.dumps(results, indent=2) + "\n")
    print(f"\nSaved {report.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
