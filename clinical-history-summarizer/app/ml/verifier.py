"""
Claim verification: does a note line actually support an extracted fact?

A quote existing in the note proves nothing about the claim attached to it.
For each (claim, cited line) pair this checks:
  1. term coverage   - are the claim's words (or synonyms) on that line?
  2. numbers         - does every number in the claim appear on that line?
  3. assertion       - does the line affirm, deny, doubt or date the term the
                       same way the claim does? (app/ml/assertion.py)

Verdicts: "supported", "contradicted", "unsupported" (needs a human).
An optional judge (a local LLM) may settle paraphrases that share no words.
It is never consulted on numbers, and cannot overturn a contradiction.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Callable, Optional

from app.ml.assertion import assertion_status
from app.ml.lexicon import canonical

Judge = Callable[[str, str], Optional[bool]]

_STOP = set(
    "a an the of in on at to for and or with without is are was were be been has have had "
    "no not nil denies denied negative absent patient pt reports reported complains noted "
    "history since when while some any level test result value reading current currently "
    "taking takes present x mg mcg g kg ml dl fl pg ng iu miu mmol mmhg min bpm c".split()
)
_NEGATED_CLAIM = re.compile(r"^\s*(no|denies|denied|without|negative for|nil|not)\b", re.I)


@dataclass
class Verdict:
    status: str
    score: float
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


def _stem(word: str) -> str:
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        word = word[:-1]
    for suffix in ("ing", "ness", "ed"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z][a-z0-9\-]*", text)


def _terms(text: str) -> list[str]:
    return [w for w in _words(text) if w not in _STOP and len(w) > 1]


def numbers(text: str) -> set[str]:
    found = re.findall(r"(?<![a-z\d.])\d+(?:\.\d+)?", text.lower())
    return {f"{float(n):g}" for n in found}


def _match(claim: str, line: str) -> tuple[float, Optional[str]]:
    """Share of claim terms found on the line, and the first matching word there."""
    wanted = _terms(claim)
    if not wanted:
        return 0.0, None
    on_line = {_stem(w): w for w in reversed(_words(line))}
    hits = [on_line[_stem(w)] for w in wanted if _stem(w) in on_line]
    anchor = min(hits, key=line.find) if hits else None
    return len(hits) / len(wanted), anchor


_REVERSERS = re.compile(r"\b(no|not|never|stop|stopped|avoid|without|discontinue)\b")


def is_written_in(instruction: str, line: str, min_coverage: float = 0.8) -> bool:
    """True only if the line itself says this. Used for doctor instructions."""
    claim, text = canonical(instruction), canonical(line)
    coverage, _ = _match(claim, text)
    if coverage < min_coverage or numbers(claim) - numbers(text):
        return False
    # "Do not take aspirin" must not turn into "take aspirin".
    return bool(_REVERSERS.search(claim)) == bool(_REVERSERS.search(text))


def verify_claim(
    claim: str,
    line: str,
    *,
    kind: str = "fact",
    judge: Optional[Judge] = None,
    min_coverage: float = 0.6,
) -> Verdict:
    """
    kind: "fact" (must be affirmed), "negative" (must be denied),
          "medication"/"allergy" (affirmed now), "history" (past or family is fine).
    """
    c, l = canonical(claim), canonical(line)
    if not c.strip() or not l.strip():
        return Verdict("unsupported", 0.0, "Nothing to compare.")

    coverage, anchor = _match(c, l)
    missing_numbers = numbers(c) - numbers(l)

    if anchor is None:
        if judge and not missing_numbers and judge(claim, line):
            return Verdict("supported", 0.6, "Paraphrase confirmed by the local language model.")
        return Verdict("unsupported", 0.0, "The cited line does not mention this.")

    status, confidence = assertion_status(l, anchor)
    negative = kind == "negative" or bool(_NEGATED_CLAIM.match(claim))

    if negative:
        if status != "absent":
            return Verdict("contradicted", confidence, f"Claimed absent, but the note says it is {status}.")
    elif status == "absent":
        return Verdict("contradicted", confidence, "The note says this is absent.")
    elif status == "possible" and not re.search(r"\b(possible|probable|likely|suspected|query)\b|\?", c):
        return Verdict("unsupported", confidence, "The note only raises this as a possibility.")
    elif status == "family" and kind != "history":
        return Verdict("contradicted", confidence, "The note attributes this to a family member.")
    elif status == "historical" and kind == "medication":
        return Verdict("contradicted", confidence, "The note says this medicine is past or stopped.")

    if missing_numbers:
        return Verdict("unsupported", coverage, f"Number not on the cited line: {', '.join(sorted(missing_numbers))}.")

    if coverage < min_coverage:
        if judge and judge(claim, line):
            return Verdict("supported", 0.6, "Paraphrase confirmed by the local language model.")
        return Verdict("unsupported", coverage, "Only part of this appears on the cited line.")

    return Verdict("supported", round(coverage * confidence, 2), "Words, numbers and context match the cited line.")
