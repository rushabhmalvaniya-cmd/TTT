
import io
import random
import re
from datetime import datetime, timedelta
import pandas as pd
import streamlit as st
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from db import DAYS, save_table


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


# ---- Timetable rules (change the numbers here) ----
MAX_DIV_PER_DAY = 5      # one division: at most 5 lectures a day
MAX_FAC_PER_DAY = 4      # one faculty: at most 4 lectures a day (3-4 is the target)
FORBIDDEN_ROOMS = {"sem-2": {"lab 4a", "lab 4b"}}   # semester -> rooms it may not use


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

def find_violations(rows, active_slots, cfg=None):
    """rows: list of lesson dicts. Returns {key: message} for every broken rule."""
    cfg = get_break_cfg(cfg)
    by_div, by_fac, out = {}, {}, {}
    for r in rows:
        if not room_allowed(r["Semester"], r["Room"]):
            out[("room", r["Day"], r["Slot"], r["Sem_Div"])] = f"{r['Semester']} cannot use {r['Room']}"
        by_div.setdefault((r["Day"], r["Sem_Div"]), []).append(r)
        by_fac.setdefault((r["Day"], r["Faculty"]), []).append(r)
    for (day, sd), lst in by_div.items():
        if len(lst) > MAX_DIV_PER_DAY:
            out[("divmax", day, sd)] = f"{sd} would have {len(lst)} lectures on {day} (max {MAX_DIV_PER_DAY})"
        types = {r["Type"] for r in lst}
        if len(lst) >= 2 and len(types) == 1:
            out[("tp", day, sd)] = f"{sd} would have only {'practical' if 'Lab' in types else 'theory'} on {day}"
        order = {s: i for i, s in enumerate(div_slots(active_slots, sd, cfg))}
        idx = sorted(order[r["Slot"]] for r in lst if r["Slot"] in order)
        if idx and idx[-1] - idx[0] + 1 != len(idx):
            out[("gap", day, sd)] = f"{sd} would get a free slot between lectures on {day}"
        if split_broken(idx, cfg["split"].get(sd), cfg["min_before"]):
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

