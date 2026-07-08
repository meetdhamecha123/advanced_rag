Implementation plan 

1] okay can't implement the claude models we only have a openai.gpt-oss-120b-1:0 model so give it to power to first thinking ans then answer so it can avoide confuse sql , nonsense tool calls (When we have a power to use anthropic claude models that time we will implement it)

2] Deep web search Implement it 

-> Why it's not Perplexity yet: it does one search → maybe one fetch → answer. Perplexity/GPT-Deep-Research do four things you don't: (a) decompose the question into sub-questions, (b) fan out parallel searches per sub-question, (c) read full pages and cross-check claims across independent sources, (d) loop until coverage is sufficient, then synthesize with inline citations.

-> Also Implement deep research mode for more advance research just like a button or dropdown whatever is best 

-> A research planner (decompose → fan-out → reflect → repeat). Before searching, an LLM pass breaks "tech news in USA/Canada/Gulf" into 3-5 sub-questions, runs them in parallel, then a reflection step asks "what's still missing?" and issues follow-up queries. Loop until a coverage/confidence threshold or a round budget. This is the core of "deep till satisfied." Pure prompt+orchestration work on top of your existing loop — no new dependency.

-> For the page parsing we can use Firecrawl its give some free tier limit so give me how to setup i will do that manually 


-> We can add neural search for research — add Exa give me the setup steps i will do that manually (Neural search for research — add Exa (formerly Metaphor) alongside Tavily. Exa does embedding-based "find pages like this idea" search, which beats keyword search for research/discovery. Use Tavily for freshness, Exa for depth)

-> Cross-source verification = your "confirm true response." For each factual claim, require ≥2 independent domains; flag conflicts; prefer primary + recent sources. Rank sources by domain authority + date, and dedupe near-identical results. You already have a cross-encoder — reuse it to rerank snippets by relevance before you spend tokens fetching.

-> Citations like Perplexity — inline [1][2] mapped to a sources list. You already stream nicely; this is a synthesis-prompt + a citations map.

3] Database — our main feature (smartest, self-correcting, good charts)

1] Self-correction only covers validation errors, not execution errors or empty/suspicious results. The highest-value DB change: after execute_sql, if the DB returns an error → feed the real DB error back and regenerate (up to N). If results are empty or shape-mismatched to the question → re-examine schema/values and retry. That's literally your "if it's confused, revert back and answer smartly."

2] The semantic layer / glossary is empty. You have a glossary table with 0 rows. This is the single biggest accuracy lever for a DB agent: define business terms → columns, metric definitions ("revenue = SUM(...)"), canonical join paths, and synonyms. With a semantic layer, "top customers by revenue" always compiles to the same correct SQL instead of the model guessing joins each time. This is also, per your own strategy notes, your defensible

 market wedge (the trust layer) — so investing here is product and accuracy.

3] Error-feedback retry with backoff. On a transient API error, feed the real error back and retry differently (you do this partially for DB — generalize it to MCP), with idempotency for sends.

4] Better tool descriptions. Recent Claude models reach for tools more conservatively and read descriptions literally — prescriptive "call this when…" descriptions measurably raise correct tool selection. Cheap, high-return.

5] Use your mcp_audit_log. Build a tiny failure-pattern view — which tool, which params, which error — so we fix the top 3 real failures instead of guessing.

-> We can also add this one : Deep-research planner + Jina/Trafilatura page parsing + citations — turns the web loop into real research.

-> PDF parsing (Docling/LlamaParse) + faithfulness verification + a RAGAS harness — the 100-PDF story.

-> MCP schema-validation + error-feedback + discovery-first — kills the nonsense.

-> Chart-selection policy + chart-critic (with the dataviz skill) — always-sensible visuals.

 
