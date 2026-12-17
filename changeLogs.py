import io
import pandas as pd
import streamlit as st
from db import get_conn

def render_logs_page():
    st.subheader("Change History & Activity Logs")
    conn = get_conn()
    logs_df = pd.read_sql("SELECT id, timestamp, action, details FROM logs ORDER BY id DESC", conn)
    conn.close()

    if logs_df.empty:
        st.info("No logs recorded yet.")
        return

    st.dataframe(logs_df, use_container_width=True)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        logs_df.to_excel(writer, index=False, sheet_name="Audit_Logs")
    st.download_button(
        "📥 Download Logs Excel",
        data=buf.getvalue(),
        file_name="timetable_logs.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )