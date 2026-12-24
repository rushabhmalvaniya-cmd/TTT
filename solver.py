"""Timetable solver (Google OR-Tools CP-SAT). Free periods between a division's lectures are impossible here."""
from itertools import combinations

import pandas as pd
from ortools.sat.python import cp_model

import timeshift as T
from db import DAYS

MIN_HARD = 3             # never fewer than this many lectures in a day
THEORY_IN_LABS = True


def solve_week(alloc_df, rooms_df, active_slots, faculty_df=None, cfg=None, week=1, rotate=True, topup=True,
               seconds=30):
    """Returns (timetable DataFrame, list of unplaced messages), or (None, error text)."""
    cfg = T.get_break_cfg(cfg)
    if alloc_df.empty:
        return None, "No allocations found. Upload your Excel sheet or add rows in Dashboard first."
    if rooms_df.empty:
        return None, "No rooms or labs found. Please add them in 'Rooms & Labs' first."

    pools = {k: T.room_pool(rooms_df, k) for k in ("theory", "lab")}
    fixed = T.get_fixed_rooms(faculty_df)
    start = {}
    if faculty_df is not None and not faculty_df.empty and "Start_Slot" in faculty_df.columns:
        start = {str(r["Faculty"]).strip(): r["Start_Slot"] for _, r in faculty_df.iterrows()}

    labs = set(pools["lab"])
    if THEORY_IN_LABS:
        pools["theory"] = pools["theory"] + pools["lab"]

    items, unplaced = [], []
    for (_, row), hrs in zip(alloc_df.iterrows(), T.weekly_plan(alloc_df, rotate, topup, week)):
        sem, div, subj, fac, kind = (str(row[c]).strip() for c in ("Semester", "Division", "Subject", "Faculty", "Type"))
        rooms = frozenset(r for r in T.rooms_for(fac, pools.get(kind.lower(), []), fixed) if T.room_allowed(sem, r))
        if hrs <= 0:
            continue
        if not rooms:
            unplaced.append(f"{sem}-{div} | {subj} ({fac}): no allowed {kind} room")
            continue
        items.append(dict(sem=sem, div=div, sd=f"{sem}-{div}", subj=subj, fac=fac, type=kind,
                          hrs=int(hrs), base=int(row["Weekly_Hours"]), rooms=rooms))


    # Every division needs its own faculty in the first period
    first, match = active_slots[0], {}

    def assign(sd, seen):
        for it in items:
            f = it["fac"]
            if it["sd"] != sd or f in seen or not T.can_teach(start.get(f, ""), first):
                continue
            seen.add(f)
            if f not in match or assign(match[f], seen):
                match[f] = sd
                return True
        return False

    missing = [sd for sd in sorted({it["sd"] for it in items}) if not assign(sd, set())]
    if missing:
        late = sorted({f"{it['fac']} ({start.get(it['fac'])})" for it in items
                       if not T.can_teach(start.get(it["fac"], ""), first)})
        return None, (f"No faculty free at {first} for: {', '.join(missing)}. "
                      f"Faculty starting later: {', '.join(late) or 'none'}")
    
    m = cp_model.CpModel()
    days = range(len(DAYS))
    order = {it["sd"]: T.div_slots(active_slots, it["sd"], cfg) for it in items}
    x = {}      # (item, day, slot) -> lecture is here
    for i, it in enumerate(items):
        for d in days:
            for s in order[it["sd"]]:
                if T.can_teach(start.get(it["fac"], ""), s):
                    x[i, d, s] = m.NewBoolVar(f"x{i}_{d}_{s}")

    def pick(test, d, s=None):
        return [v for (i, dd, ss), v in x.items() if dd == d and (s is None or ss == s) and test(items[i])]

    cost = []
    placed = [sum(v for (i, _, _), v in x.items() if i == n) for n in range(len(items))]
    for n, it in enumerate(items):
        m.Add(placed[n] <= it["hrs"])

    # Divisions: no gaps (hard), max per day, break rule, minimum per day and T/P mix (preferred)
    shortfall = []
    for sd, slots in order.items():
        k = cfg["split"].get(sd)
        for d in days:
            occ = []
            for s in slots:
                o = m.NewBoolVar(f"o{sd}{d}{s}")
                m.Add(o == sum(pick(lambda it: it["sd"] == sd, d, s)))
                occ.append(o)
            total = sum(occ)
            m.Add(total <= T.MAX_DIV_PER_DAY)

            begins = [m.NewBoolVar("") for _ in slots]          # where the day's block of lectures begins
            for p, b in enumerate(begins):
                m.Add(b >= occ[p] - (occ[p - 1] if p else 0))
                cost.append(30 * p * b)                         # start as early as possible
            m.Add(sum(begins) <= 1)                             # NO gap between lectures
            cost.append(500 * (1 - occ[0]))                                  # every day starts at the first period
            if k is not None and 0 < k < len(slots):
                after = m.NewBoolVar("")
                for p in range(k, len(slots)):
                    m.AddImplication(occ[p], after)
                before = sum(occ[:k])
                none_before = m.NewBoolVar("")
                m.Add(before == 0).OnlyEnforceIf(none_before)
                m.Add(before >= min(cfg["min_before"], k)).OnlyEnforceIf([after, none_before.Not()])

                rest = sum(occ[k:])                             # after the break: nothing, or 2 and more
                none_after = m.NewBoolVar("")
                m.Add(rest == 0).OnlyEnforceIf(none_after)
                m.Add(rest >= min(cfg["min_before"], len(slots) - k)).OnlyEnforceIf(none_after.Not())

            on = 1                                              # every division teaches every day
            m.Add(total >= MIN_HARD)
            low = m.NewIntVar(0, T.MIN_DIV_PER_DAY, "")
            m.Add(low >= T.MIN_DIV_PER_DAY - total)
            cost.append(3000 * low)                             # 4 a day matters more than anything else
            for kind in ("Theory", "Lab"):
                has = sum(pick(lambda it: it["sd"] == sd and it["type"] == kind, d))
                miss = m.NewBoolVar("")
                m.Add(has + miss + (1 - on) >= 1)
                cost.append(40 * miss)

        want = sum(it["hrs"] for it in items if it["sd"] == sd)
        got = sum(placed[n] for n, it in enumerate(items) if it["sd"] == sd)
        miss = m.NewIntVar(0, want, "")
        m.Add(miss == want - got)
        shortfall.append((miss, want))

    # Faculty
    for fac in {it["fac"] for it in items}:
        for d in days:
            for s in active_slots:
                m.Add(sum(pick(lambda it: it["fac"] == fac, d, s)) <= 1)
            m.Add(sum(pick(lambda it: it["fac"] == fac, d)) <= T.MAX_FAC_PER_DAY)
            for sd in {it["sd"] for it in items if it["fac"] == fac}:
                m.Add(sum(pick(lambda it: it["fac"] == fac and it["sd"] == sd, d)) <= T.MAX_FAC_DIV_PER_DAY)

    # Extra lectures (beyond Weekly_Hours) are limited per faculty
    for fac in {it["fac"] for it in items}:
        mine = [n for n, it in enumerate(items) if it["fac"] == fac and it["hrs"] > it["base"]]
        if not mine:
            continue
        extra = []
        for n in mine:
            e = m.NewIntVar(0, items[n]["hrs"] - items[n]["base"], "")
            m.Add(e >= placed[n] - items[n]["base"])
            extra.append(e)
        m.Add(sum(extra) <= T.MAX_FAC_EXTRA_PER_DAY * len(DAYS))

    # Same subject twice a day only when needed
    for n, it in enumerate(items):
        for d in days:
            more = m.NewIntVar(0, len(active_slots), "")
            m.Add(more >= sum(x[n, d, s] for s in order[it["sd"]] if (n, d, s) in x) - max(1, -(-it["hrs"] // len(DAYS))))
            cost.append(15 * more)

    # Rooms: for every group of rooms, never more lectures than rooms
    groups = {it["rooms"] for it in items}
    unions = set(groups)
    for size in (2, 3):
        unions |= {frozenset().union(*c) for c in combinations(groups, size)}
    for d in days:
        for s in active_slots:
            for u in unions:
                m.Add(sum(pick(lambda it: it["rooms"] <= u, d, s)) <= len(u))
            for sem in {it["sem"] for it in items}:            # one type per semester and slot (preferred)
                lab = m.NewBoolVar("")
                mix = m.NewBoolVar("")
                for v in pick(lambda it: it["sem"] == sem and it["type"] == "Lab", d, s):
                    m.AddImplication(v, lab)
                for v in pick(lambda it: it["sem"] == sem and it["type"] != "Lab", d, s):
                    m.AddBoolOr([v.Not(), lab.Not(), mix])
                cost.append(3 * mix)

    # Placing lectures matters most; the division that is furthest behind is helped first
    worst = m.NewIntVar(0, 100, "")
    for miss, want in shortfall:
        m.Add(worst * want >= 100 * miss)
        cost.append(1000 * miss)
    cost.append(500 * worst)
    m.Minimize(sum(cost))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_workers = 8
    solver.parameters.random_seed = week
    status = solver.Solve(m)
    if status == cp_model.INFEASIBLE:
        return None, "No timetable is possible with these rules (check faculty start times, loads and rooms)."
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, "No timetable found in time. Press Auto-Generate again."

    chosen = {}
    for (i, d, s), v in x.items():
        if solver.Value(v):
            chosen.setdefault((d, s), []).append(i)

    # Give rooms: keep the previous room of the division when possible
    rows, last = [], {}
    pos = {sd: {s: p for p, s in enumerate(sl)} for sd, sl in order.items()}
    for d in days:
        for s in active_slots:
            owner = {}

            def place(i, seen):
                it = items[i]
                prev = last.get((it["sd"], it["type"]))
                wrong = lambda r: it["type"] != "Lab" and r in labs     # classroom first for theory
                for room in sorted(it["rooms"], key=lambda r: (wrong(r), r != prev, r in owner, r)):
                    if room not in seen:
                        seen.add(room)
                        if room not in owner or place(owner[room], seen):
                            owner[room] = i
                            return True
                return False

            for i in sorted(chosen.get((d, s), []), key=lambda i: (len(items[i]["rooms"]), pos[items[i]["sd"]][s])):
                place(i, set())
            for room, i in owner.items():
                it = items[i]
                last[it["sd"], it["type"]] = room
                rows.append({"Day": DAYS[d], "Slot": s, "Semester": it["sem"], "Division": it["div"],
                             "Sem_Div": it["sd"], "Subject": it["subj"], "Type": it["type"],
                             "Faculty": it["fac"], "Room": room})

    for n, it in enumerate(items):
        got = sum(1 for (i, _, _), v in x.items() if i == n and solver.Value(v))
        if got < it["hrs"]:
            unplaced.append(f"{it['sd']} | {it['subj']} ({it['fac']}): placed {got}/{it['hrs']} hrs")
    cols = ["Day", "Slot", "Semester", "Division", "Sem_Div", "Subject", "Type", "Faculty", "Room"]
    return pd.DataFrame(rows, columns=cols), unplaced