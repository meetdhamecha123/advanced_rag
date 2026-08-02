"""
scraper.py — URL → structured table → CSV/XLSX → queryable connection.

The pipeline the user sees as "paste a URL, describe the columns, get a spreadsheet":

  1. INFER   one LLM call turns "name, price, rating" into a JSON schema (reused for
             every page — never re-inferred per page).
  2. CRAWL   Firecrawl /crawl with a hard page cap.
  3. EXTRACT Path A — Firecrawl extracts the schema server-side (ZERO LLM tokens/page).
             Path B — fallback: Haiku extracts from the page markdown, per page.
  4. WRITE   rows → CSV + XLSX, then auto-register the CSV as a DB connection so the
             existing NL2SQL / charts / dashboard / PDF chain works on scraped data.

Everything streams: each stage yields `_think`-shaped events so the agent's live
timeline shows real progress instead of a silent spinner.
"""

from __future__ import annotations

import asyncio
import csv
import json
import re
import time
from pathlib import Path
from typing import Any, AsyncIterator, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from loguru import logger

from app.config.settings import get_settings

# Hard ceiling on pages per job. Bounds Firecrawl credit spend AND job duration —
# raise deliberately, not by accident.
MAX_PAGES_HARD_CAP = 50
DEFAULT_PAGES = 25
# Politeness: minimum gap between our own (Path B) page fetches.
_POLITE_DELAY_SECONDS = 0.5

# Known pagination URL shapes, tried in order against the entry URL. Each entry is
# (regex over the url, template with {n}). The regex must match the FIRST page so we
# can rewrite it into pages 1..N; the template reproduces the url with n substituted.
#   /catalogue/page-1.html   → /catalogue/page-{n}.html
#   ?page=1 / &p=2           → same key, n substituted
_PAGINATION_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^(?P<pre>.*/)page-(?P<n>\d+)(?P<post>\.html?)$", re.I), "{pre}page-{n}{post}"),
    (re.compile(r"^(?P<pre>.*/)page/(?P<n>\d+)/?$", re.I), "{pre}page/{n}"),
    (re.compile(r"^(?P<pre>.*[?&](?:page|p|pg)=)(?P<n>\d+)(?P<post>.*)$", re.I), "{pre}{n}{post}"),
]
# Entry-page suffixes that stand in for "page 1" of a catalogue.
_INDEX_SUFFIXES = ("index.html", "index.htm", "")


def _think(phase: str, title: str, detail: str, icon: str, status: str) -> dict:
    """Same shape the agent loop uses, so scraper steps render in the same timeline."""
    return {"type": "thinking", "data": {
        "phase": phase, "title": title, "detail": detail, "icon": icon, "status": status}}


def _slug(text: str, fallback: str = "scrape") -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s[:40] or fallback


def robots_allows(url: str, user_agent: str = "*") -> bool:
    """Respect robots.txt. On any failure we allow — a missing/unreachable robots.txt
    is not a disallow — but an explicit Disallow is honoured."""
    try:
        p = urlparse(url)
        rp = RobotFileParser()
        rp.set_url(f"{p.scheme}://{p.netloc}/robots.txt")
        rp.read()
        return rp.can_fetch(user_agent, url)
    except Exception:
        return True


# ── 1. Schema inference ──────────────────────────────────────────────────────
_SCHEMA_SYSTEM = """You turn a user's description of wanted data into a JSON Schema.

Return ONLY a JSON object with this exact shape:
{"columns": [{"name": "snake_case_name", "type": "string|number|boolean", "description": "..."}]}

Rules:
- 3-8 columns max. Prefer the fields the user actually named.
- names are snake_case, no spaces.
- Use "number" for prices/ratings/counts (strip currency symbols at extraction time).
- If the user was vague, infer the obvious columns for that kind of page.
Return the JSON object and nothing else."""


