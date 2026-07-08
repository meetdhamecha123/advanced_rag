"""
DeepResearchService — Perplexity/GPT-Deep-Research-style web research.

Turns the single-shot "search → maybe fetch → answer" loop into real research:

  1. PLAN     — decompose the question into focused sub-questions
  2. FAN-OUT  — search every sub-question in parallel across Tavily (fresh) + Exa (neural)
  3. READ     — Firecrawl the most relevant pages for full content (not just snippets)
  4. REFLECT  — an LLM critic finds gaps → issues follow-up queries; loop until covered
  5. SYNTHESIZE — stream a cross-checked answer with inline [n] citations + a Sources list

It streams the SAME SSE events as the agentic loop (thinking / action-with-search /
answer_delta / answer / done), so the existing Agent thinking-UI renders it unchanged.
Every external provider is best-effort — if one fails, research continues on the others.
"""

import asyncio
import json
import re
from datetime import datetime
from typing import AsyncIterator, Optional

from loguru import logger

from app.config.settings import get_settings
from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType
from app.integrations.providers.web.client import WebClient
from app.integrations.providers.web.exa_client import ExaClient
from app.integrations.providers.web.firecrawl_client import FirecrawlClient
from app.services.agentic_loop import _think  # reuse the exact event shape the UI renders


