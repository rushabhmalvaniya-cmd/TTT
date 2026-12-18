"""Create tab: build faculty and allocations in the app, same columns as the Excel import."""
import re

import pandas as pd
import streamlit as st

from db import load_table, save_table, set_setting
from loadmath import get_weeks, weekly_hours
from timeshift import to_minutes

FAC_COLS = ["Faculty", "Full_Name", "Max_Weekly_Hours", "Color", "Start_Slot", "Fixed_Room"]
ALLOC_COLS = ["Semester", "Division", "Subject", "Type", "Faculty", "Weekly_Hours", "Semester_Load"]
DIVISIONS = {"Sem-2": ["A", "B"], "Sem-4": ["A", "B", "C", "D"], "Sem-6": ["A", "B", "C", "D", "E"]}
PASTEL = ["#FFE4E1", "#E0F7FA", "#E8F5E9", "#FFF9C4", "#F3E5F5", "#E3F2FD", "#FFECB3", "#FCE4EC",
          "#F1F8E9", "#EDE7F6", "#DCEDC8", "#D1C4E9", "#B2EBF2", "#FFCCBC", "#CFD8DC"]


def faculty_frame(df):
    """Faculty table with every expected column present (older databases lack Full_Name)."""
    df = df.copy()
    for col, default in (("Full_Name", ""), ("Max_Weekly_Hours", 16), ("Color", ""), ("Start_Slot", ""), ("Fixed_Room", "")):
        if col not in df.columns:
            df[col] = default
    for col in ("Faculty", "Full_Name", "Color", "Start_Slot", "Fixed_Room"):
        df[col] = df[col].fillna("").astype(str).str.strip()
    return df[FAC_COLS + [c for c in df.columns if c not in FAC_COLS]].reset_index(drop=True)


def _room_names():
    rooms = load_table("rooms")
    return rooms["Room"].dropna().astype(str).str.strip().tolist() if "Room" in rooms.columns else []

def _bad_time(text):
    return bool(text) and to_minutes(text) is None


def _valid_color(c):
    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", c or ""))


