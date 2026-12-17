"""Load maths: no fixed numbers. Weeks per semester come from the sheet or the Create tab."""
import math
import re
from collections import Counter

import pandas as pd

from db import get_setting


def get_weeks():
    """Teaching weeks per semester as saved in the database, or None if not set yet."""
    try:
        weeks = float(get_setting("weeks_per_semester"))
    except (TypeError, ValueError):
        return None
    return weeks if weeks > 0 else None


def weekly_hours(semester_load, weeks):
    """Whole lectures per week for one subject: hours / weeks, rounded up."""
    return max(1, math.ceil(round(float(semester_load) / weeks, 6)))


def infer_weeks(load_sheet):
    """Weeks per semester from the Load Count Sheet: each faculty's Total / Per Week Load.
    Returns the value if every faculty agrees on it, else None."""
    ratios = []
    for r in range(len(load_sheet) - 1):
        who = load_sheet.iloc[r, 3] if load_sheet.shape[1] > 3 else None
        if isinstance(who, str) and re.fullmatch(r"[A-Z]{2,4}", who.strip()):
            nums = [v for v in load_sheet.iloc[r + 1, 4:]
                    if isinstance(v, (int, float)) and not pd.isna(v)]
            if len(nums) >= 2 and nums[-1] > 0:
                ratios.append(round(nums[-2] / nums[-1], 2))
    if not ratios:
        return None
    value, count = Counter(ratios).most_common(1)[0]
    return value if count == len(ratios) else None