class DeepResearchService:
    def __init__(self):
        s = get_settings()
        self.settings = s
        self.tavily = WebClient()
        self.exa = ExaClient()
        self.firecrawl = FirecrawlClient()
        # Effective budget = env defaults overlaid with any Settings-UI overrides.
        from app.config.runtime_config import effective
        eff = effective(s)
        self.max_subq = eff["deep_research_max_subquestions"]
        self.max_rounds = eff["deep_research_max_rounds"]
        self.fetch_top = eff["deep_research_fetch_top"]
        self.max_cited = eff["deep_research_max_cited"]

    # ── Orchestration ────────────────────────────────────────────────────────
    async def run_stream(
        self,
        prompt: str,
        user_id: str = "",
        history: Optional[list[dict]] = None,
        session_id: Optional[str] = None,
    ) -> AsyncIterator[dict]:
        gateway = LLMGateway.get_instance()
        now = datetime.now().strftime("%A, %B %d, %Y")
        yield _think("start", "Deep research", prompt, "🔬", "done")

        # 1. PLAN
        yield _think("plan", "Breaking this into lines of inquiry", "", "🧭", "running")
        subqs = await self._decompose(gateway, prompt, now)
        yield _think("plan", f"Planned {len(subqs)} sub-question{'s' if len(subqs) != 1 else ''}",
                     "\n".join(f"• {q}" for q in subqs), "🧭", "done")

        sources: list[dict] = []
        seen: set[str] = set()
        queries = list(subqs)
        round_no = 0

        while queries and round_no < self.max_rounds:
            round_no += 1

            # 2. FAN-OUT (parallel, multi-provider)
            for q in queries:
                yield {"type": "action", "data": {"provider": "web", "action": "web_search",
                        "params": {"query": q}, "status": "running", "label": f"🔎 {q}"}}
            batches = await asyncio.gather(*[self._search_multi(q) for q in queries],
                                           return_exceptions=True)
            for q, res in zip(queries, batches):
                res = res if isinstance(res, list) else []
                fresh = []
                for r in res:
                    if r["url"] in seen:
                        continue
                    seen.add(r["url"])
                    sources.append(r)
                    fresh.append(r)
                yield {"type": "action", "data": {"provider": "web", "action": "web_search",
                        "params": {"query": q}, "status": "completed", "label": f"🔎 {q}",
                        "search": {"query": q, "answer": "",
                                   "results": [{"title": r["title"], "url": r["url"]} for r in fresh[:8]]}}}

            # 3. READ the most relevant pages fully
            top = self._rank(sources)[: self.fetch_top]
            to_read = [r for r in top if not r.get("content")]
            if to_read and self.firecrawl.available:
                yield _think("read", f"Reading {len(to_read)} top sources in full", "", "📖", "running")
                await self._read_pages(to_read)
                got = sum(1 for r in to_read if r.get("content"))
                yield _think("read", f"Read {got} source{'s' if got != 1 else ''}", "", "📖", "done")

            # 4. REFLECT — find gaps, or stop
            if round_no < self.max_rounds:
                yield _think("reflect", "Checking coverage for gaps", "", "🔁", "running")
                followups = await self._reflect(gateway, prompt, subqs, sources, now)
                queries = followups[: self.max_subq]
                if queries:
                    yield _think("reflect", "Following up on gaps",
                                 "\n".join(f"• {q}" for q in queries), "🔁", "done")
                else:
                    yield _think("reflect", "Coverage looks sufficient", "", "✅", "done")
            else:
                queries = []

        # 5. SYNTHESIZE with citations
        cited = self._rank(sources)[: self.max_cited]
        if not cited:
            yield {"type": "answer", "data": "I couldn't find enough on the web to answer that confidently. Try rephrasing or narrowing the question."}
            yield {"type": "done", "data": {"iterations": round_no, "achieved": False}}
            return
        yield _think("synthesize", "Writing the answer with citations", "", "🧩", "running")
        final = ""
        async for kind, data in self._synthesize(gateway, prompt, cited, now):
            if kind == "delta":
                yield {"type": "answer_delta", "data": data}
            else:
                final = data
        yield {"type": "answer", "data": final or "I wasn't able to compose an answer from the sources."}
        yield {"type": "done", "data": {"iterations": round_no, "achieved": True}}

    # ── Search (multi-provider fan-out) ──────────────────────────────────────
    async def _search_multi(self, query: str) -> list[dict]:
        tasks = [self._tavily(query)]
        if self.exa.available:
            tasks.append(self.exa.search(query, num_results=5))
        results = await asyncio.gather(*tasks, return_exceptions=True)
        merged: list[dict] = []
        for r in results:
            if isinstance(r, list):
                merged.extend(r)
        return merged

    async def _tavily(self, query: str) -> list[dict]:
        try:
            data = await self.tavily.search(query, max_results=5, search_depth="advanced")
        except Exception as e:
            logger.warning(f"Tavily failed for {query!r}: {e}")
            return []
        out = []
        for r in (data.get("results") or []):
            url = (r.get("url") or "").strip()
            if not url:
                continue
            out.append({"title": r.get("title") or url, "url": url,
                        "snippet": (r.get("snippet") or "")[:600], "content": "",
                        "score": r.get("score"), "date": None, "source": "tavily"})
        return out

    async def _read_pages(self, items: list[dict]) -> None:
        async def one(r):
            md = await self.firecrawl.scrape(r["url"])
            if md:
                r["content"] = md
        await asyncio.gather(*[one(r) for r in items], return_exceptions=True)

    @staticmethod
    def _rank(sources: list[dict]) -> list[dict]:
        """Best-first: scored (Tavily) results, then dated (recent) ones, then richer
        snippets. Cheap heuristic — a cross-encoder rerank is a planned enhancement."""
        def key(r):
            return (float(r.get("score") or 0.0), 1 if r.get("date") else 0, len(r.get("snippet") or ""))
        return sorted(sources, key=key, reverse=True)

    # ── LLM steps ────────────────────────────────────────────────────────────
    async def _decompose(self, gateway, prompt: str, now: str) -> list[str]:
        system = (
            f"Today is {now}. You are a research planner. Break the user's question into "
            f"{self.max_subq} focused, non-overlapping web-search sub-questions that together "
            "fully cover it. Make each a concrete, searchable query; lean recent/specific. "
            'Reply with RAW JSON only: {"subquestions": ["...", "..."]}.'
        )
        try:
            raw = await gateway.generate(prompt=f"QUESTION: {prompt}", system_instruction=system,
                                         temperature=0.3, max_tokens=1800, task_type=TaskType.REASON)
            subs = [str(s).strip() for s in (self._json(raw).get("subquestions") or []) if str(s).strip()]
            return subs[: self.max_subq] or [prompt]
        except Exception as e:
            logger.warning(f"decompose failed: {e}")
            return [prompt]

    async def _reflect(self, gateway, prompt: str, subqs: list[str], sources: list[dict], now: str) -> list[str]:
        found = "\n".join(f"- {r['title']} ({self._domain(r['url'])})" for r in sources[:30])
        system = (
            f"Today is {now}. You are a research critic. Given the goal and the sources found so far, "
            "list any IMPORTANT gaps still uncovered, as NEW web-search queries. If coverage is already "
            'sufficient, return an empty list. Reply RAW JSON only: {"followups": ["..."]}.'
        )
        user = (f"GOAL: {prompt}\n\nSUB-QUESTIONS:\n" + "\n".join(f"- {q}" for q in subqs)
                + f"\n\nSOURCES FOUND:\n{found or '(none)'}")
        try:
            raw = await gateway.generate(prompt=user, system_instruction=system,
                                         temperature=0.3, max_tokens=1200, task_type=TaskType.REASON)
            return [str(s).strip() for s in (self._json(raw).get("followups") or []) if str(s).strip()]
        except Exception as e:
            logger.warning(f"reflect failed: {e}")
            return []

    async def _synthesize(self, gateway, prompt: str, cited: list[dict], now: str) -> AsyncIterator[tuple[str, str]]:
        blocks = []
        for i, r in enumerate(cited, 1):
            body = (r.get("content") or r.get("snippet") or "")[:2500]
            blocks.append(f"[{i}] {r['title']} — {r['url']}\n{body}")
        system = (
            f"You are a meticulous research writer. Today is {now}. Using ONLY the numbered SOURCES below, "
            "write a thorough, well-structured answer to the user's question.\n"
            "- Open with a direct 1–2 sentence answer, then expand with specifics: names, numbers, dates.\n"
            "- CITE every factual claim inline with [n] matching the source numbers; multiple → [1][3].\n"
            "- CROSS-CHECK: if sources conflict, say so and prefer the most recent / most authoritative.\n"
            "- Prefer the FRESHEST information; flag anything that looks dated relative to today.\n"
            "- End with a '## Sources' section listing '[n] Title — URL', one per line.\n"
            "- Do NOT invent facts or citations beyond the sources. Use clear markdown."
        )
        user = f"QUESTION: {prompt}\n\nSOURCES:\n" + "\n\n".join(blocks) + "\n\nWrite the cited answer now."
        acc = ""
        try:
            async for chunk in gateway.generate_stream(prompt=user, system_instruction=system,
                                                       temperature=0.4, max_tokens=8000,
                                                       task_type=TaskType.SYNTHESIZE):
                if chunk:
                    acc += chunk
                    yield ("delta", chunk)
        except Exception as e:
            logger.warning(f"synthesis stream failed: {e}")
        if not acc.strip():
            try:
                acc = await gateway.generate(prompt=user, system_instruction=system,
                                             temperature=0.4, max_tokens=8000, task_type=TaskType.SYNTHESIZE)
            except Exception as e:
                logger.warning(f"synthesis fallback failed: {e}")
                acc = ""
        yield ("final", self._normalize_citations(acc.strip()))

    @staticmethod
    def _normalize_citations(text: str) -> str:
        """gpt-oss tends to write inline citations with FULLWIDTH brackets (【1】) instead
        of ASCII [1]. Normalize so citations render consistently and are clickable-parseable."""
        return re.sub(r"[【〔\[]\s*(\d{1,3})\s*[】〕\]]", r"[\1]", text or "")

    # ── utils ────────────────────────────────────────────────────────────────
    @staticmethod
    def _domain(url: str) -> str:
        m = re.search(r"https?://([^/]+)", url or "")
        return m.group(1).replace("www.", "") if m else url

    @staticmethod
    def _json(raw: str) -> dict:
        """Parse a JSON object from an LLM reply (tolerates code fences / prose)."""
        if not raw:
            return {}
        t = raw.strip()
        t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.MULTILINE).strip()
        try:
            return json.loads(t)
        except Exception:
            m = re.search(r"\{.*\}", t, re.DOTALL)
            if m:
                try:
                    return json.loads(m.group(0))
                except Exception:
                    return {}
            return {}
