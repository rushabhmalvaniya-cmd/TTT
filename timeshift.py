
import io
import random
import re
from datetime import datetime, timedelta
import pandas as pd
import streamlit as st
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import math
from db import DAYS, save_table, load_table, save_snapshot
from loadmath import get_weeks, weekly_hours


def build_time_slots(start_hhmm, num_slots, slot_mins, break_mode, break_after, break_mins):
    """break_mode: "none" | "common" | "differ"
    none   -> num_slots rows, no break
    common -> num_slots rows + ONE break row (break_mins long) after `break_after` lectures, same for all divisions
    differ -> num_slots + 1 equal rows; every division blanks out one of them as its own break
    """
    cur_dt = datetime.strptime(start_hhmm, "%H:%M")
    active_slots, display_slots = [], []
    break_label = None
    rows = num_slots + 1 if break_mode == "differ" else num_slots

    for i in range(1, rows + 1):
        end_dt = cur_dt + timedelta(minutes=slot_mins)
        label = f"{cur_dt.strftime('%I:%M')}-{end_dt.strftime('%I:%M')}"
        active_slots.append(label)
        display_slots.append(label)
        cur_dt = end_dt

        if break_mode == "common" and i == break_after and i < num_slots:
            brk_end = cur_dt + timedelta(minutes=break_mins)
            break_label = f"{cur_dt.strftime('%I:%M')}-{brk_end.strftime('%I:%M')} (Break)"
            display_slots.append(break_label)
            cur_dt = brk_end

    return active_slots, display_slots, break_label

def to_minutes(text):
    """'8:45' or '08:45-09:45' -> minutes of the day. Hours 1-6 are treated as PM."""
    m = re.match(r"\s*(\d{1,2})[:.](\d{2})", str(text))
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    if 1 <= hour <= 6:
        hour += 12
    return hour * 60 + minute


def can_teach(start_time, slot):
    """True if the slot begins at or after the faculty's start time (blank = any time)."""
    arrives = to_minutes(start_time)
    return arrives is None or to_minutes(slot) >= arrives


# ---- Break settings ----
# cfg = {"blocked": {Sem_Div: slot label that is that division's break row   (only in "differ" mode)},
#        "split":   {Sem_Div: number of lectures before its break},
#        "min_before": min lectures before the break on a day that also has lectures after it}
EMPTY_CFG = {"blocked": {}, "split": {}, "min_before": 2}


def get_break_cfg(cfg=None):
    if cfg is not None:
        return cfg
    try:
        return st.session_state.get("brk_cfg") or EMPTY_CFG
    except Exception:
        return EMPTY_CFG


def div_slots(active_slots, sem_div, cfg=None):
    """Time rows this division can actually use (its own break row removed)."""
    gone = get_break_cfg(cfg)["blocked"].get(sem_div)
    return [s for s in active_slots if s != gone]


def split_broken(positions, k, min_before):
    """True if a day has lectures after the break but only 1..min_before-1 before it
    (students would come for one lecture, then break, then more)."""
    if k is None:
        return False
    before = sum(1 for p in positions if p < k)
    return len(positions) > before and 0 < before < min_before


MAX_DIV_PER_DAY = 5      # one division: at most 5 lectures a day
MIN_DIV_PER_DAY = 4      # one division: a day with lectures must have at least 4 (a day is either off or 4-5 lectures)
MAX_FAC_PER_DAY = 4      # one faculty: at most 4 lectures a day (3-4 is the target)
MAX_FAC_DIV_PER_DAY = 2  # one faculty: at most 2 lectures a day with the SAME division
MAX_FAC_EXTRA_PER_DAY = 2    # one faculty: at most 2 extra lectures a day
MAX_EXTRA_PER_DAY = 12       # whole college: at most 12 extra lectures a day
FORBIDDEN_ROOMS = {"sem-2": {"lab 4a", "lab 4b"}}   # semester -> rooms it may not use

# Break after which lecture, per division (change the numbers here)
BREAK_AFTER = {
    "Sem-2-A": 2, "Sem-2-B": 3,
    "Sem-4-A": 2, "Sem-4-B": 3, "Sem-4-C": 2, "Sem-4-D": 3,
    "Sem-6-A": 2, "Sem-6-B": 3, "Sem-6-C": 2, "Sem-6-D": 3, "Sem-6-E": 2,
}

