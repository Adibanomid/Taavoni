"""Canonical legacy identifier parsing for migrations and Excel input only."""
import re


def split_claim_number(value):
    text = str(value if value is not None else "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")).strip()
    match = re.fullmatch(r"([0-9]+)(?:\s*[-/]?\s*([^\s].*))?", text)
    if not match:
        raise ValueError(f"Invalid legacy claim number: {value!r}")
    number = int(match.group(1))
    if number > 9223372036854775807:
        raise ValueError("Claim number exceeds the database integer range")
    region = (match.group(2) or "").strip().strip("-/").strip()
    region = " ".join(region.replace("ي", "ی").replace("ك", "ک").split())
    return number, region
