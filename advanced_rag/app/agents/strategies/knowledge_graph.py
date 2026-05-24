"""
Knowledge Graph Extraction — extracts entities and relationships from
document chunks to support multi-hop reasoning queries.

How it works:
  1. During ingestion: extract entities (people, orgs, concepts, dates)
     and relationships from each chunk using the LLM.
  2. Store the graph as a JSON adjacency list per document.
  3. At query time: extract entities from the query → traverse the graph
     to find related entities and chunks → enrich retrieval context.

This catches relational information that vector search misses:
  - "Who reported to CEO John Smith?" → finds reporting relationships
  - "What happened before the Q3 results?" → temporal connections
  - "How are Project Alpha and Budget X related?" → indirect links

Storage: JSON file per document in storage/knowledge_graphs/
"""

import json
import asyncio
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field, asdict

from loguru import logger

from app.config.settings import STORAGE_DIR
from app.llm.task_router import TaskType


GRAPH_DIR = STORAGE_DIR / "knowledge_graphs"

# Max chunks to process for KG extraction (limit LLM cost)
MAX_CHUNKS_FOR_KG = 100


@dataclass
class Entity:
    """A named entity extracted from the document."""
    name: str
    entity_type: str  # PERSON, ORG, CONCEPT, DATE, LOCATION, EVENT, METRIC
    mentions: int = 1
    chunk_indices: list[int] = field(default_factory=list)


@dataclass
class Relationship:
    """A relationship between two entities."""
    source: str
    target: str
    relation_type: str  # WORKS_FOR, PART_OF, CAUSES, BEFORE, AFTER, etc.
    description: str = ""
    chunk_index: int = 0


@dataclass
class KnowledgeGraph:
    """Full knowledge graph for a document."""
    document_id: str
    document_name: str
    entities: dict[str, Entity] = field(default_factory=dict)  # name → Entity
    relationships: list[Relationship] = field(default_factory=list)
    total_chunks_processed: int = 0


# System prompt for entity/relationship extraction
EXTRACTION_PROMPT = """Extract entities and relationships from the text.

Output format (JSON):
{
  "entities": [
    {"name": "Entity Name", "type": "PERSON|ORG|CONCEPT|DATE|LOCATION|EVENT|METRIC"}
  ],
  "relationships": [
    {"source": "Entity A", "target": "Entity B", "type": "RELATION_TYPE", "description": "brief description"}
  ]
}

Relationship types: WORKS_FOR, PART_OF, CAUSES, RELATED_TO, BEFORE, AFTER, CONTAINS, PRODUCES, MANAGES, FUNDS

Rules:
- Extract 3-8 entities per passage (focus on the most important ones)
- Extract 1-5 relationships per passage
- Normalize entity names (e.g., "Dr. Smith" and "Smith" → "Dr. Smith")
- Output ONLY valid JSON, no extra text"""


