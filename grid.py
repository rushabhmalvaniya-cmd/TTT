"""Timetable grid: click for suggestions, drag to move or swap, undo."""
import pandas as pd
import streamlit as st
from db import load_table, save_table
from smartsuggestion import suggest_faculty
from timeshift import (MAX_FAC_EXTRA_PER_DAY, can_teach, check_clash, extra_rows, get_break_cfg, get_fac_colors, get_fixed_rooms,
                       new_violations, room_allowed, rooms_for)

CSS = """
.wrap { overflow: auto; max-height: 620px; border: 1px solid #e4e4e7; border-radius: 10px; background: #fff; }
table { border-collapse: separate; border-spacing: 0; min-width: 100%; font: 12px system-ui, sans-serif; color: #18181b; }
th, td { border-right: 1px solid #e4e4e7; border-bottom: 1px solid #e4e4e7; text-align: center; }
th { position: sticky; top: 0; z-index: 3; height: 30px; background: #18181b; color: #fafafa; padding: 0 8px; }
tr.divs th { top: 31px; background: #3f3f46; }
.time { position: sticky; left: 0; z-index: 2; background: #fafafa; font-weight: 600; white-space: pre-line; padding: 0 10px; }
th.time { z-index: 4; background: #18181b; }
.end { border-right: 3px solid #71717a; }
.brk { background: #fef3c7; color: #92400e; font-weight: 700; letter-spacing: 2px; height: 26px; }
.cell { box-sizing: border-box; display: block; width: 100%; min-width: 82px; min-height: 58px;
        padding: 4px 6px; cursor: pointer; line-height: 1.3; user-select: none; }
.cell[draggable="true"] { cursor: grab; }
.cell:hover { box-shadow: inset 0 0 0 2px #a1a1aa; }
.cell:focus-visible, .cell.sel { outline: none; box-shadow: inset 0 0 0 3px #2563eb; }
.cell.empty { color: #a1a1aa; font-size: 18px; line-height: 50px; }
.cell.dim { opacity: .25; }
.cell.ok { background: #bbf7d0; box-shadow: inset 0 0 0 2px #16a34a; }
.cell.bad { background: #fecaca; box-shadow: inset 0 0 0 2px #dc2626; }
.hint { font: 12px system-ui, sans-serif; color: #71717a; min-height: 18px; margin-bottom: 4px; }
b { display: block; } span { display: block; font-size: 11px; color: #52525b; }
"""

