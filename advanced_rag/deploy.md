# Deploy — Backend on AWS (single EC2, us-east-2)

Deploys the **backend only** (FastAPI + Qdrant + Redis + ARQ worker) from your private
GitHub repo to one EC2 box in **us-east-2 (Ohio)** — next to the Claude API for low latency.

- **Region:** `us-east-2` (keep it here — the app makes many LLM round-trips; a US region
  kills the cross-ocean latency. Mumbai would undo that.)
- **Secrets:** stored in **AWS Secrets Manager** (not a plaintext `.env` in git).
- **Vector DB:** **Qdrant** as a container (no change — do NOT switch to pgvector for this).
- **Cost:** you **stop the instance when idle** (see Part 5). It is NOT meant to run 24/7.

> The **$157 AWS credit pays for the box, not Claude.** Opus/Haiku tokens bill to your
> Anthropic account (the `sk-ant` key) — a separate meter.

---

## Prerequisites (on your laptop)

- A **GitHub Personal Access Token (PAT)** with `repo` scope (the repo is private).
- **AWS CLI** installed and configured (`aws configure`, region `us-east-2`).
- `jq` installed locally (for the secret converter). Windows: `winget install jqlang.jq`.
- **Account plan upgraded** (done) so non-free-tier instance types like `t3.large` are available.

---

## Part 0 — Store your `.env` in Secrets Manager (one time)

Convert your local `.env` into a JSON key→value blob and upload it as one secret.

```bash
# From the repo root (where .env lives). Skips blank lines and #comments,
# trims spaces, keeps '=' inside values (e.g. base64 keys).
jq -Rn '
  [ inputs
    | select(length>0 and (ltrimstr(" ")|startswith("#")|not))
    | (index("=")) as $i | select($i != null)
    | { (.[:$i]|gsub("^\\s+|\\s+$";"")) : (.[$i+1:]|gsub("^\\s+|\\s+$";"")) }
  ] | add' .env > env.json

# SANITY-CHECK env.json before uploading (make sure CLAUDE_API_KEY etc. look right):
cat env.json

# Create the secret (run once). To UPDATE later: use put-secret-value instead of create-secret.
aws secretsmanager create-secret \
  --name rag-backend-env \
  --description "Advanced RAG backend .env" \
  --secret-string file://env.json \
  --region us-east-2

rm env.json    # don't leave secrets on disk
```

To update the secret after changing `.env`:
```bash
# (regenerate env.json as above, then:)
aws secretsmanager put-secret-value --secret-id rag-backend-env --secret-string file://env.json --region us-east-2
rm env.json
```

---

## Part 1 — IAM role so the box can read the secret (one time)

```bash
# Trust policy: allow EC2 to assume the role
cat > trust.json <<'EOF'
{ "Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}] }
EOF
aws iam create-role --role-name rag-ec2-role --assume-role-policy-document file://trust.json

# Permission: read ONLY this secret (least privilege). Replace <ACCOUNT_ID>.
# (If you use the auto-stop cron in Part 5-C, also add "ec2:StopInstances" to the Action list.)
cat > perm.json <<'EOF'
{ "Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"secretsmanager:GetSecretValue",
  "Resource":"arn:aws:secretsmanager:us-east-2:<ACCOUNT_ID>:secret:rag-backend-env-*"}] }
EOF
aws iam put-role-policy --role-name rag-ec2-role --policy-name read-rag-env --policy-document file://perm.json

# Instance profile (what actually attaches to the EC2)
aws iam create-instance-profile --instance-profile-name rag-ec2-profile
aws iam add-role-to-instance-profile --instance-profile-name rag-ec2-profile --role-name rag-ec2-role
rm trust.json perm.json
```
Your account id: `aws sts get-caller-identity --query Account --output text`

---

## Part 2 — Launch the EC2

Console → EC2 → **Launch instance**:
- **AMI:** Amazon Linux 2023
- **Type:** `t3.large` (2 vCPU / 8 GB)
- **Storage:** 40 GB gp3
- **Key pair:** create/download `rag-key.pem`
- **Security group:** inbound **SSH (22) from *My IP* only**. Nothing else public.
- **Advanced → IAM instance profile:** `rag-ec2-profile`

> Result: a private box next to the LLM, ~$0.083/hr from your credit while running.

---

## Part 3 — Install, clone, fetch secrets, run

SSH in (`ssh -i rag-key.pem ec2-user@<PUBLIC_IP>`), then:

```bash
# Docker + git + jq + aws cli
sudo dnf install -y docker git jq awscli
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user
exit            # re-ssh so the docker group applies
```

Re-SSH, then:
```bash
# Clone the private repo (PAT in the URL)
git clone https://<YOUR_PAT>@github.com/<you>/<repo>.git
cd <repo>/advanced_rag        # folder that contains docker-compose.yml

# Pull secrets from Secrets Manager → .env  (the IAM role authorizes this)
aws secretsmanager get-secret-value --secret-id rag-backend-env \
  --query SecretString --output text --region us-east-2 \
  | jq -r 'to_entries[] | "\(.key)=\(.value)"' > .env

# Sanity check (should show CLAUDE_API_KEY, LLM_USE_CLAUDE=true, etc.)
grep -E 'LLM_USE_CLAUDE|CLAUDE_API_KEY|LLM_PROVIDER_PRIORITY' .env

# Build + start the 4 backend services (first build ~10–20 min: torch is heavy)
docker compose up -d --build
```