def generate_timetable(alloc_df, rooms_df, active_slots, faculty_df=None, cfg=None):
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
    busy_fac, busy_div, busy_room = {}, {}, {}
    sem_slot_type = {}  # (Semester, Day, Slot) -> "Theory" or "Lab"
    lab_day = {}        # (Sem_Div, Day) -> number of practicals
    div_day = {}        # (Sem_Div, Day) -> slot indexes already used
    fac_day = {}        # (Faculty, Day) -> lectures already given
    room_at = {}        # (Sem_Div, Day, slot index) -> room used
    home_room = {}      # (Sem_Div, Type) -> room this division uses by default
    schedule, unplaced = [], []

    # Schedule Labs first (harder constraint)
    sorted_df = alloc_df.sort_values(by=["Semester", "Type", "Weekly_Hours"], ascending=[True, True, False])

    for _, row in sorted_df.iterrows():
        sem = str(row["Semester"]).strip()
        div = str(row["Division"]).strip()
        sem_div = f"{sem}-{div}"
        fac = str(row["Faculty"]).strip()
        subj = str(row["Subject"]).strip()
        stype = str(row["Type"]).strip()
        hrs = int(row["Weekly_Hours"])
        # Rooms this faculty may use for this type (their fixed room if set), minus rooms the semester may not use
        pool = rooms_for(fac, lab_rooms if stype == "Lab" else theory_rooms, fac_fixed)
        room_pool = [rm for rm in pool if room_allowed(sem, rm)]
        if not room_pool:
            unplaced.append(f"{sem_div} | {subj} ({fac}): no allowed {stype} room for {sem}")
            continue

        slots_here = div_slots(active_slots, sem_div, cfg)   # this division's rows (its break row removed)
        split_k = cfg["split"].get(sem_div)
        placed = 0
        while placed < hrs:
            best = None
            # Pass 1 keeps every rule. Pass 2 (only if pass 1 finds nothing) allows a free slot between lectures.
            for strict in (True, False):
                for di, d in enumerate(DAYS):
                    used = div_day.get((sem_div, d), [])
                    if len(used) >= MAX_DIV_PER_DAY or fac_day.get((fac, d), 0) >= MAX_FAC_PER_DAY:
                        continue
                    for si, s in enumerate(slots_here):
                        if not can_teach(fac_start.get(fac, ""), s):
                            continue
                        if strict and used and not (min(used) - 1 <= si <= max(used) + 1):
                            continue  # would leave a free slot between this division's lectures
                        if split_broken(used + [si], split_k, cfg["min_before"]):
                            continue  # never: 1 lecture, break, more lectures (no fallback)
                        key, sem_key = (d, s), (sem, d, s)
                        locked = sem_slot_type.get(sem_key)
                        if locked is not None and locked != stype:
                            continue
                        if fac in busy_fac.get(key, set()) or sem_div in busy_div.get(key, set()):
                            continue
                        free_now = [rm for rm in room_pool if rm not in busy_room.get(key, set())]
                        if not free_now:
                            continue
                        # Rooms of the lectures right before/after (same type) that this lecture should keep
                        near = [rm for rm in (room_at.get((sem_div, d, si - 1)), room_at.get((sem_div, d, si + 1)))
                                if rm in room_pool]
                        keeps_room = 0 if (not near or any(rm in free_now for rm in near)) else 1
                        practicals = lab_day.get((sem_div, d), 0) if stype == "Lab" else 0
                        # Prefer: slot locked to this type, practicals spread over days (T/P balance),
                        # same room as neighbouring lecture, lightest day, earliest slot
                        score = (0 if locked == stype else 1, practicals, keeps_room, len(used), si, di)
                        if best is None or score < best[0]:
                            best = (score, d, s, si)
                if best is not None:
                    break
            if best is None:
                break

            _, d, s, si = best
            key, sem_key = (d, s), (sem, d, s)
            free_rooms = [rm for rm in room_pool if rm not in busy_room.get(key, set())]
            # Keep the same room for back-to-back lectures, else this division's usual room
            wanted = [room_at.get((sem_div, d, si - 1)), room_at.get((sem_div, d, si + 1)),
                      home_room.get((sem_div, stype))]
            chosen_room = next((rm for rm in wanted if rm in free_rooms), free_rooms[0])
            home_room.setdefault((sem_div, stype), chosen_room)

            sem_slot_type[sem_key] = stype
            busy_fac.setdefault(key, set()).add(fac)
            busy_div.setdefault(key, set()).add(sem_div)
            busy_room.setdefault(key, set()).add(chosen_room)
            div_day.setdefault((sem_div, d), []).append(si)
            if stype == "Lab":
                lab_day[(sem_div, d)] = lab_day.get((sem_div, d), 0) + 1
            fac_day[(fac, d)] = fac_day.get((fac, d), 0) + 1
            room_at[(sem_div, d, si)] = chosen_room

            schedule.append({
                "Day": d,
                "Slot": s,
                "Semester": sem,
                "Division": div,
                "Sem_Div": sem_div,
                "Subject": subj,
                "Type": stype,
                "Faculty": fac,
                "Room": chosen_room,
            })
            placed += 1

        if placed < hrs:
            unplaced.append(f"{sem_div} | {subj} ({fac}): placed {placed}/{hrs} hrs")

    tt_df = pd.DataFrame(schedule)
    if not tt_df.empty:
        day_order = {d: i for i, d in enumerate(DAYS)}
        slot_order = {s: i for i, s in enumerate(active_slots)}
        tt_df["_d"] = tt_df["Day"].map(day_order)
        tt_df["_s"] = tt_df["Slot"].map(slot_order)
        tt_df = tt_df.sort_values(by=["_d", "_s", "Sem_Div"]).drop(columns=["_d", "_s"]).reset_index(drop=True)

    return tt_df, unplaced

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


def build_semester_html(sem_df, display_slots, break_label, selected_days, faculty_df=None):
    """One semester: Days across the top, Divisions under each Day, Time Slots down the side."""
    divs = sorted(sem_df["Division"].unique())
    if not divs or not selected_days:
        return "<p>No data to display.</p>"

    fac_colors = get_fac_colors(faculty_df)
    slot_map = get_slot_map(sem_df)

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
                        f'<div class="tt-room">{rm}</div></td>'
                    )
                else:
                    html.append(f'<td class="{end}"></td>')
        html.append('</tr>')

    html.append('</tbody></table></div>')
    return "".join(html)


