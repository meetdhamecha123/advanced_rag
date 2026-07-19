"""
Seed the "trust layer" demo — the verify-before-answer moment.

Creates a deliberately-WRONG-on-purpose dataset spread across THREE sources:

  • storage/trust_demo/orders.db      (SQLite)  — orders + revenue
  • storage/trust_demo/inventory.db   (SQLite)  — per-SKU cost (COGS)
  • storage/trust_demo/stripe.csv     (CSV)     — independent payment record

Three orders reference SKUs that have NO row in inventory, so a naive
"profit = revenue - cost" query silently UNDERCOUNTS cost and OVERSTATES profit.
The trust layer catches exactly this and shows the 3 offending rows.

Usage (run from the project root, in the venv):

  python -m scripts.seed_trust_demo              # set up the wrong-on-purpose demo
  python -m scripts.seed_trust_demo --verify     # print the trust verdict now
  python -m scripts.seed_trust_demo --fix        # add the 3 missing inventory rows → ✅
  python -m scripts.seed_trust_demo --break-reconcile   # make Stripe disagree → ❌
  python -m scripts.seed_trust_demo --clean      # remove demo connections + files

Then in the app, select all three "Demo …" connections and ask:
  "What was our profit last month, and why is it down from May?"
"""

import argparse
import asyncio
import csv
import sqlite3
import sys
from pathlib import Path

# The verdict lines contain emoji ($ ✅ ⚠️ ❌); make stdout tolerant on Windows cp1252.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app.api.v1.endpoints.database import _conn_manager
from app.database_comm import metadata_store
from app.database_comm import trust

DEMO_DIR = Path("storage/trust_demo")
ORDERS_DB = DEMO_DIR / "orders.db"
INVENTORY_DB = DEMO_DIR / "inventory.db"
STRIPE_CSV = DEMO_DIR / "stripe.csv"

NAME_ORDERS = "Demo Orders (SQLite)"
NAME_INVENTORY = "Demo Inventory (SQLite)"
NAME_STRIPE = "Demo Stripe Payments (CSV)"
DEMO_NAMES = {NAME_ORDERS, NAME_INVENTORY, NAME_STRIPE}

QUESTION = "What was our profit last month, and why is it down from May?"

# Orders: 8 clean + 3 orphans (SKU-X* have NO inventory cost). Orphan revenue = 1100.
ORDERS = [
    (1, "SKU-1", 2, 500.0, "2026-06-03"),
    (2, "SKU-2", 1, 300.0, "2026-06-05"),
    (3, "SKU-3", 3, 750.0, "2026-06-09"),
    (4, "SKU-4", 1, 250.0, "2026-06-12"),
    (5, "SKU-5", 2, 600.0, "2026-06-15"),
    (6, "SKU-1", 1, 250.0, "2026-06-18"),
    (7, "SKU-2", 2, 600.0, "2026-06-22"),
    (8, "SKU-3", 1, 250.0, "2026-06-27"),
    (9, "SKU-X1", 1, 400.0, "2026-06-28"),   # ← orphan (no inventory row)
    (10, "SKU-X2", 1, 350.0, "2026-06-29"),  # ← orphan
    (11, "SKU-X3", 1, 350.0, "2026-06-30"),  # ← orphan
]
TOTAL_REVENUE = sum(o[3] for o in ORDERS)  # 4600

INVENTORY = [
    ("SKU-1", 120.0, "Widget A"),
    ("SKU-2", 80.0, "Widget B"),
    ("SKU-3", 200.0, "Widget C"),
    ("SKU-4", 60.0, "Widget D"),
    ("SKU-5", 150.0, "Widget E"),
]
# The rows a correct dataset WOULD have — added by --fix.
INVENTORY_FIX = [
    ("SKU-X1", 110.0, "Widget X1"),
    ("SKU-X2", 90.0, "Widget X2"),
    ("SKU-X3", 95.0, "Widget X3"),
]

