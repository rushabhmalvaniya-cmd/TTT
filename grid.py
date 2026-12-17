"""Clickable timetable grid with a suggestions panel."""
import pandas as pd
import streamlit as st
from db import save_table
from smartsuggestion import suggest_faculty
from timeshift import can_teach, check_clash, get_fac_colors

CSS = """
.wrap { overflow: auto; max-height: 620px; border: 1px solid #e4e4e7; border-radius: 10px; background: #fff; }
table { border-collapse: separate; border-spacing: 0; min-width: 100%; font: 12px system-ui, sans-serif; color: #18181b; }
th, td { border-right: 1px solid #e4e4e7; border-bottom: 1px solid #e4e4e7; text-align: center; }
th { position: sticky; top: 0; z-index: 3; height: 30px; background: #18181b; color: #fafafa; padding: 0 8px; }
tr.divs th { top: 31px; background: #3f3f46; }
.time { position: sticky; left: 0; z-index: 2; background: #fafafa; font-weight: 600; white-space: nowrap; padding: 0 10px; }
th.time { z-index: 4; background: #18181b; }
.end { border-right: 3px solid #71717a; }
.brk { background: #fef3c7; color: #92400e; font-weight: 700; letter-spacing: 2px; height: 26px; }
button { all: unset; box-sizing: border-box; display: block; width: 100%; min-width: 82px; min-height: 58px;
         padding: 4px 6px; cursor: pointer; line-height: 1.3; }
button:hover { box-shadow: inset 0 0 0 2px #a1a1aa; }
button:focus-visible, button.sel { box-shadow: inset 0 0 0 3px #2563eb; }
button.empty { color: #a1a1aa; font-size: 18px; }
button.dim { opacity: .25; }
b { display: block; } span { display: block; font-size: 11px; color: #52525b; }
"""