async def infer_schema(description: str, url: str) -> dict:
    """One LLM call → the column schema, reused for every page in the job.

    Returns {"columns": [...]} plus a `json_schema` usable by Firecrawl/Haiku. Falls
    back to a generic title/description/url schema if the model returns nonsense, so a
    bad inference degrades to a usable scrape instead of failing the job.
    """
    from app.llm.gateway import LLMGateway

    fallback = {"columns": [
        {"name": "title", "type": "string", "description": "Item title or heading"},
        {"name": "description", "type": "string", "description": "Short description"},
        {"name": "url", "type": "string", "description": "Link to the item"},
    ]}
    try:
        gw = LLMGateway.get_instance()
        raw = await gw.generate(
            f"{_SCHEMA_SYSTEM}\n\nPage: {url}\nUser wants: {description}",
            max_tokens=600,
        )
        text = getattr(raw, "text", None) or str(raw)
        m = re.search(r"\{.*\}", text, re.S)
        parsed = json.loads(m.group(0)) if m else {}
        cols = parsed.get("columns") or []
        cols = [c for c in cols if isinstance(c, dict) and c.get("name")][:8]
        spec = {"columns": cols} if cols else fallback
    except Exception as e:
        logger.warning(f"schema inference failed, using fallback: {e}")
        spec = fallback

    # A JSON Schema describing a LIST of rows — what both Firecrawl and Haiku extract.
    props = {}
    for c in spec["columns"]:
        t = c.get("type") if c.get("type") in ("string", "number", "boolean") else "string"
        props[c["name"]] = {"type": t, "description": c.get("description", "")}
    spec["json_schema"] = {
        "type": "object",
        "properties": {"rows": {"type": "array", "items": {"type": "object", "properties": props}}},
        "required": ["rows"],
    }
    return spec


# ── 3b. Path B — per-page extraction with the cheap model ────────────────────
async def _extract_rows_llm(markdown: str, spec: dict, url: str) -> list[dict]:
    """Fallback extractor: Haiku reads the page markdown and returns rows.

    Deliberately the FAST model — this is structure-matching, not reasoning, and it
    runs once per page, so the tier choice is what keeps the job cheap.
    """
    from app.llm.gateway import LLMGateway

    if not markdown.strip():
        return []
    names = [c["name"] for c in spec["columns"]]
    prompt = (
        "Extract every matching row from the page content below.\n"
        f"Columns: {', '.join(names)}\n"
        'Return ONLY JSON: {"rows": [{...}, ...]}. Use null for missing values. '
        "Strip currency symbols from numbers. If the page has no matching data, "
        'return {"rows": []}.\n\n'
        f"PAGE ({url}):\n{markdown[:12000]}"
    )
    try:
        s = get_settings()
        raw = await LLMGateway.get_instance().generate(
            prompt, model_override=s.anthropic_model_fast, max_tokens=4000)
        text = getattr(raw, "text", None) or str(raw)
        m = re.search(r"\{.*\}", text, re.S)
        rows = json.loads(m.group(0)).get("rows", []) if m else []
        return [r for r in rows if isinstance(r, dict)]
    except Exception as e:
        logger.warning(f"LLM extraction failed for {url}: {e}")
        return []


def build_page_urls(url: str, max_pages: int) -> list[str]:
    """Expand a catalogue entry URL into explicit page URLs, or [] if not paginated.

    Returning [] is meaningful: it means "this doesn't look like numbered pagination,
    use the crawler instead". We only claim pagination when the shape is unambiguous,
    because guessing wrong produces a list of 404s rather than a smaller result.

    Handles the common case where the entry URL is the *index* of a catalogue
    (`/catalogue/`, `/catalogue/index.html`) whose real first page is `page-1.html`.
    """
    if max_pages <= 1 or not url:
        return []

    # 1. The URL already carries a page number → rewrite it across the range.
    for rx, tpl in _PAGINATION_PATTERNS:
        m = rx.match(url)
        if not m:
            continue
        g = m.groupdict()
        start = int(g["n"])
        out = []
        for i in range(max_pages):
            parts = {k: v for k, v in g.items() if v is not None}
            parts["n"] = str(start + i)
            out.append(tpl.format(**parts))
        return out

    # 2. A directory-ish entry URL: probe the conventional `page-N.html` sibling.
    #    Only used when it actually resolves (checked by the caller), so a site that
    #    doesn't follow the convention falls through to crawling.
    p = urlparse(url)
    path = p.path or "/"
    for suffix in _INDEX_SUFFIXES:
        if suffix and not path.endswith(suffix):
            continue
        base = path[: -len(suffix)] if suffix else path
        if not base.endswith("/"):
            base += "/"
        cand = f"{p.scheme}://{p.netloc}{base}page-{{n}}.html"
        return [cand.format(n=i) for i in range(1, max_pages + 1)]
    return []


