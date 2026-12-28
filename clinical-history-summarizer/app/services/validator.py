"""
Citation validator: never trust the model's own citations.

Each extracted item is checked against the note lines. The quote must exist,
and the cited line must support the claim (app/ml/verifier.py): same words or
synonyms, same numbers, and the same context (not denied, doubted, past, or
about a relative).
"""

from __future__ import annotations

import logging
import copy
import re
from typing import Optional

logger = logging.getLogger(__name__)

from app.ml.judge import get_judge
from app.ml.lexicon import canonical
from app.ml.verifier import Verdict, is_written_in, numbers, verify_claim
from app.models.summary import ClinicalSummary, SourceReference
from app.services.medical_normalizer import FREQUENCY_NAMES, normalize_frequency
from app.services.narrative import compose_summary


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _normalise(text: str) -> str:
    """
    Lowercase and collapse all whitespace runs to a single space.
    Used for tolerant-but-honest substring matching: the core claim must
    genuinely appear in the line, not just be thematically related.
    """
    return re.sub(r"\s+", " ", text.lower()).strip()


def _locate(ref: Optional[SourceReference], lines: list[str]) -> bool:
    """
    Check the quote really is in the note, fixing small line-number drift.
    The quote must be part of the line; a quote that merely *contains* a real
    line is treated as made up.
    """
    if ref is None or not ref.quoted_text:
        return False
    quote = _normalise(ref.quoted_text)
    if not quote:
        return False

    claimed = ref.line_number - 1
    nearby = [claimed, claimed - 1, claimed + 1, claimed - 2, claimed + 2]
    anywhere = range(len(lines)) if len(quote) >= 10 else []
    for i in [*nearby, *anywhere]:
        if 0 <= i < len(lines) and quote in _normalise(lines[i]):
            ref.line_number = i + 1
            return True
    return False


def _check(claim: str, ref: Optional[SourceReference], lines: list[str], kind: str, judge):
    """Return (verdict, source). Looks for a better line only if the cited one is silent."""
    cited = None
    if _locate(ref, lines):
        cited = verify_claim(claim, lines[ref.line_number - 1], kind=kind, judge=judge)
        if cited.status != "unsupported":
            return cited, ref

    found = [(i, verify_claim(claim, line, kind=kind)) for i, line in enumerate(lines) if line.strip()]
    for wanted in ("contradicted", "supported"):
        # A contradiction found elsewhere only counts if the line shares the whole claim.
        for i, verdict in found:
            if verdict.status == wanted and (wanted == "supported" or _covers(claim, lines[i])):
                source = SourceReference(document_id="notes", line_number=i + 1, quoted_text=lines[i].strip())
                return verdict, source

    if cited:
        return cited, ref
    return Verdict("unsupported", 0.0, "No matching quote or line in the notes."), None


def _covers(claim: str, line: str) -> bool:
    words = set(re.findall(r"[a-z]{3,}", canonical(claim)))
    return bool(words) and words <= set(re.findall(r"[a-z]{3,}", canonical(line)))


def _frequency_conflict(frequency: Optional[str], line: str, drug: str) -> Optional[str]:
    # "amlodipine once daily, metformin twice daily": read only this drug's part.
    start = line.lower().find(drug.lower())
    if start >= 0:
        line = re.split(r"[,;]|\band\b", line[start:])[0]
    claimed, written = normalize_frequency(frequency), normalize_frequency(line)
    if claimed in FREQUENCY_NAMES and written in FREQUENCY_NAMES and claimed != written:
        return f"Frequency differs: the line says {written.lower()}."
    return None


_INTERPRETATION = re.compile(r"^\s*(low|high|raised|elevated|reduced|decreased|increased|abnormal)\s+", re.I)


def _strip_invented(item, note: str) -> None:
    """Drop units and reference ranges the note never states."""
    unit = getattr(item, "unit", None)
    if unit and not re.search(rf"(?<![a-z]){re.escape(unit.lower())}(?![a-z])", note):
        item.unit = None
    reference = getattr(item, "reference_range", None)
    if reference and (not numbers(reference) or not numbers(reference) <= numbers(note)):
        item.reference_range = None


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

_LIST_FIELDS = {
    "documented_conditions": "fact",
    "symptoms": "fact",
    "pertinent_negatives": "negative",
    "risk_factors": "history",
}
# The model's own reasoning. A quote shows what prompted it, never that it is true.
_INFERENCE_FIELDS = ("differential_diagnoses", "red_flags", "uncertainties")


