import math

import pandas as pd
import streamlit as st

from loadmath import get_weeks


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

    summary = (
        faculty_df.set_index("Faculty")
        .join(planned, how="left")
        .join(actual, how="left")
        .fillna(0)
    )

    numeric_cols = [
        "Max_Weekly_Hours",
        "Planned_Lec",
        "Planned_Lab",
        "Planned_Total_Weekly",
        "Actual_Lec",
        "Actual_Lab",
        "Actual_Scheduled_Total",
    ]
    for c in numeric_cols:
        if c in summary.columns:
            summary[c] = pd.to_numeric(summary[c], errors="coerce").fillna(0).astype(int)

    summary["Extra_or_Shortfall"] = summary["Actual_Scheduled_Total"] - summary["Max_Weekly_Hours"]

    # Load per week = semester hours / teaching weeks. The weeks come from the sheet or the
    # Create tab (saved in the database), never from a fixed number in the code.
    weeks = get_weeks()
    if weeks is None:
        st.info("Teaching weeks per semester are not set. Import the Excel (the app reads them from "
                "the Load Count Sheet) or set them in Dashboard > Create.")
    else:
        sem_hours = pd.to_numeric(alloc_df["Semester_Load"], errors="coerce").fillna(0)
        exact = (sem_hours.groupby(alloc_df["Faculty"]).sum() / weeks).reindex(summary.index).fillna(0)
        summary["Sheet_Load_Per_Week"] = exact.round(2)
        summary["Counted_Load"] = exact.apply(lambda v: math.ceil(round(v, 6))).astype(int)
        summary["Note"] = [f"⚠ {e:g} is a decimal, counted as {c}" if e != c else ""
                           for e, c in zip(exact, summary["Counted_Load"])]
        fractional = summary[summary["Note"] != ""]
        if not fractional.empty:
            st.warning("Decimal loads are counted as the next whole number: "
                       + ", ".join(f"{f} {summary.loc[f, 'Sheet_Load_Per_Week']:g} -> {summary.loc[f, 'Counted_Load']}"
                                   for f in fractional.index))

    st.dataframe(summary.reset_index(), use_container_width=True)
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Planned Weekly Hours", int(summary["Planned_Total_Weekly"].sum()))
    c2.metric("Total Scheduled Hours", int(summary["Actual_Scheduled_Total"].sum()))
    c3.metric("Overloaded Faculty (> Max)", int((summary["Extra_or_Shortfall"] > 0).sum()))
    st.bar_chart(summary[["Actual_Lec", "Actual_Lab", "Max_Weekly_Hours"]])
