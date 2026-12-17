# import pandas as pd
# import streamlit as st
# from db import load_table, save_table
# from timeshift import can_teach

# def suggest_faculty(tt_df, faculty_df, day, slot, subject):
#     busy_now = set(tt_df[(tt_df["Day"] == day) & (tt_df["Slot"] == slot)]["Faculty"].tolist())
#     current_loads = tt_df["Faculty"].value_counts().to_dict()
#     subj_experts = set(tt_df[tt_df["Subject"].str.contains(subject.split("-")[0], case=False, na=False)]["Faculty"].tolist())

#     candidates = []
#     for _, row in faculty_df.iterrows():
#         f = row["Faculty"]
#         max_h = int(row["Max_Weekly_Hours"])
#         if f in busy_now or not can_teach(row.get("Start_Slot", ""), slot):
#             continue
#         cur_h = current_loads.get(f, 0)
#         rem = max_h - cur_h
#         is_expert = f in subj_experts
#         score = (100 if is_expert else 0) + rem * 2
#         full = row.get("Full_Name", "")
#         candidates.append({
#             "Faculty": f,
#             "Full_Name": "" if pd.isna(full) else str(full),
#             "Current_Weekly_Hrs": cur_h,
#             "Max_Hrs": max_h,
#             "Remaining_Hrs": rem,
#             "Subject_Match": "Yes" if is_expert else "No",
#             "Score": score,
#         })
#     if not candidates:
#         return pd.DataFrame()
#     return pd.DataFrame(candidates).sort_values(by="Score", ascending=False).drop(columns=["Score"]).reset_index(drop=True)

# def render_suggestions_page(tt_df, faculty_df):
#     st.subheader("Remove Faculty from a Slot & View Smart Suggestions")
#     if tt_df.empty:
#         st.warning("Generate a timetable first in '3. Auto Weekly Timetable'.")
#         return

#     tt_labels = [
#         f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} — Faculty: {r['Faculty']} ({r['Room']})"
#         for i, r in tt_df.iterrows()
#     ]
#     chosen_label = st.selectbox("Select a scheduled slot to change/remove faculty:", tt_labels)
#     idx = int(chosen_label.split(":")[0])
#     row = tt_df.loc[idx]

#     st.markdown(f"**Selected:** `{row['Day']} {row['Slot']}` | `{row['Sem_Div']}` | `{row['Subject']}` | Current Faculty: **`{row['Faculty']}`**")

#     suggestions = suggest_faculty(tt_df.drop(index=idx), faculty_df, row["Day"], row["Slot"], row["Subject"])
#     if suggestions.empty:
#         st.error("No free faculty available in this slot.")
#         return

#     st.dataframe(suggestions, use_container_width=True)
#     new_fac = st.selectbox("Choose replacement faculty:", suggestions["Faculty"].tolist())
#     if st.button(":material/swap_horiz: Assign Replacement Faculty", type="primary"):
#         old_fac = row["Faculty"]
#         tt_df.loc[idx, "Faculty"] = new_fac
#         save_table("timetable", tt_df, "REPLACE_FACULTY", f"{row['Day']} {row['Slot']} | {row['Sem_Div']} {row['Subject']}: {old_fac} -> {new_fac}")
#         st.success(f"Updated slot to **{new_fac}** and logged the change!")
#         st.rerun()
import pandas as pd
import streamlit as st
import streamlit_shadcn_ui as ui
from db import save_table
from timeshift import can_teach


