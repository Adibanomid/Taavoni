from datetime import date

from django import forms


def jalali_to_gregorian(jy, jm, jd):
    jy += 1595
    days = -355668 + (365 * jy) + ((jy // 33) * 8) + (((jy % 33) + 3) // 4) + jd
    days += (jm - 1) * 31 if jm < 7 else ((jm - 7) * 30) + 186

    gy = 400 * (days // 146097)
    days %= 146097

    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1

    gy += 4 * (days // 1461)
    days %= 1461

    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365

    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or (gy % 400 == 0)
    month_days = [0, 31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

    gm = 1
    while gm <= 12 and gd > month_days[gm]:
        gd -= month_days[gm]
        gm += 1

    return gy, gm, gd


def gregorian_to_jalali(gy, gm, gd):
    gregorian_month_days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    jalali_month_days = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29]

    gy -= 1600
    gm -= 1
    gd -= 1

    day_number = 365 * gy + ((gy + 3) // 4) - ((gy + 99) // 100) + ((gy + 399) // 400)
    for index in range(gm):
        day_number += gregorian_month_days[index]
    if gm > 1 and ((gy + 1600) % 4 == 0 and ((gy + 1600) % 100 != 0 or (gy + 1600) % 400 == 0)):
        day_number += 1
    day_number += gd

    jalali_day_number = day_number - 79
    jalali_cycle = jalali_day_number // 12053
    jalali_day_number %= 12053

    jy = 979 + (33 * jalali_cycle) + (4 * (jalali_day_number // 1461))
    jalali_day_number %= 1461

    if jalali_day_number >= 366:
        jy += (jalali_day_number - 1) // 365
        jalali_day_number = (jalali_day_number - 1) % 365

    jm = 0
    while jm < 11 and jalali_day_number >= jalali_month_days[jm]:
        jalali_day_number -= jalali_month_days[jm]
        jm += 1

    return jy, jm + 1, jalali_day_number + 1


def format_jalali(value):
    if not value:
        return "-"
    jy, jm, jd = gregorian_to_jalali(value.year, value.month, value.day)
    return f"{jy:04d}/{jm:02d}/{jd:02d}"


class JalaliDateInput(forms.TextInput):
    input_type = "text"

    def __init__(self, attrs=None):
        default_attrs = {
            "placeholder": "1403/05/12",
            "dir": "ltr",
            "inputmode": "numeric",
            "autocomplete": "off",
        }
        if attrs:
            default_attrs.update(attrs)
        super().__init__(default_attrs)


class JalaliDateFormField(forms.DateField):
    widget = JalaliDateInput

    def prepare_value(self, value):
        if isinstance(value, date):
            return format_jalali(value)
        return value

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, date):
            return value

        cleaned = str(value).strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        separator = "/" if "/" in cleaned else "-"
        parts = cleaned.split(separator)
        if len(parts) != 3:
            raise forms.ValidationError("تاریخ را به شکل 1403/05/12 وارد کنید.")

        try:
            year, month, day = [int(part) for part in parts]
            if year < 1700:
                year, month, day = jalali_to_gregorian(year, month, day)
            return date(year, month, day)
        except (TypeError, ValueError):
            raise forms.ValidationError("تاریخ معتبر نیست.")
