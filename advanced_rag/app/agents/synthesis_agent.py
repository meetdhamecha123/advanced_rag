"""
Synthesis Agent — generates clean, natural answers from retrieved chunks.
No citation markers in text. 1 LLM call. Fast.
"""

import re
import time
from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext
from app.llm.prompt_templates.synthesis import SYNTHESIS_SYSTEM_PROMPT


class SynthesisAgent(BaseAgent):
    """
    Generates clean, natural answers from retrieved document chunks.
    1 LLM call. No citation markers. No extras.
    """

    role = AgentRole.SYNTHESIS
    name = "Synthesis Agent"
    icon = "✍️"

    async def execute(self, context: AgentContext) -> None:
        """Generate a clean answer from retrieved chunks."""
        start = time.perf_counter()

        if not context.retrieved_chunks:
            context.answer = (
                "I couldn't find relevant information in the selected document. "
                "Please make sure a document is selected and try rephrasing your question."
            )
            return

        chunk_context = self._format_chunks(context)
        user_prompt = self._build_user_prompt(context, chunk_context)

        try:
            answer = await self._llm_call(
                prompt=user_prompt,
                system_instruction=SYNTHESIS_SYSTEM_PROMPT,
                task_type="synthesize",
                context=context,
            )

            # Strip any [Source N] or [Source N, p.X] markers the LLM still emits
            answer = self._strip_citations(answer.strip())

            context.answer = answer
            self._build_citations(context)
            context.generation_time_ms = (time.perf_counter() - start) * 1000

            logger.info(
                f"✍️ Synthesized {len(answer)} chars in "
                f"{context.generation_time_ms:.0f}ms"
            )

        except Exception as e:
            logger.error(f"Synthesis failed: {e}")
            context.answer = "I encountered an error generating the answer. Please try again."
            raise

    def _format_chunks(self, context: AgentContext) -> str:
        """Format retrieved chunks into structured context for synthesis."""
        parts = []
        for i, chunk in enumerate(context.retrieved_chunks[:15], 1):
            text = getattr(chunk, "content", getattr(chunk, "text", str(chunk)))
            text = text[:800].strip()
            if not text:
                continue

            # Build source label for citation support
            metadata = getattr(chunk, "metadata", {}) or {}
            source = (
                metadata.get("document_name")
                or metadata.get("filename")
                or metadata.get("source")
                or "Document"
            )
            page = getattr(chunk, "page_number", None) or metadata.get("page_number")
            page_info = f", Page {page}" if page else ""

            parts.append(f"### [Source {i}] — {source}{page_info}\n\n{text}\n")

        return "\n---\n\n".join(parts)

    def _build_user_prompt(self, context: AgentContext, chunk_context: str) -> str:
        """Build user prompt with conversation history + whole-document context."""
        history_context = context.metadata.get("history_context", "")
        doc_summary = context.metadata.get("document_summary", "")

        history_section = ""
        if history_context:
            history_section = (
                f"Previous conversation:\n{history_context}\n\n"
            )

        # Whole-document overview, built at ingestion. It goes BEFORE the excerpts and is
        # explicitly labelled, so the model can answer "what is this document?" from the
        # document's actual shape rather than from whichever passages happened to rank
        # top-k — while still quoting the excerpts for specifics.
        summary_section = ""
        if doc_summary:
            summary_section = (
                "WHOLE-DOCUMENT CONTEXT (covers the entire file, not just the excerpts "
                "below — use it for questions about what the document is, its structure, "
                "scope or overall coverage):\n"
                f"{doc_summary}\n\n"
            )

        # Full source pages behind the matched excerpts (small-to-big retrieval). The
        # excerpts are precise but often truncated mid-sentence or mid-table; the page
        # they came from carries the complete clause, the whole table and the
        # surrounding definitions. Placed AFTER the excerpts and explicitly framed as
        # the authority on completeness, so the model cites the precise excerpt but
        # never reports a fragment as if it were the whole passage.
        parent_pages = context.metadata.get("parent_pages", "")
        parent_section = ""
        if parent_pages:
            parent_section = (
                "\nFULL SOURCE PAGES (the complete pages the excerpts above were taken "
                "from — use these whenever an excerpt looks cut off, a table is "
                "incomplete, or a definition is missing. These are authoritative for "
                "completeness; never state that information is absent if it appears "
                "here):\n"
                f"{parent_pages}\n\n"
            )

        return (
            f"{history_section}"
            f"{summary_section}"
            f"RETRIEVED EXCERPTS (verbatim passages — cite these for specific facts):\n"
            f"{chunk_context}\n\n"
            f"{parent_section}"
            f"Question: {context.query}"
        )

    @staticmethod
    def _strip_citations(text: str) -> str:
        """
        Remove [Source N], [Source N, p.X], [1], [2,3] etc. from generated text.
        Also remove trailing reference sections.
        """
        # Remove [Source N, p.X] patterns
        text = re.sub(r'\[Source \d+(?:,\s*p\.\d+)?\]', '', text)
        # Remove standalone [N] or [N, M] numeric refs
        text = re.sub(r'\[\d+(?:,\s*\d+)*\]', '', text)
        # Remove trailing "References:" / "Sources:" sections
        text = re.sub(
            r'\n+(?:References|Sources|Citations)\s*:.*$',
            '',
            text,
            flags=re.IGNORECASE | re.DOTALL
        )
        # Clean up multiple spaces left by removed markers
        text = re.sub(r'  +', ' ', text)
        # Repair punctuation orphaned by the removals above. "a title page [10][12]:"
        # becomes "a title page :" and then, once the marker line collapses, a bare
        # ":" stranded on its own line — which reads as a rendering glitch.
        text = re.sub(r'[ \t]+([,;:.!?])', r'\1', text)      # space before punctuation
        text = re.sub(r'^[ \t]*[,;:]\s*$', '', text, flags=re.M)  # punctuation-only line
        # Clean up lines that are now just whitespace
        lines = [ln.rstrip() for ln in text.splitlines()]
        # Remove consecutive blank lines
        result = []
        prev_blank = False
        for ln in lines:
            is_blank = ln.strip() == ''
            if is_blank and prev_blank:
                continue
            result.append(ln)
            prev_blank = is_blank

        return '\n'.join(result).strip()

    def _build_citations(self, context: AgentContext) -> None:
        """No inline citations — keep citations list empty."""
        citations = []
        seen = set()

        for chunk in context.retrieved_chunks[:8]:
            chunk_id = getattr(chunk, "chunk_id", "") or getattr(chunk, "id", "")
            document_id = getattr(chunk, "document_id", "")
            page_number = getattr(chunk, "page_number", None)
            key = (chunk_id, document_id, page_number)
            if key in seen:
                continue
            seen.add(key)

            text = getattr(chunk, "content", getattr(chunk, "text", "")) or ""
            metadata = getattr(chunk, "metadata", {}) or {}
            document_name = (
                metadata.get("document_name")
                or metadata.get("filename")
                or metadata.get("source")
                or document_id
                or "Unknown"
            )

            citations.append({
                "document_id": document_id,
                "document_name": document_name,
                "chunk_id": str(chunk_id),
                "chunk_text": text,
                "text_snippet": text[:300],
                "page_number": page_number,
                "score": float(getattr(chunk, "score", 0) or 0),
            })

        context.citations = citations

    def _get_summary(self, context: AgentContext) -> str:
        return (
            f"Generated {len(context.answer or '')} chars "
            f"from {len(context.retrieved_chunks)} chunks"
        )