async def _verify_page_urls(candidates: list[str]) -> list[str]:
    """Keep the leading run of candidate page URLs that actually exist.

    build_page_urls() infers a URL *shape*; this confirms it against the live site
    before we commit the page budget to it. Verification stops at the first miss and
    returns the prefix: catalogues end (page-51 404s on a 50-page site), and a gap
    means the pattern guess was wrong. Returning [] sends the caller to the crawler.
    """
    import httpx

    good: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as c:
            for u in candidates:
                try:
                    r = await c.head(u)
                    # Some servers don't implement HEAD; confirm with a ranged GET.
                    if r.status_code >= 400:
                        r = await c.get(u, headers={"Range": "bytes=0-0"})
                    if r.status_code >= 400:
                        break
                except Exception:
                    break
                good.append(u)
    except Exception as e:
        logger.warning(f"pagination probe failed ({e}); falling back to crawl")
        return []
    # A single confirmed page is not evidence of pagination — that's just the entry
    # page, and the crawler handles it better.
    return good if len(good) >= 2 else []


def include_paths_for(url: str) -> list[str]:
    """Regexes restricting a crawl to the entry URL's own section.

    Without this the crawler leaves the catalogue and spends the page budget on
    unrelated parts of the site. Scoping to the entry directory keeps `limit`
    meaningful. Empty list = no useful constraint (crawl the whole host).
    """
    path = (urlparse(url).path or "/").rsplit("/", 1)[0]
    if not path or path == "/":
        return []
    return [f"^{re.escape(path)}/.*"]


def _row_fingerprint(row: dict) -> str:
    """Stable identity for a row, used to drop duplicates.

    Crawls legitimately revisit content (a listing page and a detail page describe
    the same item), and a retried page re-emits its rows. Without dedupe the table
    silently inflates — the user sees 'more data' that is actually the same data.
    Values are normalised so trivial whitespace/case differences don't defeat it.
    """
    parts = []
    for k in sorted(row.keys()):
        v = row.get(k)
        parts.append(f"{_norm_key(k)}={' '.join(str(v).lower().split())}")
    return "|".join(parts)


def dedupe_rows(rows: list[dict]) -> list[dict]:
    """Drop exact-duplicate rows, preserving first-seen order."""
    seen: set[str] = set()
    out: list[dict] = []
    for r in rows:
        if not r:
            continue
        fp = _row_fingerprint(r)
        if fp in seen:
            continue
        seen.add(fp)
        out.append(r)
    return out


def _coerce_rows(obj: Any) -> list[dict]:
    """Normalize whatever the extractor returned into a list of flat dicts."""
    if isinstance(obj, dict):
        for key in ("rows", "items", "data", "results", "products"):
            if isinstance(obj.get(key), list):
                obj = obj[key]
                break
        else:
            obj = [obj]
    if not isinstance(obj, list):
        return []
    return [r for r in obj if isinstance(r, dict)]


def _norm_key(k: str) -> str:
    """Loose key form for matching: lowercase, alphanumerics only."""
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


def align_rows(rows: list[dict], columns: list[str]) -> list[dict]:
    """Map each row's keys onto the schema columns, tolerating near-misses.

    Extractors (both Firecrawl and the LLM) often return a slightly different key
    than the schema asked for — 'name' vs 'product_name', 'Price' vs 'price'. Without
    this, every such value silently writes as blank, which looks like a scrape failure
    rather than a naming mismatch. Exact match wins; then case/underscore-insensitive;
    then a contains-match in either direction.
    """
    if not columns:
        return rows
    norm_cols = {_norm_key(c): c for c in columns}
    out: list[dict] = []
    for r in rows:
        aligned: dict[str, Any] = {}
        leftovers: dict[str, Any] = {}
        for k, v in r.items():
            if k in columns:                       # exact
                aligned[k] = v
                continue
            nk = _norm_key(k)
            if nk in norm_cols:                    # case / underscore variant
                aligned[norm_cols[nk]] = v
            else:
                leftovers[k] = v
        # Substring fallback for anything still unmatched (e.g. name → product_name)
        for k, v in leftovers.items():
            nk = _norm_key(k)
            for ncol, col in norm_cols.items():
                if col not in aligned and (nk in ncol or ncol in nk):
                    aligned[col] = v
                    break
        out.append(aligned)
    return out


