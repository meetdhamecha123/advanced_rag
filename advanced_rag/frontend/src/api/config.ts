import client from './client';

// Runtime configuration (Settings UI) — the small set of knobs editable without an
// .env edit + restart, plus read-only LLM engine status.
export interface RuntimeConfig {
  llm: {
    active_model: string;
    provider_priority: string;
    reasoning_effort: 'low' | 'medium' | 'high';
    reasoning_effort_options: Array<'low' | 'medium' | 'high'>;
    is_gpt_oss: boolean;
    claude_active: boolean;
    claude_note: string;
  };
  agent: {
    // Normal agentic-loop think→act→observe budget (non-Deep-Research).
    max_iterations: number;
    // Adaptive depth: auto-pick the cap by complexity (bounded by max_iterations).
    adaptive: boolean;
    // Use a tiny LLM classifier for the adaptive decision (smarter, one extra call).
    adaptive_llm: boolean;
    // Persistence-until-satisfied: self-check the answer at finish and keep going if unmet.
    verify_completion: boolean;
  };
  database: {
    // Include real per-column example values in the schema the NL2SQL model reads.
    sample_values: boolean;
    sample_values_count: number;
  };
  // Auto-confirm sensitive MCP actions (skip the confirmation modal).
  mcp_auto_confirm: boolean;
  deep_research: {
    max_subquestions: number;
    max_rounds: number;
    fetch_top: number;
    max_cited: number;
  };
  // Keys the user has overridden (differ from the env default).
  overrides: string[];
}

export interface RuntimeConfigUpdate {
  bedrock_reasoning_effort?: 'low' | 'medium' | 'high';
  agent_max_iterations?: number;
  agent_adaptive_iterations?: boolean;
  agent_adaptive_llm?: boolean;
  agent_verify_completion?: boolean;
  db_schema_sample_values?: boolean;
  db_schema_sample_values_count?: number;
  mcp_auto_confirm?: boolean;
  deep_research_max_subquestions?: number;
  deep_research_max_rounds?: number;
  deep_research_fetch_top?: number;
  deep_research_max_cited?: number;
}

export const configApi = {
  getRuntime: async (): Promise<RuntimeConfig> => {
    const { data } = await client.get('/config/runtime');
    return data;
  },
  updateRuntime: async (patch: RuntimeConfigUpdate): Promise<RuntimeConfig> => {
    const { data } = await client.put('/config/runtime', patch);
    return data;
  },
};