class KnowledgeGraphExtractor:
    """
    Extracts and stores knowledge graphs from documents.
    Used during ingestion to build entity-relationship maps.
    """

    def __init__(self):
        GRAPH_DIR.mkdir(parents=True, exist_ok=True)

    async def extract_from_document(
        self,
        document_id: str,
        document_name: str,
        chunks: list[dict],
    ) -> KnowledgeGraph:
        """
        Extract a knowledge graph from document chunks.

        Args:
            document_id: Document ID.
            document_name: Human-readable name.
            chunks: List of chunk dicts with 'content'.

        Returns:
            KnowledgeGraph with entities and relationships.
        """
        from app.llm.gateway import LLMGateway
        gateway = LLMGateway.get_instance()

        graph = KnowledgeGraph(
            document_id=document_id,
            document_name=document_name,
        )

        # Sample chunks if too many (to limit LLM cost)
        sample = chunks[:MAX_CHUNKS_FOR_KG]
        graph.total_chunks_processed = len(sample)

        # Process chunks in batches of 3 (group for efficiency)
        batch_size = 3
        for i in range(0, len(sample), batch_size):
            batch = sample[i:i + batch_size]
            combined_text = "\n\n---\n\n".join(
                c.get("content", "")[:600] for c in batch
            )

            try:
                response = await gateway.generate(
                    prompt=f"Text:\n{combined_text}",
                    system_instruction=EXTRACTION_PROMPT,
                    task_type=TaskType.REASON,
                )
                self._parse_extraction(response, graph, chunk_index=i)
            except Exception as e:
                logger.debug(f"KG extraction failed for batch {i}: {e}")
                continue

        # Save graph
        self._save(graph)

        logger.info(
            f"🕸️ Knowledge graph: {len(graph.entities)} entities, "
            f"{len(graph.relationships)} relationships"
        )

        return graph

    def get_graph(self, document_id: str) -> Optional[KnowledgeGraph]:
        """Load a pre-computed knowledge graph from disk."""
        filepath = GRAPH_DIR / f"{document_id}.json"
        if not filepath.exists():
            return None

        try:
            data = json.loads(filepath.read_text(encoding="utf-8"))
            entities = {
                name: Entity(**e_data)
                for name, e_data in data.pop("entities", {}).items()
            }
            relationships = [
                Relationship(**r) for r in data.pop("relationships", [])
            ]
            return KnowledgeGraph(
                **data, entities=entities, relationships=relationships
            )
        except Exception as e:
            logger.warning(f"Failed to load KG for {document_id}: {e}")
            return None

    def query_graph(
        self,
        document_ids: list[str],
        query_entities: list[str],
        max_hops: int = 2,
    ) -> str:
        """
        Traverse the knowledge graph to find related information.

        Args:
            document_ids: Documents to search.
            query_entities: Entities mentioned in the user's query.
            max_hops: Max relationship hops to follow.

        Returns:
            Context string with related entities and relationships.
        """
        if not query_entities:
            return ""

        all_findings = []

        for doc_id in document_ids:
            graph = self.get_graph(doc_id)
            if not graph:
                continue

            # Find matching entities (fuzzy match)
            matched = set()
            for q_entity in query_entities:
                q_lower = q_entity.lower()
                for name in graph.entities:
                    if q_lower in name.lower() or name.lower() in q_lower:
                        matched.add(name)

            if not matched:
                continue

            # Traverse relationships from matched entities
            related = set()
            for hop in range(max_hops):
                new_related = set()
                search_set = matched if hop == 0 else related

                for rel in graph.relationships:
                    if rel.source in search_set:
                        new_related.add(rel.target)
                        all_findings.append(
                            f"  • {rel.source} → {rel.relation_type} → "
                            f"{rel.target}"
                            f"{f' ({rel.description})' if rel.description else ''}"
                        )
                    elif rel.target in search_set:
                        new_related.add(rel.source)
                        all_findings.append(
                            f"  • {rel.source} → {rel.relation_type} → "
                            f"{rel.target}"
                            f"{f' ({rel.description})' if rel.description else ''}"
                        )

                related.update(new_related)

        if not all_findings:
            return ""

        # Deduplicate
        unique_findings = list(dict.fromkeys(all_findings))[:15]

        return (
            "\n🕸️ Knowledge Graph Context (entity relationships):\n"
            + "\n".join(unique_findings)
            + "\n"
        )

    def extract_entities_from_query(self, query: str) -> list[str]:
        """
        Simple entity extraction from a query string.
        Uses heuristic: capitalized words and quoted phrases.
        """
        entities = []

        # Extract quoted phrases
        import re
        quoted = re.findall(r'"([^"]+)"', query)
        entities.extend(quoted)

        # Extract capitalized multi-word phrases
        words = query.split()
        current_phrase = []
        for word in words:
            cleaned = word.strip('.,?!;:()"')
            if cleaned and cleaned[0].isupper() and len(cleaned) > 1:
                current_phrase.append(cleaned)
            else:
                if len(current_phrase) >= 1:
                    phrase = " ".join(current_phrase)
                    # Filter out common sentence starters
                    if phrase.lower() not in {
                        "what", "who", "where", "when", "how", "why",
                        "the", "is", "are", "does", "do", "can", "will",
                        "which", "tell", "explain", "describe", "compare",
                    }:
                        entities.append(phrase)
                current_phrase = []

        if current_phrase:
            phrase = " ".join(current_phrase)
            if phrase.lower() not in {"what", "who", "where", "when", "how", "why"}:
                entities.append(phrase)

        return list(set(entities))

    def delete_graph(self, document_id: str) -> bool:
        """Delete a document's knowledge graph from disk."""
        filepath = GRAPH_DIR / f"{document_id}.json"
        if filepath.exists():
            filepath.unlink()
            return True
        return False

    # ── Internal helpers ──────────────────────────────────────────────────

    def _parse_extraction(
        self, response: str, graph: KnowledgeGraph, chunk_index: int
    ) -> None:
        """Parse LLM extraction response and merge into graph."""
        try:
            # Try to extract JSON from response
            response = response.strip()
            if response.startswith("```"):
                # Strip markdown code fences
                lines = response.split("\n")
                response = "\n".join(
                    l for l in lines
                    if not l.strip().startswith("```")
                )

            data = json.loads(response)

            # Process entities
            for ent in data.get("entities", []):
                name = ent.get("name", "").strip()
                etype = ent.get("type", "CONCEPT").upper()
                if not name or len(name) < 2:
                    continue

                if name in graph.entities:
                    graph.entities[name].mentions += 1
                    if chunk_index not in graph.entities[name].chunk_indices:
                        graph.entities[name].chunk_indices.append(chunk_index)
                else:
                    graph.entities[name] = Entity(
                        name=name,
                        entity_type=etype,
                        mentions=1,
                        chunk_indices=[chunk_index],
                    )

            # Process relationships
            for rel in data.get("relationships", []):
                source = rel.get("source", "").strip()
                target = rel.get("target", "").strip()
                rtype = rel.get("type", "RELATED_TO").upper()
                desc = rel.get("description", "")

                if source and target:
                    graph.relationships.append(Relationship(
                        source=source,
                        target=target,
                        relation_type=rtype,
                        description=desc,
                        chunk_index=chunk_index,
                    ))

        except json.JSONDecodeError:
            logger.debug(f"KG extraction response was not valid JSON")
        except Exception as e:
            logger.debug(f"KG parse error: {e}")

    def _save(self, graph: KnowledgeGraph) -> None:
        """Save knowledge graph to disk."""
        filepath = GRAPH_DIR / f"{graph.document_id}.json"
        try:
            data = {
                "document_id": graph.document_id,
                "document_name": graph.document_name,
                "total_chunks_processed": graph.total_chunks_processed,
                "entities": {
                    name: asdict(entity)
                    for name, entity in graph.entities.items()
                },
                "relationships": [asdict(r) for r in graph.relationships],
            }
            filepath.write_text(
                json.dumps(data, indent=2, default=str),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"Failed to save KG: {e}")