JS = """
export default function ({ data, parentElement, setTriggerValue }) {
    let root = parentElement.querySelector(".wrap");
    let hint = parentElement.querySelector(".hint");
    if (!root) {
        hint = document.createElement("div");
        hint.className = "hint";
        parentElement.appendChild(hint);
        root = document.createElement("div");
        root.className = "wrap";
        parentElement.appendChild(root);
    }
const { days, divs, rows, cells, selected, moves, brk, brkDays } = data;
    const help = "Drag a lecture to move or swap it. Green is allowed, red is not.";
    const nodes = {};
    let source = null;
    const clearMarks = () => {
        source = null;
        Object.values(nodes).forEach((n) => n.classList.remove("ok", "bad"));
        hint.textContent = help;
    };
    hint.textContent = help;
    const el = (tag, text, cls) => {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        if (cls) node.className = cls;
        return node;
    };
    const edge = (i) => (i === divs.length - 1 ? "end" : "");

    const table = el("table"), head = el("tr"), sub = el("tr", undefined, "divs");
    const corner = el("th", "Time Slot", "time");
    corner.rowSpan = 2;
    head.appendChild(corner);
    days.forEach((day) => {
        const th = el("th", day.toUpperCase(), "end");
        th.colSpan = divs.length;
        head.appendChild(th);
        divs.forEach((d, i) => sub.appendChild(el("th", d, edge(i))));
    });
    table.append(head, sub);

    rows.forEach(({ slot, isBreak }) => {
        const tr = el("tr");
        const shown = slot.split("-").map((t) => /^0[89]/.test(t) ? t.slice(1) : t);
        tr.appendChild(el("td", shown.join(String.fromCharCode(10) + "to" + String.fromCharCode(10)), "time"));
        if (isBreak) {
            const td = el("td", "BREAK", "brk");
            td.colSpan = days.length * divs.length;
            tr.appendChild(td);
        } else {
            days.forEach((day) => divs.forEach((div, i) => {
                const id = `${day}|${slot}|${div}`;
                const cell = cells[id];
         if (!cell && brk[div] === slot && brkDays.includes(day + "|" + div)) {
                    const b = el("td", "BREAK", "brk " + edge(i));
                    b.style.fontSize = "10px";
                    b.style.letterSpacing = "1px";
                    tr.appendChild(b);
                    return;
                }
                const td = el("td", undefined, edge(i));
                                const btn = el("div", undefined, "cell");
                nodes[id] = btn;
                btn.tabIndex = 0;
                btn.setAttribute("role", "button");
                btn.setAttribute("aria-label", `${day} ${slot} division ${div}`);
                if (cell) {
                    btn.append(el("b", cell.subject), el("span", cell.faculty), el("span", cell.room));
                    if (cell.extra) {
                        const mark = el("span", "⬆ EXTRA");
                        mark.style.color = "#dc2626";
                        mark.style.fontWeight = "700";
                        btn.appendChild(mark);
                    }
                    td.style.background = cell.color;
                    if (cell.dim) btn.classList.add("dim");
                    btn.draggable = true;
                    btn.ondragstart = (e) => {
                        source = id;
                        e.dataTransfer.setData("text/plain", id);
                        e.dataTransfer.effectAllowed = "move";
                        Object.entries(moves[id] || {}).forEach(([target, reason]) => {
                            if (nodes[target]) nodes[target].classList.add(reason ? "bad" : "ok");
                        });
                    };
                    btn.ondragend = clearMarks;
                } else {
                    btn.textContent = "+";
                    btn.classList.add("empty");
                }
                btn.ondragover = (e) => {
                    if (!source || source === id) return;
                    const reason = (moves[source] || {})[id];
                    if (reason === "") {
                        e.preventDefault();
                        hint.textContent = cell ? "Drop to swap" : "Drop to move here";
                    } else {
                        hint.textContent = reason || "Keep the lecture in its own division column";
                    }
                };
                btn.ondrop = (e) => {
                    e.preventDefault();
                    const from = source;
                    clearMarks();
                    if (from) setTriggerValue("move", { from, to: id });
                };
                if (id === selected) btn.classList.add("sel");
                btn.onclick = () => setTriggerValue("cell", { day, slot, div });
                btn.onkeydown = (e) => {
                    if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        btn.onclick();
                    }
                };
                td.appendChild(btn);
                tr.appendChild(td);
            }));
        }
        table.appendChild(tr);
    });

    const { scrollLeft, scrollTop } = root;
    root.replaceChildren(table);
    root.scrollLeft = scrollLeft;
    root.scrollTop = scrollTop;
}
"""

_grid = st.components.v2.component("timetable_grid", css=CSS, js=JS)


def _remember_click(key, sem):
    cell = st.session_state[key].cell
    if cell:
        st.session_state["sel_cell"] = {**cell, "sem": sem}


def _snapshot(df):
    return df.astype(str).values.tolist()


def _commit(df, action, details):
    """Save the timetable and remember the previous one for Undo."""
    before = load_table("timetable")
    save_table("timetable", df, action, details)
    history = st.session_state.setdefault("tt_history", [])
    history.append((before, _snapshot(load_table("timetable")), details))
    del history[:-30]


def _save(df, action, details):
    _commit(df, action, details)
    st.rerun()


def _undo():
    history = st.session_state.get("tt_history", [])
    if not history:
        return
    before, after, details = history.pop()
    if _snapshot(load_table("timetable")) != after:
        history.clear()
        st.session_state["grid_msg"] = "Undo cancelled: the timetable was changed outside the grid."
        return
    save_table("timetable", before, "UNDO", f"Undid: {details}")
    st.session_state["grid_msg"] = f"Undone: {details}"


