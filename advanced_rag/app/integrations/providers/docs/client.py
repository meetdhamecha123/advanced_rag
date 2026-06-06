"""Google Docs API Client."""
import httpx
DOCS_API = "https://docs.googleapis.com/v1/documents"

class DocsClient:
    def __init__(self, access_token):
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def get_document(self, document_id):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{DOCS_API}/{document_id}", headers=self._headers)
            resp.raise_for_status()
            data = resp.json()
            return {"documentId": data["documentId"], "title": data.get("title",""), "body": self._extract_text(data)}

    def _extract_text(self, doc):
        parts = []
        for el in doc.get("body",{}).get("content",[]):
            if "paragraph" in el:
                for e in el["paragraph"].get("elements",[]):
                    if "textRun" in e: parts.append(e["textRun"].get("content",""))
        return "".join(parts)

    async def get_document_metadata(self, document_id):
        """Get document metadata (title, ID) without body text."""
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{DOCS_API}/{document_id}", headers=self._headers)
            resp.raise_for_status()
            data = resp.json()
            return {"documentId": data["documentId"], "title": data.get("title",""), "revisionId": data.get("revisionId",""), "suggestionsViewMode": data.get("suggestionsViewMode","")}

    async def create_document(self, title):
        async with httpx.AsyncClient() as c:
            resp = await c.post(DOCS_API, headers=self._headers, json={"title": title})
            resp.raise_for_status()
            return resp.json()

    async def insert_text(self, document_id, text, index=1):
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{DOCS_API}/{document_id}:batchUpdate", headers=self._headers, json={"requests": [{"insertText": {"location": {"index": index}, "text": text}}]})
            resp.raise_for_status()
            return resp.json()

    async def replace_text(self, document_id, find, replace):
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{DOCS_API}/{document_id}:batchUpdate", headers=self._headers, json={"requests": [{"replaceAllText": {"containsText": {"text": find, "matchCase": True}, "replaceText": replace}}]})
            resp.raise_for_status()
            return resp.json()