def validate_source_references(
    summary: ClinicalSummary,
    raw_notes: str,
    judge=None,
) -> ClinicalSummary:
    """
    Verify every extracted item against the note and record a verdict for each.

    Anything not "supported" (or "inference") is listed in unverified_fields.
    Source lists stay the same length as their item lists, with None for a
    missing citation, so citations never slide onto a neighbouring item.
    The input summary is not modified.
    """
    s = copy.deepcopy(summary)
    lines = raw_notes.splitlines()
    judge = judge or get_judge()
    s.verification = {}
    unverified = list(s.unverified_fields)

    def record(key: str, verdict: Verdict) -> None:
        s.verification[key] = verdict.to_dict()
        if verdict.status not in ("supported", "inference") and key not in unverified:
            unverified.append(key)

    def inference(ref) -> tuple[Verdict, Optional[SourceReference]]:
        if _locate(ref, lines):
            return Verdict("inference", 0.0, "AI reasoning based on the cited line."), ref
        return Verdict("unsupported", 0.0, "AI reasoning with no traceable line."), None

    if s.chief_complaint is not None:
        verdict, s.chief_complaint_source = _check(s.chief_complaint, s.chief_complaint_source, lines, "fact", judge)
        record("chief_complaint", verdict)
    if s.clinical_impression is not None:
        verdict, s.clinical_impression_source = inference(s.clinical_impression_source)
        record("clinical_impression", verdict)

    for name in [*_LIST_FIELDS, *_INFERENCE_FIELDS]:
        items = getattr(s, name)
        sources = list(getattr(s, f"{name}_sources"))[: len(items)]
        sources += [None] * (len(items) - len(sources))
        for i, item in enumerate(items):
            if name in _INFERENCE_FIELDS:
                verdict, sources[i] = inference(sources[i])
            else:
                verdict, sources[i] = _check(item, sources[i], lines, _LIST_FIELDS[name], judge)
            record(f"{name}[{i}]", verdict)
        setattr(s, f"{name}_sources", sources)

    note = raw_notes.lower()
    for item in [*s.clinical_findings, *s.recent_labs]:
        _strip_invented(item, note)

    for i, f in enumerate(s.clinical_findings):
        claim = f"{f.finding} {f.value or ''}".strip()
        verdict, f.source = _check(claim, f.source, lines, "fact", judge)
        bare = _INTERPRETATION.sub("", claim)
        if verdict.status == "unsupported" and bare != claim:
            measured, source = _check(bare, f.source, lines, "fact", None)
            if measured.status == "supported":
                word = _INTERPRETATION.match(claim).group(1).lower()
                verdict, f.source = Verdict("inference", 0.0, f"The value is in the note; '{word}' is the AI's reading of it."), source
        record(f"clinical_findings[{i}]", verdict)

    for i, med in enumerate(s.current_medications):
        # "Not documented" and similar filler is not a dose.
        if med.dose and not numbers(med.dose) and med.dose.lower() not in raw_notes.lower():
            med.dose = None
        # A dose whose number is nowhere in the note was made up: drop it, say so.
        if med.dose and numbers(med.dose) - numbers(raw_notes):
            med.missing_information = f"Dose '{med.dose}' removed: not written in the note."
            med.dose = None
        claim = f"{med.drug} {med.dose or ''}".strip()
        kind = "history" if (med.status or "").lower() == "discontinued" else "medication"
        verdict, med.source = _check(claim, med.source, lines, kind, judge)
        if verdict.status == "supported" and med.source:
            conflict = _frequency_conflict(med.frequency, lines[med.source.line_number - 1], med.drug)
            if conflict:
                verdict = Verdict("unsupported", 0.0, conflict)
        record(f"current_medications[{i}]", verdict)

    for i, lab in enumerate(s.recent_labs):
        claim = f"{lab.test_name} {lab.value or ''}".strip()
        verdict, lab.source = _check(claim, lab.source, lines, "fact", judge)
        record(f"recent_labs[{i}]", verdict)

    for i, allergy in enumerate(s.allergies):
        verdict, allergy.source = _check(allergy.allergen or "", allergy.source, lines, "allergy", judge)
        record(f"allergies[{i}]", verdict)

    # Shown to users as the doctor's own words, so anything not written is removed.
    plan = []
    for i, instruction in enumerate(s.doctor_recommendations):
        if instruction.strip().lower() in ("", "none", "null", "not documented"):
            continue
        if any(is_written_in(instruction, line) for line in lines):
            plan.append(instruction)
        else:
            record(f"removed_instruction[{i}]", Verdict(
                "unsupported", 0.0, f"Removed, not written in the note: {instruction}"))
    s.doctor_recommendations = plan

    s.unverified_fields = list(dict.fromkeys(unverified))
    # Replaces whatever prose the model wrote.
    s.narrative_summary = compose_summary(s)
    return detect_missing_fields(s)



# ---------------------------------------------------------------------------
# Missing field detection
# ---------------------------------------------------------------------------
def detect_missing_fields(s: ClinicalSummary) -> ClinicalSummary:
    missing: list[str] = []
    already_flagged = set(s.unverified_fields) | set(s.missing_fields)

    def _check_missing_single(field_name: str, val, source):
        if val is None and source is None and field_name not in already_flagged:
            missing.append(field_name)

    def _check_missing_list(field_name: str, item_list, source_list=None):
        if not item_list and (source_list is None or not source_list):
            if not any(f.startswith(field_name) for f in already_flagged):
                missing.append(field_name)

    _check_missing_single("chief_complaint", s.chief_complaint, s.chief_complaint_source)
    _check_missing_single("clinical_impression", s.clinical_impression, s.clinical_impression_source)
    
    _check_missing_list("documented_conditions", s.documented_conditions, s.documented_conditions_sources)
    _check_missing_list("symptoms", s.symptoms, s.symptoms_sources)
    _check_missing_list("clinical_findings", s.clinical_findings)
    _check_missing_list("pertinent_negatives", s.pertinent_negatives, s.pertinent_negatives_sources)
    _check_missing_list("risk_factors", s.risk_factors, s.risk_factors_sources)
    _check_missing_list("differential_diagnoses", s.differential_diagnoses, s.differential_diagnoses_sources)
    _check_missing_list("red_flags", s.red_flags, s.red_flags_sources)
    _check_missing_list("uncertainties", s.uncertainties, s.uncertainties_sources)
    
    _check_missing_list("current_medications", s.current_medications)
    _check_missing_list("recent_labs", s.recent_labs)
    _check_missing_list("allergies", s.allergies)

    s.missing_fields = missing
    return s

