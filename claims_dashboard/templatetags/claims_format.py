from decimal import Decimal, InvalidOperation

from django import template


register = template.Library()

PERSIAN_DIGITS = str.maketrans("0123456789٠١٢٣٤٥٦٧٨٩", "۰۱۲۳۴۵۶۷۸۹۰۱۲۳۴۵۶۷۸۹")
ASCII_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _to_persian_digits(value):
    return str(value).translate(PERSIAN_DIGITS)


def _decimal_value(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    try:
        normalized = str(value).translate(ASCII_DIGITS).replace(",", "").replace("٬", "")
        return Decimal(normalized)
    except (InvalidOperation, ValueError):
        return None


@register.filter
def persian_digits(value):
    if value is None:
        return ""
    return _to_persian_digits(value)


@register.filter
def persian_value(value):
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return _to_persian_digits(format(Decimal(str(value)), ".0f"))
    return persian_digits(value)


@register.filter
def persian_money(value):
    number = _decimal_value(value)
    if number is None:
        return persian_digits(value)
    return _to_persian_digits(format(number, ",.0f"))
