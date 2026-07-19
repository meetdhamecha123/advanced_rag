"""Google Drive API Client."""
import base64
import httpx
DRIVE_API = "https://www.googleapis.com/drive/v3"

# Google-native files (Docs/Sheets/Slides) have no direct bytes — they must be
# exported. Map each native MIME type to (export_mime, file_extension).
_GOOGLE_EXPORT = {
    "application/vnd.google-apps.document": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.drawing": ("image/png", ".png"),
}

class DriveClient:
    def __init__(self, access_token):
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def _list_paginated(self, q, max_results):
        """Fetch up to max_results files for a Drive query, following
        nextPageToken across pages (Drive returns ≤100/page). Without this the
        result is silently capped at a single page, so "all files" truncates."""
        files = []
        page_token = ""
        async with httpx.AsyncClient(timeout=30.0) as c:
            while True:
                params = {
                    "q": q,
                    "pageSize": 100,
                    "orderBy": "modifiedTime desc",
                    "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime,webViewLink)",
                }
                if page_token:
                    params["pageToken"] = page_token
                resp = await c.get(f"{DRIVE_API}/files", headers=self._headers, params=params)
                resp.raise_for_status()
                data = resp.json()
                files.extend(data.get("files", []))
                page_token = data.get("nextPageToken", "")
                if not page_token or len(files) >= max_results:
                    break
        return files[:max_results]

    async def list_files(self, query="", max_results=1000, folder_id=""):
        q_parts = []
        if query:
            # Only wrap in 'name contains' if it looks like a simple search term
            # (not a Drive API query like 'modifiedTime > ...' or 'mimeType = ...')
            if any(op in query for op in ['>', '<', '=', 'contains', 'in ']):
                q_parts.append(query)
            else:
                q_parts.append(f"name contains '{query}'")
        if folder_id: q_parts.append(f"'{folder_id}' in parents")
        q_parts.append("trashed = false")
        return await self._list_paginated(" and ".join(q_parts), max_results)

    async def search_files(self, query, max_results=1000):
        # If the caller handed us a raw Drive query (e.g. "name = '...'" or
        # "mimeType = '...'"), use it as-is. Wrapping it in `fullText contains`
        # would nest quotes and produce a malformed 400 query.
        if any(op in query for op in ['>', '<', '=', 'contains', ' in ']):
            q = f"{query} and trashed = false"
        else:
            q = f"fullText contains '{query}' and trashed = false"
        return await self._list_paginated(q, max_results)

    async def get_file_metadata(self, file_id):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{DRIVE_API}/files/{file_id}", headers=self._headers, params={"fields": "id,name,mimeType,size,modifiedTime,webViewLink,parents"})
            resp.raise_for_status()
            return resp.json()

    async def download_file(self, file_id):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{DRIVE_API}/files/{file_id}", headers=self._headers, params={"alt": "media"})
            resp.raise_for_status()
            return resp.text[:10000]

    async def download_file_bytes(self, file_id):
        """Download a file's raw bytes (base64-encoded) plus metadata.

        Unlike download_file() (which returns a truncated text preview), this
        preserves binary content intact so it can be attached to an email.
        Google-native files are exported to a downloadable format.

        Returns: {"file_id", "filename", "mime_type", "size", "content_base64"}
        """
        meta = await self.get_file_metadata(file_id)
        name = meta.get("name", "file")
        mime = meta.get("mimeType", "application/octet-stream")
        async with httpx.AsyncClient(timeout=120.0) as c:
            if mime.startswith("application/vnd.google-apps"):
                export_mime, ext = _GOOGLE_EXPORT.get(mime, ("application/pdf", ".pdf"))
                resp = await c.get(f"{DRIVE_API}/files/{file_id}/export",
                                   headers=self._headers, params={"mimeType": export_mime})
                resp.raise_for_status()
                content, out_mime = resp.content, export_mime
                if not name.lower().endswith(ext):
                    name = f"{name}{ext}"
            else:
                resp = await c.get(f"{DRIVE_API}/files/{file_id}",
                                   headers=self._headers, params={"alt": "media"})
                resp.raise_for_status()
                content, out_mime = resp.content, mime
        return {
            "file_id": file_id,
            "filename": name,
            "mime_type": out_mime,
            "size": len(content),
            "content_base64": base64.b64encode(content).decode(),
        }

    async def find_file_by_name(self, name):
        """Resolve a human-supplied file name to a Drive file (best match).

        Tries a name-contains lookup first, then full-text search as a fallback.
        Returns the first matching file dict, or None.
        """
        files = await self.list_files(query=name, max_results=5)
        if not files:
            files = await self.search_files(name, max_results=5)
        return files[0] if files else None

    async def resolve_folder_id(self, folder_name):
        """Best-match a folder NAME → its Drive id (so 'save to Finance folder' works). '' if none."""
        if not folder_name:
            return ""
        safe = folder_name.replace("'", "\\'")
        q = (f"mimeType = 'application/vnd.google-apps.folder' and name contains '{safe}' "
             "and trashed = false")
        files = await self._list_paginated(q, 5)
        return files[0]["id"] if files else ""

    async def upload_file_bytes(self, content_bytes, filename,
                                mime_type="application/octet-stream", parent_id=""):
        """Upload NEW file bytes to Drive via a multipart/related request (metadata + media).

        Requires the drive / drive.file WRITE scope. Returns the created file's metadata
        (id, name, mimeType, size, webViewLink) so the caller can link to it.
        """
        import json
        import uuid
        meta = {"name": filename}
        if parent_id:
            meta["parents"] = [parent_id]
        boundary = f"----driveboundary{uuid.uuid4().hex}"
        body = (
            f"--{boundary}\r\n"
            "Content-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(meta)}\r\n"
            f"--{boundary}\r\n"
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8") + content_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
        headers = {**self._headers, "Content-Type": f"multipart/related; boundary={boundary}"}
        async with httpx.AsyncClient(timeout=120.0) as c:
            resp = await c.post(
                "https://www.googleapis.com/upload/drive/v3/files",
                headers=headers,
                params={"uploadType": "multipart", "fields": "id,name,mimeType,size,webViewLink"},
                content=body,
            )
            resp.raise_for_status()
            return resp.json()

    async def create_folder(self, name, parent_id=""):
        meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent_id: meta["parents"] = [parent_id]
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{DRIVE_API}/files", headers=self._headers, json=meta)
            resp.raise_for_status()
            return resp.json()

    async def share_file(self, file_id, email, role="reader"):
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{DRIVE_API}/files/{file_id}/permissions", headers=self._headers, json={"type": "user", "role": role, "emailAddress": email})
            resp.raise_for_status()
            return resp.json()

    async def delete_file(self, file_id):
        async with httpx.AsyncClient() as c:
            resp = await c.delete(f"{DRIVE_API}/files/{file_id}", headers=self._headers)
            return resp.status_code == 204

    async def copy_file(self, file_id, new_name=""):
        body = {}
        if new_name: body["name"] = new_name
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{DRIVE_API}/files/{file_id}/copy", headers=self._headers, json=body)
            resp.raise_for_status()
            return resp.json()
