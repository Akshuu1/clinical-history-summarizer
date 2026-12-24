"""
Rule-based second pass for facts a small model tends to skip: measurements and
medicines written plainly in the note. It only adds what is literally on a
line, and every addition still goes through the claim verifier.
"""
from __future__ import annotations

import re

_NUMBER = r"(\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?)"
_MEASURES = [
    "BP", "Pulse", "HR", "SpO2", "RR", "Temp", "Temperature", "Weight",
    "Hb", "MCV", "MCH", "Ferritin", "Platelets", "WBC", "TSH", "B12", "Creatinine",
    "Urea", "Sodium", "Potassium", "HbA1c", "RBS", "FBS", "Fasting glucose",
    "LDL", "HDL", "Cholesterol", "Triglycerides", "CRP", "ESR", "INR", "pus cells",
]
_MEASURE = re.compile(
    rf"\b({'|'.join(map(re.escape, sorted(_MEASURES, key=len, reverse=True)))})\b\s*[:=]?\s*{_NUMBER}",
    re.IGNORECASE,
)
# "Admit if SpO2 below 88%" is a threshold, and these are not this patient's current drugs.
_NOT_A_MEASUREMENT = re.compile(r"\b(if|below|above|target|keep|goal|under|over)\b", re.I)
_NOT_A_PRESCRIPTION = re.compile(r"allerg|reaction|\bstop|\bavoid|discontinu", re.I)


def measurements(lines: list[str]):
    """Yield (name, value, line_number)."""
    for number, line in enumerate(lines, 1):
        if _NOT_A_MEASUREMENT.search(line):
            continue
        for match in _MEASURE.finditer(line):
            yield match.group(1), match.group(2).replace(" ", ""), number


def medicines(lines: list[str], known: set[str]):
    """Yield (drug, dose or None, line_number) for known drug names."""
    for number, line in enumerate(lines, 1):
        if _NOT_A_PRESCRIPTION.search(line):
            continue
        for drug in sorted(known):
            found = re.search(rf"(?<![a-z]){re.escape(drug)}(?![a-z])", line, re.IGNORECASE)
            if found:
                dose = re.match(r"\s*(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml))\b", line[found.end():], re.I)
                yield found.group(0), dose.group(1) if dose else None, number
