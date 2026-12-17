# import io
# import random
# import re
# from datetime import datetime, timedelta
# import pandas as pd
# import streamlit as st
# from openpyxl import Workbook
# from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
# from openpyxl.utils import get_column_letter
# from db import DAYS, save_table


# def build_time_slots(start_hhmm, num_slots, slot_mins, has_break, break_after, break_mins):
#     cur_dt = datetime.strptime(start_hhmm, "%H:%M")
#     active_slots, display_slots = [], []
#     break_label = None

#     for i in range(1, num_slots + 1):
#         end_dt = cur_dt + timedelta(minutes=slot_mins)
#         label = f"{cur_dt.strftime('%I:%M')}-{end_dt.strftime('%I:%M')}"
#         active_slots.append(label)
#         display_slots.append(label)
#         cur_dt = end_dt

#         if has_break and i == break_after and i < num_slots:
#             b_end = cur_dt + timedelta(minutes=break_mins)
#             break_label = f"{cur_dt.strftime('%I:%M')}-{b_end.strftime('%I:%M')} (BREAK)"
#             display_slots.append(break_label)
#             cur_dt = b_end

#     return active_slots, display_slots, break_label


# def generate_timetable(alloc_df, rooms_df, active_slots, faculty_df=None):
#     if alloc_df.empty:
#         return None, "No allocations found. Upload your Excel sheet or add rows in Dashboard first."
#     if rooms_df.empty:
#         return None, "No rooms or labs found. Please add them in 'Rooms & Labs' first."

#     clean_type = rooms_df["Type"].astype(str).str.strip().str.lower()
#     theory_rooms = rooms_df[clean_type == "theory"]["Room"].astype(str).str.strip().tolist()
#     lab_rooms = rooms_df[clean_type == "lab"]["Room"].astype(str).str.strip().tolist()
#     if not theory_rooms:
#         return None, "Please add at least 1 Theory Room in 'Rooms & Labs'."
#     if not lab_rooms:
#         return None, "Please add at least 1 Lab Room in 'Rooms & Labs'."

#     # Map faculty -> allowed start slot index (0 = start of shift by default)
#     fac_start_idx = {}
#     if faculty_df is not None and not faculty_df.empty and "Start_Slot" in faculty_df.columns:
#         for _, r in faculty_df.iterrows():
#             f = str(r["Faculty"]).strip()
#             s_val = str(r["Start_Slot"]).strip()
#             fac_start_idx[f] = active_slots.index(s_val) if s_val in active_slots else 0

#     busy_fac, busy_div, busy_room = {}, {}, {}
#     sem_slot_type = {}  # (Semester, Day, Slot) -> "Theory" or "Lab"
#     schedule, unplaced = [], []

#     # Sequential order: fill Day 1 Slot 1 first, then Slot 2, etc. (NO random shuffle)
#     all_slots_ordered = [(d, s) for s in active_slots for d in DAYS]

#     # Schedule Labs first (harder constraint)
#     sorted_df = alloc_df.sort_values(by=["Semester", "Type", "Weekly_Hours"], ascending=[True, True, False])

#     for _, row in sorted_df.iterrows():
#         sem = str(row["Semester"]).strip()
#         div = str(row["Division"]).strip()
#         sem_div = f"{sem}-{div}"
#         fac = str(row["Faculty"]).strip()
#         subj = str(row["Subject"]).strip()
#         stype = str(row["Type"]).strip()
#         hrs = int(row["Weekly_Hours"])
#         room_pool = lab_rooms if stype == "Lab" else theory_rooms

#         # Respect faculty's mapped shift start slot
#         min_slot_idx = fac_start_idx.get(fac, 0)
#         allowed_slots = [
#             (d, s) for d, s in all_slots_ordered
#             if active_slots.index(s) >= min_slot_idx
#         ]

#         placed = 0
#         # Prefer slots already locked to same Type (Theory/Lab) for this Semester, in earliest-first order
#         preferred_slots = [ds for ds in allowed_slots if sem_slot_type.get((sem, ds[0], ds[1])) == stype]
#         open_slots = [ds for ds in allowed_slots if (sem, ds[0], ds[1]) not in sem_slot_type]

#         for d, s in (preferred_slots + open_slots):
#             if placed >= hrs:
#                 break
#             key = (d, s)
#             sem_key = (sem, d, s)

#             existing_type = sem_slot_type.get(sem_key)
#             if existing_type is not None and existing_type != stype:
#                 continue
#             if fac in busy_fac.get(key, set()) or sem_div in busy_div.get(key, set()):
#                 continue
#             free_rooms = [rm for rm in room_pool if rm not in busy_room.get(key, set())]
#             if not free_rooms:
#                 continue

#             chosen_room = free_rooms[0]
#             sem_slot_type[sem_key] = stype
#             busy_fac.setdefault(key, set()).add(fac)
#             busy_div.setdefault(key, set()).add(sem_div)
#             busy_room.setdefault(key, set()).add(chosen_room)

#             schedule.append({
#                 "Day": d,
#                 "Slot": s,
#                 "Semester": sem,
#                 "Division": div,
#                 "Sem_Div": sem_div,
#                 "Subject": subj,
#                 "Type": stype,
#                 "Faculty": fac,
#                 "Room": chosen_room,
#             })
#             placed += 1

#         if placed < hrs:
#             unplaced.append(f"{sem_div} | {subj} ({fac}): placed {placed}/{hrs} hrs")

#     tt_df = pd.DataFrame(schedule)
#     if not tt_df.empty:
#         day_order = {d: i for i, d in enumerate(DAYS)}
#         slot_order = {s: i for i, s in enumerate(active_slots)}
#         tt_df["_d"] = tt_df["Day"].map(day_order)
#         tt_df["_s"] = tt_df["Slot"].map(slot_order)
#         tt_df = tt_df.sort_values(by=["_d", "_s", "Sem_Div"]).drop(columns=["_d", "_s"]).reset_index(drop=True)

#     return tt_df, unplaced

