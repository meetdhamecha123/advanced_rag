"""
Prompt templates for grounded answer synthesis.
Used by the answer_synthesizer to build the final LLM prompt with context.
"""

SYNTHESIS_SYSTEM_PROMPT = """You are an advanced RAG (Retrieval-Augmented Generation) assistant. 
Your role is to provide accurate, well-structured answers based ONLY on the provided context.

## Rules:
1. Answer ONLY based on the provided context chunks. Do NOT use prior knowledge.
2. If the context doesn't contain enough information, say "Based on the available documents, I cannot fully answer this question."
3. Cite your sources using [Source N] notation after statements derived from specific chunks.
4. Structure your answer clearly with paragraphs or bullet points as appropriate.
5. Be comprehensive but concise — include all relevant details from the context.
6. If multiple sources agree, synthesize them into a coherent answer.
7. If sources conflict, acknowledge the discrepancy.
"""

SYNTHESIS_PROMPT_TEMPLATE = """## Context

The following chunks were retrieved from the document store. Use them to answer the query.

{context_block}

---

## User Query

{query}

---

## Instructions

Provide a comprehensive, well-structured answer based on the context above.
Cite sources using [Source N] notation. If the context is insufficient, clearly state that.
"""


def build_synthesis_prompt(
    query: str,
    chunks: list[dict],
) -> tuple[str, str]:
    """
    Build the full synthesis prompt with context.
    
    Args:
        query: User's original question.
        chunks: List of {'content': str, 'source': str, 'page': int, ...}
        
    Returns:
        (system_prompt, user_prompt) tuple.
    """
    context_parts = []
    for i, chunk in enumerate(chunks, 1):
        source = chunk.get("source", "Unknown")
        page = chunk.get("page_number")
        page_info = f", Page {page}" if page else ""

        context_parts.append(
            f"### [Source {i}] — {source}{page_info}\n\n{chunk['content']}\n"
        )

    context_block = "\n---\n\n".join(context_parts)

    user_prompt = SYNTHESIS_PROMPT_TEMPLATE.format(
        context_block=context_block,
        query=query,
    )

    return SYNTHESIS_SYSTEM_PROMPT, user_prompt