def _room_lists(rooms_df):
    lists = {}
    for _, r in rooms_df.iterrows():
        lists.setdefault(str(r["Type"]).strip().lower(), []).append(str(r["Room"]).strip())
    return lists


def _index_by_slot(lessons):
    by_slot = {}
    for i, r in lessons.items():
        by_slot.setdefault((r["Day"], r["Slot"]), []).append(i)
    return by_slot


def _plan_move(lessons, by_slot, rooms, starts, src, day, slot, active, fixed):
    """Returns ({row: (day, slot, room)}, "") if allowed, else ({}, reason)."""
    a = lessons[src]
    if (a["Day"], a["Slot"]) == (day, slot):
        return {}, "It is already here"
    if slot == get_break_cfg()["blocked"].get(a["Sem_Div"]):
        return {}, "That is this division's break time"
    dest = next((i for i in by_slot.get((day, slot), [])
                 if lessons[i]["Semester"] == a["Semester"] and lessons[i]["Division"] == a["Division"]), None)
    moving = [(src, day, slot)]
    if dest is not None:
        moving.append((dest, a["Day"], a["Slot"]))

    changes = {}
    for i, d, s in moving:
        r = lessons[i]
        fac = r["Faculty"]
        others = [lessons[j] for j in by_slot.get((d, s), []) if j not in (src, dest)]
        if not can_teach(starts.get(fac, ""), s):
            return {}, f"{fac} arrives at {starts[fac]}"
        for o in others:
            if o["Faculty"] == fac:
                return {}, f"{fac} is teaching {o['Sem_Div']} on {d} at {s}"
        for o in others:
            if o["Semester"] == r["Semester"] and o["Type"] != r["Type"]:
                return {}, f"{d} {s} already has {o['Type']} classes in {r['Semester']}"
        used = {o["Room"] for o in others}
        room = r["Room"]
        pool = rooms_for(fac, rooms.get(r["Type"].lower(), []), fixed)
        if room in used or room not in pool or not room_allowed(r["Semester"], room):
            room = next((x for x in pool if x not in used and room_allowed(r["Semester"], x)), None)
            if room is None:
                return {}, f"No free {r['Type'].lower()} room on {d} at {s}"
        changes[i] = (d, s, room)
    reason = new_violations(lessons, changes, active)
    if reason:
        return {}, reason
    return changes, ""


def _drop(key, sem, rooms_df, faculty_df, active):
    move = st.session_state[key].move
    if not move:
        return
    day, slot, div = move["from"].split("|")
    to_day, to_slot, to_div = move["to"].split("|")
    if div != to_div:
        return
    tt = load_table("timetable")
    lessons = tt.to_dict("index")
    src = next((i for i, r in lessons.items() if (r["Day"], r["Slot"], r["Semester"], r["Division"])
                == (day, slot, sem, div)), None)
    if src is None:
        return
    changes, reason = _plan_move(lessons, _index_by_slot(lessons), _room_lists(rooms_df),
                                 _start_times(faculty_df), src, to_day, to_slot, active, get_fixed_rooms(faculty_df))
    if reason:
        st.session_state["grid_msg"] = reason
        return
    r = lessons[src]
    details = f"{r['Sem_Div']} {r['Subject']}: {day} {slot} -> {to_day} {to_slot}"
    if len(changes) == 2:
        details += " (swapped)"
    for i, (d, s, room) in changes.items():
        tt.loc[i, ["Day", "Slot", "Room"]] = [d, s, room]
    _commit(tt, "GRID_MOVE", details)
    st.session_state["sel_cell"] = {"day": to_day, "slot": to_slot, "div": div, "sem": sem}
    st.session_state["grid_msg"] = details

