"""Google Sheets API Client."""
import httpx
SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"

class SheetsClient:
    def __init__(self, access_token):
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def get_spreadsheet(self, spreadsheet_id):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{SHEETS_API}/{spreadsheet_id}", headers=self._headers)
            resp.raise_for_status()
            data = resp.json()
            return {"spreadsheetId": data["spreadsheetId"], "title": data.get("properties",{}).get("title",""), "sheets": [{"title": s.get("properties",{}).get("title",""), "sheetId": s.get("properties",{}).get("sheetId",0)} for s in data.get("sheets",[])]}

    async def read_range(self, spreadsheet_id, range_):
        async with httpx.AsyncClient() as c:
            resp = await c.get(f"{SHEETS_API}/{spreadsheet_id}/values/{range_}", headers=self._headers)
            resp.raise_for_status()
            return resp.json()

    async def write_range(self, spreadsheet_id, range_, values):
        async with httpx.AsyncClient() as c:
            resp = await c.put(f"{SHEETS_API}/{spreadsheet_id}/values/{range_}", headers=self._headers, params={"valueInputOption": "USER_ENTERED"}, json={"values": values})
            resp.raise_for_status()
            return resp.json()

    async def append_rows(self, spreadsheet_id, range_, values):
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{SHEETS_API}/{spreadsheet_id}/values/{range_}:append", headers=self._headers, params={"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"}, json={"values": values})
            resp.raise_for_status()
            return resp.json()

    async def create_spreadsheet(self, title):
        async with httpx.AsyncClient() as c:
            resp = await c.post(SHEETS_API, headers=self._headers, json={"properties": {"title": title}})
            resp.raise_for_status()
            return resp.json()

    async def clear_range(self, spreadsheet_id, range_):
        async with httpx.AsyncClient() as c:
            resp = await c.post(f"{SHEETS_API}/{spreadsheet_id}/values/{range_}:clear", headers=self._headers, json={})
            resp.raise_for_status()
            return resp.json()