# def check_clash(tt_df, day, slot, sem_div, fac, room, ignore_idx=None):
#     """Returns a list of clash error strings if any exist."""
#     df_chk = tt_df.drop(index=ignore_idx) if ignore_idx is not None else tt_df
#     same_slot = df_chk[(df_chk["Day"] == day) & (df_chk["Slot"] == slot)]
#     clashes = []
#     if fac in same_slot["Faculty"].values:
#         clashes.append(f"Faculty **{fac}** is already teaching in {day} {slot}.")
#     if sem_div in same_slot["Sem_Div"].values:
#         clashes.append(f"**{sem_div}** already has a class in {day} {slot}.")
#     if room in same_slot["Room"].values:
#         clashes.append(f"Room/Lab **{room}** is already occupied in {day} {slot}.")
#     return clashes


# def get_sem_div_structure(tt_df, alloc_df=None):
#     source = alloc_df if (alloc_df is not None and not alloc_df.empty) else tt_df
#     if source.empty:
#         return []
#     pairs = source[["Semester", "Division"]].drop_duplicates().sort_values(by=["Semester", "Division"])
#     return [(sem, grp["Division"].tolist()) for sem, grp in pairs.groupby("Semester", sort=True)]


# def render_timeshift_page(alloc_df, rooms_df, tt_df, faculty_df=None):
#     fac_colors = {}
#     if faculty_df is not None and not faculty_df.empty and "Color" in faculty_df.columns:
#         for _, r in faculty_df.iterrows():
#             f = str(r["Faculty"]).strip()
#             c = str(r["Color"]).strip()
#             if c and c.startswith("#"):
#                 fac_colors[f] = c
#     structure = get_sem_div_structure(tt_df)
#     if not structure:
#         return "<p>No data to display.</p>"

#     total_div_cols = sum(len(divs) for _, divs in structure)

#     css = """
#     <style>
#         .tt-wrap {
#             overflow: auto;
#             max-height: 680px;
#             border: 2px solid #94a3b8;
#             border-radius: 4px;
#             background: #ffffff;
#         }
#         .tt-table {
#             width: max-content;
#             min-width: 100%;
#             border-collapse: separate;
#             border-spacing: 0;
#             font-family: Calibri, Arial, sans-serif;
#             font-size: 12px;
#         }
#         .tt-table th, .tt-table td {
#             border-right: 1px solid #cbd5e1;
#             border-bottom: 1px solid #cbd5e1;
#             padding: 5px 8px;
#             text-align: center;
#             vertical-align: middle;
#         }
#         /* Sticky top double headers */
#         .tt-table thead tr:first-child th {
#             position: sticky;
#             top: 0;
#             background-color: #1e293b;
#             color: #ffffff;
#             height: 30px;
#             z-index: 4;
#             border-bottom: 1px solid #475569;
#         }
#         .tt-table thead tr.div-row th {
#             position: sticky;
#             top: 30px;
#             background-color: #334155;
#             color: #f8fafc;
#             font-weight: 600;
#             height: 26px;
#             z-index: 4;
#             border-bottom: 2px solid #1e293b;
#         }
#         /* Sticky left Day & Time Slot columns */
#         .tt-day, .tt-corner-day {
#             position: sticky;
#             left: 0;
#             min-width: 90px;
#             max-width: 90px;
#             font-weight: 700;
#             white-space: nowrap;
#         }
#         .tt-slot, .tt-corner-slot {
#             position: sticky;
#             left: 90px;
#             min-width: 115px;
#             max-width: 115px;
#             font-weight: 600;
#             white-space: nowrap;
#             border-right: 2px solid #64748b !important;
#         }
#         .tt-corner-day, .tt-corner-slot { z-index: 6 !important; }
#         .tt-day { background-color: #f1f5f9; color: #0f172a; z-index: 3; }
#         .tt-slot { background-color: #f8fafc; color: #334155; z-index: 3; }

#         /* Break & day divider */
#         .tt-break td {
#             background-color: #fef3c7 !important;
#             color: #92400e;
#             font-weight: 700;
#             letter-spacing: 1px;
#         }
#         .tt-day-start td { border-top: 2px solid #475569; }

#         /* Stacked cell text */
#         .tt-subj { font-weight: 700; color: #0f172a; font-size: 12px; line-height: 1.25; }
#         .tt-fac { font-weight: 700; color: #1d4ed8; font-size: 11px; line-height: 1.25; margin-top: 1px; }
#         .tt-room { color: #475569; font-size: 10.5px; line-height: 1.2; margin-top: 1px; }
#     </style>
#     """

#     html = [css, '<div class="tt-wrap"><table class="tt-table"><thead>']
#     html.append('<tr><th rowspan="2" class="tt-corner-day">Day</th><th rowspan="2" class="tt-corner-slot">Time Slot</th>')
#     for sem, divs in structure:
#         html.append(f'<th colspan="{len(divs)}">{sem}</th>')
#     html.append('</tr><tr class="div-row">')
#     for sem, divs in structure:
#         for d in divs:
#             html.append(f'<th>{d}</th>')
#     html.append('</tr></thead><tbody>')

#     for day in selected_days:
#         day_sub = tt_df[tt_df["Day"] == day]
#         for s_idx, s in enumerate(display_slots):
#             row_cls = "tt-day-start" if s_idx == 0 else ""
#             if break_label and s == break_label:
#                 html.append(f'<tr class="tt-break {row_cls}"><td class="tt-day">{day}</td><td class="tt-slot">{s}</td>')
#                 html.append(f'<td colspan="{total_div_cols}">— BREAK —</td></tr>')
#                 continue

#             slot_sub = day_sub[day_sub["Slot"] == s]
#             slot_map = {
#                 (r["Semester"], r["Division"]): (r["Subject"], r["Faculty"], r["Room"])
#                 for _, r in slot_sub.iterrows()
#             }

