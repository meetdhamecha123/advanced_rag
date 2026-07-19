"""Gmail API Client."""
import base64
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
import httpx

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"

class GmailClient:
    def __init__(self, access_token):
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def search_emails(self, query, max_results=10):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{GMAIL_API}/messages", headers=self._headers, params={"q": query, "maxResults": max_results})
            resp.raise_for_status()
            msgs = resp.json().get("messages", [])
            results = []
            for m in msgs[:max_results]:
                d = await self._get_message(c, m["id"])
                if d: results.append(d)
            return results

    async def _get_message(self, client, message_id):
        resp = await client.get(f"{GMAIL_API}/messages/{message_id}", headers=self._headers, params={"format": "metadata", "metadataHeaders": ["From","To","Subject","Date"]})
        if resp.status_code != 200: return None
        data = resp.json()
        hdrs = {h["name"]: h["value"] for h in data.get("payload",{}).get("headers",[])}
        return {"id": data["id"], "threadId": data.get("threadId",""), "snippet": data.get("snippet",""), "from": hdrs.get("From",""), "to": hdrs.get("To",""), "subject": hdrs.get("Subject",""), "date": hdrs.get("Date",""), "labelIds": data.get("labelIds",[])}

    async def get_email(self, message_id):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{GMAIL_API}/messages/{message_id}", headers=self._headers, params={"format": "full"})
            resp.raise_for_status()
            data = resp.json()
            hdrs = {h["name"]: h["value"] for h in data.get("payload",{}).get("headers",[])}
            return {"id": data["id"], "threadId": data.get("threadId",""), "from": hdrs.get("From",""), "to": hdrs.get("To",""), "subject": hdrs.get("Subject",""), "date": hdrs.get("Date",""), "body": self._extract_body(data.get("payload",{})), "labelIds": data.get("labelIds",[])}

    def _extract_body(self, payload):
        if payload.get("body",{}).get("data"):
            return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", errors="replace")
        for part in payload.get("parts",[]):
            if part.get("mimeType") == "text/plain" and part.get("body",{}).get("data"):
                return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="replace")
        return ""

    async def get_thread(self, thread_id):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{GMAIL_API}/threads/{thread_id}", headers=self._headers, params={"format": "metadata", "metadataHeaders": ["From","To","Subject","Date"]})
            resp.raise_for_status()
            data = resp.json()
            return {"threadId": thread_id, "messages": [{"id": m["id"], "snippet": m.get("snippet",""), "from": {h["name"]:h["value"] for h in m.get("payload",{}).get("headers",[])}.get("From",""), "subject": {h["name"]:h["value"] for h in m.get("payload",{}).get("headers",[])}.get("Subject",""), "date": {h["name"]:h["value"] for h in m.get("payload",{}).get("headers",[])}.get("Date","")} for m in data.get("messages",[])]}

    async def list_labels(self):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{GMAIL_API}/labels", headers=self._headers)
            resp.raise_for_status()
            return resp.json().get("labels", [])

    async def send_email(self, to, subject, body, cc="", bcc="", attachments=None):
        """Send an email, optionally with file attachments.

        `attachments` is a list of dicts shaped like DriveClient.download_file_bytes():
            {"filename": str, "mime_type": str, "content_base64": <base64 str>}
        """
        msg = MIMEMultipart("mixed")
        msg["to"] = to; msg["subject"] = subject
        if cc: msg["cc"] = cc
        if bcc: msg["bcc"] = bcc
        # Body as multipart/alternative: plain-text fallback + a BEAUTIFUL HTML rendering
        # of the Markdown (headings, bold, links, bulleted lists, real bordered tables) —
        # so the email doesn't arrive as literal "**bold**" and "| pipes |".
        try:
            from app.utils.md_html import md_to_html
            alt = MIMEMultipart("alternative")
            alt.attach(MIMEText(body, "plain", "utf-8"))
            alt.attach(MIMEText(md_to_html(body, subject), "html", "utf-8"))
            msg.attach(alt)
        except Exception:
            msg.attach(MIMEText(body, "plain", "utf-8"))
        for att in (attachments or []):
            raw_b64 = att.get("content_base64") or att.get("data")
            if not raw_b64:
                continue
            file_bytes = base64.b64decode(raw_b64)
            mime_type = att.get("mime_type") or "application/octet-stream"
            maintype, _, subtype = mime_type.partition("/")
            part = MIMEBase(maintype or "application", subtype or "octet-stream")
            part.set_payload(file_bytes)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=att.get("filename", "attachment"))
            msg.attach(part)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        async with httpx.AsyncClient(timeout=60.0) as c:
            resp = await c.post(f"{GMAIL_API}/messages/send", headers=self._headers, json={"raw": raw})
            resp.raise_for_status()
            return resp.json()

    async def draft_email(self, to, subject, body):
        msg = MIMEText(body); msg["to"] = to; msg["subject"] = subject
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{GMAIL_API}/drafts", headers=self._headers, json={"message": {"raw": raw}})
            resp.raise_for_status()
            return resp.json()

    async def reply_email(self, message_id, thread_id, body):
        orig = await self.get_email(message_id)
        msg = MIMEText(body); msg["to"] = orig.get("from",""); msg["subject"] = f"Re: {orig.get('subject','')}"
        msg["In-Reply-To"] = message_id; msg["References"] = message_id
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{GMAIL_API}/messages/send", headers=self._headers, json={"raw": raw, "threadId": thread_id})
            resp.raise_for_status()
            return resp.json()

    async def forward_email(self, message_id, to):
        orig = await self.get_email(message_id)
        body = f"---------- Forwarded message ----------\n{orig.get('body','')}"
        msg = MIMEText(body); msg["to"] = to; msg["subject"] = f"Fwd: {orig.get('subject','')}"
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{GMAIL_API}/messages/send", headers=self._headers, json={"raw": raw})
            resp.raise_for_status()
            return resp.json()
