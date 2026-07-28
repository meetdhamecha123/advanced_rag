# Deploy the frontend — AWS Amplify + Cloudflare Tunnel (no domain needed)

Puts the React app on **Amplify** (public HTTPS) and exposes the EC2 backend through a
**free Cloudflare Tunnel** — no domain, no ACM cert, and **no inbound ports opened**
(the tunnel dials out, so the security group stays SSH-from-your-IP only).

```
Browser → https://<app>.amplifyapp.com   (Amplify: React app)
            └── calls → https://<random>.trycloudflare.com/api/v1   (tunnel → EC2 :8000)
```

> ⚠️ **The backend becomes reachable from the internet.** Part 1 adds a shared-key gate
> first — without it, anyone with the URL can drive your Gmail/Drive/Slack tools and burn
> Claude tokens. Do not skip it.

> ⚠️ **Free-tunnel URLs are random and change on every restart.** After a restart you must
> update Amplify's `VITE_API_BASE_URL` and the OAuth redirect URIs. A $10/yr domain removes
> this churn permanently — worth it if this becomes more than a demo.

---

## Part 1 — Turn on the API key gate (already coded)

Generate a key and add it to the backend secret.

```bash
# 1. generate a strong key (run anywhere)
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Add these to your `.env`, then push the updated secret (see deploy.md Part 0 to re-upload):
```ini
API_ACCESS_KEY=<the key you just generated>
CORS_EXTRA_ORIGINS=https://main.<your-amplify-id>.amplifyapp.com
FRONTEND_URL=https://main.<your-amplify-id>.amplifyapp.com
```
- `API_ACCESS_KEY` — every `/api/v1` call must send `X-API-Key`. Health + OAuth callbacks
  stay open (probes and provider redirects need them).
- `CORS_EXTRA_ORIGINS` — comma-separated; without your Amplify origin the browser blocks
  every request.
- Fill the Amplify URL in after Part 3, then re-deploy the secret and restart.

---

## Part 2 — Cloudflare Tunnel on the EC2 box

SSH in (`ssh -i rag-key.pem ec2-user@3.141.114.211`), then:

```bash
# install cloudflared
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 \
  -o cloudflared && chmod +x cloudflared && sudo mv cloudflared /usr/local/bin/

# run it as a service so it survives reboots/disconnects
sudo tee /etc/systemd/system/cloudflared.service >/dev/null <<'EOF'
[Unit]
Description=Cloudflare quick tunnel -> local :8000
After=network-online.target docker.service

[Service]
ExecStart=/usr/local/bin/cloudflared tunnel --no-autoupdate --url http://localhost:8000
Restart=always
RestartSec=5
User=ec2-user

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload && sudo systemctl enable --now cloudflared
sleep 10

# grab the public URL it was assigned
sudo journalctl -u cloudflared --no-pager | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -1
```

**Copy that `https://….trycloudflare.com` URL — it's your public API base.**

Verify it works (health is intentionally un-gated):
```bash
curl -s https://<your-tunnel>.trycloudflare.com/api/v1/health/
```

And confirm the gate is live (should be **401**):
```bash
curl -s -o /dev/null -w "%{http_code}\n" https://<your-tunnel>.trycloudflare.com/api/v1/agent/sessions
curl -s -o /dev/null -w "%{http_code}\n" -H "X-API-Key: <YOUR_KEY>" https://<your-tunnel>.trycloudflare.com/api/v1/agent/sessions
```
Want `401` then `200`. If the first returns 200, the gate is **not** on — fix before continuing.

---

## Part 3 — Amplify

Console → **AWS Amplify** → **Create new app** → **GitHub** → authorize → pick
`meetdhamecha123/advanced_rag`, branch `main`.

**App settings:**
- **Monorepo:** check "My app is a monorepo" → root directory: `advanced_rag/frontend`
- **Build settings** — use this `amplify.yml`:

```yaml
version: 1
applications:
  - appRoot: advanced_rag/frontend
    frontend:
      phases:
        preBuild:
          commands:
            - npm ci
        build:
          commands:
            - npm run build
      artifacts:
        baseDirectory: dist
        files:
          - '**/*'
      cache:
        paths:
          - node_modules/**/*
```

**Environment variables** (Amplify → App settings → Environment variables):
| Name | Value |
|---|---|
| `VITE_API_BASE_URL` | `https://<your-tunnel>.trycloudflare.com/api/v1` |
| `VITE_API_KEY` | the key from Part 1 |

Click **Save and deploy**. You get `https://main.<id>.amplifyapp.com`.

> **SPA routing:** Amplify → Rewrites and redirects → add
> Source `/<*>` → Target `/index.html` → Type `200 (Rewrite)`.
> Without it, refreshing on `/agent` returns 404.

---

## Part 4 — Close the loop

1. Put the real Amplify URL into `CORS_EXTRA_ORIGINS` + `FRONTEND_URL` (Part 1), re-upload
   the secret, and redeploy the backend (push to main, or restart on the box).
2. **OAuth redirect URIs** — Google Cloud Console *and* Slack app settings currently point at
   `http://localhost:8000/...`. Add the tunnel equivalents:
   - `https://<tunnel>/api/v1/integrations/callback/google`
   - `https://<tunnel>/api/v1/integrations/callback/slack`
   and update `GOOGLE_REDIRECT_URI` / `SLACK_REDIRECT_URI` in the secret. Until you do,
   connecting Google/Slack from the Amplify site will fail.
3. Both Amplify and the backend now **auto-deploy on push to `main`**.

---

## Honest limitations

- **`VITE_API_KEY` ships in the JS bundle** — anyone who opens devtools on your Amplify site
  can read it. It stops random internet scanners, **not** a determined visitor you shared the
  link with. It is a gate, not real multi-user auth. Real auth = per-user login (Cognito or
  your own), which is a bigger piece of work.
- **The tunnel URL rotates on restart** — see the warning at the top.
- **Single instance, no HA.** If the box is down, the site loads but every API call fails.