def _faculty_crud(faculty_df, alloc_df):
    fac = faculty_frame(faculty_df)
    st.markdown("#### Faculty (the only source for names, colours and arrival times)")
    event = st.dataframe(
        fac,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="multi-row",
        key="faculty_select_table",
    )
    selected_rows = event.selection.rows
    if selected_rows:
        selected_df = fac.iloc[selected_rows]
        st.caption(
            f"Selected {len(selected_rows)} row(s): "
            f"{', '.join(selected_df['Faculty'].astype(str).tolist())}"
        )
    with st.expander("Set max weekly hours for everyone"):
        cap = st.number_input("Max weekly hours", 1, 40, 18, key="fac_bulk_cap")
        if st.button("Apply to all faculty", key="fac_bulk_btn"):
            fac["Max_Weekly_Hours"] = int(cap)
            save_table("faculty", fac, "UPDATE_FACULTY", f"Set max weekly hours to {int(cap)} for all faculty")
            st.rerun()
    mode = st.radio("Faculty action", ["Add", "Edit", "Delete"], horizontal=True, key="fac_mode")

    if mode == "Add":
        with st.form("fac_add", clear_on_submit=True):
            c1, c2 = st.columns(2)
            initials = c1.text_input("Initials (short code used in the grid)")
            name = c2.text_input("Full name")
            c3, c4, c5 = st.columns(3)
            hours = c3.number_input("Max weekly hours", 1, 40, 16)
            color = c4.color_picker("Colour code", PASTEL[len(fac) % len(PASTEL)])
            arrive = c5.text_input("Arrival time (e.g. 8:45, blank = any time)")
            fixed = st.multiselect("Fixed room(s): this faculty teaches only here (optional)", _room_names())
            if st.form_submit_button("Add faculty", type="primary"):
                initials = initials.strip()
                if not initials:
                    st.error("Initials are required.")
                elif initials.lower() in fac["Faculty"].str.lower().tolist():
                    st.error(f"{initials} already exists.")
                elif _bad_time(arrive.strip()):
                    st.error("Arrival time should look like 8:45 or 10:00.")
                else:
                    row = {"Faculty": initials, "Full_Name": name.strip(), "Max_Weekly_Hours": int(hours),
                        "Color": color, "Start_Slot": arrive.strip(), "Fixed_Room": ", ".join(fixed)}
                    save_table("faculty", pd.concat([fac, pd.DataFrame([row])], ignore_index=True),
                               "ADD_FACULTY", f"Added {initials} ({name.strip()}) arrives {arrive.strip() or 'any time'}")
                    st.rerun()
        return

    if fac.empty:
        st.info("No faculty yet. Use Add.")
        return
    who = st.selectbox("Faculty", fac["Faculty"].tolist(),
                       format_func=lambda f: f"{f} - {fac.loc[fac['Faculty'] == f, 'Full_Name'].iloc[0] or 'no name'}",
                       key="fac_pick")
    i = fac.index[fac["Faculty"] == who][0]
    row = fac.loc[i]

    if mode == "Edit":
        st.caption("Initials cannot change here, because allocations and the timetable use them.")
        c1, c2 = st.columns(2)
        name = c1.text_input("Full name", row["Full_Name"], key=f"fe_name_{who}")
        hours = c2.number_input("Max weekly hours", 1, 40, int(row["Max_Weekly_Hours"] or 16), key=f"fe_hrs_{who}")
        c3, c4 = st.columns(2)
        color = c3.color_picker("Colour code", row["Color"] if _valid_color(row["Color"]) else PASTEL[0],
                                key=f"fe_col_{who}")
        arrive = c4.text_input("Arrival time (blank = any time)", row["Start_Slot"], key=f"fe_arr_{who}")
        names = _room_names()
        fixed = st.multiselect("Fixed room(s): this faculty teaches only here (optional)", names,
                               default=[x.strip() for x in row["Fixed_Room"].split(",") if x.strip() in names],
                               key=f"fe_fix_{who}")
        if st.button("Save changes", type="primary", key=f"fe_save_{who}"):
            if _bad_time(arrive.strip()):
                st.error("Arrival time should look like 8:45 or 10:00.")
            else:
                fac.loc[i, ["Full_Name", "Max_Weekly_Hours", "Color", "Start_Slot", "Fixed_Room"]] = [
                    name.strip(), int(hours), color, arrive.strip(), ", ".join(fixed)]
                save_table("faculty", fac, "UPDATE_FACULTY", f"Edited {who}: {name.strip()}, arrives {arrive.strip() or 'any time'}")
                st.rerun()
    else:
        used = int((alloc_df["Faculty"].astype(str).str.strip() == who).sum()) if not alloc_df.empty else 0
        if used:
            st.error(f"{who} is used in {used} allocation(s). Change or delete those first.")
        elif st.button(f"Delete {who}", key=f"fd_{who}"):
            save_table("faculty", fac.drop(index=i).reset_index(drop=True), "DELETE_FACULTY", f"Deleted {who}")
            st.rerun()


def _alloc_label(r):
    return f"{r['Semester']}-{r['Division']} | {r['Subject']} ({r['Type']}) | {r['Faculty']} | {r['Weekly_Hours']} hrs/wk"


def _allocation_crud(alloc_df, faculty_df, weeks):
    fac = faculty_frame(faculty_df)
    st.markdown("#### Subject allocation (same columns as the Excel import)")
    st.dataframe(alloc_df, use_container_width=True, hide_index=True)
    if fac.empty:
        st.info("Add faculty first, then allocations can use them.")
        return
    names = dict(zip(fac["Faculty"], fac["Full_Name"]))
    fac_label = lambda f: f"{f} - {names.get(f) or 'no name'}"
    mode = st.radio("Allocation action", ["Add", "Edit", "Delete"], horizontal=True, key="alloc_mode")

    if mode == "Add":
        with st.form("alloc_add", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            sem = c1.selectbox("Semester", list(DIVISIONS))
            divs = c2.multiselect("Divisions", ["A", "B", "C", "D", "E"], default=["A"],
                                  help="Divisions that do not exist in the semester are ignored.")
            kind = c3.radio("Type", ["Theory", "Lab"], horizontal=True)
            c4, c5, c6 = st.columns([2, 2, 1])
            subj = c4.text_input("Subject")
            who = c5.selectbox("Faculty", fac["Faculty"].tolist(), format_func=fac_label)
            load = c6.number_input("Semester hours", 1, 300, 36,
                                   help="Hours for one division over the whole semester, as in the sheet.")
            if st.form_submit_button("Add allocation", type="primary"):
                divs = [d for d in divs if d in DIVISIONS[sem]]
                subj = subj.strip()
                have = {(r["Semester"], r["Division"], r["Subject"], r["Type"]) for _, r in alloc_df.iterrows()}
                dupes = [d for d in divs if (sem, d, subj, kind) in have]
                if not subj or not divs:
                    st.error("Enter a subject and pick at least one valid division.")
                elif dupes:
                    st.error(f"{subj} ({kind}) already exists for {sem} {', '.join(dupes)}.")
                else:
                    new = pd.DataFrame([{"Semester": sem, "Division": d, "Subject": subj, "Type": kind,
                                         "Faculty": who, "Weekly_Hours": weekly_hours(load, weeks),
                                         "Semester_Load": int(load)} for d in divs])
                    save_table("allocations", pd.concat([alloc_df, new], ignore_index=True)[ALLOC_COLS],
                               "ADD_ALLOCATION", f"Added {subj} ({kind}) {sem} {','.join(divs)} -> {who}")
                    st.rerun()
        return

    if alloc_df.empty:
        st.info("No allocations yet. Use Add.")
        return
    pick = st.selectbox("Allocation", list(alloc_df.index), format_func=lambda n: _alloc_label(alloc_df.loc[n]),
                        key="alloc_pick")
    row = alloc_df.loc[pick]
    if mode == "Edit":
        c1, c2 = st.columns(2)
        faculty_list = fac["Faculty"].tolist()
        current = str(row["Faculty"]).strip()
        if current not in faculty_list:
            faculty_list.append(current)
        who = c1.selectbox("Faculty", faculty_list, index=faculty_list.index(current),
                           format_func=fac_label, key=f"ae_fac_{pick}")
        load = c2.number_input("Semester hours", 1, 300, int(row["Semester_Load"]), key=f"ae_hrs_{pick}")
        if st.button("Save changes", type="primary", key=f"ae_save_{pick}"):
            alloc_df.loc[pick, ["Faculty", "Weekly_Hours", "Semester_Load"]] = [who, weekly_hours(load, weeks), int(load)]
            save_table("allocations", alloc_df, "UPDATE_ALLOCATIONS", f"Edited {_alloc_label(alloc_df.loc[pick])}")
            st.rerun()
    elif st.button("Delete this allocation", key=f"ad_{pick}"):
        save_table("allocations", alloc_df.drop(index=pick).reset_index(drop=True),
                   "DELETE_ALLOCATION", f"Deleted {_alloc_label(row)}")
        st.rerun()


def _weeks_setting(alloc_df):
    """Teaching weeks per semester: the one number that turns semester hours into weekly lectures."""
    weeks = get_weeks()
    with st.expander("Teaching weeks per semester" + (f" ({weeks:g})" if weeks else " (not set)"),
                     expanded=weeks is None):
        st.caption("Weekly lectures = semester hours / weeks, rounded up. An Excel import fills this in "
                   "from the Load Count Sheet; here you can set it by hand.")
        value = st.number_input("Weeks", min_value=1.0, max_value=60.0, step=1.0,
                                value=float(weeks) if weeks else 12.0, key="weeks_input")
        if st.button("Save weeks", key="weeks_save"):
            set_setting("weeks_per_semester", f"{value:g}")
            if not alloc_df.empty:
                new = alloc_df.copy()
                new["Weekly_Hours"] = [weekly_hours(h, value) for h in pd.to_numeric(new["Semester_Load"]).fillna(0)]
                save_table("allocations", new, "UPDATE_ALLOCATIONS",
                           f"Recalculated weekly hours for {value:g} weeks")
            st.rerun()
    return weeks


def render_create_tab(faculty_df, alloc_df):
    st.caption("Build the same data the Excel upload creates, without a file. "
               "After changes, regenerate the timetable in page 3.")
    weeks = _weeks_setting(alloc_df)
    part = st.radio("Edit", ["Faculty", "Subject allocation"], horizontal=True, key="create_part")
    if part == "Faculty":
        _faculty_crud(faculty_df, alloc_df)
    elif weeks is None:
        st.info("Set the teaching weeks above first, so semester hours can become weekly lectures.")
    else:
        _allocation_crud(alloc_df, faculty_df, weeks)