# Stripe payments that reconcile with orders revenue (sum == 4600).
STRIPE_OK = [
    ("pi_1001", 1000.0, "2026-06-30"),
    ("pi_1002", 900.0, "2026-06-30"),
    ("pi_1003", 800.0, "2026-06-29"),
    ("pi_1004", 700.0, "2026-06-28"),
    ("pi_1005", 600.0, "2026-06-27"),
    ("pi_1006", 600.0, "2026-06-22"),
]
# Divergent payments (sum == 4100 → ~10.9% off) for --break-reconcile.
STRIPE_BROKEN = STRIPE_OK[:-1] + [("pi_1006", 100.0, "2026-06-22")]


def _write_orders():
    ORDERS_DB.unlink(missing_ok=True)
    con = sqlite3.connect(ORDERS_DB)
    con.execute("CREATE TABLE orders (OrderId INTEGER PRIMARY KEY, SKU TEXT, Qty INTEGER, "
                "Total REAL, OrderDate TEXT)")
    con.executemany("INSERT INTO orders VALUES (?,?,?,?,?)", ORDERS)
    con.commit()
    con.close()


def _write_inventory(include_fix: bool):
    INVENTORY_DB.unlink(missing_ok=True)
    con = sqlite3.connect(INVENTORY_DB)
    con.execute("CREATE TABLE inventory (SKU TEXT PRIMARY KEY, UnitCost REAL, Name TEXT)")
    rows = INVENTORY + (INVENTORY_FIX if include_fix else [])
    con.executemany("INSERT INTO inventory VALUES (?,?,?)", rows)
    con.commit()
    con.close()


def _write_stripe(broken: bool):
    with open(STRIPE_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["payment_id", "amount", "created"])
        w.writerows(STRIPE_BROKEN if broken else STRIPE_OK)


async def _clean_connections():
    for c in _conn_manager.list_connections():
        if c.name in DEMO_NAMES:
            await _conn_manager.delete_connection(c.id)


async def _ensure_connections() -> dict[str, str]:
    """Return {'orders': id, 'inventory': id, 'stripe': id}, recreating cleanly."""
    await _clean_connections()
    orders = await _conn_manager.create_connection(
        name=NAME_ORDERS, connector_type="sqlite", file_path=str(ORDERS_DB.resolve()))
    inventory = await _conn_manager.create_connection(
        name=NAME_INVENTORY, connector_type="sqlite", file_path=str(INVENTORY_DB.resolve()))
    stripe = await _conn_manager.create_connection(
        name=NAME_STRIPE, connector_type="csv", file_path=str(STRIPE_CSV.resolve()))
    return {"orders": orders.id, "inventory": inventory.id, "stripe": stripe.id}


async def _write_glossary_and_spec(ids: dict[str, str]):
    await metadata_store.add_glossary_term(
        ids["orders"], "profit",
        "Profit = revenue - cost of goods sold (COGS) - ad spend. "
        "Revenue = SUM(orders.Total). COGS = SUM(inventory.UnitCost * orders.Qty) joined on SKU.")
    spec = {
        "metrics": {
            "profit": {
                "aliases": {"orders": ids["orders"], "inventory": ids["inventory"], "stripe": ids["stripe"]},
                "reconcile": {
                    "label": "revenue against Stripe payments",
                    "primary": {"label": "Orders revenue",
                                "sql": "SELECT COALESCE(SUM(Total),0) FROM {orders}.orders"},
                    "secondary": {"label": "Stripe payments",
                                  "sql": "SELECT COALESCE(SUM(amount),0) FROM {stripe}"},
                    "tolerance_pct": 1.0,
                },
                "completeness": [{
                    "label": "orders with no matching inventory cost",
                    "rows_sql": ("SELECT o.OrderId, o.SKU, o.Total FROM {orders}.orders o "
                                 "LEFT JOIN {inventory}.inventory i ON o.SKU = i.SKU WHERE i.SKU IS NULL"),
                    "impact_sql": ("SELECT COALESCE(SUM(o.Total),0) FROM {orders}.orders o "
                                   "LEFT JOIN {inventory}.inventory i ON o.SKU = i.SKU WHERE i.SKU IS NULL"),
                    "total_sql": "SELECT COUNT(*) FROM {orders}.orders",
                }],
            }
        }
    }
    trust.save_spec(ids["orders"], spec)