Verify:
```bash
docker compose ps                       # want 4 Up/healthy
docker compose logs -f rag-api | grep -i "Registered\|Gateway\|Ready"
# expect: 🔑 Registered 1 keys for anthropic (model: claude-opus-4-8)
curl -s http://localhost:8000/api/v1/health   # {"status":"ok",...}
```

---

## Part 4 — Use it (SSH tunnel, backend stays private)

From your **laptop**:
```bash
ssh -i rag-key.pem -L 8000:localhost:8000 ec2-user@<PUBLIC_IP>
```
- API docs: <http://localhost:8000/docs>
- Or run your **local** frontend (`cd frontend && npm run preview`) — its
  `VITE_API_BASE_URL` already points at `localhost:8000`, so the local UI drives the AWS
  backend. OAuth callbacks to `localhost:8000` keep working through the tunnel.

---

## Part 5 — Cost control: DON'T run 24/7

A t3.large left running all month is ~$60 of your credit. Used a few hours a day and
stopped, it's ~$10. Stopping keeps your data (EBS persists; `restart: unless-stopped`
means containers auto-start when the box boots).

**A. Manual stop when you finish (primary):**
```bash
aws ec2 stop-instances  --instance-ids <INSTANCE_ID> --region us-east-2
aws ec2 start-instances --instance-ids <INSTANCE_ID> --region us-east-2   # next session
```
(Or console → Instance state → Stop / Start.) After Start, the public IP changes — grab
the new one and re-run the Part 4 tunnel. Warm again in ~1–2 min, no rebuild.

**B. Safety net — auto-shutdown so a forgotten box can't bleed credit.** Run this on the
box at the start of each session; it force-stops the instance after 4 hours:
```bash
sudo shutdown -h +240
# cancel it if you're staying longer:  sudo shutdown -c
```

**C. Optional — auto-stop when idle (no SSH tunnel connected for 30 min):**
```bash
sudo tee /usr/local/bin/idle-stop.sh >/dev/null <<'EOF'
#!/bin/bash
# Stop the instance after 2 consecutive idle checks (~30 min) with no tunnel on :8000.
MARK=/tmp/idle_count
if ss -tnH 'sport = :8000' | grep -q ESTAB; then echo 0 > $MARK; exit 0; fi
c=$(( $(cat $MARK 2>/dev/null || echo 0) + 1 )); echo $c > $MARK
if [ "$c" -ge 2 ]; then
  ID=$(curl -s http://169.254.169.254/latest/meta-data/instance-id)
  aws ec2 stop-instances --instance-ids "$ID" --region us-east-2
fi
EOF
sudo chmod +x /usr/local/bin/idle-stop.sh
# run every 15 min via cron 
( crontab -l 2>/dev/null; echo "*/15 * * * * /usr/local/bin/idle-stop.sh" ) | crontab -
```
> Needs the IAM role to also allow `ec2:StopInstances` — add that action to `perm.json`
> in Part 1 if you use this. Skip it and just use A + B if you prefer manual control.

**D. Budget alert.** Billing → Budgets → monthly budget $25, email alert at 80% & 100%.

---

## Part 6 — Redeploying code changes later

Because AWS builds from git, there is **no stale-image problem** here (unlike local
`docker cp`). To ship an update:
```bash
cd <repo>/advanced_rag
git pull
docker compose up -d --build      # rebuilds only what changed
```

---

## Notes / decisions baked in

- **Vector DB = Qdrant** (container). Not pgvector — Qdrant is already integrated, faster
  for vectors, and needs zero change. Revisit only if you later move to RDS Postgres.
- **Metadata = SQLite on EBS.** Fine for single-instance. Move to RDS Postgres only when
  you need durability / multiple app instances / real multi-tenant clients.
- **Single worker** (`WORKERS=1`) is correct for one box. Horizontal scaling later needs
  the confirmation-gate / key-pool / metrics state moved to Redis first.
- **No auth yet** — fine for a private, tunnel-only testing box; a blocker before real
  external users.


# ssh -i rag-key.pem -L 8000:localhost:8000 ec2-user@3.131.153.182

aws ec2 stop-instances --instance-ids i-0b37ff6e9920a8dd3 --region us-east-2 


<!-- ssh -i rag-key.pem ec2-user@3.141.114.211 -->

 aws ec2 authorize-security-group-ingress --group-id sg-02cc701b5e11553aa --protocol tcp --port 22 --cidr 106.215.155.0/24 --region us-east-2


 $ip = (Invoke-RestMethod 'https://api.ipify.org?format=json').ip

aws ec2 authorize-security-group-ingress --group-id sg-02cc701b5e11553aa --protocol tcp --port 22 --cidr "$ip/32" --region us-east-2

ssh -i rag-key.pem ec2-user@3.141.114.211
