# import pandas as pd
# import streamlit as st

# from db import DB_PATH, init_db, load_table, save_table, set_setting
# from loadmath import get_weeks, infer_weeks, weekly_hours
# from room import render_rooms_page
# from timeshift import render_timeshift_page
# from smartsuggestion import render_suggestions_page
# from load_tracker import render_load_tracker_page
# from changeLogs import render_logs_page
# from create_tab import faculty_frame, render_create_tab

# st.set_page_config(page_title="Faculty Load & Auto Timetable", layout="wide")
# init_db()

# PASTEL_COLORS = [
#     "#FFE4E1", "#E0F7FA", "#E8F5E9", "#FFF9C4", "#F3E5F5",
#     "#E3F2FD", "#FFECB3", "#FCE4EC", "#F1F8E9", "#EDE7F6",
#     "#DCEDC8", "#D1C4E9", "#B2EBF2", "#FFCCBC", "#CFD8DC",
# ]


# def import_full_excel(uploaded_file):
#     try:
#         xls = pd.ExcelFile(uploaded_file)
#         sheet_names = xls.sheet_names

#         saved_raw = []
#         for idx, sname in enumerate(sheet_names[:3]):
#             raw_df = pd.read_excel(uploaded_file, sheet_name=sname, header=None).fillna("").astype(str)
#             save_table(f"raw_sheet_{idx + 1}", raw_df)
#             saved_raw.append((idx + 1, sname))

#         save_table("raw_sheets_meta", pd.DataFrame(saved_raw, columns=["idx", "sheet_name"]))

#         if "Division Wise" not in sheet_names:
#             return None, f"Saved raw tabs, but 'Division Wise' sheet not found. Found: {sheet_names}"

#         weeks = infer_weeks(pd.read_excel(uploaded_file, sheet_name=sheet_names[0], header=None)) or get_weeks()
#         if weeks is None:
#             return None, ("Could not read the teaching weeks from the Load Count Sheet (Total / Per Week Load). "
#                           "Set them in the Create tab first, then import again.")

#         df = pd.read_excel(uploaded_file, sheet_name="Division Wise", header=None)
#         rows = []
#         blocks = [
#             ("Sem-2", 2, 3, [(5, "A"), (6, "B")]),
#             ("Sem-4", 8, 9, [(11, "A"), (12, "B"), (13, "C"), (14, "D")]),
#             ("Sem-6", 16, 17, [(19, "A"), (20, "B"), (21, "C"), (22, "D"), (23, "E")]),
#         ]
#         for sem_name, sub_col, load_col, div_cols in blocks:
#             for r in range(5, len(df)):
#                 subj = df.iloc[r, sub_col]
#                 if pd.isna(subj) or str(subj).strip() in ["", "-", "Mentor", "Yoga", "UDP-II"]:
#                     continue
#                 subj_str = str(subj).strip()
#                 load_val = pd.to_numeric(df.iloc[r, load_col], errors="coerce")
#                 sem_load = int(load_val) if pd.notna(load_val) else 30
#                 sub_type = "Lab" if ("-P" in subj_str.upper() or "PRACTICAL" in subj_str.upper() or "LAB" in subj_str.upper()) else "Theory"
#                 weekly_hrs = weekly_hours(sem_load, weeks)
#                 for d_col, d_name in div_cols:
#                     if d_col < df.shape[1]:
#                         fac = df.iloc[r, d_col]
#                         if pd.notna(fac) and str(fac).strip() not in ["", "-"]:
#                             rows.append({
#                                 "Semester": sem_name,
#                                 "Division": d_name,
#                                 "Subject": subj_str,
#                                 "Type": sub_type,
#                                 "Faculty": str(fac).strip(),
#                                 "Weekly_Hours": weekly_hrs,
#                                 "Semester_Load": sem_load,
#                             })
#         if not rows:
#             return None, "Raw tabs saved, but could not detect faculty rows in 'Division Wise'."
#         set_setting("weeks_per_semester", f"{weeks:g}")
#         return pd.DataFrame(rows), None
#     except Exception as e:
#         return None, f"Excel parsing error: {type(e).__name__}: {e}"

# # ----------------------------
# # UI NAVIGATION
# # ----------------------------
# st.title("🎓 Faculty Load & Auto Timetable Manager")
# st.sidebar.caption(f"Database: `{DB_PATH}` (SQLite persistent)")
# page = st.sidebar.radio(
#     "Navigation",
#     [
#         "1. Dashboard (3 Excel Tabs & Upload)",
#         "2. Rooms & Labs",
#         "3. Auto Weekly Timetable (Master Grid)",
#         "4. Replace Faculty (Smart Suggestions)",
#         "5. Lecture & Lab vs Actual Load",
#         "6. Change Logs (Audit Trail)",
#     ],
# )

# alloc_df = load_table("allocations")
# rooms_df = load_table("rooms")
# faculty_df = load_table("faculty")
# tt_df = load_table("timetable")

# if page == "1. Dashboard (3 Excel Tabs & Upload)":
#     tab_upload, tab_create = st.tabs(["📤 Upload Excel", "✍️ Create (no Excel)"])

#     with tab_create:
#         render_create_tab(faculty_df, alloc_df)

#     with tab_upload:
#         st.subheader("Upload Subject Allocation Excel (Same 3-Tab Layout)")
#         uploaded = st.file_uploader("Upload your 'Copy of Subject Allocation (1).xlsx'", type=["xlsx"])
#         if uploaded is not None:
#             if st.button("Import All 3 Tabs & Parse Allocation", type="primary"):
#                 parsed, err = import_full_excel(uploaded)
#                 if err:
#                     st.warning(err)
#                 else:
#                     save_table("allocations", parsed, "IMPORT_EXCEL", f"Imported 3 tabs & {len(parsed)} allocations from '{uploaded.name}'")
#                     existing = set(faculty_df["Faculty"].tolist()) if not faculty_df.empty else set()
#                     new_facs = [f for f in parsed["Faculty"].unique() if f not in existing]
#                     if new_facs:
#                         base_idx = len(faculty_df)
#                         extra = pd.DataFrame([
#                             {
#                                 "Faculty": f,
#                                 "Full_Name": "",
#                                 "Max_Weekly_Hours": 16,
#                                 "Color": PASTEL_COLORS[(base_idx + i) % len(PASTEL_COLORS)],
#                                 "Start_Slot": "",
#                             }
#                             for i, f in enumerate(new_facs)
#                         ])
#                         save_table("faculty", pd.concat([faculty_frame(faculty_df), extra], ignore_index=True), "ADD_FACULTY", f"Auto-added: {', '.join(new_facs)}")
#                     st.success(f"Saved all 3 tabs and {len(parsed)} allocations to SQLite!")
#                     st.rerun()

#         meta_df = load_table("raw_sheets_meta")
#         if not meta_df.empty:
#             st.markdown("### Uploaded Excel View (Exact 3-Tab Layout)")
#             tabs = st.tabs(meta_df["sheet_name"].tolist())
#             for i, (_, mrow) in enumerate(meta_df.iterrows()):
#                 with tabs[i]:
#                     st.dataframe(load_table(f"raw_sheet_{int(mrow['idx'])}"), use_container_width=True, height=420)
#         else:
#             st.info("Upload your Excel file above to view all 3 original tabs here.")

#     with st.expander("✏️ Bulk edit allocation table"):
#         edited_alloc = st.data_editor(alloc_df, num_rows="dynamic", use_container_width=True)
#         if st.button("Save Allocation Changes"):
#             save_table("allocations", edited_alloc, "UPDATE_ALLOCATIONS", f"Updated allocations ({len(edited_alloc)} rows)")
#             st.success("Saved to SQLite.")
#             st.rerun()

# elif page == "2. Rooms & Labs":
#     render_rooms_page(rooms_df)

# elif page == "3. Auto Weekly Timetable (Master Grid)":
#     render_timeshift_page(alloc_df, rooms_df, tt_df, faculty_df)

# elif page == "4. Replace Faculty (Smart Suggestions)":
#     render_suggestions_page(tt_df, faculty_df)