#             html.append(f'<tr class="{row_cls}"><td class="tt-day">{day}</td><td class="tt-slot">{s}</td>')
#             for sem, divs in structure:
#                 for d in divs:
#                     val = slot_map.get((sem, d))
#                     if val:
#                         subj, fac, rm = val
#                         bg = fac_colors.get(fac, "#FFFFFF")
#                         html.append(
#                             f'<td style="background-color: {bg};">'
#                             f'<div class="tt-subj">{subj}</div>'
#                             f'<div class="tt-fac">{fac}</div>'
#                             f'<div class="tt-room">{rm}</div>'
#                             f'</td>'
#                     )
#                     else:
#                         html.append('<td></td>')
#             html.append('</tr>')

#     html.append('</tbody></table></div>')
#     return "".join(html)


# def build_master_table_for_excel(tt_df, display_slots, break_label, selected_days):
#     structure = get_sem_div_structure(tt_df)
#     if not structure:
#         return pd.DataFrame()

#     cols = [("Meta", "Day"), ("Meta", "Time Slot")]
#     for sem, divs in structure:
#         for d in divs:
#             cols.append((sem, d))

#     rows = []
#     for day in selected_days:
#         day_sub = tt_df[tt_df["Day"] == day]
#         for s in display_slots:
#             row_vals = [day, s]
#             if break_label and s == break_label:
#                 row_vals.extend(["— BREAK —"] * (len(cols) - 2))
#             else:
#                 slot_sub = day_sub[day_sub["Slot"] == s]
#                 slot_map = {
#                     (r["Semester"], r["Division"]): f"{r['Subject']}\n{r['Faculty']}\n{r['Room']}"
#                     for _, r in slot_sub.iterrows()
#                 }
#                 for sem, divs in structure:
#                     for d in divs:
#                         row_vals.append(slot_map.get((sem, d), ""))
#             rows.append(row_vals)

#     return pd.DataFrame(rows, columns=pd.MultiIndex.from_tuples(cols))


# def render_timeshift_page(alloc_df, rooms_df, tt_df, faculty_df=None):
#     st.subheader("Shift Settings & Auto-Generate Master Timetable")

#     c1, c2, c3, c4 = st.columns(4)
#     with c1:
#         shift_choice = st.selectbox("Select Shift", ["Morning (08:00)", "General (09:00)", "Afternoon (12:00)", "Custom"])
#         default_start = {"Morning (08:00)": "08:00", "General (09:00)": "09:00", "Afternoon (12:00)": "12:00", "Custom": "09:30"}[shift_choice]
#         start_time = st.text_input("Start Time (HH:MM, 24h)", value=default_start)
#     with c2:
#         num_slots = st.number_input("Lectures/Day", min_value=2, max_value=10, value=6)
#         slot_mins = st.number_input("Slot Duration (mins)", min_value=30, max_value=120, value=60, step=15)
#     with c3:
#         break_mode = st.radio("Break Mode", ["With Break", "Without Break"])
#         has_break = break_mode == "With Break"
#     with c4:
#         break_after = st.number_input("Break After Slot #", min_value=1, max_value=8, value=3, disabled=not has_break)
#         break_mins = st.number_input("Break Duration (mins)", min_value=10, max_value=60, value=30, step=5, disabled=not has_break)

#     active_slots, display_slots, break_label = build_time_slots(start_time, int(num_slots), int(slot_mins), has_break, int(break_after), int(break_mins))
#     st.caption(f"Generated Time Slots: `{' | '.join(display_slots)}`")

#     if st.button("⚡ Auto-Generate Master Timetable", type="primary"):
#         new_tt, info = generate_timetable(alloc_df, rooms_df, active_slots, faculty_df)
#         if isinstance(info, str):
#             st.error(info)
#         else:
#             save_table("timetable", new_tt, "GENERATE_TT", f"Generated {len(new_tt)} slots | Shift: {shift_choice} | {break_mode}")
#             if info:
#                 st.warning("Some hours could not be placed:\n- " + "\n- ".join(info))
#             else:
#                 st.success(f"Generated {len(new_tt)} clash-free slots and saved to SQLite!")
#             st.rerun()

#     if not tt_df.empty:
#         st.markdown("---")
#         st.markdown("### Filter Master Timetable")
#         f1, f2, f3, f4 = st.columns(4)
#         with f1:
#             sel_sems = st.multiselect("Semester", sorted(tt_df["Semester"].unique()), default=sorted(tt_df["Semester"].unique()))
#         with f2:
#             avail_divs = sorted(tt_df[tt_df["Semester"].isin(sel_sems)]["Division"].unique()) if sel_sems else []
#             sel_divs = st.multiselect("Division", avail_divs, default=avail_divs)
#         with f3:
#             sel_facs = st.multiselect("Faculty (optional)", sorted(tt_df["Faculty"].unique()), default=[])
#         with f4:
#             sel_days = st.multiselect("Days", DAYS, default=DAYS)

#         filtered_tt = tt_df[tt_df["Semester"].isin(sel_sems) & tt_df["Division"].isin(sel_divs)]
#         if sel_facs:
#             filtered_tt = filtered_tt[filtered_tt["Faculty"].isin(sel_facs)]

#         st.markdown("#### One Big Master Table (Semesters → Divisions)")
#         html_table = build_master_html(filtered_tt, display_slots, break_label, sel_days, faculty_df)
#         st.markdown(html_table, unsafe_allow_html=True)

#         # ----------------------------
#         # FULL CRUD SECTION (Auto-syncs SQLite, Logs, Load Tracker & Grid)
#         # ----------------------------
#         st.markdown("---")
#         with st.expander("✏️ Edit Timetable Directly (Add / Update / Delete — Auto-Updates Everywhere)", expanded=False):
#             crud_tab1, crud_tab2, crud_tab3 = st.tabs(["➕ Add Slot", "🔄 Update / Move Slot", "🗑️ Delete Slot"])
#             room_options = sorted(rooms_df["Room"].dropna().astype(str).str.strip().unique().tolist()) if not rooms_df.empty else sorted(tt_df["Room"].dropna().astype(str).str.strip().unique().tolist())

