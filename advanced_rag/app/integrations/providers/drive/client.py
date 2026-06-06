"""Google Drive API Client."""
import httpx
DRIVE_API = "https://www.googleapis.com/drive/v3"

class DriveClient:
    def __init__(self, access_token):
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def list_files(self, query="", max_results=20, folder_id=""):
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
        async with httpx.AsyncClient(timeout=30.0) as c:
            resp = await c.get(f"{DRIVE_API}/files", headers=self._headers, params={
                "q": " and ".join(q_parts),
                "pageSize": max_results,
                "orderBy": "modifiedTime desc",
                "fields": "files(id,name,mimeType,size,modifiedTime,webViewLink)",
            })
            resp.raise_for_status()
            return resp.json().get("files", [])

    async def search_files(self, query, max_results=20):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{DRIVE_API}/files", headers=self._headers, params={"q": f"fullText contains '{query}' and trashed = false", "pageSize": max_results, "fields": "files(id,name,mimeType,size,modifiedTime,webViewLink)"})
            resp.raise_for_status()
            return resp.json().get("files", [])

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
