"""
Plain-language summary built from verified items only.

No model writes this text, so it cannot add a unit, a diagnosis or a doctor's
plan that the note does not contain.
"""
from __future__ import annotations

from app.models.summary import ClinicalSummary


def compose_summary(s: ClinicalSummary) -> str | None:
    def backed(key: str) -> bool:
        return s.verification.get(key, {}).get("status") == "supported"

    def pick(name: str, label) -> list[str]:
        return [label(item) for i, item in enumerate(getattr(s, name)) if backed(f"{name}[{i}]")]

    def joined(*parts) -> str:
        return " ".join(str(p) for p in parts if p)

    sections = [
        ("Main reason for the visit", [s.chief_complaint] if s.chief_complaint and backed("chief_complaint") else []),
        ("Symptoms", pick("symptoms", str)),
        ("Not present", pick("pertinent_negatives", str)),
        ("Conditions written by the doctor", pick("documented_conditions", str)),
        ("Results", pick("recent_labs", lambda l: joined(l.test_name, l.value, l.unit))),
        ("Medicines", pick("current_medications", lambda m: joined(m.drug, m.dose))),
        # Never drop a medicine that is in the note just because a detail was wrong.
        ("Medicines to check in the note", [
            m.drug for i, m in enumerate(s.current_medications)
            if not backed(f"current_medications[{i}]") and m.source
            and m.drug.lower() in m.source.quoted_text.lower()
        ]),
        ("Allergies", pick("allergies", lambda a: a.allergen or "")),
        # Already limited to sentences written in the note.
        ("Doctor's instructions", list(s.doctor_recommendations)),
    ]
    lines = [f"{title}: {'; '.join(i.strip().rstrip('.') for i in items)}."
             for title, items in sections if items]
    return "\n".join(lines) or None