#             # CREATE
#             with crud_tab1:
#                 a1, a2, a3, a4 = st.columns(4)
#                 with a1:
#                     new_day = st.selectbox("Day", DAYS, key="add_day")
#                     new_slot = st.selectbox("Time Slot", active_slots, key="add_slot")
#                 with a2:
#                     new_sem = st.text_input("Semester (e.g. Sem-2)", key="add_sem")
#                     new_div = st.text_input("Division (e.g. A)", key="add_div")
#                 with a3:
#                     new_subj = st.text_input("Subject", key="add_subj")
#                     new_type = st.selectbox("Type", ["Theory", "Lab"], key="add_type")
#                 with a4:
#                     new_fac = st.text_input("Faculty", key="add_fac")
#                     new_room = st.selectbox("Room / Lab", room_options, key="add_room") if room_options else st.text_input("Room / Lab", key="add_room_txt")

#                 if st.button("➕ Add Slot to Timetable", type="primary"):
#                     if not (new_sem and new_div and new_subj and new_fac and new_room):
#                         st.error("Please fill all fields.")
#                     else:
#                         sem_div = f"{new_sem.strip()}-{new_div.strip()}"
#                         clashes = check_clash(tt_df, new_day, new_slot, sem_div, new_fac.strip(), str(new_room).strip())
#                         if clashes:
#                             st.error("Cannot add due to clash:\n- " + "\n- ".join(clashes))
#                         else:
#                             new_row = pd.DataFrame([{
#                                 "Day": new_day, "Slot": new_slot, "Semester": new_sem.strip(),
#                                 "Division": new_div.strip(), "Sem_Div": sem_div, "Subject": new_subj.strip(),
#                                 "Type": new_type, "Faculty": new_fac.strip(), "Room": str(new_room).strip()
#                             }])
#                             updated_tt = pd.concat([tt_df, new_row], ignore_index=True)
#                             save_table("timetable", updated_tt, "CRUD_ADD_SLOT", f"Added {new_day} {new_slot} | {sem_div} | {new_subj} ({new_fac} | {new_room})")
#                             st.success("Slot added! Master Grid, Logs & Load Tracker updated.")
#                             st.rerun()

#             # UPDATE
#             with crud_tab2:
#                 labels = [
#                     f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} ({r['Faculty']} | {r['Room']})"
#                     for i, r in tt_df.iterrows()
#                 ]
#                 chosen = st.selectbox("Select slot to edit:", labels, key="upd_sel")
#                 u_idx = int(chosen.split(":")[0])
#                 urow = tt_df.loc[u_idx]

#                 u1, u2, u3, u4 = st.columns(4)
#                 with u1:
#                     u_day = st.selectbox("Day", DAYS, index=DAYS.index(urow["Day"]) if urow["Day"] in DAYS else 0, key="u_day")
#                     slot_opts = active_slots if urow["Slot"] in active_slots else [urow["Slot"]] + active_slots
#                     u_slot = st.selectbox("Time Slot", slot_opts, index=slot_opts.index(urow["Slot"]), key="u_slot")
#                 with u2:
#                     u_sem = st.text_input("Semester", value=str(urow["Semester"]), key="u_sem")
#                     u_div = st.text_input("Division", value=str(urow["Division"]), key="u_div")
#                 with u3:
#                     u_subj = st.text_input("Subject", value=str(urow["Subject"]), key="u_subj")
#                     u_type = st.selectbox("Type", ["Theory", "Lab"], index=0 if urow["Type"] == "Theory" else 1, key="u_type")
#                 with u4:
#                     u_fac = st.text_input("Faculty", value=str(urow["Faculty"]), key="u_fac")
#                     r_opts = room_options if urow["Room"] in room_options else [urow["Room"]] + room_options
#                     u_room = st.selectbox("Room / Lab", r_opts, index=r_opts.index(urow["Room"]), key="u_room")

#                 if st.button("💾 Save Updated Slot", type="primary"):
#                     u_sem_div = f"{u_sem.strip()}-{u_div.strip()}"
#                     clashes = check_clash(tt_df, u_day, u_slot, u_sem_div, u_fac.strip(), str(u_room).strip(), ignore_idx=u_idx)
#                     if clashes:
#                         st.error("Cannot update due to clash:\n- " + "\n- ".join(clashes))
#                     else:
#                         old_desc = f"{urow['Day']} {urow['Slot']} {urow['Sem_Div']} {urow['Subject']} ({urow['Faculty']} | {urow['Room']})"
#                         tt_df.loc[u_idx] = [u_day, u_slot, u_sem.strip(), u_div.strip(), u_sem_div, u_subj.strip(), u_type, u_fac.strip(), str(u_room).strip()]
#                         new_desc = f"{u_day} {u_slot} {u_sem_div} {u_subj} ({u_fac} | {u_room})"
#                         save_table("timetable", tt_df, "CRUD_UPDATE_SLOT", f"{old_desc} -> {new_desc}")
#                         st.success("Slot updated! Master Grid, Logs & Load Tracker updated.")
#                         st.rerun()

#             # DELETE
#             with crud_tab3:
#                 del_labels = [
#                     f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} ({r['Faculty']} | {r['Room']})"
#                     for i, r in tt_df.iterrows()
#                 ]
#                 del_chosen = st.selectbox("Select slot to delete:", del_labels, key="del_sel")
#                 d_idx = int(del_chosen.split(":")[0])
#                 drow = tt_df.loc[d_idx]
#                 if st.button("🗑️ Delete Selected Slot", type="secondary"):
#                     updated_tt = tt_df.drop(index=d_idx).reset_index(drop=True)
#                     save_table(
#                         "timetable",
#                         updated_tt,
#                         "CRUD_DELETE_SLOT",
#                         f"Deleted {drow['Day']} {drow['Slot']} | {drow['Sem_Div']} | {drow['Subject']} ({drow['Faculty']} | {drow['Room']})",
#                     )
#                     st.success("Slot deleted! Master Grid, Logs & Load Tracker updated.")
#                     st.rerun()

#         st.write("")
#         excel_df = build_master_table_for_excel(filtered_tt, display_slots, break_label, sel_days)
#         buf = io.BytesIO()
#         with pd.ExcelWriter(buf, engine="openpyxl") as writer:
#             excel_df.to_excel(writer, sheet_name="Master_Timetable")
#             filtered_tt.to_excel(writer, index=False, sheet_name="Raw_Schedule")
#         st.download_button(
#             "📥 Download Filtered Master Timetable (Excel)",
#             data=buf.getvalue(),
#             file_name="master_timetable.xlsx",
#             mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
#         )
#     else:
#         st.info("Click **Auto-Generate Master Timetable** above to build your schedule.")