async def _verify(ids: dict[str, str]):
    """Build the trust report against the current data state and print it."""
    from app.database_comm.db_agent import DBAgentState
    state = DBAgentState(
        question=QUESTION,
        connection_ids=[ids["orders"], ids["inventory"], ids["stripe"]],
    )
    state.generated_sql = "SELECT SUM(o.Total) - SUM(i.UnitCost*o.Qty) AS profit FROM ..."
    state.results = {"columns": ["profit"], "rows": [[TOTAL_REVENUE]], "row_count": 1}
    report = await trust.build_trust_report(state, _conn_manager)
    print("\n===== TRUST VERDICT =====")
    if not report:
        print("  (no report produced)")
        return
    print(f"  verdict : {report['verdict']}")
    print(f"  headline: {report['headline']}")
    for c in report["checks"]:
        print(f"   [{c['status']:>4}] {c['name']}: {c['reason']}")
        if c.get("rows"):
            print(f"          rows: {c['rows']['columns']}")
            for r in c["rows"]["rows"]:
                print(f"                {r}")
    print("=========================\n")


def _current_ids() -> dict[str, str]:
    by_name = {c.name: c.id for c in _conn_manager.list_connections()}
    return {
        "orders": by_name.get(NAME_ORDERS, ""),
        "inventory": by_name.get(NAME_INVENTORY, ""),
        "stripe": by_name.get(NAME_STRIPE, ""),
    }


async def main():
    ap = argparse.ArgumentParser(description="Seed / drive the trust-layer demo.")
    ap.add_argument("--verify", action="store_true", help="print the trust verdict for the current data")
    ap.add_argument("--fix", action="store_true", help="add the 3 missing inventory rows (→ ✅ verified)")
    ap.add_argument("--break-reconcile", action="store_true", help="make Stripe disagree with orders (→ ❌)")
    ap.add_argument("--clean", action="store_true", help="delete demo connections + files")
    args = ap.parse_args()

    if args.clean:
        await _clean_connections()
        for p in (ORDERS_DB, INVENTORY_DB, STRIPE_CSV):
            p.unlink(missing_ok=True)
        print("Cleaned demo connections and files.")
        return

    if args.verify:
        ids = _current_ids()
        if not all(ids.values()):
            print("Demo not set up yet — run `python -m scripts.seed_trust_demo` first.")
            return
        await _verify(ids)
        return

    # Set up (or re-shape) the data, then (re)register connections + spec.
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    _write_orders()
    _write_inventory(include_fix=args.fix)
    _write_stripe(broken=args.break_reconcile)

    ids = await _ensure_connections()
    await _write_glossary_and_spec(ids)

    state_txt = ("FIXED (inventory complete)" if args.fix
                 else "BROKEN RECONCILIATION" if args.break_reconcile
                 else "WRONG-ON-PURPOSE (3 orphan orders)")
    print(f"\n[OK] Trust demo ready -- state: {state_txt}")
    print(f"   Orders     : {ids['orders']}")
    print(f"   Inventory  : {ids['inventory']}")
    print(f"   Stripe CSV : {ids['stripe']}")
    print(f"\n   In the app, select all three 'Demo ...' connections and ask:")
    print(f'     "{QUESTION}"')
    print(f"\n   Or print the verdict now:  python -m scripts.seed_trust_demo --verify\n")
    await _verify(ids)


if __name__ == "__main__":
    asyncio.run(main())
