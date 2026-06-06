"""Diagnose Drive API 403 — check actual token validity and Drive access."""
import asyncio
import sqlite3
import time
import json
import sys
sys.path.insert(0, '/app')

async def main():
    from app.config.settings import get_settings
    from cryptography.fernet import Fernet
    import httpx

    settings = get_settings()
    encryption_key = settings.oauth_encryption_key or settings.db_encryption_key
    fernet = Fernet(encryption_key.encode())

    # Read token from DB
    conn = sqlite3.connect('/app/storage/metadata.db')
    row = conn.execute(
        "SELECT access_token_encrypted, refresh_token_encrypted, expires_at, scopes "
        "FROM oauth_tokens WHERE provider='google' LIMIT 1"
    ).fetchone()
    conn.close()

    if not row:
        print("❌ No Google OAuth token found in DB")
        return

    access_token = fernet.decrypt(row[0].encode()).decode()
    refresh_token = fernet.decrypt(row[1].encode()).decode() if row[1] else ""
    expires_at = row[2]
    stored_scopes = row[3]

    print(f"=== Token Info ===")
    print(f"  Stored scopes: {stored_scopes}")
    print(f"  Expires at: {expires_at}")
    print(f"  Current time: {time.time()}")
    print(f"  Token expired: {expires_at < time.time()}")
    print(f"  Has refresh_token: {bool(refresh_token)}")
    print(f"  Access token (first 20): {access_token[:20]}...")

    async with httpx.AsyncClient() as client:
        # Step 1: Check token info with Google
        print(f"\n=== Google TokenInfo ===")
        resp = await client.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"access_token": access_token}
        )
        print(f"  Status: {resp.status_code}")
        if resp.status_code == 200:
            info = resp.json()
            print(f"  Email: {info.get('email', '?')}")
            print(f"  Scopes: {info.get('scope', '?')}")
            print(f"  Expires in: {info.get('expires_in', '?')}s")
            
            actual_scopes = info.get('scope', '')
            has_drive = 'drive' in actual_scopes
            print(f"  Has Drive scope: {has_drive}")
        else:
            print(f"  Error: {resp.text}")
            # Token expired, try refresh
            if refresh_token:
                print(f"\n=== Refreshing Token ===")
                refresh_resp = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": settings.google_client_id,
                        "client_secret": settings.google_client_secret,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token",
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"}
                )
                print(f"  Refresh status: {refresh_resp.status_code}")
                if refresh_resp.status_code == 200:
                    new_data = refresh_resp.json()
                    access_token = new_data["access_token"]
                    print(f"  New token obtained (first 20): {access_token[:20]}...")
                    print(f"  Expires in: {new_data.get('expires_in', '?')}s")
                    
                    # Check scopes of new token
                    info_resp = await client.get(
                        "https://oauth2.googleapis.com/tokeninfo",
                        params={"access_token": access_token}
                    )
                    if info_resp.status_code == 200:
                        new_info = info_resp.json()
                        print(f"  New token scopes: {new_info.get('scope', '?')}")
                else:
                    print(f"  Refresh failed: {refresh_resp.text}")
                    return

        # Step 2: Test Drive API directly
        print(f"\n=== Testing Drive API ===")
        drive_resp = await client.get(
            "https://www.googleapis.com/drive/v3/files",
            headers={"Authorization": f"Bearer {access_token}"},
            params={
                "q": "trashed = false",
                "pageSize": 3,
                "fields": "files(id,name,mimeType)"
            }
        )
        print(f"  Status: {drive_resp.status_code}")
        if drive_resp.status_code == 200:
            files = drive_resp.json().get("files", [])
            print(f"  ✅ Success! Found {len(files)} files:")
            for f in files:
                print(f"    - {f.get('name', '?')} ({f.get('mimeType', '?')})")
        else:
            print(f"  ❌ Error: {drive_resp.text[:500]}")

asyncio.run(main())