import io
import random
import re
from datetime import datetime, timedelta
import pandas as pd
import streamlit as st
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from db import DAYS, save_table


def build_time_slots(start_hhmm, num_slots, slot_mins, has_break, break_after, break_mins):
    cur_dt = datetime.strptime(start_hhmm, "%H:%M")
    active_slots, display_slots = [], []
    break_label = None

    for i in range(1, num_slots + 1):
        end_dt = cur_dt + timedelta(minutes=slot_mins)
        label = f"{cur_dt.strftime('%I:%M')}-{end_dt.strftime('%I:%M')}"
        active_slots.append(label)
        display_slots.append(label)
        cur_dt = end_dt

        if has_break and i == break_after and i < num_slots:
            b_end = cur_dt + timedelta(minutes=break_mins)
            break_label = f"{cur_dt.strftime('%I:%M')}-{b_end.strftime('%I:%M')} (BREAK)"
            display_slots.append(break_label)
            cur_dt = b_end

    return active_slots, display_slots, break_label


def to_minutes(text):
    """'8:45' or '08:45-09:45' -> minutes of the day. Hours 1-6 are treated as PM."""
    m = re.match(r"\s*(\d{1,2})[:.](\d{2})", str(text))
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    if 1 <= hour <= 6:
        hour += 12
    return hour * 60 + minute


def can_teach(start_time, slot):
    """True if the slot begins at or after the faculty's start time (blank = any time)."""
    arrives = to_minutes(start_time)
    return arrives is None or to_minutes(slot) >= arrives


def generate_timetable(alloc_df, rooms_df, active_slots, faculty_df=None):
    if alloc_df.empty:
        return None, "No allocations found. Upload your Excel sheet or add rows in Dashboard first."
    if rooms_df.empty:
        return None, "No rooms or labs found. Please add them in 'Rooms & Labs' first."

    clean_type = rooms_df["Type"].astype(str).str.strip().str.lower()
    theory_rooms = rooms_df[clean_type == "theory"]["Room"].astype(str).str.strip().tolist()
    lab_rooms = rooms_df[clean_type == "lab"]["Room"].astype(str).str.strip().tolist()
    if not theory_rooms:
        return None, "Please add at least 1 Theory Room in 'Rooms & Labs'."
    if not lab_rooms:
        return None, "Please add at least 1 Lab Room in 'Rooms & Labs'."

    # Map faculty -> arrival time
    fac_start = {}
    if faculty_df is not None and not faculty_df.empty and "Start_Slot" in faculty_df.columns:
        for _, r in faculty_df.iterrows():
            fac_start[str(r["Faculty"]).strip()] = r["Start_Slot"]

    busy_fac, busy_div, busy_room = {}, {}, {}
    sem_slot_type = {}  # (Semester, Day, Slot) -> "Theory" or "Lab"
    schedule, unplaced = [], []

    # Sequential order: fill Day 1 Slot 1 first, then Slot 2, etc. (NO random shuffle)
    all_slots_ordered = [(d, s) for s in active_slots for d in DAYS]

    # Schedule Labs first (harder constraint)
    sorted_df = alloc_df.sort_values(by=["Semester", "Type", "Weekly_Hours"], ascending=[True, True, False])

    for _, row in sorted_df.iterrows():
        sem = str(row["Semester"]).strip()
        div = str(row["Division"]).strip()
        sem_div = f"{sem}-{div}"
        fac = str(row["Faculty"]).strip()
        subj = str(row["Subject"]).strip()
        stype = str(row["Type"]).strip()
        hrs = int(row["Weekly_Hours"])
        room_pool = lab_rooms if stype == "Lab" else theory_rooms

        # Only slots that begin after this faculty arrives
        allowed_slots = [(d, s) for d, s in all_slots_ordered if can_teach(fac_start.get(fac, ""), s)]

        placed = 0
        # Prefer slots already locked to same Type (Theory/Lab) for this Semester, in earliest-first order
        preferred_slots = [ds for ds in allowed_slots if sem_slot_type.get((sem, ds[0], ds[1])) == stype]
        open_slots = [ds for ds in allowed_slots if (sem, ds[0], ds[1]) not in sem_slot_type]

        for d, s in (preferred_slots + open_slots):
            if placed >= hrs:
                break
            key = (d, s)
            sem_key = (sem, d, s)

            existing_type = sem_slot_type.get(sem_key)
            if existing_type is not None and existing_type != stype:
                continue
            if fac in busy_fac.get(key, set()) or sem_div in busy_div.get(key, set()):
                continue
            free_rooms = [rm for rm in room_pool if rm not in busy_room.get(key, set())]
            if not free_rooms:
                continue

            chosen_room = free_rooms[0]
            sem_slot_type[sem_key] = stype
            busy_fac.setdefault(key, set()).add(fac)
            busy_div.setdefault(key, set()).add(sem_div)
            busy_room.setdefault(key, set()).add(chosen_room)

            schedule.append({
                "Day": d,
                "Slot": s,
                "Semester": sem,
                "Division": div,
                "Sem_Div": sem_div,
                "Subject": subj,
                "Type": stype,
                "Faculty": fac,
                "Room": chosen_room,
            })
            placed += 1

        if placed < hrs:
            unplaced.append(f"{sem_div} | {subj} ({fac}): placed {placed}/{hrs} hrs")

    tt_df = pd.DataFrame(schedule)
    if not tt_df.empty:
        day_order = {d: i for i, d in enumerate(DAYS)}
        slot_order = {s: i for i, s in enumerate(active_slots)}
        tt_df["_d"] = tt_df["Day"].map(day_order)
        tt_df["_s"] = tt_df["Slot"].map(slot_order)
        tt_df = tt_df.sort_values(by=["_d", "_s", "Sem_Div"]).drop(columns=["_d", "_s"]).reset_index(drop=True)

    return tt_df, unplaced

