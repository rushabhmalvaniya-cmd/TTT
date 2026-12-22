import io
import pandas as pd
import streamlit as st
from db import get_conn, list_snapshots, load_snapshot, restore_snapshot


def render_versions():
    st.markdown("#### Saved timetable versions")
    message = st.session_state.pop("restore_msg", None)
    if message:
        st.success(message)
    versions = list_snapshots()
    if not versions:
        st.info("No versions yet. Each Auto-Generate saves one.")
        return

    labels = {v[0]: f"Version {v[0]} | {v[1]} | {v[2]}" for v in versions}
    snap_id = st.selectbox("Choose a version", list(labels), format_func=labels.get)
    week1, week2 = load_snapshot(snap_id)
    with st.expander("Preview"):
        st.markdown("**Week 1**")
        st.dataframe(week1, hide_index=True)
        if not week2.empty:
            st.markdown("**Week 2**")
            st.dataframe(week2, hide_index=True)

    if st.button("↩ Roll back to this version", type="primary"):
        restore_snapshot(snap_id)
        st.session_state.pop("tt_history", None)     # old undo steps no longer apply
        st.session_state.pop("sel_cell", None)
        st.session_state["restore_msg"] = f"Version {snap_id} is now the current timetable."
        st.rerun()


def render_logs_page():
    st.subheader("Change History & Activity Logs")
    render_versions()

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