# elif page == "5. Lecture & Lab vs Actual Load":
#     render_load_tracker_page(alloc_df, faculty_df, tt_df)

# elif page == "6. Change Logs (Audit Trail)":
#     render_logs_page()

import pandas as pd
import streamlit as st
import streamlit_shadcn_ui as ui

from db import DB_PATH, init_db, load_table, save_table, set_setting
from loadmath import get_weeks, infer_weeks, weekly_hours
from room import render_rooms_page
from timeshift import render_timeshift_page
from smartsuggestion import render_suggestions_page
from load_tracker import render_load_tracker_page
from changeLogs import render_logs_page
from create_tab import faculty_frame, render_create_tab

st.set_page_config(page_title="Faculty Load & Auto Timetable", layout="wide")
init_db()

# Subtle minimal academic styling (single clean container feel)
st.markdown(
    """
    <style>
        /* Use full screen width with tight, clean padding */
        .block-container {
            padding-top: 3.5rem !important;
            padding-bottom: 1.5rem !important;
            padding-left: 1.5rem !important;
            padding-right: 1.5rem !important;
            max-width: 100% !important;
        }

        /* Clean shadcn-style sidebar */
        section[data-testid="stSidebar"] {
            background-color: #fafafa;
            border-right: 1px solid #e4e4e7;
            width: 240px !important;
        }
        section[data-testid="stSidebar"] > div {
            padding-top: 1.25rem;
            padding-left: 0.75rem;
            padding-right: 0.75rem;
        }

        /* Sidebar nav buttons */
        section[data-testid="stSidebar"] .stButton > button {
            text-align: left;
            justify-content: flex-start;
            border-radius: 6px;
            border: 1px solid transparent;
            padding: 0.45rem 0.75rem;
            font-size: 0.875rem;
            font-weight: 500;
            color: #3f3f46;
            background: transparent;
            transition: background 0.15s ease;
        }
        section[data-testid="stSidebar"] .stButton > button:hover {
            background: #f4f4f5;
            color: #09090b;
            border-color: transparent;
        }
        /* Active nav button (primary) */
        section[data-testid="stSidebar"] .stButton > button[kind="primary"] {
            background: #09090b;
            color: #ffffff;
            border-color: #09090b;
        }

        /* Page header typography */
        /* Bigger, sharper page title */
        .page-title {
            font-size: 2rem !important;
            font-weight: 700 !important;
            letter-spacing: -0.025em;
            line-height: 1.2;
            margin: 0 !important;
            color: #09090b;
        }
        .page-subtitle {
            font-size: 0.925rem;
            color: #71717a;
            margin: 0.2rem 0 1rem 0 !important;
        }

        /* File uploader dropzone */
        [data-testid="stFileUploader"] section {
            min-height: 68px !important;
            height: 68px !important;
            padding: 0 1rem !important;
            display: flex !important;
            align-items: center !important;
        }

        /* Import 3 Tabs button (matches the uploader height) */
        div.st-key-import_excel_btn button {
            height: 68px !important;
            min-height: 68px !important;
            font-weight: 600 !important;
            font-size: 0.95rem !important;
            margin-top: 0 !important;
        }

        /* Full-width shadcn-style tabs */
        div[data-baseweb="tab-list"] {
            width: 100% !important;
            background-color: #f4f4f5;
            padding: 4px;
            border-radius: 8px;
            gap: 4px;
        }
        div[data-baseweb="tab-list"] button[role="tab"] {
            flex: 1 1 0% !important;
            justify-content: center;
            border-radius: 6px;
            padding: 0.4rem 0.75rem;
            color: #71717a;
            font-weight: 500;
            border: none !important;
        }
        div[data-baseweb="tab-list"] button[role="tab"][aria-selected="true"] {
            background-color: #ffffff !important;
            color: #09090b !important;
            box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
        }
        div[data-baseweb="tab-highlight"],
        div[data-baseweb="tab-border"] {
            display: none !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)
PASTEL_COLORS = [
    "#FFE4E1", "#E0F7FA", "#E8F5E9", "#FFF9C4", "#F3E5F5",
    "#E3F2FD", "#FFECB3", "#FCE4EC", "#F1F8E9", "#EDE7F6",
    "#DCEDC8", "#D1C4E9", "#B2EBF2", "#FFCCBC", "#CFD8DC",
]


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

        weeks = infer_weeks(pd.read_excel(uploaded_file, sheet_name=sheet_names[0], header=None)) or get_weeks()
        if weeks is None:
            return None, (
                "Could not read the teaching weeks from the Load Count Sheet (Total / Per Week Load). "
                "Set them in the Create tab first, then import again."
            )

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
                sub_type = (
                    "Lab"
                    if ("-P" in subj_str.upper() or "PRACTICAL" in subj_str.upper() or "LAB" in subj_str.upper())
                    else "Theory"
                )
                weekly_hrs = weekly_hours(sem_load, weeks)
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
        set_setting("weeks_per_semester", f"{weeks:g}")
        return pd.DataFrame(rows), None
    except Exception as e:
        return None, f"Excel parsing error: {type(e).__name__}: {e}"


# ----------------------------
# SIDEBAR NAVIGATION
# ----------------------------
PAGES = [
    "Dashboard",
    "Rooms & Labs",
    "Auto Timetable",
    "Replace Faculty",
    "Load Tracker",
    "Change Logs",
]

if "active_page" not in st.session_state:
    st.session_state["active_page"] = "Dashboard"

with st.sidebar:
    st.markdown(
        """
        <div style="padding: 0.25rem 0.5rem 0.75rem 0.5rem; border-bottom: 1px solid #e4e4e7; margin-bottom: 0.75rem;">
            <div style="font-size: 1rem; font-weight: 600; color: #09090b; letter-spacing: -0.01em;">
                Faculty Load Manager
            </div>
            <div style="font-size: 0.75rem; color: #71717a; margin-top: 2px;">
                SQLite: timetable.db
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    for p in PAGES:
        is_active = st.session_state["active_page"] == p
        if st.button(
            p,
            key=f"nav_{p}",
            type="primary" if is_active else "secondary",
            use_container_width=True,
        ):
            st.session_state["active_page"] = p
            st.rerun()

page = st.session_state["active_page"]

alloc_df = load_table("allocations")
rooms_df = load_table("rooms")
faculty_df = load_table("faculty")
tt_df = load_table("timetable")

# ----------------------------
# UNIFIED SINGLE-CONTAINER LAYOUT
# Pattern: Title -> [Tabs, optional] -> [Action Buttons, optional] -> Tables
# ----------------------------
PAGE_META = {
    "Dashboard": ("Dashboard & Allocations", "Import your 3-tab Excel allocation sheet or create records manually."),
    "Rooms & Labs": ("Rooms & Labs", "Manage classrooms, laboratories, and seating capacity."),
    "Auto Timetable": ("Auto Weekly Timetable", "Master weekly schedule grid generated from allocations."),
    "Replace Faculty": ("Replace Faculty", "Smart substitution suggestions based on availability and load."),
    "Load Tracker": ("Lecture & Lab Load Tracker", "Compare planned weekly hours against actually scheduled slots."),
    "Change Logs": ("Change History & Activity Logs", "Chronological audit trail of system modifications."),
}

title_text, subtitle_text = PAGE_META[page]

# Single consistent container for every page
with st.container():
    if page == "Dashboard":
        col_title, col_tabs, col_actions = st.columns([2.2, 2.0, 1.4], vertical_alignment="center")

        with col_title:
            st.markdown(f"<p class='page-title'>{title_text}</p>", unsafe_allow_html=True)
            st.markdown(
                f"<p class='page-subtitle' style='margin-bottom: 0 !important;'>{subtitle_text}</p>",
                unsafe_allow_html=True,
            )

        with col_tabs:
            active_tab = ui.tabs(
                options=["Upload Excel", "Create (No Excel)", "Bulk Edit"],
                key="dashboard_tabs",
            )

        with col_actions:
            b1, b2 = st.columns(2)
            with b1:
                if st.button(":material/refresh:", key="dash_refresh", use_container_width=True):
                    st.rerun()
            with b2:
                st.button(":material/download: Export", type="primary", key="dash_export", use_container_width=True)

        st.divider()
    else:
        st.markdown(f"<p class='page-title'>{title_text}</p>", unsafe_allow_html=True)
        st.markdown(f"<p class='page-subtitle'>{subtitle_text}</p>", unsafe_allow_html=True)

    # 2. PAGE BODY
    if page == "Dashboard":

        if active_tab == "Upload Excel":
            # Action row
            col_upload, col_btn = st.columns([3, 1], vertical_alignment="center")
            with col_upload:
                uploaded = st.file_uploader(
                    "Upload 'Copy of Subject Allocation (1).xlsx'",
                    type=["xlsx"],
                    label_visibility="collapsed",
                )
            with col_btn:
                import_clicked = st.button(
                    ":material/upload: Import 3 Tabs",
                    key="import_excel_btn",
                    type="primary",
                    use_container_width=True,
                    disabled=(uploaded is None),
                )

            if import_clicked and uploaded is not None:
                parsed, err = import_full_excel(uploaded)
                if err:
                    st.warning(err)
                else:
                    save_table(
                        "allocations",
                        parsed,
                        "IMPORT_EXCEL",
                        f"Imported 3 tabs & {len(parsed)} allocations from '{uploaded.name}'",
                    )
                    existing = set(faculty_df["Faculty"].tolist()) if not faculty_df.empty else set()
                    new_facs = [f for f in parsed["Faculty"].unique() if f not in existing]
                    if new_facs:
                        base_idx = len(faculty_df)
                        extra = pd.DataFrame([
                            {
                                "Faculty": f,
                                "Full_Name": "",
                                "Max_Weekly_Hours": 16,
                                "Color": PASTEL_COLORS[(base_idx + i) % len(PASTEL_COLORS)],
                                "Start_Slot": "",
                            }
                            for i, f in enumerate(new_facs)
                        ])
                        save_table(
                            "faculty",
                            pd.concat([faculty_frame(faculty_df), extra], ignore_index=True),
                            "ADD_FACULTY",
                            f"Auto-added: {', '.join(new_facs)}",
                        )
                    st.success(f"Saved all 3 tabs and {len(parsed)} allocations to SQLite!")
                    st.rerun()

            # Tables
            meta_df = load_table("raw_sheets_meta")
            if not meta_df.empty:
                sheet_names = meta_df["sheet_name"].tolist()
                tabs = st.tabs(sheet_names)
                for i, sname in enumerate(sheet_names):
                    with tabs[i]:
                        selected_row = meta_df[meta_df["sheet_name"] == sname].iloc[0]
                        st.dataframe(
                            load_table(f"raw_sheet_{int(selected_row['idx'])}"),
                            use_container_width=True,
                            height=420,
                        )
                st.dataframe(
                    load_table(f"raw_sheet_{int(selected_row['idx'])}"),
                    use_container_width=True,
                    height=420,
                )
            else:
                ui.alert(
                    title="No File Uploaded",
                    description="Upload your Excel file above to view all 3 original tabs here.",
                    key="no_excel_alert",
                )

        elif active_tab == "Create (No Excel)":
            render_create_tab(faculty_df, alloc_df)

        elif active_tab == "Bulk Edit":
            if st.button("Save Allocation Changes", type="primary"):
                save_table(
                    "allocations",
                    st.session_state.get("edited_alloc_df", alloc_df),
                    "UPDATE_ALLOCATIONS",
                    "Updated allocations from Bulk Edit",
                )
                st.success("Saved to SQLite.")
                st.rerun()

            edited = st.data_editor(alloc_df, num_rows="dynamic", use_container_width=True)
            st.session_state["edited_alloc_df"] = edited

    elif page == "Rooms & Labs":
        render_rooms_page(rooms_df)

    elif page == "Auto Timetable":
        render_timeshift_page(alloc_df, rooms_df, tt_df, faculty_df)

    elif page == "Replace Faculty":
        render_suggestions_page(tt_df, faculty_df)

    elif page == "Load Tracker":
        render_load_tracker_page(alloc_df, faculty_df, tt_df)

    elif page == "Change Logs":
        render_logs_page()