def _free_rooms(tt_df, rooms_df, day, slot, lesson_type, sem=None, fac=None, fixed=None):
    busy = set(tt_df[(tt_df["Day"] == day) & (tt_df["Slot"] == slot)]["Room"])
    same_type = rooms_df["Type"].astype(str).str.strip().str.lower() == lesson_type.lower()
    pool = rooms_df[same_type]["Room"].astype(str).str.strip().tolist()
    if fac is not None:
        pool = rooms_for(fac, pool, fixed or {})   # a faculty with a fixed room only gets that room
    return [r for r in pool if r not in busy and (sem is None or room_allowed(sem, r))]


def _start_times(faculty_df):
    if faculty_df is None or faculty_df.empty or "Start_Slot" not in faculty_df.columns:
        return {}
    return {str(r["Faculty"]).strip(): r["Start_Slot"] for _, r in faculty_df.iterrows()}


def _filled_panel(idx, tt_df, rooms_df, faculty_df, day, slot):
    row = tt_df.loc[idx]
    st.markdown(f"**{row['Subject']}** ({row['Type']})  \n{row['Faculty']} · {row['Room']}")

    st.markdown("**Change faculty**")
    others = tt_df.drop(index=idx)
    free = suggest_faculty(others, faculty_df, day, slot, row["Subject"]) if not faculty_df.empty else pd.DataFrame()
    if not free.empty:
        free = free[free["Faculty"] != row["Faculty"]]
    if free.empty:
        st.caption("No other faculty is free at this time.")
    else:
        info = {r["Faculty"]: r for _, r in free.iterrows()}
        pick = st.selectbox(
            "Free faculty (best match first)",
            list(info),
            format_func=lambda f: f"{f}" + (f" ({info[f]['Full_Name']})" if info[f].get("Full_Name") else "")
            + f": {info[f]['Remaining_Hrs']} hrs left"
            + (", teaches this subject" if info[f]["Subject_Match"] == "Yes" else ""),
            key=f"fac_{day}_{slot}_{idx}",
        )
        if st.button("Assign faculty", key=f"fac_btn_{day}_{slot}_{idx}", type="primary"):
            # The new faculty brings their fixed room (if they have one)
            ok_rooms = _free_rooms(others, rooms_df, day, slot, row["Type"], row["Semester"],
                                   pick, get_fixed_rooms(faculty_df))
            if not ok_rooms:
                st.error(f"{pick}'s room is not free at this time.")
            else:
                new_df = tt_df.copy()
                new_df.loc[idx, "Faculty"] = pick
                if row["Room"] not in ok_rooms:
                    new_df.loc[idx, "Room"] = ok_rooms[0]
                _save(new_df, "REPLACE_FACULTY", f"{day} {slot} | {row['Sem_Div']} {row['Subject']}: {row['Faculty']} -> {pick}")

    st.markdown("**Change room**")
    rooms = _free_rooms(tt_df, rooms_df, day, slot, row["Type"], row["Semester"],
                        row["Faculty"], get_fixed_rooms(faculty_df))
    if not rooms:
        st.caption("No other room is free at this time.")
    else:
        room = st.selectbox("Free rooms", rooms, key=f"room_{day}_{slot}_{idx}")
        if st.button("Change room", key=f"room_btn_{day}_{slot}_{idx}"):
            new_df = tt_df.copy()
            new_df.loc[idx, "Room"] = room
            _save(new_df, "CHANGE_ROOM", f"{day} {slot} | {row['Sem_Div']} {row['Subject']}: {row['Room']} -> {room}")

    st.markdown("---")
    if st.button("Remove lecture", key=f"del_{day}_{slot}_{idx}"):
        _save(tt_df.drop(index=idx).reset_index(drop=True), "GRID_REMOVE",
              f"{day} {slot} | {row['Sem_Div']} {row['Subject']} ({row['Faculty']})")