def build_excel(tt_df, display_slots, break_label, selected_days, faculty_df=None):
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
                        cell = ws.cell(row, col, f"{subj}\n{fac}\n{rm}")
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

    c1, c2, c3 = st.columns(3)
    with c1:
        shift_choice = st.selectbox("Select Shift", ["Morning (08:00)", "General (09:00)", "Afternoon (12:00)", "Custom"])
        default_start = {"Morning (08:00)": "08:00", "General (09:00)": "09:00", "Afternoon (12:00)": "12:00", "Custom": "09:30"}[shift_choice]
        start_time = st.text_input("Start Time (HH:MM, 24h)", value=default_start)
    with c2:
        num_slots = st.number_input("Lectures/Day", min_value=2, max_value=10, value=6)
        slot_mins = st.number_input("Slot Duration (mins)", min_value=30, max_value=120, value=60, step=15)
    with c3:
        mode_label = st.radio("Break Mode", ["No Break", "Common Break", "Different Break per Division"])
        break_mode = {"No Break": "none", "Common Break": "common", "Different Break per Division": "differ"}[mode_label]

    n = int(num_slots)
    has_break = break_mode != "none"
    d1, d2, d3, d4 = st.columns(4)
    with d1:
        min_before = st.number_input("Min lectures BEFORE break", min_value=1, max_value=max(1, n - 1),
                                     value=min(2, max(1, n - 1)), disabled=not has_break)
    with d2:
        min_after = st.number_input("Min lectures AFTER break", min_value=1, max_value=max(1, n - 1),
                                    value=min(2, max(1, n - 1)), disabled=not has_break)
    lo, hi = int(min_before), max(int(min_before), n - int(min_after))
    with d3:
        break_after = st.number_input("Common break after lecture #", min_value=lo, max_value=hi, value=lo,
                                      disabled=break_mode != "common")
    with d4:
        break_mins = st.number_input("Common break duration (mins)", min_value=10, max_value=60, value=30, step=5,
                                     disabled=break_mode != "common")

    active_slots, display_slots, break_label = build_time_slots(
        start_time, n, int(slot_mins), break_mode, int(break_after), int(break_mins))
    st.caption(f"Generated Time Slots: `{' | '.join(display_slots)}`"
               + ("  (each division blanks out one of these rows as its own break)" if break_mode == "differ" else ""))

    # Break settings handed to the generator, the grid and the rule checks
    pair_list = []
    if not alloc_df.empty:
        pairs = alloc_df[["Semester", "Division"]].drop_duplicates().sort_values(by=["Semester", "Division"])
        pair_list = [(str(s).strip(), str(d).strip()) for s, d in pairs.itertuples(index=False, name=None)]
    sem_divs = [f"{s}-{d}" for s, d in pair_list]
    cfg = {"blocked": {}, "split": {}, "min_before": int(min_before)}
    if break_mode == "common":
        cfg["split"] = {sd: int(break_after) for sd in sem_divs}
    elif break_mode == "differ":
        allowed = list(range(int(min_before), n - int(min_after) + 1))
        if not allowed:
            st.error("Lectures/Day is too small for the min before/after rules. Raise Lectures/Day or lower the minimums.")
            allowed = [max(1, n // 2)]
        elif len(allowed) == 1:
            st.info(f"Only one break position fits ({allowed[0]} lectures, break, {n - allowed[0]} lectures), so every "
                    "division gets the same one. Raise Lectures/Day or lower 'Min lectures AFTER break' to stagger them.")
        with st.expander("☕ Break position per Division (auto-staggered, change if you want)", expanded=False):
            st.caption("The break takes one full slot of that division. Different divisions break at different times "
                       "so rooms, labs and faculty are used better.")
            cols_per_row = 4
            for i in range(0, len(sem_divs), cols_per_row):
                row_cols = st.columns(cols_per_row)
                for j, sd in enumerate(sem_divs[i:i + cols_per_row]):
                    with row_cols[j]:
                        k = st.number_input(f"{sd} break after lecture #", min_value=allowed[0], max_value=allowed[-1],
                                            value=allowed[(i + j) % len(allowed)],
                                            key=f"brk_{n}_{int(min_before)}_{int(min_after)}_{sd}")
                        cfg["split"][sd] = int(k)
                        cfg["blocked"][sd] = active_slots[int(k)]
    st.session_state["brk_cfg"] = cfg

    for kind, text in st.session_state.pop("gen_notes", []):
        getattr(st, kind)(text)

    if st.button(":material/bolt: Auto-Generate Master Timetable", type="primary"):
        new_tt, info = generate_timetable(alloc_df, rooms_df, active_slots, faculty_df, cfg)
        if isinstance(info, str):
            st.error(info)
        else:
            save_table("timetable", new_tt, "GENERATE_TT", f"Generated {len(new_tt)} slots | Shift: {shift_choice} | {mode_label}")
            notes = []
            if info:
                notes.append(("warning", "Some hours could not be placed (add them by hand in the grid):\n- " + "\n- ".join(info)))
            broken = find_violations(new_tt.to_dict("records"), active_slots)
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
        excel_bytes = build_excel(filtered_tt, display_slots, break_label, sel_days, faculty_df)
        st.download_button(
            "📥 Download Filtered Master Timetable (Excel)",
            data=excel_bytes,
            file_name="master_timetable.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        st.info("Click **Auto-Generate Master Timetable** above to build your schedule.")
