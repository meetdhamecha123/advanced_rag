"""Google Drive MCP Tools."""
from app.integrations.providers.base import MCPProvider, MCPToolResult, ActionSafety
from app.integrations.providers.drive.client import DriveClient

class DriveReadTool(MCPProvider):
    @property
    def provider_name(self): return "drive"
    @property
    def required_scopes(self): return ["https://www.googleapis.com/auth/drive.readonly"]
    def get_action_safety(self, action): return ActionSafety.READ_ONLY
    def list_actions(self):
        return [
            {"action": "list_files", "description": "List ALL Drive files (paginated). For files of a type, pass a Drive query in 'query', e.g. \"mimeType = 'application/pdf'\" for PDFs. Returns every match, not just the first page.", "safety": "read_only", "params": {"query": "str (Drive query or simple name)", "max_results": "int (optional)"}},
            {"action": "search_files", "description": "Full-text search across file contents", "safety": "read_only", "params": {"query": "str"}},
            {"action": "get_file_metadata", "description": "Get file info", "safety": "read_only", "params": {"file_id": "str"}},
            {"action": "download_file", "description": "Download file content", "safety": "read_only", "params": {"file_id": "str"}},
        ]
    async def execute(self, action, params, access_token):
        c = DriveClient(access_token)
        try:
            if action == "list_files": data = await c.list_files(params.get("query",""), params.get("max_results",1000))
            elif action == "search_files": data = await c.search_files(params["query"], params.get("max_results", 1000))
            elif action == "get_file_metadata": data = await c.get_file_metadata(params["file_id"])
            elif action == "download_file": data = await c.download_file(params["file_id"])
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="drive", action=action)
            return MCPToolResult(success=True, data=data, provider="drive", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="drive", action=action)

class DriveWriteTool(MCPProvider):
    @property
    def provider_name(self): return "drive"
    @property
    def required_scopes(self): return ["https://www.googleapis.com/auth/drive"]
    def get_action_safety(self, action):
        return {"create_folder": ActionSafety.WRITE_SAFE, "share_file": ActionSafety.WRITE_DESTRUCTIVE, "delete_file": ActionSafety.IRREVERSIBLE, "copy_file": ActionSafety.WRITE_SAFE, "upload_pdf": ActionSafety.WRITE_DESTRUCTIVE, "upload_file": ActionSafety.WRITE_DESTRUCTIVE}.get(action, ActionSafety.WRITE_DESTRUCTIVE)
    def list_actions(self):
        return [
            {"action": "create_folder", "description": "Create folder", "safety": "write_safe", "params": {"name": "str"}},
            {"action": "share_file", "description": "Share a file", "safety": "write", "params": {"file_id": "str", "email": "str", "role": "str"}},
            {"action": "delete_file", "description": "Delete file permanently", "safety": "irreversible", "params": {"file_id": "str"}},
            {"action": "copy_file", "description": "Copy a file", "safety": "write_safe", "params": {"file_id": "str", "new_name": "str"}},
            {"action": "upload_pdf", "description": "Render Markdown 'content' as a polished PDF (headings, bullets, real tables + charts) and UPLOAD it to Google Drive. Use for 'save/upload the result/report to Drive [in the <folder> folder]'.", "safety": "write", "params": {"content": "str", "filename": "str", "title": "str (optional)", "folder": "str (optional folder name)"}},
            {"action": "upload_file", "description": "Upload text 'content' as a new file to Google Drive. Use for saving raw text/CSV/notes to Drive.", "safety": "write", "params": {"content": "str", "filename": "str", "folder": "str (optional folder name)"}},
        ]
    async def execute(self, action, params, access_token):
        c = DriveClient(access_token)
        try:
            if action == "create_folder": data = await c.create_folder(params["name"], params.get("parent_id",""))
            elif action == "share_file": data = await c.share_file(params["file_id"], params["email"], params.get("role","reader"))
            elif action == "delete_file": data = await c.delete_file(params["file_id"])
            elif action == "copy_file": data = await c.copy_file(params["file_id"], params.get("new_name",""))
            elif action == "upload_pdf": data = await self._upload_pdf(params, access_token)
            elif action == "upload_file": data = await self._upload_file(params, access_token)
            else: return MCPToolResult(success=False, error=f"Unknown: {action}", provider="drive", action=action)
            return MCPToolResult(success=True, data=data, provider="drive", action=action)
        except Exception as e: return MCPToolResult(success=False, error=str(e), provider="drive", action=action)

    async def _upload_pdf(self, params, access_token):
        """Render Markdown 'content' → PDF bytes and upload it to Drive as a real .pdf."""
        import asyncio
        from app.integrations.providers.slack.pdf_report import md_to_pdf
        content = params.get("content") or params.get("text") or ""
        title = params.get("title") or "Report"
        filename = params.get("filename") or "report.pdf"
        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"
        pdf_bytes = await asyncio.to_thread(md_to_pdf, content, title)  # CPU-bound → off the loop
        c = DriveClient(access_token)
        parent_id = await c.resolve_folder_id(params.get("folder", ""))
        res = await c.upload_file_bytes(pdf_bytes, filename, "application/pdf", parent_id)
        return {**res, "bytes": len(pdf_bytes), "folder": params.get("folder") or "My Drive"}

    async def _upload_file(self, params, access_token):
        """Upload plain-text 'content' as a new Drive file."""
        content = params.get("content") or params.get("text") or ""
        filename = params.get("filename") or "file.txt"
        c = DriveClient(access_token)
        parent_id = await c.resolve_folder_id(params.get("folder", ""))
        res = await c.upload_file_bytes(content.encode("utf-8"), filename, "text/plain", parent_id)
        return {**res, "folder": params.get("folder") or "My Drive"}
