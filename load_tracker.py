import pandas as pd
import streamlit as st

def render_load_tracker_page(alloc_df, faculty_df, tt_df):
    st.subheader("Lecture & Lab Count vs Actual Load Tracker")
    if alloc_df.empty:
        st.info("Upload your Excel sheet or add allocations first to view load counts.")
        return

    planned = alloc_df.groupby(["Faculty", "Type"])["Weekly_Hours"].sum().unstack(fill_value=0)
    for col in ["Theory", "Lab"]:
        if col not in planned.columns:
            planned[col] = 0
    planned["Planned_Total_Weekly"] = planned["Theory"] + planned["Lab"]
    planned = planned.rename(columns={"Theory": "Planned_Lec", "Lab": "Planned_Lab"})

    if not tt_df.empty:
        actual = tt_df.groupby(["Faculty", "Type"]).size().unstack(fill_value=0)
        for col in ["Theory", "Lab"]:
            if col not in actual.columns:
                actual[col] = 0
        actual["Actual_Scheduled_Total"] = actual["Theory"] + actual["Lab"]
        actual = actual.rename(columns={"Theory": "Actual_Lec", "Lab": "Actual_Lab"})
    else:
        actual = pd.DataFrame(columns=["Actual_Lec", "Actual_Lab", "Actual_Scheduled_Total"])

    summary = faculty_df.set_index("Faculty").join(planned, how="left").join(actual, how="left").fillna(0)
    for c in summary.columns:
        summary[c] = summary[c].astype(int)
    summary["Extra_or_Shortfall"] = summary["Actual_Scheduled_Total"] - summary["Max_Weekly_Hours"]

    st.dataframe(summary.reset_index(), use_container_width=True)
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Planned Weekly Hours", int(summary["Planned_Total_Weekly"].sum()))
    c2.metric("Total Scheduled Hours", int(summary["Actual_Scheduled_Total"].sum()))
    c3.metric("Overloaded Faculty (> Max)", int((summary["Extra_or_Shortfall"] > 0).sum()))
    st.bar_chart(summary[["Actual_Lec", "Actual_Lab", "Max_Weekly_Hours"]])