# ── 4. Output ────────────────────────────────────────────────────────────────
def write_outputs(rows: list[dict], columns: list[str], base_name: str) -> dict:
    """Write rows to CSV and XLSX under storage/scrapes/. Returns paths + shape.

    XLSX is best-effort: if openpyxl is missing we still return the CSV rather than
    failing the whole job.
    """
    out_dir = Path("storage/scrapes")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{base_name}_{int(time.time())}"
    csv_path = out_dir / f"{stem}.csv"

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in columns})

    xlsx_path: Optional[Path] = out_dir / f"{stem}.xlsx"
    try:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "Scraped"
        ws.append(columns)
        for r in rows:
            ws.append([r.get(c, "") for c in columns])
        for i, c in enumerate(columns, start=1):
            width = max(len(str(c)), *(len(str(r.get(c, ""))) for r in rows[:200])) if rows else len(str(c))
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(max(width + 2, 10), 50)
        wb.save(xlsx_path)
    except Exception as e:
        logger.warning(f"XLSX write skipped ({e}); CSV still available")
        xlsx_path = None

    return {"csv_path": str(csv_path), "xlsx_path": str(xlsx_path) if xlsx_path else None,
            "rows": len(rows), "columns": columns}


async def register_connection(csv_path: str, name: str) -> Optional[str]:
    """Register the scraped CSV as a DB connection, REPLACING a prior scrape of the
    same source rather than stacking another entry.

    This is the payoff: once registered it appears in the Connections rail and the
    EXISTING NL2SQL / charts / dashboard / PDF chain works on scraped data with no
    new code.

    Re-scraping the same site is normal (you tweak the description, you retry a bad
    run). Creating a fresh connection each time left five identical 'books.toscrape.com'
    rows in the rail with no way to tell which held good data. Matching on `name` and
    repointing the existing connection keeps the rail honest: one source, one entry,
    always the latest data. Best-effort — a failure here doesn't invalidate the files.
    """
    try:
        from app.api.v1.endpoints.database import _conn_manager

        for cfg in _conn_manager.list_connections():
            if getattr(cfg, "name", None) != name:
                continue
            # Same source scraped again → drop the stale registration and re-add so
            # the connector picks up the new file. Delete-then-create (rather than
            # mutating in place) also clears any cached schema for the old CSV.
            try:
                await _conn_manager.delete_connection(cfg.id)
            except Exception as e:
                logger.warning(f"Could not replace existing scrape connection {cfg.id}: {e}")
            break

        cfg = await _conn_manager.create_connection(
            name=name, connector_type="csv", file_path=csv_path)
        return cfg.id
    except Exception as e:
        logger.warning(f"Could not register scraped CSV as a connection: {e}")
        return None


