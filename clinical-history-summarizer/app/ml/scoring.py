"""
Score an extraction against a hand-labelled note.

  recall    = share of labelled facts the output contains   (1 - recall = missed)
  precision = share of output facts that are in the labels  (1 - precision = wrong)

Matching is lenient on wording (synonyms, extra words) and strict on numbers.
One output item may cover several labels ("no fever or cough"). Repeats are
not penalised.
"""
from __future__ import annotations

from app.ml.lexicon import canonical
from app.ml.verifier import _stem, _terms, numbers

FIELDS = ("symptoms", "negatives", "medications", "allergies", "measurements", "conditions", "plan")


def _words(text: str) -> set[str]:
    return {_stem(w) for w in _terms(canonical(text))}


def text_matches(label: str, predicted: str, threshold: float = 0.6) -> bool:
    """Most of the label's words appear in the prediction, with no clashing number."""
    want, got = _words(label), _words(predicted)
    if not want or not numbers(label) <= numbers(predicted):
        return False
    return len(want & got) / len(want) >= threshold


def matches(field: str, label, predicted) -> bool:
    if field == "medications":
        if not text_matches(label["drug"], predicted["drug"], 1.0):
            return False
        dose = numbers(label.get("dose", ""))
        return not dose or dose <= numbers(predicted.get("dose") or "")
    if field == "measurements":
        name, value = label
        return bool(_words(name) & _words(predicted)) and numbers(value) <= numbers(predicted)
    return text_matches(label, predicted)


def score_note(gold: dict, predicted: dict) -> dict:
    """Return counts per field, plus the facts that were missed and the wrong ones."""
    result = {}
    for field in FIELDS:
        labels, items = gold.get(field, []), predicted.get(field, [])
        missed = [l for l in labels if not any(matches(field, l, p) for p in items)]
        wrong = [p for p in items if not any(matches(field, l, p) for l in labels)]
        result[field] = {
            "labelled": len(labels),
            "found": len(labels) - len(missed),
            "predicted": len(items),
            "correct": len(items) - len(wrong),
            "missed": missed,
            "wrong": wrong,
        }
    return result


def totals(notes: list[dict]) -> dict:
    """Pool the counts from several score_note() results."""
    out = {}
    for field in (*FIELDS, "all"):
        rows = [n[f] for n in notes for f in (FIELDS if field == "all" else [field])]
        labelled, found, predicted, correct = (
            sum(r[k] for r in rows) for k in ("labelled", "found", "predicted", "correct")
        )
        recall = found / labelled if labelled else None
        precision = correct / predicted if predicted else None
        f1 = 2 * precision * recall / (precision + recall) if precision and recall else 0.0
        out[field] = {
            "labelled": labelled, "predicted": predicted,
            "missed": labelled - found, "wrong": predicted - correct,
            "recall": recall, "precision": precision, "f1": f1,
        }
    return out
