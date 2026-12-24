"""Word-boundary matching that respects "no", "history of" and family mentions."""
from __future__ import annotations

import re

from app.ml.assertion import assertion_status
from app.ml.lexicon import canonical


def is_asserted(text: str, keyword: str, allowed: tuple[str, ...] = ("present", "possible")) -> bool:
    """True if keyword appears as whole words and applies to this patient."""
    text, keyword = canonical(str(text or "")), canonical(keyword)
    if not keyword or not re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", text):
        return False
    return assertion_status(text, keyword)[0] in allowed
