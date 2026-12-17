"""Personal data masking: e-mail, IBAN, payment card, phone, French social-security number.

Applied to the question before any model sees it (the API generator is a third party;
the routed and searched question needs no personal data) and to everything sent to the
tracing backend. Not applied to document text: an internal policy may name its DPO's
address, and that text is already restricted by the document's ACL.

Each kind is replaced by a fixed placeholder ([EMAIL], [IBAN]…); the matched values are
never logged or returned.
"""

from __future__ import annotations

import re

_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
# Country code, 2 check digits, then 11 to 30 letters/digits, optionally in groups of 4.
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b")
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
# French NIR: sex (1/2), year, month, department (digits or 2A/2B), commune, order, key.
_NIR = re.compile(
    r"\b[12] ?\d{2} ?(?:0[1-9]|1[0-2]|[2-9]\d) ?(?:\d{2}|2[AB]) ?\d{3} ?\d{3} ?\d{2}\b"
)
# +33 6 12 34 56 78, 06 12 34 56 78, 06.12.34.56.78, +221 77 123 45 67…
_PHONE = re.compile(r"(?<![\w+])(?:\+\d{1,3}(?:[ .-]?\d){7,12}|0\d(?:[ .-]?\d{2}){4})(?![\d])")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _card(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    return "[CARD]" if 13 <= len(digits) <= 19 and _luhn_ok(digits) else match.group(0)


def redact(text: str) -> tuple[str, list[str]]:
    """Text with personal data masked, and the kinds found (no values)."""
    kinds: list[str] = []

    def sub(pattern: re.Pattern[str], placeholder: str, kind: str, s: str) -> str:
        out, n = pattern.subn(placeholder, s)
        if n and kind not in kinds:
            kinds.append(kind)
        return out

    text = sub(_EMAIL, "[EMAIL]", "email", text)
    text = sub(_IBAN, "[IBAN]", "iban", text)
    text = sub(_NIR, "[NIR]", "nir", text)
    carded = _CARD.sub(_card, text)
    if carded != text:
        kinds.append("card")
    text = sub(_PHONE, "[PHONE]", "phone", carded)
    return text, kinds


def mask(text: str) -> str:
    """Only the masked text (for traces)."""
    return redact(text)[0]
