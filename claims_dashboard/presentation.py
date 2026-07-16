def gregorian_to_jalali(year, month, day):
    gregorian_month_days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    jalali_month_days = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29]

    gregorian_year = year - 1600
    gregorian_month = month - 1
    gregorian_day = day - 1

    day_number = (
        (365 * gregorian_year)
        + ((gregorian_year + 3) // 4)
        - ((gregorian_year + 99) // 100)
        + ((gregorian_year + 399) // 400)
    )
    day_number += sum(gregorian_month_days[:gregorian_month])
    if gregorian_month > 1 and (
        (year % 4 == 0 and year % 100 != 0) or year % 400 == 0
    ):
        day_number += 1
    day_number += gregorian_day

    jalali_day_number = day_number - 79
    jalali_cycle = jalali_day_number // 12053
    jalali_day_number %= 12053

    jalali_year = 979 + (33 * jalali_cycle) + (4 * (jalali_day_number // 1461))
    jalali_day_number %= 1461
    if jalali_day_number >= 366:
        jalali_year += (jalali_day_number - 1) // 365
        jalali_day_number = (jalali_day_number - 1) % 365

    jalali_month = 0
    while jalali_month < 11 and jalali_day_number >= jalali_month_days[jalali_month]:
        jalali_day_number -= jalali_month_days[jalali_month]
        jalali_month += 1

    return jalali_year, jalali_month + 1, jalali_day_number + 1


def format_jalali(value, empty="-"):
    if not value:
        return empty
    year, month, day = gregorian_to_jalali(value.year, value.month, value.day)
    return f"{year:04d}/{month:02d}/{day:02d}"


def yes_no(value):
    return "بله" if value else "خیر"


def badge_class(value):
    return {
        "accepted": "success",
        "verified": "success",
        "matched": "success",
        "rejected": "secondary",
        "unknown": "secondary",
        "unverified": "secondary",
        "unchecked": "secondary",
        "claimed": "primary",
        "needs_review": "warning",
        "disputed": "warning",
        "suspicious": "danger",
        "suspected_forgery": "danger",
        "confirmed_forgery": "danger",
        "unmatched": "warning",
        "conflicted": "danger",
    }.get(value, "info")
