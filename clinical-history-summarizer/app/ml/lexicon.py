"""Small clinical synonym list so "Hb" can support "Hemoglobin" and similar."""
from __future__ import annotations

import re

# canonical term -> other ways it gets written
_SYNONYMS = {
    "hemoglobin": ["haemoglobin", "hb"],
    "mcv": ["mean corpuscular volume"],
    "mch": ["mean corpuscular hemoglobin", "mean corpuscular haemoglobin"],
    "wbc": ["white blood cell count", "white cell count"],
    "anemia": ["anaemia"],
    "breathlessness": ["breathless", "shortness of breath", "dyspnoea", "dyspnea", "sob"],
    "dizziness": ["dizzy", "giddiness", "giddy"],
    "fatigue": ["tired", "tiredness", "exhausted"],
    "pallor": ["pale"],
    "syncope": ["fainting", "fainted", "faint"],
    "hypertension": ["htn", "high blood pressure"],
    "diabetes": ["t2dm", "t1dm", "diabetic", "dm"],
    "heart rate": ["pulse", "hr"],
    "blood pressure": ["bp"],
    "oxygen saturation": ["spo2"],
    "temperature": ["temp"],
    "respiratory rate": ["rr"],
    "room air": ["ra"],
    "ldl": ["ldl cholesterol"],
    "hdl": ["hdl cholesterol"],
    "swelling": ["swollen"],
    "creatinine": ["creat"],
    "potassium": ["k"],
    "sodium": ["na"],
    "palpitations": ["heart beats fast", "beats fast", "racing heart"],
    "menorrhagia": ["heavy menstrual bleeding", "heavy periods", "periods have become very heavy"],
    "fever": ["febrile", "pyrexia"],
    "vomiting": ["vomited", "vomits"],
}

_PATTERNS = sorted(
    ((alias, canon) for canon, aliases in _SYNONYMS.items() for alias in aliases),
    key=lambda pair: -len(pair[0]),
)


def canonical(text: str) -> str:
    """Lowercase and rewrite known synonyms to one spelling."""
    text = re.sub(r"\s+", " ", text.lower())
    for alias, canon in _PATTERNS:
        text = re.sub(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", canon, text)
    return text
