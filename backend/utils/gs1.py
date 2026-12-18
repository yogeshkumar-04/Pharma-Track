"""Minimal GS1 element-string parser (AI 01 GTIN, 10 batch, 11 mfg, 17 expiry).

Barcodes on medicines are NOT guaranteed to carry batch/expiry, so parsed values are
only suggestions: callers must ask the user to confirm them.
"""
import calendar
import datetime as dt
import re

FIXED = {"01": 14, "02": 14, "11": 6, "15": 6, "17": 6, "20": 2}
VARIABLE = {"10": 20, "21": 20, "30": 8, "37": 8}
GS = "\x1d"


def _date(yymmdd: str):
    try:
        yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6])
        year = 2000 + yy
        if dd == 0:
            dd = calendar.monthrange(year, mm)[1]
        return dt.date(year, mm, dd)
    except (ValueError, TypeError):
        return None


def parse_gs1(raw: str):
    if not raw:
        return None
    raw = raw.strip()
    fields = {}
    if "(" in raw:
        for ai, val in re.findall(r"\((\d{2,4})\)([^()]*)", raw):
            fields[ai] = val.strip()
    else:
        i = 0
        while i < len(raw):
            ai = raw[i:i + 2]
            if ai in FIXED:
                n = FIXED[ai]
                fields[ai] = raw[i + 2:i + 2 + n]
                i += 2 + n
            elif ai in VARIABLE:
                j = raw.find(GS, i + 2)
                end = j if j != -1 else len(raw)
                fields[ai] = raw[i + 2:end][:VARIABLE[ai]]
                i = end + 1
            else:
                return None
    if "01" not in fields:
        return None
    return {
        "gtin": fields["01"],
        "batch_number": fields.get("10"),
        "expiry_date": _date(fields["17"]) if "17" in fields else None,
        "mfg_date": _date(fields["11"]) if "11" in fields else None,
        "needs_confirmation": True,
    }