# ── The streaming pipeline ───────────────────────────────────────────────────
async def scrape_to_table(
    url: str,
    description: str = "",
    max_pages: int = DEFAULT_PAGES,
    single_page: bool = False,
) -> AsyncIterator[dict]:
    """Run the full pipeline, streaming `_think` events, then one terminal 'result'.

    Yields:
      {"type": "thinking", ...}                     — live progress steps
      {"type": "scrape_result", "data": {...}}      — terminal payload for the UI card
    """
    from app.integrations.providers.web.firecrawl_client import FirecrawlClient

    started = time.time()
    max_pages = max(1, min(int(max_pages or DEFAULT_PAGES), MAX_PAGES_HARD_CAP))
    if single_page:
        max_pages = 1
    host = urlparse(url).netloc or url

    # Ethics gate — refuse rather than quietly ignoring robots.txt.
    if not robots_allows(url):
        yield _think("scrape", "Blocked by robots.txt", host, "🚫", "error")
        yield {"type": "scrape_result", "data": {
            "ok": False, "error": f"{host} disallows crawling this path in robots.txt.", "url": url}}
        return

    client = FirecrawlClient()
    if not client.available:
        yield _think("scrape", "Scraper unavailable", "FIRECRAWL_API_KEY not set", "🚫", "error")
        yield {"type": "scrape_result", "data": {
            "ok": False, "error": "Scraping needs FIRECRAWL_API_KEY.", "url": url}}
        return

    # 1 ── schema
    yield _think("scrape", "Planning extraction", description or "auto-detect columns", "🔎", "running")
    spec = await infer_schema(description, url)
    columns = [c["name"] for c in spec["columns"]]
    yield _think("scrape", f"Columns · {', '.join(columns)}", url, "🔎", "done")

    rows: list[dict] = []
    pages_done = 0
    used_fallback = False

    if single_page:
        # ── single page: Path A, then B ──
        yield _think("scrape", "Scraping page", url, "📄", "running")
        data = await client.scrape_json(url, spec["json_schema"], description)
        rows = _coerce_rows(data)
        if not rows:
            used_fallback = True
            yield _think("scrape", "Falling back to page extraction", "server-side returned nothing", "⚠️", "running")
            md = await client.scrape(url)
            rows = await _extract_rows_llm(md, spec, url)
        pages_done = 1
        yield _think("scrape", f"Scraped 1 page · {len(rows)} rows", url, "📄", "done")
    else:
        # ── Preferred: PAGINATION MODE ──
        # If the entry URL exposes numbered pages, fetch exactly those. Link-discovery
        # crawling is the wrong tool for a numbered catalogue: it walks breadth-first
        # into item-detail pages (which yield ~1 row each) and never reaches page 2,
        # producing a handful of rows that look like the same page scraped repeatedly.
        candidates = build_page_urls(url, max_pages)
        page_urls = await _verify_page_urls(candidates) if candidates else []

        if page_urls:
            yield _think("scrape", f"Paginated site detected · {len(page_urls)} pages",
                         f"{host} · fetching pages directly", "🧭", "running")
            done = 0

            async def _progress(u: str, got: Optional[dict]) -> None:
                nonlocal done
                done += 1

            results = await client.scrape_json_many(
                page_urls, spec["json_schema"], description, on_page=_progress)

            empty_pages = 0
            for page_url, data in results:
                got = _coerce_rows(data)
                if not got:
                    empty_pages += 1
                rows.extend(got)
            pages_done = sum(1 for _, d in results if d is not None)
            yield _think("scrape", f"Fetched {pages_done}/{len(page_urls)} pages · {len(rows)} rows",
                         "server-side extraction", "🧪", "done")

            # Per-page LLM fallback for the pages Path A couldn't parse, so one bad
            # page doesn't silently shrink the table.
            if empty_pages and empty_pages < len(page_urls):
                used_fallback = True
                yield _think("scrape", f"Re-extracting {empty_pages} empty page(s)",
                             "fast model", "⚠️", "running")
                for page_url, data in results:
                    if _coerce_rows(data):
                        continue
                    md = await client.scrape(page_url)
                    if md:
                        rows.extend(await _extract_rows_llm(md, spec, page_url))
                    await asyncio.sleep(_POLITE_DELAY_SECONDS)
                yield _think("scrape", f"Recovered to {len(rows)} rows", "per-page fallback", "🧪", "done")

        # ── Fallback: link-discovery CRAWL (non-paginated sites) ──
        page_docs: list[dict] = []
        if not rows:
            yield _think("scrape", f"Crawling {host}", f"up to {max_pages} pages", "🕷️", "running")
            job_id = await client.crawl_start(
                url, max_pages, spec["json_schema"], description,
                include_paths=include_paths_for(url))
            if job_id:
                async for snap in client.crawl_watch(job_id):
                    pages_done = snap["completed"]
                    total = snap["total"] or max_pages
                    # Accumulate: crawl_watch drains the `next` cursor on the terminal
                    # poll, so the final snapshot is the authoritative full set.
                    page_docs = snap["data"] or page_docs
                    status = snap["status"]
                    if status == "completed":
                        yield _think("scrape", f"Crawled {pages_done} pages", host, "🕷️", "done")
                    elif status in ("failed", "cancelled"):
                        yield _think("scrape", f"Crawl {status}", host, "⚠️", "error")
                    else:
                        yield _think("scrape", f"Scraped {pages_done}/{total} pages", host, "📄", "running")

                # Harvest Path A's server-side extraction.
                pages_with_rows = 0
                for doc in page_docs:
                    got = _coerce_rows(doc.get("json"))
                    if got:
                        pages_with_rows += 1
                    rows.extend(got)

                # Don't accept Path A just because it returned SOMETHING. If most
                # crawled pages produced nothing, server-side extraction didn't fit
                # this site's markup and Path B will do better — the old code took any
                # non-empty result and reported a partial scrape as a success.
                if rows and pages_with_rows * 2 < len(page_docs):
                    yield _think("scrape",
                                 f"Only {pages_with_rows}/{len(page_docs)} pages parsed",
                                 "retrying with per-page extraction", "⚠️", "running")
                    rows = []
                elif rows:
                    yield _think("scrape", f"Extracted {len(rows)} rows",
                                 "server-side (no LLM tokens)", "🧪", "done")

        # ── Path B fallback: extract per page with the fast model ──
        if not rows and page_docs:
            used_fallback = True
            yield _think("scrape", "Falling back to per-page extraction",
                         f"{len(page_docs)} pages · fast model", "⚠️", "running")
            for i, doc in enumerate(page_docs[:max_pages], start=1):
                md = (doc.get("markdown") or "")
                page_url = ((doc.get("metadata") or {}).get("sourceURL")) or url
                got = await _extract_rows_llm(md, spec, page_url)
                rows.extend(got)
                yield _think("scrape", f"Extracted {i}/{len(page_docs)} · {len(rows)} rows",
                             page_url, "🧪", "running")
            yield _think("scrape", f"Extracted {len(rows)} rows", "per-page fallback", "🧪", "done")
        elif not rows:
            # Nothing worked (crawl empty, or pagination mode found no rows) — try the
            # entry page alone so the user gets something rather than an empty job.
            used_fallback = True
            yield _think("scrape", "Nothing extracted — scraping entry page", url, "⚠️", "running")
            md = await client.scrape(url)
            rows = await _extract_rows_llm(md, spec, url)
            pages_done = max(pages_done, 1 if md else 0)

    if not rows:
        yield _think("scrape", "No rows found", host, "🚫", "error")
        yield {"type": "scrape_result", "data": {
            "ok": False, "error": "No matching data found on that site.", "url": url,
            "pages": pages_done, "columns": columns}}
        return

    # 4 ── write + register
    # Align extractor key names onto the schema first — otherwise a 'name' vs
    # 'product_name' mismatch writes a column of blanks that looks like a failure.
    rows = align_rows(rows, columns)
    # Then dedupe: overlapping pages and Path-B retries legitimately re-emit rows, and
    # a table that silently double-counts is worse than one that's honestly smaller.
    before = len(rows)
    rows = dedupe_rows(rows)
    if before != len(rows):
        yield _think("scrape", f"Removed {before - len(rows)} duplicate rows",
                     f"{len(rows)} unique", "🧹", "done")
    yield _think("scrape", "Building table", f"{len(rows)} rows × {len(columns)} columns", "📊", "running")
    out = write_outputs(rows, columns, _slug(host))
    conn_id = await register_connection(out["csv_path"], f"{host} (scraped)")
    yield _think("scrape",
                 "Saved CSV + Excel" + (" · added to Connections" if conn_id else ""),
                 Path(out["csv_path"]).name, "💾", "done")

    yield {"type": "scrape_result", "data": {
        "ok": True,
        "url": url,
        "host": host,
        "pages": pages_done,
        "rows": out["rows"],
        "columns": columns,
        "preview": rows[:20],
        "csv_path": out["csv_path"],
        "xlsx_path": out["xlsx_path"],
        "connection_id": conn_id,
        "used_fallback": used_fallback,
        "elapsed_ms": int((time.time() - started) * 1000),
    }}
