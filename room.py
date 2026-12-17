import streamlit as st
from db import load_table, save_table

def render_rooms_page(rooms_df):
    st.subheader("Manage Classrooms & Labs")
    st.info("Add classrooms with **Type** = `Theory` and labs with **Type** = `Lab` before generating the timetable.")
    edited_rooms = st.data_editor(rooms_df, num_rows="dynamic", use_container_width=True)
    if st.button("Save Rooms & Labs", type="primary"):
        edited_rooms["Room"] = edited_rooms["Room"].astype(str).str.strip()
        edited_rooms["Type"] = edited_rooms["Type"].astype(str).str.strip()
        save_table("rooms", edited_rooms, "UPDATE_ROOMS", f"Saved rooms & labs ({len(edited_rooms)} total)")
        st.success("Rooms and labs saved to SQLite.")
        st.rerun()