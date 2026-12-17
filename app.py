import pandas as pd
import streamlit as st

from db import DB_PATH, init_db, load_table, save_table
from room import render_rooms_page
from timeshift import render_timeshift_page
from smartsuggestion import render_suggestions_page
from load_tracker import render_load_tracker_page
from changeLogs import render_logs_page

st.set_page_config(page_title="Faculty Load & Auto Timetable", layout="wide")
init_db()

def import_full_excel(uploaded_file):
    try:
        xls = pd.ExcelFile(uploaded_file)
        sheet_names = xls.sheet_names

        saved_raw = []
        for idx, sname in enumerate(sheet_names[:3]):
            raw_df = pd.read_excel(uploaded_file, sheet_name=sname, header=None).fillna("").astype(str)
            save_table(f"raw_sheet_{idx + 1}", raw_df)
            saved_raw.append((idx + 1, sname))

        save_table("raw_sheets_meta", pd.DataFrame(saved_raw, columns=["idx", "sheet_name"]))

        if "Division Wise" not in sheet_names:
            return None, f"Saved raw tabs, but 'Division Wise' sheet not found. Found: {sheet_names}"

        df = pd.read_excel(uploaded_file, sheet_name="Division Wise", header=None)
        rows = []
        blocks = [
            ("Sem-2", 2, 3, [(5, "A"), (6, "B")]),
            ("Sem-4", 8, 9, [(11, "A"), (12, "B"), (13, "C"), (14, "D")]),
            ("Sem-6", 16, 17, [(19, "A"), (20, "B"), (21, "C"), (22, "D"), (23, "E")]),
        ]
        for sem_name, sub_col, load_col, div_cols in blocks:
            for r in range(5, len(df)):
                subj = df.iloc[r, sub_col]
                if pd.isna(subj) or str(subj).strip() in ["", "-", "Mentor", "Yoga", "UDP-II"]:
                    continue
                subj_str = str(subj).strip()
                load_val = pd.to_numeric(df.iloc[r, load_col], errors="coerce")
                sem_load = int(load_val) if pd.notna(load_val) else 30
                sub_type = "Lab" if ("-P" in subj_str.upper() or "PRACTICAL" in subj_str.upper() or "LAB" in subj_str.upper()) else "Theory"
                weekly_hrs = max(1, round(sem_load / 15))
                for d_col, d_name in div_cols:
                    if d_col < df.shape[1]:
                        fac = df.iloc[r, d_col]
                        if pd.notna(fac) and str(fac).strip() not in ["", "-"]:
                            rows.append({
                                "Semester": sem_name,
                                "Division": d_name,
                                "Subject": subj_str,
                                "Type": sub_type,
                                "Faculty": str(fac).strip(),
                                "Weekly_Hours": weekly_hrs,
                                "Semester_Load": sem_load,
                            })
        if not rows:
            return None, "Raw tabs saved, but could not detect faculty rows in 'Division Wise'."
        return pd.DataFrame(rows), None
    except Exception as e:
        return None, f"Excel parsing error: {type(e).__name__}: {e}"

# ----------------------------
# UI NAVIGATION
# ----------------------------
st.title("🎓 Faculty Load & Auto Timetable Manager")
st.sidebar.caption(f"Database: `{DB_PATH}` (SQLite persistent)")
page = st.sidebar.radio(
    "Navigation",
    [
        "1. Dashboard (3 Excel Tabs & Upload)",
        "2. Rooms & Labs",
        "3. Auto Weekly Timetable (Master Grid)",
        "4. Replace Faculty (Smart Suggestions)",
        "5. Lecture & Lab vs Actual Load",
        "6. Change Logs (Audit Trail)",
    ],
)

alloc_df = load_table("allocations")
rooms_df = load_table("rooms")
faculty_df = load_table("faculty")
tt_df = load_table("timetable")

