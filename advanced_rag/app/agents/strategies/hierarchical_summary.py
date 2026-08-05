"""
Hierarchical Document Summarization — pre-computes summaries at multiple
levels during ingestion so the LLM has richer context at query time.

Summary Hierarchy:
  - Level 1: Chunk summaries (1-sentence per chunk, already in content)
  - Level 2: Section summaries (groups of 5-10 chunks → paragraph summary)
  - Level 3: Document summary (full document → executive summary)

At query time, the Synthesis Agent receives:
  - Raw chunk text (as before)
  - Section summaries (broader context around retrieved chunks)
  - Document summary (big picture)

This gives the LLM "zoom levels" — it sees the trees AND the forest.

Storage: JSON file per document in storage/summaries/
"""

import json
import asyncio
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field, asdict

from loguru import logger

from app.config.settings import STORAGE_DIR
from app.llm.task_router import TaskType


SUMMARIES_DIR = STORAGE_DIR / "summaries"

# Number of chunks to group into a section
SECTION_GROUP_SIZE = 8


@dataclass
class SectionSummary:
    """Summary for a group of consecutive chunks (a logical section)."""
    section_index: int
    start_chunk: int
    end_chunk: int
    page_range: str        # e.g. "pages 5-12"
    summary: str
    key_topics: list[str] = field(default_factory=list)


@dataclass
class DocumentSummaryData:
    """Full hierarchical summary for a document."""
    document_id: str
    document_name: str
    executive_summary: str = ""
    total_sections: int = 0
    total_chunks: int = 0
    total_pages: int = 0
    key_entities: list[str] = field(default_factory=list)
    key_topics: list[str] = field(default_factory=list)
    sections: list[SectionSummary] = field(default_factory=list)