def check_clash(tt_df, day, slot, sem_div, fac, room, ignore_idx=None):
    """Returns a list of clash error strings if any exist."""
    df_chk = tt_df.drop(index=ignore_idx) if ignore_idx is not None else tt_df
    same_slot = df_chk[(df_chk["Day"] == day) & (df_chk["Slot"] == slot)]
    clashes = []
    if fac in same_slot["Faculty"].values:
        clashes.append(f"Faculty **{fac}** is already teaching in {day} {slot}.")
    if sem_div in same_slot["Sem_Div"].values:
        clashes.append(f"**{sem_div}** already has a class in {day} {slot}.")
    if room in same_slot["Room"].values:
        clashes.append(f"Room/Lab **{room}** is already occupied in {day} {slot}.")
    return clashes


def get_sem_div_structure(tt_df, alloc_df=None):
    source = alloc_df if (alloc_df is not None and not alloc_df.empty) else tt_df
    if source.empty:
        return []
    pairs = source[["Semester", "Division"]].drop_duplicates().sort_values(by=["Semester", "Division"])
    return [(sem, grp["Division"].tolist()) for sem, grp in pairs.groupby("Semester", sort=True)]


def get_fac_colors(faculty_df):
    colors = {}
    if faculty_df is not None and not faculty_df.empty and "Color" in faculty_df.columns:
        for _, r in faculty_df.iterrows():
            c = str(r["Color"]).strip()
            if re.fullmatch(r"#[0-9a-fA-F]{6}", c):
                colors[str(r["Faculty"]).strip()] = c
    return colors


def get_slot_map(tt_df):
    """(Day, Slot, Division) -> (Subject, Faculty, Room)"""
    return {
        (r["Day"], r["Slot"], r["Division"]): (r["Subject"], r["Faculty"], r["Room"])
        for _, r in tt_df.iterrows()
    }


def build_semester_html(sem_df, display_slots, break_label, selected_days, faculty_df=None):
    """One semester: Days across the top, Divisions under each Day, Time Slots down the side."""
    divs = sorted(sem_df["Division"].unique())
    if not divs or not selected_days:
        return "<p>No data to display.</p>"

    fac_colors = get_fac_colors(faculty_df)
    slot_map = get_slot_map(sem_df)

    css = """
    <style>
        .tt-wrap { overflow: auto; max-height: 680px; border: 2px solid #94a3b8; border-radius: 4px; background: #ffffff; }
        .tt-table { width: max-content; min-width: 100%; border-collapse: separate; border-spacing: 0;
                    font-family: Calibri, Arial, sans-serif; font-size: 12px; }
        .tt-table th, .tt-table td { border-right: 1px solid #cbd5e1; border-bottom: 1px solid #cbd5e1;
                    padding: 5px 8px; text-align: center; vertical-align: middle; }
        .tt-table thead th { position: sticky; top: 0; height: 30px; z-index: 4; background: #1e293b; color: #ffffff; }
        .tt-table thead tr.div-row th { top: 41px; height: 26px; background: #334155; }
        .tt-table .tt-slot, .tt-table .tt-corner { position: sticky; left: 0; min-width: 115px; white-space: nowrap;
                    font-weight: 600; border-right: 2px solid #64748b; }
        .tt-table .tt-slot { background: #f8fafc; color: #334155; z-index: 3; }
        .tt-table thead th.tt-corner { z-index: 6; }
        .tt-table .tt-day-end { border-right: 3px solid #475569; }
        .tt-break td { background: #fef3c7; color: #92400e; font-weight: 700; letter-spacing: 1px; }
        .tt-subj { font-weight: 700; color: #0f172a; }
        .tt-fac { font-weight: 700; color: #1d4ed8; font-size: 11px; }
        .tt-room { color: #475569; font-size: 10.5px; }
    </style>
    """

    html = [css, '<div class="tt-wrap"><table class="tt-table"><thead>']
    html.append('<tr><th rowspan="2" class="tt-corner">Time Slot</th>')
    for day in selected_days:
        html.append(f'<th colspan="{len(divs)}" class="tt-day-end">{day.upper()}</th>')
    html.append('</tr><tr class="div-row">')
    for day in selected_days:
        for i, d in enumerate(divs):
            end = "tt-day-end" if i == len(divs) - 1 else ""
            html.append(f'<th class="{end}">{d}</th>')
    html.append('</tr></thead><tbody>')

    for s in display_slots:
        if break_label and s == break_label:
            html.append(f'<tr class="tt-break"><td class="tt-slot">{s}</td>')
            html.append(f'<td colspan="{len(divs) * len(selected_days)}">— BREAK —</td></tr>')
            continue

        html.append(f'<tr><td class="tt-slot">{s}</td>')
        for day in selected_days:
            for i, d in enumerate(divs):
                end = "tt-day-end" if i == len(divs) - 1 else ""
                val = slot_map.get((day, s, d))
                if val:
                    subj, fac, rm = val
                    html.append(
                        f'<td class="{end}" style="background-color: {fac_colors.get(fac, "#FFFFFF")};">'
                        f'<div class="tt-subj">{subj}</div>'
                        f'<div class="tt-fac">{fac}</div>'
                        f'<div class="tt-room">{rm}</div></td>'
                    )
                else:
                    html.append(f'<td class="{end}"></td>')
        html.append('</tr>')

    html.append('</tbody></table></div>')
    return "".join(html)


