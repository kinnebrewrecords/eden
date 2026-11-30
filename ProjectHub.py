"""Supabase-backed, project-scoped collaboration for managers and foremen."""

from pathlib import Path
from uuid import uuid4


BUCKET_NAME = "eden-project-hub-files"
ALLOWED_UPLOADS = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def _rows(response):
    return getattr(response, "data", None) or []


def list_project_hubs(store):
    response = (
        store.client.table("eden_project_hubs")
        .select("id, owner_user_id, project_name, created_at")
        .order("created_at", desc=True)
        .execute()
    )
    return _rows(response)


def ensure_project_hub(store, project, owner_user_id):
    project_id = project.get("id")
    if not project_id:
        raise ValueError("This project needs a saved project ID before sharing.")

    response = (
        store.client.table("eden_project_hubs")
        .select("id, owner_user_id, project_name, created_at")
        .eq("id", project_id)
        .limit(1)
        .execute()
    )
    existing = _rows(response)

    if existing:
        hub = existing[0]
        if hub.get("owner_user_id") != owner_user_id:
            raise PermissionError(
                "This project hub belongs to another Eden account."
            )
        if hub.get("project_name") != project.get("name"):
            store.client.table("eden_project_hubs").update(
                {"project_name": project.get("name", "Project")}
            ).eq("id", project_id).execute()
            hub["project_name"] = project.get("name", "Project")
        return hub

    response = store.client.table("eden_project_hubs").insert(
        {
            "id": project_id,
            "owner_user_id": owner_user_id,
            "project_name": project.get("name", "Project"),
        }
    ).execute()
    created = _rows(response)
    if created:
        return created[0]

    return {
        "id": project_id,
        "owner_user_id": owner_user_id,
        "project_name": project.get("name", "Project"),
    }


def create_foreman_invitation(store, project_id, invited_email, invited_by):
    email = invited_email.strip().lower()
    if not email or "@" not in email:
        raise ValueError("Enter the foreman's email address.")

    response = store.client.table("eden_project_hub_invitations").insert(
        {
            "project_id": project_id,
            "invited_email": email,
            "invited_by": invited_by,
        }
    ).execute()
    invitations = _rows(response)
    return invitations[0] if invitations else {"invited_email": email}


def list_project_invitations(store, project_id=None):
    query = store.client.table("eden_project_hub_invitations").select(
        "id, project_id, invited_email, invited_by, created_at, accepted_at"
    )
    if project_id:
        query = query.eq("project_id", project_id)
    response = query.order("created_at", desc=True).execute()
    return _rows(response)


def accept_project_invitation(store, invitation_id):
    return store.client.rpc(
        "accept_eden_project_hub_invitation",
        {"p_invitation_id": invitation_id},
    ).execute()


def list_messages(store, project_id, limit=200):
    response = (
        store.client.table("eden_project_hub_messages")
        .select("id, project_id, sender_user_id, message, created_at")
        .eq("project_id", project_id)
        .order("created_at", desc=False)
        .limit(limit)
        .execute()
    )
    return _rows(response)


def post_message(store, project_id, sender_user_id, message):
    text = str(message).strip()
    if not text:
        raise ValueError("Write a message before sending.")
    if len(text) > 4000:
        raise ValueError("Messages must be 4,000 characters or fewer.")

    response = store.client.table("eden_project_hub_messages").insert(
        {
            "project_id": project_id,
            "sender_user_id": sender_user_id,
            "message": text,
        }
    ).execute()
    messages = _rows(response)
    return messages[0] if messages else None


def list_daily_logs(store, project_id, limit=100):
    response = (
        store.client.table("eden_project_hub_daily_logs")
        .select(
            "id, project_id, author_user_id, log_date, work_completed, "
            "details, created_at"
        )
        .eq("project_id", project_id)
        .order("log_date", desc=True)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return _rows(response)


def create_daily_log(
    store,
    project_id,
    author_user_id,
    log_date,
    work_completed,
    details,
):
    work = str(work_completed).strip()
    if not work:
        raise ValueError("Describe the work completed before saving.")

    response = store.client.table("eden_project_hub_daily_logs").insert(
        {
            "project_id": project_id,
            "author_user_id": author_user_id,
            "log_date": str(log_date),
            "work_completed": work,
            "details": details or {},
        }
    ).execute()
    logs = _rows(response)
    return logs[0] if logs else None


def list_files(store, project_id, kind=None, daily_log_id=None):
    query = store.client.table("eden_project_hub_files").select(
        "id, project_id, daily_log_id, uploaded_by, kind, original_name, "
        "storage_path, content_type, size_bytes, created_at"
    ).eq("project_id", project_id)
    if kind:
        query = query.eq("kind", kind)
    if daily_log_id:
        query = query.eq("daily_log_id", daily_log_id)
    response = query.order("created_at", desc=True).execute()
    return _rows(response)


def upload_project_file(
    store,
    project_id,
    uploader_user_id,
    uploaded_file,
    kind,
    daily_log_id=None,
):
    original_name = Path(uploaded_file.name).name
    suffix = Path(original_name).suffix.lower()
    content_type = ALLOWED_UPLOADS.get(suffix)
    if not content_type:
        raise ValueError("Upload a PDF, JPG, PNG, or WEBP file.")

    data = uploaded_file.getvalue()
    if not data:
        raise ValueError("The selected file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("Files must be 100 MB or smaller.")
    if kind not in {"blueprint", "daily_log"}:
        raise ValueError("Choose a supported project file category.")

    file_id = str(uuid4())
    storage_path = f"{project_id}/{file_id}/{original_name}"
    store.client.storage.from_(BUCKET_NAME).upload(
        storage_path,
        data,
        file_options={
            "content-type": content_type,
            "upsert": "false",
        },
    )

    metadata = {
        "id": file_id,
        "project_id": project_id,
        "daily_log_id": daily_log_id,
        "uploaded_by": uploader_user_id,
        "kind": kind,
        "original_name": original_name,
        "storage_path": storage_path,
        "content_type": content_type,
        "size_bytes": len(data),
    }
    response = store.client.table("eden_project_hub_files").insert(
        metadata
    ).execute()
    files = _rows(response)
    return files[0] if files else metadata


def create_file_link(store, storage_path, expires_in=3600):
    response = store.client.storage.from_(BUCKET_NAME).create_signed_url(
        storage_path,
        expires_in,
    )
    return response.get("signedURL") or response.get("signedUrl")
