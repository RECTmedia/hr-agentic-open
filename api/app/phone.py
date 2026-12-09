"""Indonesian phone numbers to E.164 (+62...), the key that tells two applications belong to the same person."""
import re


def normalize(raw: str | None) -> str | None:
    """'0812-3456-7890', '62812 3456 7890' and '+62 812 3456 7890' all give '+6281234567890'; anything else None."""
    if not raw:
        return None
    digits = re.sub(r"@.*$", "", raw.strip())  # OpenWA-style ids: 6281234567890@c.us
    digits = re.sub(r"[\s\-.()]", "", digits)
    if digits.startswith("+"):
        digits = digits[1:]
    elif digits.startswith("00"):  # international prefix: 0062...
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = "62" + digits[1:]
    if digits.startswith("620"):  # "+62 (0)812...": the trunk zero written after the country code
        digits = "62" + digits[3:]
    if not re.fullmatch(r"\d{9,15}", digits) or not digits.startswith("62"):
        return None  # shortcut: Indonesian numbers only; widen when a client hires abroad
    return "+" + digits
