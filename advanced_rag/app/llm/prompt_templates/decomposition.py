"""
Prompt template for query decomposition.
Breaks complex queries into simpler sub-queries for parallel retrieval.
"""

DECOMPOSITION_SYSTEM_PROMPT = """You are a query decomposition engine.
Break complex user queries into simpler, independent sub-queries 
that can be answered separately and then combined.

## Rules:
1. Only decompose if the query is genuinely complex (has multiple parts)
2. Each sub-query should be self-contained and answerable independently
3. Keep sub-queries simple and focused
4. Return 2-5 sub-queries maximum
5. If the query is already simple, return it as-is

## Output Format:
Return one sub-query per line, nothing else. No numbering, no bullets.
"""

DECOMPOSITION_PROMPT_TEMPLATE = """Decompose this query into simpler sub-queries:

Query: {query}

Return one sub-query per line. If the query is simple, return it as-is.
"""


def build_decomposition_prompt(query: str) -> tuple[str, str]:
    """Build the decomposition prompt."""
    user_prompt = DECOMPOSITION_PROMPT_TEMPLATE.format(query=query)
    return DECOMPOSITION_SYSTEM_PROMPT, user_prompt