def break_positions(n, min_before, min_after):
    """Allowed 'break after lecture #' values. If only one value fits (all divisions would get the same
    break time), 'min lectures AFTER break' is relaxed so the breaks can still be different."""
    allowed = list(range(min_before, n - min_after + 1))
    if len(allowed) < 2:
        allowed = list(range(min_before, n)) or [max(1, n // 2)]
    return allowed


def extra_rows(tt_df, alloc_df):
    """Index labels of lectures beyond the normal Weekly_Hours. They are spread over different days."""
    if tt_df is None or tt_df.empty or alloc_df is None or alloc_df.empty:
        return set()
    normal = {}
    for _, a in alloc_df.iterrows():
        key = (f"{str(a['Semester']).strip()}-{str(a['Division']).strip()}",
               str(a["Subject"]).strip(), str(a["Faculty"]).strip(), str(a["Type"]).strip())
        normal[key] = normal.get(key, 0) + int(a["Weekly_Hours"])
    out, by_fac, by_day = set(), {}, {}
    for key, grp in tt_df.groupby(["Sem_Div", "Subject", "Faculty", "Type"]):
        left = list(grp.index)
        for _ in range(len(grp) - normal.get(key, 0)):
            i = min(reversed(left), key=lambda x: (by_fac.get((key[2], tt_df.at[x, "Day"]), 0),
                                                   by_day.get(tt_df.at[x, "Day"], 0)))
            left.remove(i)
            out.add(i)
            day = tt_df.at[i, "Day"]
            by_fac[(key[2], day)] = by_fac.get((key[2], day), 0) + 1
            by_day[day] = by_day.get(day, 0) + 1
    return out


def split_week_hours(alloc_df, rotate=True):
    """2-week rotation of fractional hours. Returns (week1, week2): lectures per week for every row of alloc_df.
    Example: 30 hrs / 12 weeks = 2.5 per week -> one week 3 lectures, the other week 2 (so 5 in 2 weeks).
    The subjects that need the extra lecture take turns inside each division: the 1st gets it in week 1,
    the 2nd in week 2, the 3rd in week 1 ... so every week carries about half of the extras."""
    weeks = get_weeks() if rotate else None
    w1, w2, turn = [], [], {}
    for _, r in alloc_df.iterrows():
        fixed = int(r["Weekly_Hours"])
        try:
            load = float(r["Semester_Load"])
        except (KeyError, TypeError, ValueError):
            load = float("nan")
        if not weeks or load != load or fixed != weekly_hours(load, weeks):   # no weeks / no load / hours edited by hand
            w1.append(fixed)
            w2.append(fixed)
            continue
        total2 = math.ceil(round(2 * load / weeks, 6))      # lectures needed over 2 weeks
        lo = total2 // 2
        hi = total2 - lo
        if lo == hi:
            w1.append(hi)
            w2.append(hi)
            continue
        key = f"{str(r['Semester']).strip()}-{str(r['Division']).strip()}"
        n = turn.get(key, 0)
        turn[key] = n + 1
        a, b = (hi, lo) if n % 2 == 0 else (lo, hi)
        w1.append(a)
        w2.append(b)
    return w1, w2

def weekly_plan(alloc_df, rotate=True, topup=True, week=1):
    """Lectures per week for every row of alloc_df, for week 1 or week 2.
    1) 2-week rotation of fractional hours (split_week_hours).
    2) topup: a division whose weekly load is below MIN_DIV_PER_DAY x 6 days gets extra lectures so that it teaches
       4+ lectures on EVERY day. The extras go to theory subjects (2 lectures at a time) of the least loaded faculty,
       and the subjects that get them this week are different from the ones next week (they take turns)."""
    w1, w2 = split_week_hours(alloc_df, rotate)
    df = alloc_df.reset_index(drop=True)
    goal = MIN_DIV_PER_DAY * len(DAYS)
    groups = {}
    for i, r in df.iterrows():
        groups.setdefault((str(r["Semester"]).strip(), str(r["Division"]).strip()), []).append(i)

    def add_extras(base, skip):
        hrs, got = list(base), set()
        fac_load = {}
        for i, r in df.iterrows():
            fac_load[str(r["Faculty"]).strip()] = fac_load.get(str(r["Faculty"]).strip(), 0) + hrs[i]
        for idxs in groups.values():
            need = goal - sum(hrs[i] for i in idxs)
            pool = [i for i in idxs if str(df.at[i, "Type"]).strip() != "Lab"] or idxs
            mine = set()
            while need > 0:
                fresh = [i for i in pool if i not in mine and i not in skip] or [i for i in pool if i not in mine] or pool
                i = min(fresh, key=lambda x: (fac_load[str(df.at[x, "Faculty"]).strip()], x))
                add = min(2, need)
                hrs[i] += add
                fac_load[str(df.at[i, "Faculty"]).strip()] += add
                mine.add(i)
                got.add(i)
                need -= add
        return hrs, got

    if not topup:
        return list(w1 if week == 1 else w2)
    h1, got1 = add_extras(w1, set())
    if week == 1:
        return h1
    h2, _ = add_extras(w2, got1)
    return h2

def plan_day_quota(total, offset=0):
    """Spread one division's weekly lectures over the days so a teaching day never has 1-3 lectures.
    Returns {day index: lectures}. Days without lectures are simply left out."""
    n_days = len(DAYS)
    if total <= 0:
        return {}
    most = min(n_days, max(1, total // MIN_DIV_PER_DAY))        # most days that still give 4+ each
    least = max(1, -(-total // MAX_DIV_PER_DAY))                # fewest days that keep each day at 5 or less
    n = min(n_days, most if least <= most else least)
    base, extra = divmod(total, n)
    days = sorted({(int(i * n_days / n) + offset) % n_days for i in range(n)})
    return {d: base + (1 if (i + offset) % n < extra else 0) for i, d in enumerate(days)}


def room_allowed(sem, room):
    return str(room).strip().lower() not in FORBIDDEN_ROOMS.get(str(sem).strip().lower(), set())

def get_fixed_rooms(faculty_df):
    """{faculty: [rooms]} from the Fixed_Room column (comma separated, blank = none)."""
    out = {}
    if faculty_df is not None and not faculty_df.empty and "Fixed_Room" in faculty_df.columns:
        for _, r in faculty_df.iterrows():
            rooms = [x.strip() for x in str(r["Fixed_Room"]).split(",") if x.strip() and x.strip().lower() != "nan"]
            if rooms:
                out[str(r["Faculty"]).strip()] = rooms
    return out


def rooms_for(fac, pool, fixed):
    """Rooms (out of `pool`, all rooms of one type) this faculty may use: their fixed room(s) if they have any of this type."""
    mine = [rm for rm in fixed.get(fac, []) if rm in pool]
    return mine or list(pool)


def room_pool(rooms_df, stype):
    if rooms_df is None or rooms_df.empty:
        return []
    same = rooms_df["Type"].astype(str).str.strip().str.lower() == str(stype).strip().lower()
    return rooms_df[same]["Room"].astype(str).str.strip().tolist()

def find_violations(rows, active_slots, cfg=None, check_min=False):
    """rows: list of lesson dicts. Returns {key: message} for every broken rule.
    check_min=True also reports divisions with 1-3 lectures on a day (used after auto-generate only)."""
    cfg = get_break_cfg(cfg)
    by_div, by_fac, out = {}, {}, {}
    pairs = {}
    for r in rows:
        key = (r["Day"], r["Sem_Div"], r["Faculty"])
        pairs[key] = pairs.get(key, 0) + 1
        if pairs[key] > MAX_FAC_DIV_PER_DAY:
            out[("facdiv",) + key] = (f"{r['Faculty']} would have more than {MAX_FAC_DIV_PER_DAY} lectures "
                                      f"with {r['Sem_Div']} on {r['Day']}")
        if not room_allowed(r["Semester"], r["Room"]):
            out[("room", r["Day"], r["Slot"], r["Sem_Div"])] = f"{r['Semester']} cannot use {r['Room']}"
        by_div.setdefault((r["Day"], r["Sem_Div"]), []).append(r)
        by_fac.setdefault((r["Day"], r["Faculty"]), []).append(r)
    for (day, sd), lst in by_div.items():
        if len(lst) > MAX_DIV_PER_DAY:
            out[("divmax", day, sd)] = f"{sd} would have {len(lst)} lectures on {day} (max {MAX_DIV_PER_DAY})"
        if check_min and len(lst) < MIN_DIV_PER_DAY:
            out[("divmin", day, sd)] = f"{sd} has only {len(lst)} lecture(s) on {day} (min {MIN_DIV_PER_DAY})"
        types = {r["Type"] for r in lst}
        if len(lst) >= 2 and len(types) == 1:
            out[("tp", day, sd)] = f"{sd} would have only {'practical' if 'Lab' in types else 'theory'} on {day}"
        order = {s: i for i, s in enumerate(div_slots(active_slots, sd, cfg))}
        idx = sorted(order[r["Slot"]] for r in lst if r["Slot"] in order)
        if idx and idx[-1] - idx[0] + 1 != len(idx):
            out[("gap", day, sd)] = f"{sd} would get a free slot between lectures on {day}"
        k = cfg["split"].get(sd)
        before = sum(1 for p in idx if k is not None and p < k)
        lonely = before and 0 < len(idx) - before < cfg["min_before"]     # break, then just one lecture
        if lonely or split_broken(idx, k, cfg["min_before"]):
            out[("split", day, sd)] = f"{sd} would have too few lectures before the break on {day}"
    for (day, fac), lst in by_fac.items():
        if len(lst) > MAX_FAC_PER_DAY:
            out[("facmax", day, fac)] = f"{fac} would have {len(lst)} lectures on {day} (max {MAX_FAC_PER_DAY})"
    return out


def new_violations(lessons, changes, active_slots, cfg=None):
    """lessons: {idx: row dict}; changes: {idx: (day, slot, room)}.
    Returns the first rule this move newly breaks, or ''. Rules already broken before are ignored."""
    after = {i: ({**r, "Day": changes[i][0], "Slot": changes[i][1], "Room": changes[i][2]}
                 if i in changes else r) for i, r in lessons.items()}
    dd, fd = set(), set()
    for i in changes:
        for r in (lessons[i], after[i]):
            dd.add((r["Sem_Div"], r["Day"]))
            fd.add((r["Faculty"], r["Day"]))
    pick = lambda rows: [r for r in rows if (r["Sem_Div"], r["Day"]) in dd or (r["Faculty"], r["Day"]) in fd]
    before = find_violations(pick(lessons.values()), active_slots, cfg)
    for key, msg in find_violations(pick(after.values()), active_slots, cfg).items():
        if key not in before:
            return msg
    return ""

def generate_timetable(alloc_df, rooms_df, active_slots, faculty_df=None, cfg=None, week=1, rotate=True, seed=0, topup=True):
    """Builds one week. Works slot by slot (Mon 1st lecture, Mon 2nd lecture ...), so a division's day is always
    filled from the top without gaps and gets the 4-5 lectures planned for it (never 1-3).
    week=2 builds the alternate week of the 2-week rotation. seed: different seed = different random tie-breaks."""
    cfg = get_break_cfg(cfg)
    if alloc_df.empty:
        return None, "No allocations found. Upload your Excel sheet or add rows in Dashboard first."
    if rooms_df.empty:
        return None, "No rooms or labs found. Please add them in 'Rooms & Labs' first."

    clean_type = rooms_df["Type"].astype(str).str.strip().str.lower()
    theory_rooms = rooms_df[clean_type == "theory"]["Room"].astype(str).str.strip().tolist()
    lab_rooms = rooms_df[clean_type == "lab"]["Room"].astype(str).str.strip().tolist()
    if not theory_rooms:
        return None, "Please add at least 1 Theory Room in 'Rooms & Labs'."
    if not lab_rooms:
        return None, "Please add at least 1 Lab Room in 'Rooms & Labs'."

    # Map faculty -> arrival time
    fac_start = {}
    if faculty_df is not None and not faculty_df.empty and "Start_Slot" in faculty_df.columns:
        for _, r in faculty_df.iterrows():
            fac_start[str(r["Faculty"]).strip()] = r["Start_Slot"]
    fac_fixed = get_fixed_rooms(faculty_df)
    rng = random.Random(seed)
    n_days = len(DAYS)

    # Lectures per week for this week number (2-week rotation + extra lectures for light divisions, see weekly_plan)
    alloc_df = alloc_df.copy().reset_index(drop=True)
    alloc_df["_hrs"] = weekly_plan(alloc_df, rotate, topup, week)

    # Day plan: every division gets 4-5 lectures on each teaching day (never 1-3).
    # Even seeds: all divisions of a semester teach on the same days. Odd seeds: each division gets its own
    # days, which spreads the faculty better. generate_best tries both and keeps the better timetable.
    totals = alloc_df.groupby(["Semester", "Division"])["_hrs"].sum()
    sems_ = sorted({s_ for s_, _ in totals.index})
    quota = {}   # (Sem_Div, day index) -> planned lectures
    for k_, ((s_, d_), tot) in enumerate(sorted(totals.items())):
        sd_ = f"{str(s_).strip()}-{str(d_).strip()}"
        shift = (sems_.index(s_) if seed % 2 == 0 else k_) + seed // 2
        for di_, q_ in plan_day_quota(min(int(tot), MAX_DIV_PER_DAY * n_days), shift).items():
            quota[(sd_, di_)] = q_
    teach_days = {}
    for (sd_, di_) in quota:
        teach_days.setdefault(sd_, []).append(di_)

    # One entry per subject of a division
    unplaced, items = [], []
    for _, row in alloc_df.iterrows():
        sem = str(row["Semester"]).strip()
        div = str(row["Division"]).strip()
        sem_div = f"{sem}-{div}"
        fac = str(row["Faculty"]).strip()
        subj = str(row["Subject"]).strip()
        stype = str(row["Type"]).strip()
        hrs = int(row["_hrs"])
        if hrs <= 0:
            continue
        # Rooms this faculty may use for this type (their fixed room if set), minus rooms the semester may not use
        pool = rooms_for(fac, lab_rooms if stype == "Lab" else theory_rooms, fac_fixed)
        allowed = [rm for rm in pool if room_allowed(sem, rm)]
        if not allowed:
            unplaced.append(f"{sem_div} | {subj} ({fac}): no allowed {stype} room for {sem}")
            continue
        days_n = max(1, len(teach_days.get(sem_div, [])))
        items.append({"sem": sem, "div": div, "sd": sem_div, "fac": fac, "subj": subj, "type": stype,
                      "hrs": hrs, "left": hrs, "rooms": allowed, "per_day": {},
                      "base": int(row["Weekly_Hours"]),
                      "cap": max(1, -(-hrs // days_n))})      # most lectures of this subject on one day
    by_div, sem_divs = {}, {}
    for it in items:
        by_div.setdefault(it["sd"], []).append(it)
    for sd_, lst in by_div.items():
        sem_divs.setdefault(lst[0]["sem"], []).append(sd_)
    pos = {sd_: {s: i for i, s in enumerate(div_slots(active_slots, sd_, cfg))} for sd_ in by_div}
    types_present = sorted({it["type"] for it in items})

    busy_fac, busy_room = {}, {}   # (day, slot) -> set
    slot_type = {}                 # (Semester, day, slot) -> "Theory" or "Lab" (one type per semester and slot)
    div_day = {}                   # (Sem_Div, day) -> slot indexes used
    fac_day = {}                   # (Faculty, day) -> lectures given
    room_at = {}                   # (Sem_Div, day, slot index) -> room
    home_room = {}                 # (Sem_Div, type) -> usual room
    day_types = {}                 # (Sem_Div, day) -> types already given that day
    schedule = []
    fac_div_day = {}               # (Faculty, Sem_Div, day) -> lectures
    fac_extra, day_extra = {}, {}  # extra lectures per (Faculty, day) and per day

    def is_extra(it):
        return it["hrs"] - it["left"] >= it["base"]

    def behind(sds):
        """Share of lectures still not placed (higher = gets served first)."""
        mine = [x for sd_ in sds for x in by_div[sd_]]
        return sum(x["left"] for x in mine) / max(1, sum(x["hrs"] for x in mine))

    def free_rooms(it, key, taken=()):
        return [rm for rm in it["rooms"] if rm not in busy_room.get(key, set()) and rm not in taken]

    def pick_room(it, d, si, free):
        wanted = [room_at.get((it["sd"], d, si - 1)), room_at.get((it["sd"], d, si + 1)),
                  home_room.get((it["sd"], it["type"]))]
        return next((rm for rm in wanted if rm in free), free[0])

    def put(it, d, s, si, rm):
        key = (d, s)
        if is_extra(it):
            fac_extra[(it["fac"], d)] = fac_extra.get((it["fac"], d), 0) + 1
            day_extra[d] = day_extra.get(d, 0) + 1
        fac_div_day[(it["fac"], it["sd"], d)] = fac_div_day.get((it["fac"], it["sd"], d), 0) + 1
        busy_fac.setdefault(key, set()).add(it["fac"])
        busy_room.setdefault(key, set()).add(rm)
        slot_type[(it["sem"], d, s)] = it["type"]
        div_day.setdefault((it["sd"], d), []).append(si)
        fac_day[(it["fac"], d)] = fac_day.get((it["fac"], d), 0) + 1
        room_at[(it["sd"], d, si)] = rm
        home_room.setdefault((it["sd"], it["type"]), rm)
        day_types.setdefault((it["sd"], d), set()).add(it["type"])
        it["left"] -= 1
        it["per_day"][d] = it["per_day"].get(d, 0) + 1
        schedule.append({"Day": d, "Slot": s, "Semester": it["sem"], "Division": it["div"], "Sem_Div": it["sd"],
                         "Subject": it["subj"], "Type": it["type"], "Faculty": it["fac"], "Room": rm})

    def fits(it, d, s, taken_fac=()):
        return (it["left"] > 0 and it["fac"] not in taken_fac
                and fac_day.get((it["fac"], d), 0) < MAX_FAC_PER_DAY
                and fac_div_day.get((it["fac"], it["sd"], d), 0) < MAX_FAC_DIV_PER_DAY
                and (not is_extra(it) or (fac_extra.get((it["fac"], d), 0) < MAX_FAC_EXTRA_PER_DAY
                                          and day_extra.get(d, 0) < MAX_EXTRA_PER_DAY))
                and it["fac"] not in busy_fac.get((d, s), set())
                and can_teach(fac_start.get(it["fac"], ""), s))

    # ---- Main pass: slot by slot ----
    for di, d in enumerate(DAYS):
        for s in active_slots:
            # the semester that is most behind picks first
            for sem, sds in sorted(sem_divs.items(), key=lambda kv: (-behind(kv[1]), rng.random())):
                want = [sd_ for sd_ in sds
                        if s in pos[sd_] and len(div_day.get((sd_, d), [])) < quota.get((sd_, di), 0)]
                if not want:
                    continue
                locked = slot_type.get((sem, d, s))
                best = None
                for stype in ([locked] if locked else rng.sample(types_present, len(types_present))):
                    taken_fac, taken_rm, plan = set(), set(), []
                    for sd_ in sorted(want, key=lambda x: rng.random()):
                        pick = None
                        days_left = max(1, sum(1 for x in teach_days.get(sd_, []) if x >= di))
                        for same_day_ok in (False, True):      # 2nd round: allow one more lecture of a subject that day
                            for it in by_div[sd_]:
                                if it["type"] != stype or not fits(it, d, s, taken_fac):
                                    continue
                                if not same_day_ok and it["per_day"].get(d, 0) >= it["cap"]:
                                    continue
                                free = free_rooms(it, (d, s), taken_rm)
                                if not free:
                                    continue
                                need = it["left"] / days_left            # how urgent this subject is
                                if pick is None or (-need, rng.random()) < pick[0]:
                                    pick = ((-need, rng.random()), it, free)
                            if pick:
                                break
                        if pick:
                            _, it, free = pick
                            rm = pick_room(it, d, pos[sd_][s], free)
                            taken_fac.add(it["fac"])
                            taken_rm.add(rm)
                            plan.append((it, rm, pos[sd_][s], it["left"] / days_left))
                    missing = sum(1 for it, _, _, _ in plan if stype not in day_types.get((it["sd"], d), set()))
                    score = (sum(p[3] for p in plan), missing, rng.random())
                    if plan and (best is None or score > best[0]):
                        best = (score, plan)
                if best:
                    for it, rm, si, _ in best[1]:
                        put(it, d, s, si, rm)

    # ---- Leftover hours: the division that is most behind gets the next lecture ----
    stuck = set()
    while True:
        todo = [x for x in items if x["left"] > 0 and id(x) not in stuck]
        if not todo:
            break
        it = max(todo, key=lambda x: (behind([x["sd"]]), x["left"], rng.random()))
        sd_, sem = it["sd"], it["sem"]
        split_k = cfg["split"].get(sd_)
        best = None
        for strict in (True, False):
            for di, d in enumerate(DAYS):
                used = div_day.get((sd_, d), [])
                if len(used) >= MAX_DIV_PER_DAY:
                    continue
                for s, si in pos[sd_].items():
                    if si in used or not fits(it, d, s) or not free_rooms(it, (d, s)):
                        continue
                    locked = slot_type.get((sem, d, s))
                    if locked is not None and locked != it["type"]:
                        continue
                    if strict and used and not (min(used) - 1 <= si <= max(used) + 1):
                        continue   # would leave a free slot between this division's lectures
                    if split_broken(used + [si], split_k, cfg["min_before"]):
                        continue
                    score = (0 if 0 < len(used) < MAX_DIV_PER_DAY else 1, it["per_day"].get(d, 0), si, di)
                    if best is None or score < best[0]:
                        best = (score, d, s, si)
            if best is not None:
                break
        if best is None:
            stuck.add(id(it))
            continue
        _, d, s, si = best
        put(it, d, s, si, pick_room(it, d, si, free_rooms(it, (d, s))))
    for it in items:
        if it["left"] > 0:
            unplaced.append(f"{it['sd']} | {it['subj']} ({it['fac']}): placed {it['hrs'] - it['left']}/{it['hrs']} hrs") 

    tt_df = pd.DataFrame(schedule)
    if not tt_df.empty:
        day_order = {d: i for i, d in enumerate(DAYS)}
        slot_order = {s: i for i, s in enumerate(active_slots)}
        tt_df["_d"] = tt_df["Day"].map(day_order)
        tt_df["_s"] = tt_df["Slot"].map(slot_order)
        tt_df = tt_df.sort_values(by=["_d", "_s", "Sem_Div"]).drop(columns=["_d", "_s"]).reset_index(drop=True)

    return tt_df, unplaced

def compact_timetable(tt_df, rooms_df, active_slots, faculty_df=None, cfg=None, rounds=6):
    """Packs every division's day from the top: lectures slide up into earlier free rows of the same day
    (the division's own break row is skipped) whenever the faculty, a room and the theory/lab rule allow it.
    Only moves lectures (nothing added or removed), and a day is kept only if it did not get worse."""
    cfg = get_break_cfg(cfg)
    if tt_df is None or tt_df.empty:
        return tt_df
    rows = tt_df.reset_index(drop=True).to_dict("records")
    fac_start = {}
    if faculty_df is not None and not faculty_df.empty and "Start_Slot" in faculty_df.columns:
        for _, r in faculty_df.iterrows():
            fac_start[str(r["Faculty"]).strip()] = r["Start_Slot"]
    fixed = get_fixed_rooms(faculty_df)
    kind = rooms_df["Type"].astype(str).str.strip().str.lower()
    pools = {k: rooms_df[kind == k]["Room"].astype(str).str.strip().tolist() for k in ("theory", "lab")}

    def index():
        bf, br, ty = {}, {}, {}
        for r in rows:
            bf.setdefault((r["Day"], r["Slot"]), []).append(r["Faculty"])
            br.setdefault((r["Day"], r["Slot"]), []).append(r["Room"])
            ty.setdefault((r["Semester"], r["Day"], r["Slot"]), []).append(r["Type"])
        return bf, br, ty

    def badness(idxs, pos, k):
        ps = sorted(pos[rows[i]["Slot"]] for i in idxs)
        return (ps[-1] - ps[0] + 1 - len(ps), int(split_broken(ps, k, cfg["min_before"])), ps[0])

    for _ in range(rounds):
        moved = False
        groups = {}
        for i, r in enumerate(rows):
            groups.setdefault((r["Sem_Div"], r["Day"]), []).append(i)
        for (sd, day), idxs in groups.items():
            order = div_slots(active_slots, sd, cfg)
            pos = {s: p for p, s in enumerate(order)}
            if any(rows[i]["Slot"] not in pos for i in idxs):
                continue
            k = cfg["split"].get(sd)
            start_state = [(rows[i]["Slot"], rows[i]["Room"]) for i in idxs]
            start_bad = badness(idxs, pos, k)
            changed = False
            while True:
                used = {pos[rows[i]["Slot"]]: i for i in idxs}
                hole = next((p for p in range(len(order)) if p not in used and any(q > p for q in used)), None)
                if hole is None:
                    break
                target = order[hole]
                bf, br, ty = index()
                done = False
                for q in sorted(q for q in used if q > hole):          # slide the nearest lecture up first
                    r = rows[used[q]]
                    if r["Faculty"] in bf.get((day, target), []) or not can_teach(fac_start.get(r["Faculty"], ""), target):
                        continue
                    if any(t != r["Type"] for t in ty.get((r["Semester"], day, target), [])):
                        continue
                    taken = set(br.get((day, target), []))
                    pool = rooms_for(r["Faculty"], pools.get(str(r["Type"]).strip().lower(), []), fixed)
                    room = r["Room"] if (r["Room"] not in taken and r["Room"] in pool and room_allowed(r["Semester"], r["Room"])) \
                        else next((x for x in pool if x not in taken and room_allowed(r["Semester"], x)), None)
                    if room is None:
                        continue
                    r["Slot"], r["Room"] = target, room
                    done = changed = True
                    break
                if not done:
                    break
            if changed and badness(idxs, pos, k) > start_bad:      # got worse: undo this day
                for i, (sl, rm) in zip(idxs, start_state):
                    rows[i]["Slot"], rows[i]["Room"] = sl, rm
            elif changed:
                moved = True
        if not moved:
            break

    out = pd.DataFrame(rows)
    day_order = {d: i for i, d in enumerate(DAYS)}
    slot_order = {s: i for i, s in enumerate(active_slots)}
    out["_d"] = out["Day"].map(day_order)
    out["_s"] = out["Slot"].map(slot_order)
    return out.sort_values(by=["_d", "_s", "Sem_Div"]).drop(columns=["_d", "_s"]).reset_index(drop=True)

def generate_best(alloc_df, rooms_df, active_slots, faculty_df=None, cfg=None, week=1, rotate=True, topup=True):
    """Builds one week with the constraint solver (no free periods between a division's lectures)."""
    from solver import solve_week   # imported here because solver.py imports this file
    return solve_week(alloc_df, rooms_df, active_slots, faculty_df, cfg, week, rotate, topup)

def check_clash(tt_df, day, slot, sem_div, fac, room, ignore_idx=None, active_slots=None, allowed_rooms=None):
    """Returns a list of clash error strings if any exist."""
    df_chk = tt_df.drop(index=ignore_idx) if ignore_idx is not None else tt_df
    same_slot = df_chk[(df_chk["Day"] == day) & (df_chk["Slot"] == slot)]
    clashes = []
    if fac in same_slot["Faculty"].values:
        clashes.append(f"Faculty **{fac}** is already teaching in {day} {slot}.")
    if sem_div in same_slot["Sem_Div"].values:
        clashes.append(f"**{sem_div}** already has a class in {day} {slot}.")
    if room in same_slot["Room"].values:
        clashes.append(f"Room/Lab **{room}** is already occupied in {day} {slot}.")

    # Rule checks
    sem = sem_div.rsplit("-", 1)[0]
    if not room_allowed(sem, room):
        clashes.append(f"**{sem}** is not allowed to use **{room}**.")
    if allowed_rooms and room not in allowed_rooms:
        clashes.append(f"Faculty **{fac}** must use {' / '.join(allowed_rooms)}, not **{room}**.")
    div_day = df_chk[(df_chk["Day"] == day) & (df_chk["Sem_Div"] == sem_div)]
    if len(div_day) >= MAX_DIV_PER_DAY:
        clashes.append(f"**{sem_div}** already has {MAX_DIV_PER_DAY} lectures on {day}.")
    if len(div_day[div_day["Faculty"] == fac]) >= MAX_FAC_DIV_PER_DAY:
        clashes.append(f"Faculty **{fac}** already has {MAX_FAC_DIV_PER_DAY} lectures with **{sem_div}** on {day}.")
    if len(df_chk[(df_chk["Day"] == day) & (df_chk["Faculty"] == fac)]) >= MAX_FAC_PER_DAY:
        clashes.append(f"Faculty **{fac}** already has {MAX_FAC_PER_DAY} lectures on {day}.")
    if active_slots and slot in active_slots:
        cfg = get_break_cfg()
        if slot == cfg["blocked"].get(sem_div):
            clashes.append(f"{slot} is the break time of **{sem_div}**.")
        elif not div_day.empty:
            mine = div_slots(active_slots, sem_div, cfg)
            used = sorted(mine.index(s) for s in div_day["Slot"] if s in mine)
            pos = mine.index(slot)
            if used and not (used[0] - 1 <= pos <= used[-1] + 1):
                clashes.append(f"This would leave a free slot between **{sem_div}** lectures on {day}.")
            if split_broken(sorted(used + [pos]), cfg["split"].get(sem_div), cfg["min_before"]):
                clashes.append(f"**{sem_div}** would have too few lectures before the break on {day}.")
    return clashes


def get_sem_div_structure(tt_df, alloc_df=None):
    source = alloc_df if (alloc_df is not None and not alloc_df.empty) else tt_df
    if source.empty:
        return []
    pairs = source[["Semester", "Division"]].drop_duplicates().sort_values(by=["Semester", "Division"])
    return [(sem, grp["Division"].tolist()) for sem, grp in pairs.groupby("Semester", sort=True)]


def get_fac_colors(faculty_df):
    colors = {}
    if faculty_df is not None and not faculty_df.empty and "Color" in faculty_df.columns:
        for _, r in faculty_df.iterrows():
            c = str(r["Color"]).strip()
            if re.fullmatch(r"#[0-9a-fA-F]{6}", c):
                colors[str(r["Faculty"]).strip()] = c
    return colors


def get_slot_map(tt_df):
    """(Day, Slot, Division) -> (Subject, Faculty, Room)"""
    return {
        (r["Day"], r["Slot"], r["Division"]): (r["Subject"], r["Faculty"], r["Room"])
        for _, r in tt_df.iterrows()
    }


def build_semester_html(sem_df, display_slots, break_label, selected_days, faculty_df=None, alloc_df=None):
    """One semester: Days across the top, Divisions under each Day, Time Slots down the side."""
    divs = sorted(sem_df["Division"].unique())
    if not divs or not selected_days:
        return "<p>No data to display.</p>"

    fac_colors = get_fac_colors(faculty_df)
    slot_map = get_slot_map(sem_df)
    extras = {(sem_df.at[i, "Day"], sem_df.at[i, "Slot"], sem_df.at[i, "Division"])
              for i in extra_rows(sem_df, alloc_df)}

    css = """
    <style>
        .tt-wrap { overflow: auto; max-height: 680px; border: 2px solid #94a3b8; border-radius: 4px; background: #ffffff; }
        .tt-table { width: max-content; min-width: 100%; border-collapse: separate; border-spacing: 0;
                    font-family: Calibri, Arial, sans-serif; font-size: 12px; }
        .tt-table th, .tt-table td { border-right: 1px solid #cbd5e1; border-bottom: 1px solid #cbd5e1;
                    padding: 5px 8px; text-align: center; vertical-align: middle; }
        .tt-table thead th { position: sticky; top: 0; height: 30px; z-index: 4; background: #1e293b; color: #ffffff; }
        .tt-table thead tr.div-row th { top: 41px; height: 26px; background: #334155; }
        .tt-table .tt-slot, .tt-table .tt-corner { position: sticky; left: 0; min-width: 115px; white-space: nowrap;
                    font-weight: 600; border-right: 2px solid #64748b; }
        .tt-table .tt-slot { background: #f8fafc; color: #334155; z-index: 3; }
        .tt-table thead th.tt-corner { z-index: 6; }
        .tt-table .tt-day-end { border-right: 3px solid #475569; }
        .tt-break td { background: #fef3c7; color: #92400e; font-weight: 700; letter-spacing: 1px; }
        .tt-subj { font-weight: 700; color: #0f172a; }
        .tt-fac { font-weight: 700; color: #1d4ed8; font-size: 11px; }
        .tt-room { color: #475569; font-size: 10.5px; }
    </style>
    """

    html = [css, '<div class="tt-wrap"><table class="tt-table"><thead>']
    html.append('<tr><th rowspan="2" class="tt-corner">Time Slot</th>')
    for day in selected_days:
        html.append(f'<th colspan="{len(divs)}" class="tt-day-end">{day.upper()}</th>')
    html.append('</tr><tr class="div-row">')
    for day in selected_days:
        for i, d in enumerate(divs):
            end = "tt-day-end" if i == len(divs) - 1 else ""
            html.append(f'<th class="{end}">{d}</th>')
    html.append('</tr></thead><tbody>')

    for s in display_slots:
        if break_label and s == break_label:
            html.append(f'<tr class="tt-break"><td class="tt-slot">{s}</td>')
            html.append(f'<td colspan="{len(divs) * len(selected_days)}">— BREAK —</td></tr>')
            continue

        html.append(f'<tr><td class="tt-slot">{s}</td>')
        for day in selected_days:
            for i, d in enumerate(divs):
                end = "tt-day-end" if i == len(divs) - 1 else ""
                val = slot_map.get((day, s, d))
                if val:
                    subj, fac, rm = val
                    html.append(
                        f'<td class="{end}" style="background-color: {fac_colors.get(fac, "#FFFFFF")};">'
                        f'<div class="tt-subj">{subj}</div>'
                        f'<div class="tt-fac">{fac}</div>'
                        f'<div class="tt-room">{rm}</div>'
                        + ('<div style="color:#dc2626;font-weight:700">⬆ EXTRA</div>' if (day, s, d) in extras else '')
                        + '</td>'
                    )
                else:
                    html.append(f'<td class="{end}"></td>')
        html.append('</tr>')

    html.append('</tbody></table></div>')
    return "".join(html)


def build_excel(tt_df, display_slots, break_label, selected_days, faculty_df=None, alloc_df=None):
    """Excel file with one tab per Semester."""
    wb = Workbook()
    wb.remove(wb.active)
    fac_colors = get_fac_colors(faculty_df)
    thin = Side(style="thin", color="94A3B8")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def fill(color):
        return PatternFill("solid", fgColor=color.lstrip("#"))

    for sem in sorted(tt_df["Semester"].unique()):
        sem_df = tt_df[tt_df["Semester"] == sem]
        divs = sorted(sem_df["Division"].unique())
        if not selected_days:
            break
        slot_map = get_slot_map(sem_df)
        extras = {(sem_df.at[i, "Day"], sem_df.at[i, "Slot"], sem_df.at[i, "Division"])
                  for i in extra_rows(sem_df, alloc_df)}
        blocked = get_break_cfg()["blocked"]
        ws = wb.create_sheet(re.sub(r"[\\/*?:\[\]]", "-", str(sem))[:31])
        last_col = 1 + len(divs) * len(selected_days)

        # Row 1: Semester title, Row 2: Days, Row 3: Divisions
        ws.cell(1, 1, str(sem))
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
        ws.cell(2, 1, "Time Slot")
        ws.merge_cells("A2:A3")
        col = 2
        for day in selected_days:
            ws.cell(2, col, day.upper())
            ws.merge_cells(start_row=2, start_column=col, end_row=2, end_column=col + len(divs) - 1)
            for i, d in enumerate(divs):
                ws.cell(3, col + i, d)
            col += len(divs)

        # Row 4 onwards: Time Slots
        for row, s in enumerate(display_slots, start=4):
            ws.cell(row, 1, s)
            if break_label and s == break_label:
                ws.cell(row, 2, "— BREAK —")
                ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=last_col)
                ws.cell(row, 2).fill = fill("#FEF3C7")
                continue
            ws.row_dimensions[row].height = 48
            col = 2
            for day in selected_days:
                for d in divs:
                    val = slot_map.get((day, s, d))
                    if val:
                        subj, fac, rm = val
                        mark = "\n⬆ EXTRA" if (day, s, d) in extras else ""
                        cell = ws.cell(row, col, f"{subj}\n{fac}\n{rm}{mark}")
                        if fac in fac_colors:
                            cell.fill = fill(fac_colors[fac])
                    elif blocked.get(f"{sem}-{d}") == s:
                        ws.cell(row, col, "BREAK").fill = fill("#FEF3C7")
                    col += 1

        for cells in ws.iter_rows(min_row=1, max_row=3 + len(display_slots), max_col=last_col):
            for cell in cells:
                cell.border = border
                cell.alignment = center
                if cell.row <= 3 or cell.column == 1:
                    cell.font = Font(bold=True)
        ws.column_dimensions["A"].width = 24
        for c in range(2, last_col + 1):
            ws.column_dimensions[get_column_letter(c)].width = 14
        ws.freeze_panes = "B4"

    raw = wb.create_sheet("Raw_Schedule")
    raw.append(list(tt_df.columns))
    for r in tt_df.itertuples(index=False):
        raw.append(list(r))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_timeshift_page(alloc_df, rooms_df, tt_df, faculty_df=None):
    st.subheader("Shift Settings & Auto-Generate Master Timetable")

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        start_time = st.text_input("Start Time (HH:MM, 24h)", value="08:45")
    with c2:
        n = int(st.number_input("Lectures/Day", min_value=4, max_value=10, value=6))
    with c3:
        slot_mins = int(st.number_input("Slot Duration (mins)", min_value=30, max_value=120, value=60, step=15))
    with c4:
        mode_label = st.radio("Break Mode", ["No Break", "Common Break", "Different Break per Division"])
    break_mode = {"No Break": "none", "Common Break": "common", "Different Break per Division": "differ"}[mode_label]

    # A break always has at least 2 lectures before it and 2 after it
    if break_mode == "differ" and n < 5:
        n = 5       # 4 lectures allow only one break position, so different breaks need 5
        st.info("Different breaks need at least 5 lectures a day, so 5 is being used.")
    allowed = list(range(2, n - 1))
    break_after, break_mins = 2, 30
    if break_mode == "common":
        d1, d2 = st.columns(2)
        with d1:
            break_after = st.selectbox("Break after lecture #", allowed)
        with d2:
            break_mins = int(st.number_input("Break duration (mins)", min_value=10, max_value=60, value=30, step=5))

    active_slots, display_slots, break_label = build_time_slots(
        start_time, n, slot_mins, break_mode, break_after, break_mins)
    st.caption(f"Time Slots: `{' | '.join(display_slots)}`")

    # Break settings handed to the generator, the grid and the rule checks
    sem_divs = []
    if not alloc_df.empty:
        pairs = alloc_df[["Semester", "Division"]].drop_duplicates().sort_values(by=["Semester", "Division"])
        sem_divs = [f"{str(s).strip()}-{str(d).strip()}" for s, d in pairs.itertuples(index=False, name=None)]
    cfg = {"blocked": {}, "split": {}, "min_before": 2}
    if break_mode == "common":
        cfg["split"] = {sd: break_after for sd in sem_divs}
    elif break_mode == "differ":
        for sd in sem_divs:
            k = BREAK_AFTER.get(sd, 2)
            cfg["split"][sd] = k if k in allowed else allowed[-1]
            cfg["blocked"][sd] = active_slots[cfg["split"][sd]]
        if len(allowed) == 1:
            st.info("With 4 lectures every break must be 2 + 2, so all divisions break together. "
                    "Use 5 or more lectures for different break times.")
    st.session_state["brk_cfg"] = cfg

    for kind, text in st.session_state.pop("gen_notes", []):
        getattr(st, kind)(text)

    rotate = topup = True   # 2-week rotation and 6 teaching days are always on

    if st.button(":material/bolt: Auto-Generate Master Timetable", type="primary"):
        new_tt, info = generate_best(alloc_df, rooms_df, active_slots, faculty_df, cfg, week=1, rotate=rotate, topup=topup)
        if isinstance(info, str):
            st.error(info)
        else:
            save_table("timetable", new_tt, "GENERATE_TT", f"Generated {len(new_tt)} slots | Start: {start_time} | {mode_label}")
            # w1, w2 = weekly_plan(alloc_df, rotate, topup, 1), weekly_plan(alloc_df, rotate, topup, 2)
            # w1, w2 = split_week_hours(alloc_df, rotate)
            w1, w2 = weekly_plan(alloc_df, rotate, topup, 1), weekly_plan(alloc_df, rotate, topup, 2)
            if w1 != w2:      # some subjects alternate -> build week 2 as well
                tt2, info2 = generate_best(alloc_df, rooms_df, active_slots, faculty_df, cfg, week=2, rotate=rotate, topup=topup)
                save_table("timetable_w2", tt2, "GENERATE_TT_W2", f"Generated week 2: {len(tt2)} slots")
                info = list(info) + [f"(Week 2) {m}" for m in info2]
            else:
                save_table("timetable_w2", new_tt.iloc[0:0], None, None)
            save_snapshot(new_tt, load_table("timetable_w2"),
                          f"{len(new_tt)} slots | Start: {start_time} | {mode_label}")
            notes = []
            if info:
                notes.append(("warning", "Some hours could not be placed (add them by hand in the grid):\n- " + "\n- ".join(info)))
            broken = find_violations(new_tt.to_dict("records"), active_slots, check_min=True)
            if broken:
                notes.append(("warning", f"{len(broken)} rule exceptions were unavoidable:\n- " + "\n- ".join(sorted(broken.values())[:15])))
            if not notes:
                notes.append(("success", f"Generated {len(new_tt)} slots, every rule satisfied."))
            st.session_state["gen_notes"] = notes
            st.rerun()

    if not tt_df.empty:
        st.markdown("---")
        st.markdown("### Filter Master Timetable")
        f1, f2, f3, f4 = st.columns(4)
        with f1:
            sel_sems = st.multiselect("Semester", sorted(tt_df["Semester"].unique()), default=sorted(tt_df["Semester"].unique()))
        with f2:
            avail_divs = sorted(tt_df[tt_df["Semester"].isin(sel_sems)]["Division"].unique()) if sel_sems else []
            sel_divs = st.multiselect("Division", avail_divs, default=avail_divs)
        with f3:
            sel_facs = st.multiselect("Faculty (optional)", sorted(tt_df["Faculty"].unique()), default=[])
        with f4:
            sel_days = st.multiselect("Days", DAYS, default=DAYS)

        filtered_tt = tt_df[tt_df["Semester"].isin(sel_sems) & tt_df["Division"].isin(sel_divs)]
        if sel_facs:
            filtered_tt = filtered_tt[filtered_tt["Faculty"].isin(sel_facs)]

        st.markdown("#### Semester-wise Timetable")
        from grid import render_grid  # imported here because grid.py imports this file
        render_grid(tt_df, alloc_df, rooms_df, faculty_df, display_slots, break_label,
                    sel_sems, sel_divs, sel_days, sel_facs)

        # Week 2 of the 2-week rotation (read-only view)
        tt_w2 = load_table("timetable_w2")
        w1_h = weekly_plan(alloc_df, st.session_state.get("rotate_weeks", True), st.session_state.get("topup_days", True), 1)
        w2_h = weekly_plan(alloc_df, st.session_state.get("rotate_weeks", True), st.session_state.get("topup_days", True), 2)
        if not tt_w2.empty and not alloc_df.empty:
            with st.expander("🔁 Week 2 timetable (alternate week) + rotation plan", expanded=False):
                plan = alloc_df[["Semester", "Division", "Subject", "Faculty"]].copy()
                plan.insert(4, "Normal/week", alloc_df["Weekly_Hours"].values)
                plan["Week 1"], plan["Week 2"] = w1_h, w2_h
                plan = plan[(plan["Week 1"] != plan["Week 2"]) | (plan["Week 1"] != plan["Normal/week"])]
                st.caption("Subjects whose lectures differ from the normal weekly hours: extra lectures take turns between weeks.")
                st.dataframe(plan, width="stretch", hide_index=True)
                for sem in sorted(tt_w2["Semester"].unique()):
                    if sem in sel_sems:
                        st.markdown(f"**{sem} - Week 2**")
                        st.html(build_semester_html(tt_w2[tt_w2["Semester"] == sem], display_slots,
                                                    break_label, sel_days, faculty_df, alloc_df))

        # ----------------------------
        # FULL CRUD SECTION (Auto-syncs SQLite, Logs, Load Tracker & Grid)
        # ----------------------------
        st.markdown("---")
        with st.expander("✏️ Edit Timetable Directly (Add / Update / Delete — Auto-Updates Everywhere)", expanded=False):
            crud_tab1, crud_tab2, crud_tab3 = st.tabs(["➕ Add Slot", "🔄 Update / Move Slot", "🗑️ Delete Slot"])
            room_options = sorted(rooms_df["Room"].dropna().astype(str).str.strip().unique().tolist()) if not rooms_df.empty else sorted(tt_df["Room"].dropna().astype(str).str.strip().unique().tolist())

            # CREATE
            with crud_tab1:
                a1, a2, a3, a4 = st.columns(4)
                with a1:
                    new_day = st.selectbox("Day", DAYS, key="add_day")
                    new_slot = st.selectbox("Time Slot", active_slots, key="add_slot")
                with a2:
                    new_sem = st.text_input("Semester (e.g. Sem-2)", key="add_sem")
                    new_div = st.text_input("Division (e.g. A)", key="add_div")
                with a3:
                    new_subj = st.text_input("Subject", key="add_subj")
                    new_type = st.selectbox("Type", ["Theory", "Lab"], key="add_type")
                with a4:
                    new_fac = st.text_input("Faculty", key="add_fac")
                    new_room = st.selectbox("Room / Lab", room_options, key="add_room") if room_options else st.text_input("Room / Lab", key="add_room_txt")

                if st.button("➕ Add Slot to Timetable", type="primary"):
                    if not (new_sem and new_div and new_subj and new_fac and new_room):
                        st.error("Please fill all fields.")
                    else:
                        sem_div = f"{new_sem.strip()}-{new_div.strip()}"
                        clashes = check_clash(tt_df, new_day, new_slot, sem_div, new_fac.strip(), str(new_room).strip(), active_slots=active_slots,
                                              allowed_rooms=rooms_for(new_fac.strip(), room_pool(rooms_df, new_type), get_fixed_rooms(faculty_df)))
                        if clashes:
                            st.error("Cannot add due to clash:\n- " + "\n- ".join(clashes))
                        else:
                            new_row = pd.DataFrame([{
                                "Day": new_day, "Slot": new_slot, "Semester": new_sem.strip(),
                                "Division": new_div.strip(), "Sem_Div": sem_div, "Subject": new_subj.strip(),
                                "Type": new_type, "Faculty": new_fac.strip(), "Room": str(new_room).strip()
                            }])
                            updated_tt = pd.concat([tt_df, new_row], ignore_index=True)
                            save_table("timetable", updated_tt, "CRUD_ADD_SLOT", f"Added {new_day} {new_slot} | {sem_div} | {new_subj} ({new_fac} | {new_room})")
                            st.success("Slot added! Master Grid, Logs & Load Tracker updated.")
                            st.rerun()

            # UPDATE
            with crud_tab2:
                labels = [
                    f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} ({r['Faculty']} | {r['Room']})"
                    for i, r in tt_df.iterrows()
                ]
                chosen = st.selectbox("Select slot to edit:", labels, key="upd_sel")
                u_idx = int(chosen.split(":")[0])
                urow = tt_df.loc[u_idx]

                u1, u2, u3, u4 = st.columns(4)
                with u1:
                    u_day = st.selectbox("Day", DAYS, index=DAYS.index(urow["Day"]) if urow["Day"] in DAYS else 0, key="u_day")
                    slot_opts = active_slots if urow["Slot"] in active_slots else [urow["Slot"]] + active_slots
                    u_slot = st.selectbox("Time Slot", slot_opts, index=slot_opts.index(urow["Slot"]), key="u_slot")
                with u2:
                    u_sem = st.text_input("Semester", value=str(urow["Semester"]), key="u_sem")
                    u_div = st.text_input("Division", value=str(urow["Division"]), key="u_div")
                with u3:
                    u_subj = st.text_input("Subject", value=str(urow["Subject"]), key="u_subj")
                    u_type = st.selectbox("Type", ["Theory", "Lab"], index=0 if urow["Type"] == "Theory" else 1, key="u_type")
                with u4:
                    u_fac = st.text_input("Faculty", value=str(urow["Faculty"]), key="u_fac")
                    r_opts = room_options if urow["Room"] in room_options else [urow["Room"]] + room_options
                    u_room = st.selectbox("Room / Lab", r_opts, index=r_opts.index(urow["Room"]), key="u_room")

                if st.button("💾 Save Updated Slot", type="primary"):
                    u_sem_div = f"{u_sem.strip()}-{u_div.strip()}"
                    clashes = check_clash(tt_df, u_day, u_slot, u_sem_div, u_fac.strip(), str(u_room).strip(), ignore_idx=u_idx, active_slots=active_slots,
                                          allowed_rooms=rooms_for(u_fac.strip(), room_pool(rooms_df, u_type), get_fixed_rooms(faculty_df)))
                    if clashes:
                        st.error("Cannot update due to clash:\n- " + "\n- ".join(clashes))
                    else:
                        old_desc = f"{urow['Day']} {urow['Slot']} {urow['Sem_Div']} {urow['Subject']} ({urow['Faculty']} | {urow['Room']})"
                        tt_df.loc[u_idx] = [u_day, u_slot, u_sem.strip(), u_div.strip(), u_sem_div, u_subj.strip(), u_type, u_fac.strip(), str(u_room).strip()]
                        new_desc = f"{u_day} {u_slot} {u_sem_div} {u_subj} ({u_fac} | {u_room})"
                        save_table("timetable", tt_df, "CRUD_UPDATE_SLOT", f"{old_desc} -> {new_desc}")
                        st.success("Slot updated! Master Grid, Logs & Load Tracker updated.")
                        st.rerun()

            # DELETE
            with crud_tab3:
                del_labels = [
                    f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} ({r['Faculty']} | {r['Room']})"
                    for i, r in tt_df.iterrows()
                ]
                del_chosen = st.selectbox("Select slot to delete:", del_labels, key="del_sel")
                d_idx = int(del_chosen.split(":")[0])
                drow = tt_df.loc[d_idx]
                if st.button("🗑️ Delete Selected Slot", type="secondary"):
                    updated_tt = tt_df.drop(index=d_idx).reset_index(drop=True)
                    save_table(
                        "timetable",
                        updated_tt,
                        "CRUD_DELETE_SLOT",
                        f"Deleted {drow['Day']} {drow['Slot']} | {drow['Sem_Div']} | {drow['Subject']} ({drow['Faculty']} | {drow['Room']})",
                    )
                    st.success("Slot deleted! Master Grid, Logs & Load Tracker updated.")
                    st.rerun()

        st.write("")
        excel_bytes = build_excel(filtered_tt, display_slots, break_label, sel_days, faculty_df, alloc_df)
        st.download_button(
            "📥 Download Filtered Master Timetable (Excel)",
            data=excel_bytes,
            file_name="master_timetable.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        st.info("Click **Auto-Generate Master Timetable** above to build your schedule.")
