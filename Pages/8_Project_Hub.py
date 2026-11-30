from datetime import date

import streamlit as st

from AuthGate import require_eden_login
from EdenAuth import current_user, get_authenticated_workspace_store
from EdenTheme import apply_eden_theme
from ProjectHub import (
    accept_project_invitation,
    create_daily_log,
    create_file_link,
    create_foreman_invitation,
    ensure_project_hub,
    list_daily_logs,
    list_files,
    list_messages,
    list_project_hubs,
    list_project_invitations,
    post_message,
    upload_project_file,
)
from ProjectManager import ProjectManager


st.set_page_config(page_title="Project Hub", layout="wide")
apply_eden_theme()
require_eden_login()

store, user = get_authenticated_workspace_store()
if not store or not user:
    st.error("Your Eden session expired. Please sign in again.")
    st.stop()

st.title("Project Hub")
st.caption("Shared project files, manager and foreman messages, and daily logs.")

projects = ProjectManager()
active_project = projects.get_active_project()

try:
    invitations = list_project_invitations(store)
    hubs = list_project_hubs(store)
except Exception as error:
    st.error("Could not load shared projects. Confirm the Project Hub SQL setup is installed in Supabase.")
    st.exception(error)
    st.stop()

pending = [
    item for item in invitations
    if not item.get("accepted_at")
    and item.get("invited_email", "").lower() == user.get("email", "").lower()
]
if pending:
    st.subheader("Project invitations")
    for invitation in pending:
        st.write(f"Invitation to project `{invitation['project_id']}`")
        if st.button("Accept invitation", key=f"accept_{invitation['id']}"):
            accept_project_invitation(store, invitation["id"])
            st.success("Invitation accepted. The shared project is now available.")
            st.rerun()

if active_project:
    try:
        ensure_project_hub(store, active_project, user["user_id"])
        hubs = list_project_hubs(store)
    except Exception as error:
        st.error(f"Could not open this project for sharing: {error}")

if not hubs:
    st.info("Open a project on the Dashboard to create its shared hub, or accept a project invitation above.")
    st.stop()

hub_options = {f"{hub['project_name']} · {hub['id'][:8]}": hub for hub in hubs}
selected_label = st.selectbox("Shared project", list(hub_options))
hub = hub_options[selected_label]
project_id = hub["id"]
is_owner = hub.get("owner_user_id") == user["user_id"]

if is_owner:
    with st.expander("Invite a foreman"):
        with st.form(f"invite_form_{project_id}"):
            invite_email = st.text_input("Foreman's Eden account email")
            submitted = st.form_submit_button("Send project invitation")
        if submitted:
            try:
                create_foreman_invitation(store, project_id, invite_email, user["user_id"])
                st.success("Invitation created. Ask the foreman to sign in to Eden and accept it in Project Hub.")
                st.rerun()
            except Exception as error:
                st.error(f"Could not create invitation: {error}")

messages_tab, blueprint_tab, log_tab = st.tabs(["Messages", "Blueprints", "Shared Daily Logs"])

with messages_tab:
    st.subheader("Project messages")
    for message in list_messages(store, project_id):
        st.markdown(f"**{message['created_at'][:16].replace('T', ' ')}** · {message['sender_user_id'][:8]}")
        st.write(message["message"])
        st.divider()
    with st.form(f"message_form_{project_id}", clear_on_submit=True):
        body = st.text_area("Message", max_chars=4000, placeholder="Share a project update or question…")
        send = st.form_submit_button("Send message")
    if send:
        try:
            post_message(store, project_id, user["user_id"], body)
            st.rerun()
        except Exception as error:
            st.error(str(error))

with blueprint_tab:
    st.subheader("Project blueprints and uploads")
    with st.form(f"blueprint_upload_{project_id}"):
        upload = st.file_uploader("Upload blueprint or project document", type=["pdf", "jpg", "jpeg", "png", "webp"])
        save_upload = st.form_submit_button("Upload file")
    if save_upload:
        try:
            if upload is None:
                st.error("Choose a file first.")
            else:
                upload_project_file(store, project_id, user["user_id"], upload, "blueprint")
                st.success("File uploaded to this project.")
                st.rerun()
        except Exception as error:
            st.error(f"Upload failed: {error}")
    for file in list_files(store, project_id, kind="blueprint"):
        try:
            link = create_file_link(store, file["storage_path"])
            st.link_button(f"{file['original_name']} · {file['size_bytes'] // 1024} KB", link)
        except Exception as error:
            st.warning(f"Could not open {file['original_name']}: {error}")

with log_tab:
    st.subheader("Shared Daily Logs")
    with st.form(f"shared_log_form_{project_id}", clear_on_submit=True):
        log_date = st.date_input("Log date", value=date.today())
        work = st.text_area("Work completed", placeholder="Describe today's work…")
        details = st.text_area("Notes, conditions, issues, or tomorrow's plan (optional)")
        photos = st.file_uploader("Attach field photos or documents", type=["pdf", "jpg", "jpeg", "png", "webp"], accept_multiple_files=True)
        save_log = st.form_submit_button("Save shared daily log")
    if save_log:
        try:
            log = create_daily_log(store, project_id, user["user_id"], log_date, work, {"notes": details})
            if log:
                for photo in photos or []:
                    upload_project_file(store, project_id, user["user_id"], photo, "daily_log", log["id"])
                st.success("Shared daily log saved.")
                st.rerun()
        except Exception as error:
            st.error(f"Could not save the daily log: {error}")
    for log in list_daily_logs(store, project_id):
        with st.expander(f"{log['log_date']} · {log['work_completed'][:80]}"):
            st.write(log["work_completed"])
            for key, value in (log.get("details") or {}).items():
                if value:
                    st.caption(key.replace("_", " ").title())
                    st.write(value)
            for file in list_files(store, project_id, kind="daily_log", daily_log_id=log["id"]):
                try:
                    st.link_button(file["original_name"], create_file_link(store, file["storage_path"]))
                except Exception as error:
                    st.warning(f"Could not open {file['original_name']}: {error}")
