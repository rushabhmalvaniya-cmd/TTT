import pandas as pd
import streamlit as st
from db import load_table, save_table
from timeshift import can_teach

def suggest_faculty(tt_df, faculty_df, day, slot, subject):
    busy_now = set(tt_df[(tt_df["Day"] == day) & (tt_df["Slot"] == slot)]["Faculty"].tolist())
    current_loads = tt_df["Faculty"].value_counts().to_dict()
    subj_experts = set(tt_df[tt_df["Subject"].str.contains(subject.split("-")[0], case=False, na=False)]["Faculty"].tolist())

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
    return pd.DataFrame(candidates).sort_values(by="Score", ascending=False).drop(columns=["Score"]).reset_index(drop=True)

def render_suggestions_page(tt_df, faculty_df):
    st.subheader("Remove Faculty from a Slot & View Smart Suggestions")
    if tt_df.empty:
        st.warning("Generate a timetable first in '3. Auto Weekly Timetable'.")
        return

    tt_labels = [
        f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} — Faculty: {r['Faculty']} ({r['Room']})"
        for i, r in tt_df.iterrows()
    ]
    chosen_label = st.selectbox("Select a scheduled slot to change/remove faculty:", tt_labels)
    idx = int(chosen_label.split(":")[0])
    row = tt_df.loc[idx]

    st.markdown(f"**Selected:** `{row['Day']} {row['Slot']}` | `{row['Sem_Div']}` | `{row['Subject']}` | Current Faculty: **`{row['Faculty']}`**")

    suggestions = suggest_faculty(tt_df.drop(index=idx), faculty_df, row["Day"], row["Slot"], row["Subject"])
    if suggestions.empty:
        st.error("No free faculty available in this slot.")
        return

    st.dataframe(suggestions, use_container_width=True)
    new_fac = st.selectbox("Choose replacement faculty:", suggestions["Faculty"].tolist())
    if st.button("✅ Assign Replacement Faculty", type="primary"):
        old_fac = row["Faculty"]
        tt_df.loc[idx, "Faculty"] = new_fac
        save_table("timetable", tt_df, "REPLACE_FACULTY", f"{row['Day']} {row['Slot']} | {row['Sem_Div']} {row['Subject']}: {old_fac} -> {new_fac}")
        st.success(f"Updated slot to **{new_fac}** and logged the change!")
        st.rerun()