"""
Knowledge-graph store for GraphRAG (pure-Python, JSON-persisted).

Nodes are normalized entity names; each node keeps the chunk snippets it was
seen in, so retrieval can return supporting text without an external lookup.
Edges are (subject)-[relation]->(object) triples; an undirected adjacency index
powers multi-hop neighborhood expansion.

Deliberately dependency-free (no networkx) and isolated from the main retrieval
pipeline — GraphRAG is opt-in and cannot destabilize existing search.
"""

import json
from pathlib import Path
from typing import Optional

from loguru import logger

from app.config.settings import get_settings

_MAX_CHUNKS_PER_NODE = 25


def _norm(s: str) -> str:
    return " ".join((s or "").lower().split())


class GraphStore:
    def __init__(self, path: Optional[str] = None):
        settings = get_settings()
        base = Path(path or getattr(settings, "graph_dir", "storage/graph"))
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "graph.json"
        self.nodes: dict[str, dict] = {}
        self.edges: list[dict] = []
        self.adj: dict[str, set[str]] = {}
        self._load()

    # ── Mutation ──────────────────────────────────────────────────────────
    def add_triple(self, subj: str, rel: str, obj: str, document_id: str, snippet: str) -> None:
        s, o = _norm(subj), _norm(obj)
        if not s or not o:
            return
        self._ensure_node(s, subj, document_id, snippet)
        self._ensure_node(o, obj, document_id, snippet)
        self.edges.append({"s": s, "r": rel, "o": o})
        self.adj.setdefault(s, set()).add(o)
        self.adj.setdefault(o, set()).add(s)

    def _ensure_node(self, key: str, label: str, document_id: str, snippet: str) -> None:
        node = self.nodes.setdefault(key, {"label": label, "chunks": []})
        snip = (snippet or "")[:400]
        if snip and len(node["chunks"]) < _MAX_CHUNKS_PER_NODE:
            if not any(c["snippet"] == snip for c in node["chunks"]):
                node["chunks"].append({"document_id": document_id, "snippet": snip})

    # ── Query ─────────────────────────────────────────────────────────────
    def find_nodes(self, terms: list[str]) -> set[str]:
        """Match entity terms against node keys (substring, both directions)."""
        out: set[str] = set()
        norm_terms = [_norm(t) for t in terms if t and t.strip()]
        for key in self.nodes:
            for t in norm_terms:
                if t and (t in key or key in t):
                    out.add(key)
                    break
        return out

    def neighborhood(self, nodes: set[str], hops: int = 1) -> set[str]:
        frontier = set(nodes)
        seen = set(nodes)
        for _ in range(max(0, hops)):
            nxt: set[str] = set()
            for n in frontier:
                nxt |= self.adj.get(n, set())
            nxt -= seen
            seen |= nxt
            frontier = nxt
            if not frontier:
                break
        return seen

    def chunks_for_nodes(self, nodes: set[str]) -> list[dict]:
        seen_snip: set[str] = set()
        out: list[dict] = []
        for n in nodes:
            for c in self.nodes.get(n, {}).get("chunks", []):
                if c["snippet"] not in seen_snip:
                    seen_snip.add(c["snippet"])
                    out.append(c)
        return out

    def stats(self) -> dict:
        return {"nodes": len(self.nodes), "edges": len(self.edges)}

    # ── Persistence ───────────────────────────────────────────────────────
    def save(self) -> None:
        data = {"nodes": self.nodes, "edges": self.edges}
        self._path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        logger.info(f"🕸️ Graph saved: {self.stats()}")

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self.nodes = data.get("nodes", {})
            self.edges = data.get("edges", [])
            for e in self.edges:
                self.adj.setdefault(e["s"], set()).add(e["o"])
                self.adj.setdefault(e["o"], set()).add(e["s"])
        except Exception as e:
            logger.warning(f"Graph load failed (starting empty): {e}")
