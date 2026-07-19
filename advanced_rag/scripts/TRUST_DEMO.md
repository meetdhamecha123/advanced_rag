# Trust Layer Demo — "catch a wrong answer before you act on it"

The differentiator: after a data question, the system runs **independent verification
queries** across your (messy, multi-source) data and shows a verdict —
✅ Verified / ⚠️ Verified with caveats / ❌ Don't trust this yet — as the headline of
the answer, with the exact offending rows one click away.

## Run it (5 lines)

```bash
# from the project root, in the venv:
python -m scripts.seed_trust_demo          # creates 3 sources with 3 wrong-on-purpose orders
python -m scripts.seed_trust_demo --verify # prints the verdict now (no app needed)
```

Then start the app, open the **Database** page (or the **Agent** page → Databases tab),
select all three **"Demo …"** connections, and ask:

> **What was our profit last month, and why is it down from May?**

You'll get **⚠️ Verified with caveats** — *"3 of 11 orders with no matching inventory
cost — up to $1,100 off"* — with a **Show the 3 rows** button revealing SKU-X1/X2/X3.
Revenue is separately cross-checked against the Stripe CSV (✅ matches within 0.0%).

## The three moments (acceptance)

| Command | What changes | Verdict |
|---|---|---|
| `python -m scripts.seed_trust_demo` | 3 orders reference SKUs with no inventory cost | ⚠️ caveats + the 3 rows + $1,100 impact |
| `python -m scripts.seed_trust_demo --fix` | adds the 3 missing inventory rows, re-ask | ✅ Verified |
| `python -m scripts.seed_trust_demo --break-reconcile` | Stripe total no longer matches orders | ❌ Don't trust — $4,600 vs $4,100 (10.9% off) |

Clean up with `python -m scripts.seed_trust_demo --clean`.

## How it works (what's actually being verified)

The verification rules live in a per-connection **semantic-layer spec**
(`storage/trust_specs/<connection_id>.json`, written by the seed). For the `profit`
metric it declares:

- **Reconciliation** — orders revenue vs an independent Stripe payment record; disagree
  beyond tolerance → ❌.
- **Completeness / orphan probe** — orders that a JOIN would silently drop (no matching
  inventory cost), with the count, the dollar impact, and the exact rows.
- **Metric resolution** — was "profit" resolved from the glossary, or guessed?

Each probe is its own SQL run through **DuckDB federation**, so it works across SQLite +
MySQL + CSV + Sheets in one session — not just a single cloud warehouse. Accumulating
these per-customer rules is the moat.

## Where the code lives

- `app/database_comm/trust.py` — the TrustReport engine + spec store (never raises).
- `app/database_comm/db_agent.py` — emits a `trust` SSE event after a read, before synthesis.
- `app/services/agentic_loop.py` — uses the report for the controller observation.
- `frontend/src/components/database/TrustVerdict.tsx` — the verdict card + "Show the rows".
- Rendered on both the **Database chat** and the **Agent** answer.