def _empty_panel(tt_df, alloc_df, rooms_df, faculty_df, day, slot, sem, div, active):
    sem_div = f"{sem}-{div}"
    starts = _start_times(faculty_df)
    fixed = get_fixed_rooms(faculty_df)
    # Same rule as the generator: one semester has only Theory or only Lab in a slot
    here = tt_df[(tt_df["Semester"] == sem) & (tt_df["Day"] == day) & (tt_df["Slot"] == slot)]
    locked = here["Type"].iloc[0] if not here.empty else None

    extra = st.checkbox("Allow extra lecture (beyond weekly hours)",
                        key=f"extra_{sem_div}_{day}_{slot}")
    options = []
    skipped = []
    mine = alloc_df[(alloc_df["Semester"].astype(str).str.strip() == sem)
                    & (alloc_df["Division"].astype(str).str.strip() == div)]
    for _, a in mine.iterrows():
        subj, fac, kind = (str(a[c]).strip() for c in ("Subject", "Faculty", "Type"))
        done = ((tt_df["Sem_Div"] == sem_div) & (tt_df["Subject"] == subj)
                & (tt_df["Faculty"] == fac) & (tt_df["Type"] == kind)).sum()
        left = int(a["Weekly_Hours"]) - int(done)
        if left <= 0 and not extra:
            skipped.append(f"{subj} ({fac}): all hours placed")
            continue
        if locked and kind != locked:
            skipped.append(f"{subj} ({fac}): {kind} not allowed, this slot is {locked}")
            continue
        if not can_teach(starts.get(fac, ""), slot):
            skipped.append(f"{subj} ({fac}): arrives at {starts.get(fac, '')}")
            continue
        rooms = _free_rooms(tt_df, rooms_df, day, slot, kind, sem, fac, fixed)
        if not rooms:
            skipped.append(f"{subj} ({fac}): no free {kind.lower()} room")
            continue
        clashes = check_clash(tt_df, day, slot, sem_div, fac, rooms[0], active_slots=active)
        if left <= 0:
            today = sum(1 for x in extra_rows(tt_df, alloc_df)
                        if tt_df.at[x, "Faculty"] == fac and tt_df.at[x, "Day"] == day)
            if today >= MAX_FAC_EXTRA_PER_DAY:
                clashes.append(f"already has {MAX_FAC_EXTRA_PER_DAY} extra lectures on {day}.")
        if clashes:
            skipped.append(f"{subj} ({fac}): " + " ".join(c.replace("**", "") for c in clashes))
            continue
        options.append((subj, fac, kind, left, rooms))
        
    st.markdown("**Add a lecture**")
    if locked:
        st.caption(f"Only {locked} fits here, because this semester already has {locked} in this slot.")
    if not options:
        st.caption("Nothing can be added here:")
        for line in skipped:
            st.caption(f"• {line}")
        return

    i = st.selectbox(
        "Lectures that still need hours",
        range(len(options)),
        format_func=lambda n: f"{options[n][0]} · {options[n][1]} ("
        + (f"{options[n][3]} hrs left)" if options[n][3] > 0 else "extra)"),
        key=f"add_{sem_div}_{day}_{slot}",
    )
    subj, fac, kind, left, rooms = options[i]
    room = st.selectbox("Room", rooms, key=f"add_room_{sem_div}_{day}_{slot}_{kind}")
    if st.button("Add lecture", key=f"add_btn_{sem_div}_{day}_{slot}", type="primary"):
        new_row = pd.DataFrame([{
            "Day": day, "Slot": slot, "Semester": sem, "Division": div, "Sem_Div": sem_div,
            "Subject": subj, "Type": kind, "Faculty": fac, "Room": room,
        }])
        _save(pd.concat([tt_df, new_row], ignore_index=True),
              "GRID_ADD_EXTRA" if left <= 0 else "GRID_ADD",
              f"{day} {slot} | {sem_div} | {subj} ({fac} | {room})" + (" [extra]" if left <= 0 else ""))


