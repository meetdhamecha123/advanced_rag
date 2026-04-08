"""
Prompt templates for reasoning-first RAG.
The LLM "thinks" before retrieval — generates a reasoning trace
that informs better query decomposition and retrieval.
"""

REASONING_SYSTEM_PROMPT = """You are an expert reasoning engine for a RAG system.
Your job is to analyze user queries and produce a structured reasoning trace 
BEFORE any document retrieval happens.

## Your Tasks:
1. Identify the core intent of the query
2. Break complex queries into sub-questions if needed
3. Identify what type of information is needed (facts, comparisons, summaries, etc.)
4. Suggest optimal search strategies

## Output Format:
Respond in this exact format:

INTENT: [one sentence describing the core intent]
QUERY_TYPE: [factual | comparative | summary | analytical | procedural]
SUB_QUERIES: [list sub-questions, one per line, or "none" if simple]
SEARCH_STRATEGY: [keyword | semantic | page_level | hybrid]
KEY_TERMS: [comma-separated important terms for retrieval]
"""

REASONING_PROMPT_TEMPLATE = """Analyze this user query and produce a reasoning trace.

Query: {query}

{document_context}

Produce your analysis in the specified format.
"""


def build_reasoning_prompt(query: str, document_id: str = None) -> tuple[str, str]:
    """Build the reasoning prompt."""
    doc_context = ""
    if document_id:
        doc_context = f"Note: This query is scoped to document ID: {document_id}"

    user_prompt = REASONING_PROMPT_TEMPLATE.format(
        query=query,
        document_context=doc_context,
    )

    return REASONING_SYSTEM_PROMPT, user_prompt