if page == "1. Dashboard (3 Excel Tabs & Upload)":
    st.subheader("Upload Subject Allocation Excel (Same 3-Tab Layout)")
    uploaded = st.file_uploader("Upload your 'Copy of Subject Allocation (1).xlsx'", type=["xlsx"])
    if uploaded is not None:
        if st.button("Import All 3 Tabs & Parse Allocation", type="primary"):
            parsed, err = import_full_excel(uploaded)
            if err:
                st.warning(err)
            else:
                save_table("allocations", parsed, "IMPORT_EXCEL", f"Imported 3 tabs & {len(parsed)} allocations from '{uploaded.name}'")
                existing = set(faculty_df["Faculty"].tolist()) if not faculty_df.empty else set()
                new_facs = [f for f in parsed["Faculty"].unique() if f not in existing]
                PASTEL_COLORS = [
                    "#FFE4E1", "#E0F7FA", "#E8F5E9", "#FFF9C4", "#F3E5F5",
                    "#E3F2FD", "#FFECB3", "#FCE4EC", "#F1F8E9", "#EDE7F6",
                    "#DCEDC8", "#D1C4E9", "#B2EBF2", "#FFCCBC", "#CFD8DC",
                ]
                if new_facs:
                    base_idx = len(faculty_df)
                    extra = pd.DataFrame([
                        {
                            "Faculty": f,
                            "Max_Weekly_Hours": 16,
                            "Color": PASTEL_COLORS[(base_idx + i) % len(PASTEL_COLORS)],
                            "Start_Slot": "",
                        }
                        for i, f in enumerate(new_facs)
                    ])
                    save_table("faculty", pd.concat([faculty_df, extra], ignore_index=True), "ADD_FACULTY", f"Auto-added: {', '.join(new_facs)}")
                st.success(f"Saved all 3 tabs and {len(parsed)} allocations to SQLite!")
                st.rerun()

    meta_df = load_table("raw_sheets_meta")
    if not meta_df.empty:
        st.markdown("### Uploaded Excel View (Exact 3-Tab Layout)")
        tabs = st.tabs(meta_df["sheet_name"].tolist())
        for i, (_, mrow) in enumerate(meta_df.iterrows()):
            with tabs[i]:
                st.dataframe(load_table(f"raw_sheet_{int(mrow['idx'])}"), use_container_width=True, height=420)
    else:
        st.info("Upload your Excel file above to view all 3 original tabs here.")

    with st.expander("✏️ Edit Parsed Allocation Table & Faculty Limits"):
        edited_alloc = st.data_editor(alloc_df, num_rows="dynamic", use_container_width=True)
        if st.button("Save Allocation Changes"):
            save_table("allocations", edited_alloc, "UPDATE_ALLOCATIONS", f"Updated allocations ({len(edited_alloc)} rows)")
            st.success("Saved to SQLite.")
            st.rerun()

        PASTEL_COLORS = [
            "#FFE4E1", "#E0F7FA", "#E8F5E9", "#FFF9C4", "#F3E5F5",
            "#E3F2FD", "#FFECB3", "#FCE4EC", "#F1F8E9", "#EDE7F6",
            "#DCEDC8", "#D1C4E9", "#B2EBF2", "#FFCCBC", "#CFD8DC",
        ]
        if "Color" not in faculty_df.columns:
            faculty_df["Color"] = [PASTEL_COLORS[i % len(PASTEL_COLORS)] for i in range(len(faculty_df))]
        if "Start_Slot" not in faculty_df.columns:
            faculty_df["Start_Slot"] = ""
        edited_fac = st.data_editor(faculty_df, num_rows="dynamic", use_container_width=True)
        if st.button("Save Faculty Limits"):
            save_table("faculty", edited_fac, "UPDATE_FACULTY", f"Updated faculty limits ({len(edited_fac)} faculty)")
            st.success("Saved to SQLite.")
            st.rerun()

elif page == "2. Rooms & Labs":
    render_rooms_page(rooms_df)

elif page == "3. Auto Weekly Timetable (Master Grid)":
    render_timeshift_page(alloc_df, rooms_df, tt_df, faculty_df)

elif page == "4. Replace Faculty (Smart Suggestions)":
    render_suggestions_page(tt_df, faculty_df)

elif page == "5. Lecture & Lab vs Actual Load":
    render_load_tracker_page(alloc_df, faculty_df, tt_df)

elif page == "6. Change Logs (Audit Trail)":
    render_logs_page()