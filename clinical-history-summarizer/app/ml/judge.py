"""
Optional second opinion for paraphrases the verifier cannot match by words,
e.g. "tachycardia" against "Pulse 102/min". Enabled with VERIFIER_JUDGE=ollama.
Runs locally only.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from app.ml import ollama

logger = logging.getLogger(__name__)

_PROMPT = """You check clinical documentation.
Note line: "{line}"
Claim: "{claim}"
Does the note line, on its own, clearly state or directly imply the claim?
A possibility, a denial, a relative's condition or a new diagnosis does not count.
Answer with one word: YES or NO."""


def _ollama_judge(claim: str, line: str) -> Optional[bool]:
    try:
        answer = ollama.generate(_PROMPT.format(claim=claim, line=line), 5, json_mode=False)
    except ollama.OllamaError as exc:
        logger.warning("Verifier judge unavailable: %s", exc)
        return None
    return answer.strip().upper().startswith("YES")


def get_judge():
    return _ollama_judge if os.environ.get("VERIFIER_JUDGE", "").lower() == "ollama" else None
