# import streamlit as st
# from db import load_table, save_table

# def render_rooms_page(rooms_df):
#     st.subheader("Manage Classrooms & Labs")
#     st.info("Add classrooms with **Type** = `Theory` and labs with **Type** = `Lab` before generating the timetable.")
#     edited_rooms = st.data_editor(rooms_df, num_rows="dynamic", use_container_width=True)
#     if st.button("Save Rooms & Labs", type="primary"):
#         edited_rooms["Room"] = edited_rooms["Room"].astype(str).str.strip()
#         edited_rooms["Type"] = edited_rooms["Type"].astype(str).str.strip()
#         save_table("rooms", edited_rooms, "UPDATE_ROOMS", f"Saved rooms & labs ({len(edited_rooms)} total)")
#         st.success("Rooms and labs saved to SQLite.")
#         st.rerun()

import streamlit as st
from db import save_table


def shadcn_alert(title: str, description: str, variant: str = "info"):
    """Minimal shadcn-style alert with info, warning, error, and success variants."""
    styles = {
        "info":    ("#eff6ff", "#bfdbfe", "#1e3a8a", "#1d4ed8"),
        "warning": ("#fffbeb", "#fde68a", "#78350f", "#b45309"),
        "error":   ("#fef2f2", "#fecaca", "#7f1d1d", "#b91c1c"),
        "success": ("#f0fdf4", "#bbf7d0", "#14532d", "#15803d"),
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


def render_rooms_page(rooms_df):
    # Info alert
    shadcn_alert(
        title="Setup Note",
        description="Add classrooms with Type = 'Theory' and labs with Type = 'Lab' before generating the timetable.",
        variant="info",
    )

    # Success message after rerun
    if st.session_state.pop("rooms_saved", False):
        shadcn_alert(
            title="Saved",
            description="Rooms and labs have been saved to SQLite.",
            variant="success",
        )

    # Warning if table is empty
    if rooms_df.empty:
        shadcn_alert(
            title="No Rooms Found",
            description="Your rooms table is currently empty. Add at least one Theory room and one Lab.",
            variant="warning",
        )

    edited_rooms = st.data_editor(rooms_df, num_rows="dynamic", use_container_width=True)

    if st.button(":material/save: Save Rooms & Labs", type="primary"):
        df = edited_rooms.copy()
        df["Room"] = df["Room"].fillna("").astype(str).str.strip()
        df["Type"] = df["Type"].fillna("").astype(str).str.strip()

        # Error checks
        if (df["Room"] == "").any():
            shadcn_alert(
                title="Validation Error",
                description="Room name cannot be empty. Please fill in or remove blank rows.",
                variant="error",
            )
            return

        if df["Room"].duplicated().any():
            dups = ", ".join(df[df["Room"].duplicated()]["Room"].unique().tolist())
            shadcn_alert(
                title="Duplicate Room Detected",
                description=f"Each room must be unique. Duplicate entries found: {dups}",
                variant="error",
            )
            return

        # Warning if invalid Type values are entered
        invalid_types = set(df["Type"].unique()) - {"Theory", "Lab"}
        if invalid_types:
            shadcn_alert(
                title="Unrecognized Type",
                description=f"Expected 'Theory' or 'Lab'. Found: {', '.join(sorted(invalid_types))}",
                variant="warning",
            )

        save_table("rooms", df, "UPDATE_ROOMS", f"Saved rooms & labs ({len(df)} total)")
        st.session_state["rooms_saved"] = True
        st.rerun()