JS = """
export default function ({ data, parentElement, setTriggerValue }) {
    let root = parentElement.querySelector(".wrap");
    if (!root) {
        root = document.createElement("div");
        root.className = "wrap";
        parentElement.appendChild(root);
    }
    const { days, divs, rows, cells, selected } = data;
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
        tr.appendChild(el("td", slot, "time"));
        if (isBreak) {
            const td = el("td", "BREAK", "brk");
            td.colSpan = days.length * divs.length;
            tr.appendChild(td);
        } else {
            days.forEach((day) => divs.forEach((div, i) => {
                const id = `${day}|${slot}|${div}`;
                const cell = cells[id];
                const td = el("td", undefined, edge(i));
                const btn = el("button");
                btn.type = "button";
                btn.setAttribute("aria-label", `${day} ${slot} division ${div}`);
                if (cell) {
                    btn.append(el("b", cell.subject), el("span", cell.faculty), el("span", cell.room));
                    td.style.background = cell.color;
                    if (cell.dim) btn.classList.add("dim");
                } else {
                    btn.textContent = "+";
                    btn.classList.add("empty");
                }
                if (id === selected) btn.classList.add("sel");
                btn.onclick = () => setTriggerValue("cell", { day, slot, div });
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


def _save(df, action, details):
    save_table("timetable", df, action, details)
    st.rerun()


def _free_rooms(tt_df, rooms_df, day, slot, lesson_type):
    busy = set(tt_df[(tt_df["Day"] == day) & (tt_df["Slot"] == slot)]["Room"])
    same_type = rooms_df["Type"].astype(str).str.strip().str.lower() == lesson_type.lower()
    return [r for r in rooms_df[same_type]["Room"].astype(str).str.strip() if r not in busy]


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
            format_func=lambda f: f"{f}: {info[f]['Remaining_Hrs']} hrs left"
            + (", teaches this subject" if info[f]["Subject_Match"] == "Yes" else ""),
            key=f"fac_{day}_{slot}_{idx}",
        )
        if st.button("Assign faculty", key=f"fac_btn_{day}_{slot}_{idx}", type="primary"):
            new_df = tt_df.copy()
            new_df.loc[idx, "Faculty"] = pick
            _save(new_df, "REPLACE_FACULTY", f"{day} {slot} | {row['Sem_Div']} {row['Subject']}: {row['Faculty']} -> {pick}")

    st.markdown("**Change room**")
    rooms = _free_rooms(tt_df, rooms_df, day, slot, row["Type"])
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


def _empty_panel(tt_df, alloc_df, rooms_df, faculty_df, day, slot, sem, div):
    sem_div = f"{sem}-{div}"
    starts = _start_times(faculty_df)
    # Same rule as the generator: one semester has only Theory or only Lab in a slot
    here = tt_df[(tt_df["Semester"] == sem) & (tt_df["Day"] == day) & (tt_df["Slot"] == slot)]
    locked = here["Type"].iloc[0] if not here.empty else None

    options = []
    mine = alloc_df[(alloc_df["Semester"].astype(str).str.strip() == sem)
                    & (alloc_df["Division"].astype(str).str.strip() == div)]
    for _, a in mine.iterrows():
        subj, fac, kind = (str(a[c]).strip() for c in ("Subject", "Faculty", "Type"))
        done = ((tt_df["Sem_Div"] == sem_div) & (tt_df["Subject"] == subj)
                & (tt_df["Faculty"] == fac) & (tt_df["Type"] == kind)).sum()
        left = int(a["Weekly_Hours"]) - int(done)
        if left <= 0 or (locked and kind != locked) or not can_teach(starts.get(fac, ""), slot):
            continue
        rooms = _free_rooms(tt_df, rooms_df, day, slot, kind)
        if rooms and not check_clash(tt_df, day, slot, sem_div, fac, rooms[0]):
            options.append((subj, fac, kind, left, rooms))

    st.markdown("**Add a lecture**")
    if locked:
        st.caption(f"Only {locked} fits here, because this semester already has {locked} in this slot.")
    if not options:
        st.caption("Nothing fits: all hours are placed, or the faculty or rooms are not free.")
        return

    i = st.selectbox(
        "Lectures that still need hours",
        range(len(options)),
        format_func=lambda n: f"{options[n][0]} · {options[n][1]} ({options[n][3]} hrs left)",
        key=f"add_{sem_div}_{day}_{slot}",
    )
    subj, fac, kind, _, rooms = options[i]
    room = st.selectbox("Room", rooms, key=f"add_room_{sem_div}_{day}_{slot}_{kind}")
    if st.button("Add lecture", key=f"add_btn_{sem_div}_{day}_{slot}", type="primary"):
        new_row = pd.DataFrame([{
            "Day": day, "Slot": slot, "Semester": sem, "Division": div, "Sem_Div": sem_div,
            "Subject": subj, "Type": kind, "Faculty": fac, "Room": room,
        }])
        _save(pd.concat([tt_df, new_row], ignore_index=True), "GRID_ADD",
              f"{day} {slot} | {sem_div} | {subj} ({fac} | {room})")


def render_grid(tt_df, alloc_df, rooms_df, faculty_df, display_slots, break_label,
                sems, divs_shown, days, faculty_filter):
    if faculty_df is None:
        faculty_df = pd.DataFrame()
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

    colors = get_fac_colors(faculty_df)
    cells = {
        f"{r['Day']}|{r['Slot']}|{r['Division']}": {
            "subject": r["Subject"], "faculty": r["Faculty"], "room": r["Room"],
            "color": colors.get(r["Faculty"], "#ffffff"),
            "dim": bool(faculty_filter) and r["Faculty"] not in faculty_filter,
        }
        for _, r in sem_df.iterrows()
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
                "selected": f"{sel['day']}|{sel['slot']}|{sel['div']}" if sel else None,
            },
            on_cell_change=lambda: _remember_click(key, sem),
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
                _empty_panel(tt_df, alloc_df, rooms_df, faculty_df, day, slot, sem, div)
            else:
                _filled_panel(match.index[0], tt_df, rooms_df, faculty_df, day, slot)