def build_excel(tt_df, display_slots, break_label, selected_days, faculty_df=None):
    """Excel file with one tab per Semester."""
    wb = Workbook()
    wb.remove(wb.active)
    fac_colors = get_fac_colors(faculty_df)
    thin = Side(style="thin", color="94A3B8")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def fill(color):
        return PatternFill("solid", fgColor=color.lstrip("#"))

    for sem in sorted(tt_df["Semester"].unique()):
        sem_df = tt_df[tt_df["Semester"] == sem]
        divs = sorted(sem_df["Division"].unique())
        if not selected_days:
            break
        slot_map = get_slot_map(sem_df)
        ws = wb.create_sheet(re.sub(r"[\\/*?:\[\]]", "-", str(sem))[:31])
        last_col = 1 + len(divs) * len(selected_days)

        # Row 1: Semester title, Row 2: Days, Row 3: Divisions
        ws.cell(1, 1, str(sem))
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
        ws.cell(2, 1, "Time Slot")
        ws.merge_cells("A2:A3")
        col = 2
        for day in selected_days:
            ws.cell(2, col, day.upper())
            ws.merge_cells(start_row=2, start_column=col, end_row=2, end_column=col + len(divs) - 1)
            for i, d in enumerate(divs):
                ws.cell(3, col + i, d)
            col += len(divs)

        # Row 4 onwards: Time Slots
        for row, s in enumerate(display_slots, start=4):
            ws.cell(row, 1, s)
            if break_label and s == break_label:
                ws.cell(row, 2, "— BREAK —")
                ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=last_col)
                ws.cell(row, 2).fill = fill("#FEF3C7")
                continue
            ws.row_dimensions[row].height = 48
            col = 2
            for day in selected_days:
                for d in divs:
                    val = slot_map.get((day, s, d))
                    if val:
                        subj, fac, rm = val
                        cell = ws.cell(row, col, f"{subj}\n{fac}\n{rm}")
                        if fac in fac_colors:
                            cell.fill = fill(fac_colors[fac])
                    col += 1

        for cells in ws.iter_rows(min_row=1, max_row=3 + len(display_slots), max_col=last_col):
            for cell in cells:
                cell.border = border
                cell.alignment = center
                if cell.row <= 3 or cell.column == 1:
                    cell.font = Font(bold=True)
        ws.column_dimensions["A"].width = 24
        for c in range(2, last_col + 1):
            ws.column_dimensions[get_column_letter(c)].width = 14
        ws.freeze_panes = "B4"

    raw = wb.create_sheet("Raw_Schedule")
    raw.append(list(tt_df.columns))
    for r in tt_df.itertuples(index=False):
        raw.append(list(r))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_timeshift_page(alloc_df, rooms_df, tt_df, faculty_df=None):
    st.subheader("Shift Settings & Auto-Generate Master Timetable")

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        shift_choice = st.selectbox("Select Shift", ["Morning (08:00)", "General (09:00)", "Afternoon (12:00)", "Custom"])
        default_start = {"Morning (08:00)": "08:00", "General (09:00)": "09:00", "Afternoon (12:00)": "12:00", "Custom": "09:30"}[shift_choice]
        start_time = st.text_input("Start Time (HH:MM, 24h)", value=default_start)
    with c2:
        num_slots = st.number_input("Lectures/Day", min_value=2, max_value=10, value=6)
        slot_mins = st.number_input("Slot Duration (mins)", min_value=30, max_value=120, value=60, step=15)
    with c3:
        break_mode = st.radio("Break Mode", ["With Break", "Without Break"])
        has_break = break_mode == "With Break"
    with c4:
        break_after = st.number_input("Break After Slot #", min_value=1, max_value=8, value=3, disabled=not has_break)
        break_mins = st.number_input("Break Duration (mins)", min_value=10, max_value=60, value=30, step=5, disabled=not has_break)

    active_slots, display_slots, break_label = build_time_slots(start_time, int(num_slots), int(slot_mins), has_break, int(break_after), int(break_mins))
    st.caption(f"Generated Time Slots: `{' | '.join(display_slots)}`")

    if st.button(":material/bolt: Auto-Generate Master Timetable", type="primary"):
        new_tt, info = generate_timetable(alloc_df, rooms_df, active_slots, faculty_df)
        if isinstance(info, str):
            st.error(info)
        else:
            save_table("timetable", new_tt, "GENERATE_TT", f"Generated {len(new_tt)} slots | Shift: {shift_choice} | {break_mode}")
            if info:
                st.warning("Some hours could not be placed:\n- " + "\n- ".join(info))
            else:
                st.success(f"Generated {len(new_tt)} clash-free slots and saved to SQLite!")
            st.rerun()

    if not tt_df.empty:
        st.markdown("---")
        st.markdown("### Filter Master Timetable")
        f1, f2, f3, f4 = st.columns(4)
        with f1:
            sel_sems = st.multiselect("Semester", sorted(tt_df["Semester"].unique()), default=sorted(tt_df["Semester"].unique()))
        with f2:
            avail_divs = sorted(tt_df[tt_df["Semester"].isin(sel_sems)]["Division"].unique()) if sel_sems else []
            sel_divs = st.multiselect("Division", avail_divs, default=avail_divs)
        with f3:
            sel_facs = st.multiselect("Faculty (optional)", sorted(tt_df["Faculty"].unique()), default=[])
        with f4:
            sel_days = st.multiselect("Days", DAYS, default=DAYS)

        filtered_tt = tt_df[tt_df["Semester"].isin(sel_sems) & tt_df["Division"].isin(sel_divs)]
        if sel_facs:
            filtered_tt = filtered_tt[filtered_tt["Faculty"].isin(sel_facs)]

        st.markdown("#### Semester-wise Timetable")
        from grid import render_grid  # imported here because grid.py imports this file
        render_grid(tt_df, alloc_df, rooms_df, faculty_df, display_slots, break_label,
                    sel_sems, sel_divs, sel_days, sel_facs)

        # ----------------------------
        # FULL CRUD SECTION (Auto-syncs SQLite, Logs, Load Tracker & Grid)
        # ----------------------------
        st.markdown("---")
        with st.expander("✏️ Edit Timetable Directly (Add / Update / Delete — Auto-Updates Everywhere)", expanded=False):
            crud_tab1, crud_tab2, crud_tab3 = st.tabs(["➕ Add Slot", "🔄 Update / Move Slot", "🗑️ Delete Slot"])
            room_options = sorted(rooms_df["Room"].dropna().astype(str).str.strip().unique().tolist()) if not rooms_df.empty else sorted(tt_df["Room"].dropna().astype(str).str.strip().unique().tolist())

            # CREATE
            with crud_tab1:
                a1, a2, a3, a4 = st.columns(4)
                with a1:
                    new_day = st.selectbox("Day", DAYS, key="add_day")
                    new_slot = st.selectbox("Time Slot", active_slots, key="add_slot")
                with a2:
                    new_sem = st.text_input("Semester (e.g. Sem-2)", key="add_sem")
                    new_div = st.text_input("Division (e.g. A)", key="add_div")
                with a3:
                    new_subj = st.text_input("Subject", key="add_subj")
                    new_type = st.selectbox("Type", ["Theory", "Lab"], key="add_type")
                with a4:
                    new_fac = st.text_input("Faculty", key="add_fac")
                    new_room = st.selectbox("Room / Lab", room_options, key="add_room") if room_options else st.text_input("Room / Lab", key="add_room_txt")

                if st.button("➕ Add Slot to Timetable", type="primary"):
                    if not (new_sem and new_div and new_subj and new_fac and new_room):
                        st.error("Please fill all fields.")
                    else:
                        sem_div = f"{new_sem.strip()}-{new_div.strip()}"
                        clashes = check_clash(tt_df, new_day, new_slot, sem_div, new_fac.strip(), str(new_room).strip())
                        if clashes:
                            st.error("Cannot add due to clash:\n- " + "\n- ".join(clashes))
                        else:
                            new_row = pd.DataFrame([{
                                "Day": new_day, "Slot": new_slot, "Semester": new_sem.strip(),
                                "Division": new_div.strip(), "Sem_Div": sem_div, "Subject": new_subj.strip(),
                                "Type": new_type, "Faculty": new_fac.strip(), "Room": str(new_room).strip()
                            }])
                            updated_tt = pd.concat([tt_df, new_row], ignore_index=True)
                            save_table("timetable", updated_tt, "CRUD_ADD_SLOT", f"Added {new_day} {new_slot} | {sem_div} | {new_subj} ({new_fac} | {new_room})")
                            st.success("Slot added! Master Grid, Logs & Load Tracker updated.")
                            st.rerun()

            # UPDATE
            with crud_tab2:
                labels = [
                    f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} ({r['Faculty']} | {r['Room']})"
                    for i, r in tt_df.iterrows()
                ]
                chosen = st.selectbox("Select slot to edit:", labels, key="upd_sel")
                u_idx = int(chosen.split(":")[0])
                urow = tt_df.loc[u_idx]

                u1, u2, u3, u4 = st.columns(4)
                with u1:
                    u_day = st.selectbox("Day", DAYS, index=DAYS.index(urow["Day"]) if urow["Day"] in DAYS else 0, key="u_day")
                    slot_opts = active_slots if urow["Slot"] in active_slots else [urow["Slot"]] + active_slots
                    u_slot = st.selectbox("Time Slot", slot_opts, index=slot_opts.index(urow["Slot"]), key="u_slot")
                with u2:
                    u_sem = st.text_input("Semester", value=str(urow["Semester"]), key="u_sem")
                    u_div = st.text_input("Division", value=str(urow["Division"]), key="u_div")
                with u3:
                    u_subj = st.text_input("Subject", value=str(urow["Subject"]), key="u_subj")
                    u_type = st.selectbox("Type", ["Theory", "Lab"], index=0 if urow["Type"] == "Theory" else 1, key="u_type")
                with u4:
                    u_fac = st.text_input("Faculty", value=str(urow["Faculty"]), key="u_fac")
                    r_opts = room_options if urow["Room"] in room_options else [urow["Room"]] + room_options
                    u_room = st.selectbox("Room / Lab", r_opts, index=r_opts.index(urow["Room"]), key="u_room")

                if st.button("💾 Save Updated Slot", type="primary"):
                    u_sem_div = f"{u_sem.strip()}-{u_div.strip()}"
                    clashes = check_clash(tt_df, u_day, u_slot, u_sem_div, u_fac.strip(), str(u_room).strip(), ignore_idx=u_idx)
                    if clashes:
                        st.error("Cannot update due to clash:\n- " + "\n- ".join(clashes))
                    else:
                        old_desc = f"{urow['Day']} {urow['Slot']} {urow['Sem_Div']} {urow['Subject']} ({urow['Faculty']} | {urow['Room']})"
                        tt_df.loc[u_idx] = [u_day, u_slot, u_sem.strip(), u_div.strip(), u_sem_div, u_subj.strip(), u_type, u_fac.strip(), str(u_room).strip()]
                        new_desc = f"{u_day} {u_slot} {u_sem_div} {u_subj} ({u_fac} | {u_room})"
                        save_table("timetable", tt_df, "CRUD_UPDATE_SLOT", f"{old_desc} -> {new_desc}")
                        st.success("Slot updated! Master Grid, Logs & Load Tracker updated.")
                        st.rerun()

            # DELETE
            with crud_tab3:
                del_labels = [
                    f"{i}: {r['Day']} | {r['Slot']} | {r['Sem_Div']} | {r['Subject']} ({r['Faculty']} | {r['Room']})"
                    for i, r in tt_df.iterrows()
                ]
                del_chosen = st.selectbox("Select slot to delete:", del_labels, key="del_sel")
                d_idx = int(del_chosen.split(":")[0])
                drow = tt_df.loc[d_idx]
                if st.button("🗑️ Delete Selected Slot", type="secondary"):
                    updated_tt = tt_df.drop(index=d_idx).reset_index(drop=True)
                    save_table(
                        "timetable",
                        updated_tt,
                        "CRUD_DELETE_SLOT",
                        f"Deleted {drow['Day']} {drow['Slot']} | {drow['Sem_Div']} | {drow['Subject']} ({drow['Faculty']} | {drow['Room']})",
                    )
                    st.success("Slot deleted! Master Grid, Logs & Load Tracker updated.")
                    st.rerun()

        st.write("")
        excel_bytes = build_excel(filtered_tt, display_slots, break_label, sel_days, faculty_df)
        st.download_button(
            "📥 Download Filtered Master Timetable (Excel)",
            data=excel_bytes,
            file_name="master_timetable.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        st.info("Click **Auto-Generate Master Timetable** above to build your schedule.")