def render_grid(tt_df, alloc_df, rooms_df, faculty_df, display_slots, break_label,
                sems, divs_shown, days, faculty_filter):
    if faculty_df is None:
        faculty_df = pd.DataFrame()
    message = st.session_state.pop("grid_msg", None)
    if message:
        st.toast(message)
    history = st.session_state.get("tt_history", [])
    st.button("↩ Undo", on_click=_undo, disabled=not history,
    help=f"Undo: {history[-1][2]}" if history else "Nothing to undo yet")
    hidden = set(tt_df["Slot"]) - set(display_slots)
    if hidden:
        st.warning("Some saved lectures use other time slots, so they are not shown. "
                   "Pick the same shift settings or generate again.")
    if not sems or not days:
        st.info("Select at least one semester and one day.")
        return

    sem = st.radio("Semester", sems, horizontal=True, key="grid_sem")
    sem_df = tt_df[tt_df["Semester"] == sem]
    divs = sorted(d for d in sem_df["Division"].unique() if d in divs_shown)
    if not divs:
        st.info("No divisions selected for this semester.")
        return

    sel = st.session_state.get("sel_cell")
    if sel and not (sel["sem"] == sem and sel["day"] in days and sel["div"] in divs
                    and sel["slot"] in display_slots):
        sel = None

    blocked = get_break_cfg()["blocked"]
    brk = {d: blocked[f"{sem}-{d}"] for d in divs if f"{sem}-{d}" in blocked}   # division -> its break row
    slot_pos = {s: i for i, s in enumerate(display_slots)}
    brk_days = sorted({f"{r['Day']}|{r['Division']}" for _, r in sem_df.iterrows()
                       if brk.get(r["Division"]) and slot_pos.get(r["Slot"], -1) > slot_pos.get(brk[r["Division"]], 99)})

    colors = get_fac_colors(faculty_df)
    extras = extra_rows(tt_df, alloc_df)
    cells = {
        f"{r['Day']}|{r['Slot']}|{r['Division']}": {
            "subject": r["Subject"], "faculty": r["Faculty"], "room": r["Room"],
            "color": colors.get(r["Faculty"], "#ffffff"),
            "extra": i in extras,
            "dim": bool(faculty_filter) and r["Faculty"] not in faculty_filter,
        }
        for i, r in sem_df.iterrows()
    }

    # For every lecture shown: which cells of its own division can take it
    lessons = tt_df.to_dict("index")
    by_slot, rooms, starts = _index_by_slot(lessons), _room_lists(rooms_df), _start_times(faculty_df)
    fixed = get_fixed_rooms(faculty_df)
    active = [s for s in display_slots if s != break_label]
    moves = {}
    for i, r in sem_df.iterrows():
        if r["Day"] not in days or r["Division"] not in divs:
            continue
        moves[f"{r['Day']}|{r['Slot']}|{r['Division']}"] = {
            f"{d}|{s}|{r['Division']}": _plan_move(lessons, by_slot, rooms, starts, i, d, s, active, fixed)[1]
            for d in days for s in display_slots
            if s != break_label and s != brk.get(r["Division"]) and (d, s) != (r["Day"], r["Slot"])
        }

    left, right = st.columns([4, 1.3])
    with left:
        key = f"grid_{sem}"
        _grid(
            key=key,
            data={
                "days": list(days),
                "divs": divs,
                "rows": [{"slot": s, "isBreak": s == break_label} for s in display_slots],
                "cells": cells,
                "brk": brk,
                "brkDays": brk_days,
                "moves": moves,
                "selected": f"{sel['day']}|{sel['slot']}|{sel['div']}" if sel else None,
            },
            on_cell_change=lambda: _remember_click(key, sem),
            on_move_change=lambda: _drop(key, sem, rooms_df, faculty_df, active),
        )
    with right:
        with st.container(border=True):
            if not sel:
                st.caption("Click any cell to see suggestions.")
                return
            day, slot, div = sel["day"], sel["slot"], sel["div"]
            st.markdown(f"#### {day}\n{slot} · {sem} {div}")
            match = sem_df[(sem_df["Day"] == day) & (sem_df["Slot"] == slot) & (sem_df["Division"] == div)]
            if match.empty:
                _empty_panel(tt_df, alloc_df, rooms_df, faculty_df, day, slot, sem, div, active)
            else:
                _filled_panel(match.index[0], tt_df, rooms_df, faculty_df, day, slot)