def shadcn_alert(title: str, description: str, variant: str = "info"):
    """Monochrome black-and-white shadcn-style alert."""
    styles = {
        "info":    ("#ffffff", "#e4e4e7", "#09090b", "#71717a"),
        "warning": ("#fafafa", "#a1a1aa", "#09090b", "#52525b"),
        "error":   ("#09090b", "#09090b", "#ffffff", "#d4d4d8"),
        "success": ("#f4f4f5", "#d4d4d8", "#09090b", "#3f3f46"),
    }
    bg, border, title_color, text_color = styles.get(variant, styles["info"])
    st.markdown(
        f"""
        <div style="
            background: {bg};
            border: 1px solid {border};
            border-radius: 8px;
            padding: 0.75rem 1rem;
            margin: 0.5rem 0 1rem 0;
        ">
            <div style="font-weight: 600; font-size: 0.875rem; color: {title_color}; margin-bottom: 0.15rem;">
                {title}
            </div>
            <div style="font-size: 0.825rem; color: {text_color};">
                {description}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def suggest_faculty(tt_df, faculty_df, day, slot, subject):
    busy_now = set(tt_df[(tt_df["Day"] == day) & (tt_df["Slot"] == slot)]["Faculty"].tolist())
    current_loads = tt_df["Faculty"].value_counts().to_dict()
    subj_experts = set(
        tt_df[tt_df["Subject"].str.contains(subject.split("-")[0], case=False, na=False)]["Faculty"].tolist()
    )

    candidates = []
    for _, row in faculty_df.iterrows():
        f = row["Faculty"]
        max_h = int(row["Max_Weekly_Hours"])
        if f in busy_now or not can_teach(row.get("Start_Slot", ""), slot):
            continue
        cur_h = current_loads.get(f, 0)
        rem = max_h - cur_h
        is_expert = f in subj_experts
        score = (100 if is_expert else 0) + rem * 2
        full = row.get("Full_Name", "")
        candidates.append({
            "Faculty": f,
            "Full_Name": "" if pd.isna(full) else str(full),
            "Current_Weekly_Hrs": cur_h,
            "Max_Hrs": max_h,
            "Remaining_Hrs": rem,
            "Subject_Match": "Yes" if is_expert else "No",
            "Score": score,
        })
    if not candidates:
        return pd.DataFrame()
    return (
        pd.DataFrame(candidates)
        .sort_values(by="Score", ascending=False)
        .drop(columns=["Score"])
        .reset_index(drop=True)
    )


def render_suggestions_page(tt_df, faculty_df):
    # Success confirmation after rerun
    last_msg = st.session_state.pop("replace_success_msg", None)
    if last_msg:
        shadcn_alert(title="Faculty Updated", description=last_msg, variant="success")

    # Warning alert if timetable is empty
    if tt_df.empty:
        shadcn_alert(
            title="No Timetable Found",
            description="Generate a timetable first in 'Auto Timetable' before replacing faculty.",
            variant="warning",
        )
        return

    # 1. Slot selector
    tt_labels = [
        f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} — Faculty: {r['Faculty']} ({r['Room']})"
        for i, r in tt_df.iterrows()
    ]
    chosen_label = st.selectbox("Select a scheduled slot to change or remove faculty:", tt_labels)
    idx = int(chosen_label.split(":")[0])
    row = tt_df.loc[idx]

    # 2. shadcn Metric Cards for the selected slot
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        ui.metric_card(
            title="Day & Slot",
            content=f"{row['Day']}",
            description=str(row["Slot"]),
            key="sug_card_slot",
        )
    with c2:
        ui.metric_card(
            title="Class",
            content=str(row["Sem_Div"]),
            description=str(row["Room"]),
            key="sug_card_class",
        )
    with c3:
        ui.metric_card(
            title="Subject",
            content=str(row["Subject"]),
            description="Scheduled subject",
            key="sug_card_subj",
        )
    with c4:
        ui.metric_card(
            title="Current Faculty",
            content=str(row["Faculty"]),
            description="Will be replaced",
            key="sug_card_fac",
        )

    # 3. Compute candidates
    suggestions = suggest_faculty(tt_df.drop(index=idx), faculty_df, row["Day"], row["Slot"], row["Subject"])
    if suggestions.empty:
        shadcn_alert(
            title="No Available Faculty",
            description="No free faculty are available for this day and time slot.",
            variant="error",
        )
        return

    # 4. shadcn Radio Group filter (All vs Subject Experts Only)
    filter_choice = ui.radio_group(
        options=[
            {"label": f"All Available ({len(suggestions)})", "value": "all", "id": "rf_all"},
            {
                "label": f"Subject Match Only ({(suggestions['Subject_Match'] == 'Yes').sum()})",
                "value": "experts",
                "id": "rf_exp",
            },
        ],
        default_value="all",
        key="sug_filter_radio",
    )

    display_df = (
        suggestions[suggestions["Subject_Match"] == "Yes"].reset_index(drop=True)
        if filter_choice == "experts"
        else suggestions
    )

    if display_df.empty:
        shadcn_alert(
            title="No Subject Matches",
            description="No subject-matched faculty are free in this slot. Switch back to 'All Available'.",
            variant="info",
        )
        return

    # 5. shadcn Table
    st.markdown("**Suggested Replacement Faculty**")
    ui.table(data=display_df, maxHeight=320, key="sug_ui_table")

    # 6. Action bar with shadcn Button + Confirmation Alert Dialog
    col_sel, col_btn = st.columns([3, 1], vertical_alignment="bottom")
    with col_sel:
        new_fac = st.selectbox("Choose replacement faculty:", display_df["Faculty"].tolist())
    with col_btn:
        open_dialog = ui.button(
            text="Assign Replacement",
            variant="default",
            key="sug_open_dialog_btn",
        )

    # shadcn Alert Dialog to confirm replacement
    confirmed = ui.alert_dialog(
        show=open_dialog,
        title="Confirm Faculty Replacement",
        description=(
            f"Replace {row['Faculty']} with {new_fac} for "
            f"{row['Day']} {row['Slot']} — {row['Sem_Div']} ({row['Subject']})?"
        ),
        confirm_label="Confirm & Log Change",
        cancel_label="Cancel",
        key="sug_confirm_dialog",
    )

    if confirmed:
        old_fac = row["Faculty"]
        tt_df.loc[idx, "Faculty"] = new_fac
        save_table(
            "timetable",
            tt_df,
            "REPLACE_FACULTY",
            f"{row['Day']} {row['Slot']} | {row['Sem_Div']} {row['Subject']}: {old_fac} -> {new_fac}",
        )
        st.session_state["replace_success_msg"] = (
            f"Updated {row['Day']} {row['Slot']} ({row['Sem_Div']} {row['Subject']}) "
            f"from {old_fac} to {new_fac} and logged the change."
        )
        st.rerun()