class HierarchicalSummarizer:
    """
    Generates multi-level summaries for a document during ingestion.
    Stores them on disk for use at query time.
    """

    def __init__(self):
        SUMMARIES_DIR.mkdir(parents=True, exist_ok=True)

    async def summarize_document(
        self,
        document_id: str,
        document_name: str,
        chunks: list[dict],
        total_pages: int = 0,
    ) -> DocumentSummaryData:
        """
        Generate hierarchical summaries for a document.

        Args:
            document_id: Unique document ID.
            document_name: Human-readable filename.
            chunks: List of chunk dicts with 'content' and 'page_number'.
            total_pages: Total pages in document.

        Returns:
            DocumentSummaryData with all levels of summaries.
        """
        from app.llm.gateway import LLMGateway
        gateway = LLMGateway.get_instance()

        result = DocumentSummaryData(
            document_id=document_id,
            document_name=document_name,
            total_chunks=len(chunks),
            total_pages=total_pages,
        )

        if not chunks:
            return result

        # ── Level 2: Section summaries ────────────────────────────────────
        section_groups = self._group_chunks_into_sections(chunks)
        result.total_sections = len(section_groups)

        section_tasks = []
        for i, group in enumerate(section_groups):
            section_tasks.append(
                self._summarize_section(gateway, group, i)
            )

        # Process sections in parallel (bounded concurrency)
        section_results = await asyncio.gather(
            *section_tasks, return_exceptions=True
        )

        for sec_result in section_results:
            if isinstance(sec_result, SectionSummary):
                result.sections.append(sec_result)
            elif isinstance(sec_result, Exception):
                logger.warning(f"Section summary failed: {sec_result}")

        # ── Level 3: Document summary ─────────────────────────────────────
        # Use section summaries to build the executive summary
        section_text = "\n".join(
            f"Section {s.section_index + 1} ({s.page_range}): {s.summary}"
            for s in result.sections
        )

        if section_text:
            try:
                exec_summary = await gateway.generate(
                    prompt=(
                        f"Document: {document_name}\n\n"
                        f"Section Summaries:\n{section_text}\n\n"
                        f"Write a comprehensive executive summary (3-5 paragraphs) "
                        f"covering the main themes, findings, and key points. "
                        f"Also list the top 5-10 key entities (people, organizations, "
                        f"concepts) and top 5-10 key topics."
                    ),
                    system_instruction=(
                        "You are a document analyst. Produce a structured summary. "
                        "Format:\nEXECUTIVE SUMMARY:\n<summary>\n\n"
                        "KEY ENTITIES:\n- entity1\n- entity2\n\n"
                        "KEY TOPICS:\n- topic1\n- topic2"
                    ),
                    task_type=TaskType.SYNTHESIZE,
                )
                self._parse_executive_summary(exec_summary, result)
            except Exception as e:
                logger.warning(f"Executive summary failed: {e}")
                # Fallback: concatenate section summaries
                result.executive_summary = section_text[:2000]

        # ── Save to disk ──────────────────────────────────────────────────
        self._save(result)

        logger.info(
            f"📊 Hierarchical summary: {result.total_sections} sections, "
            f"{len(result.key_entities)} entities, "
            f"{len(result.key_topics)} topics"
        )

        return result

    def get_summary(self, document_id: str) -> Optional[DocumentSummaryData]:
        """Load a pre-computed document summary from disk."""
        filepath = SUMMARIES_DIR / f"{document_id}.json"
        if not filepath.exists():
            return None

        try:
            data = json.loads(filepath.read_text(encoding="utf-8"))
            sections = [
                SectionSummary(**s) for s in data.pop("sections", [])
            ]
            return DocumentSummaryData(**data, sections=sections)
        except Exception as e:
            logger.warning(f"Failed to load summary for {document_id}: {e}")
            return None

    # Char budget for the injected overview. Generous on purpose: these are summaries,
    # not raw pages, so the whole map of a long document costs a few thousand tokens —
    # cheap against a large context window, and it is what lets the model answer
    # "what is in this file?" / "list the sections" from the document's real shape.
    _MAX_CONTEXT_CHARS = 14_000

    def get_context_for_query(
        self,
        document_ids: list[str],
        retrieved_chunk_pages: Optional[list[int]] = None,
    ) -> str:
        """
        Whole-document context to inject into synthesis (and validation) prompts.

        Returns the FULL executive summary plus EVERY section summary, in document
        order, bounded by a char budget.

        It used to return `executive_summary[:1000]` plus at most 3 sections, and only
        when retrieved pages were supplied. That is enough to add flavour to a passage
        lookup but not to describe a document: asked to list the sections of a 10-section
        file, the model could see 3 of them, so it either guessed or answered from
        whichever chunks ranked top-k. Worse, the claims it produced then failed the
        faithfulness check (0/12 grounded) because the evidence naming those sections had
        been truncated away — a correct answer flagged as a hallucination and re-written.
        """
        parts: list[str] = []
        used = 0

        for doc_id in document_ids:
            summary = self.get_summary(doc_id)
            if not summary:
                continue

            if summary.executive_summary:
                block = (
                    f"\n📄 Document Overview ({summary.document_name}"
                    f"{f', {summary.total_pages} pages' if summary.total_pages else ''}):\n"
                    f"{summary.executive_summary}\n"
                )
                parts.append(block)
                used += len(block)

            # Every section, in document order — this IS the table of contents.
            # Sections nearest the retrieved passages come first so that, if the budget
            # runs out on a very long document, the most relevant ones survive.
            sections = list(summary.sections or [])
            if sections and retrieved_chunk_pages:
                near = self._find_relevant_sections(sections, retrieved_chunk_pages)
                near_ids = {id(s) for s in near}
                sections = near + [s for s in sections if id(s) not in near_ids]

            for sec in sections:
                if used >= self._MAX_CONTEXT_CHARS:
                    parts.append("\n… (further sections omitted — context budget reached)\n")
                    break
                block = f"\n📑 Section ({sec.page_range}):\n{sec.summary}\n"
                parts.append(block)
                used += len(block)

        return "\n".join(parts) if parts else ""

    def delete_summary(self, document_id: str) -> bool:
        """Delete a document's summary from disk."""
        filepath = SUMMARIES_DIR / f"{document_id}.json"
        if filepath.exists():
            filepath.unlink()
            return True
        return False

    # ── Internal helpers ──────────────────────────────────────────────────

    def _group_chunks_into_sections(
        self, chunks: list[dict]
    ) -> list[list[dict]]:
        """Group chunks into logical sections."""
        groups = []
        for i in range(0, len(chunks), SECTION_GROUP_SIZE):
            groups.append(chunks[i:i + SECTION_GROUP_SIZE])
        return groups

    async def _summarize_section(
        self, gateway, chunks: list[dict], section_index: int
    ) -> SectionSummary:
        """Summarize a group of chunks into a section summary."""
        text = "\n\n".join(
            c.get("content", "")[:500] for c in chunks
        )
        pages = sorted(set(
            c.get("page_number", 0) for c in chunks if c.get("page_number")
        ))
        page_range = (
            f"pages {min(pages)}-{max(pages)}" if pages
            else f"section {section_index + 1}"
        )

        try:
            summary_text = await gateway.generate(
                prompt=(
                    f"Summarize this section ({page_range}) in 2-3 sentences. "
                    f"Focus on key facts, findings, and concepts.\n\n"
                    f"Text:\n{text}"
                ),
                system_instruction=(
                    "You are a document summarizer. Write concise, "
                    "informative section summaries. No fluff."
                ),
                task_type=TaskType.SYNTHESIZE,
            )

            return SectionSummary(
                section_index=section_index,
                start_chunk=section_index * SECTION_GROUP_SIZE,
                end_chunk=(section_index + 1) * SECTION_GROUP_SIZE - 1,
                page_range=page_range,
                summary=summary_text.strip(),
            )
        except Exception as e:
            logger.warning(f"Section {section_index} summary failed: {e}")
            # Fallback: use first 200 chars of section
            return SectionSummary(
                section_index=section_index,
                start_chunk=section_index * SECTION_GROUP_SIZE,
                end_chunk=(section_index + 1) * SECTION_GROUP_SIZE - 1,
                page_range=page_range,
                summary=text[:200] + "...",
            )

    def _parse_executive_summary(
        self, response: str, result: DocumentSummaryData
    ) -> None:
        """Parse the executive summary response."""
        current_section = ""
        entities = []
        topics = []
        summary_lines = []

        for line in response.strip().split("\n"):
            stripped = line.strip()
            if stripped.upper().startswith("EXECUTIVE SUMMARY"):
                current_section = "summary"
                continue
            elif stripped.upper().startswith("KEY ENTITIES"):
                current_section = "entities"
                continue
            elif stripped.upper().startswith("KEY TOPICS"):
                current_section = "topics"
                continue

            if current_section == "summary" and stripped:
                summary_lines.append(stripped)
            elif current_section == "entities" and stripped.startswith("-"):
                entities.append(stripped.lstrip("- ").strip())
            elif current_section == "topics" and stripped.startswith("-"):
                topics.append(stripped.lstrip("- ").strip())

        result.executive_summary = "\n".join(summary_lines) or response[:1000]
        result.key_entities = entities[:15]
        result.key_topics = topics[:15]

    def _find_relevant_sections(
        self,
        sections: list[SectionSummary],
        chunk_pages: list[int],
    ) -> list[SectionSummary]:
        """Find sections that overlap with retrieved chunk pages."""
        relevant = []
        for sec in sections:
            # Parse page range
            try:
                parts = sec.page_range.replace("pages ", "").split("-")
                sec_start = int(parts[0])
                sec_end = int(parts[-1]) if len(parts) > 1 else sec_start

                for page in chunk_pages:
                    if sec_start <= page <= sec_end:
                        relevant.append(sec)
                        break
            except (ValueError, IndexError):
                continue

        return relevant

    def _save(self, data: DocumentSummaryData) -> None:
        """Save summary to disk."""
        filepath = SUMMARIES_DIR / f"{data.document_id}.json"
        try:
            # Convert to dict, handling nested dataclasses
            d = asdict(data)
            filepath.write_text(
                json.dumps(d, indent=2, default=str),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"Failed to save summary: {e}")
