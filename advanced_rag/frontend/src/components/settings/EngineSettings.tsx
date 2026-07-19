/**
 * EngineSettings — LLM engine status + reasoning effort, and the deep-research budget.
 *
 * Both read/write the same runtime-config endpoint (GET/PUT /config/runtime). Editable
 * values persist server-side and take effect immediately (no .env edit + restart):
 *   • reasoning effort  → gateway._reasoning_kwargs
 *   • research budget   → DeepResearchService
 * Exports two Grid cards so they slot into the Settings grid next to the built-ins.
 */
import { useState } from 'react';
import {
  Box, Card, CardContent, Typography, Chip, TextField, MenuItem, Slider,
  Button, Tooltip, alpha, Switch,
} from '@mui/material';
import {
  MemoryRounded, TravelExploreRounded, InfoOutlined, PsychologyRounded, SecurityRounded,
  StorageRounded,
} from '@mui/icons-material';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSnackbar } from 'notistack';
import { configApi, type RuntimeConfig, type RuntimeConfigUpdate } from '@/api/config';
import { useSectionStyles } from './sectionStyles';

function useRuntimeConfig() {
  return useQuery({ queryKey: ['config', 'runtime'], queryFn: configApi.getRuntime });
}

function InfoRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <Box sx={{
      display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 1.5,
      py: 1, borderBottom: (t) => `1px solid ${t.palette.divider}`, '&:last-child': { borderBottom: 'none' },
    }}>
      <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 500, fontSize: '0.82rem' }}>
        {label}
      </Typography>
      {children}
    </Box>
  );
}

/* ── LLM Engine card: model status + reasoning effort ──────────────────────── */
export function LlmEngineCard() {
  const { theme, isDark, cardSx, sectionHeaderSx } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();
  const { data, isLoading } = useRuntimeConfig();

  const setEffort = useMutation({
    mutationFn: (effort: 'low' | 'medium' | 'high') =>
      configApi.updateRuntime({ bedrock_reasoning_effort: effort }),
    onSuccess: (fresh) => {
      queryClient.setQueryData(['config', 'runtime'], fresh);
      enqueueSnackbar('Reasoning effort updated', { variant: 'success' });
    },
    onError: (e: Error) => enqueueSnackbar(`Update failed: ${e.message}`, { variant: 'error' }),
  });

  const llm = data?.llm;

  return (
    <Card sx={cardSx}>
      <CardContent sx={{ p: 3 }}>
        <Typography variant="h6" sx={sectionHeaderSx}>
          <MemoryRounded sx={{ fontSize: 18, color: theme.palette.primary.main }} />
          LLM Engine
        </Typography>

        {isLoading || !llm ? (
          <Typography variant="caption" color="text.disabled">Loading…</Typography>
        ) : (
          <>
            <InfoRow label="Active model">
              <Typography sx={{ fontFamily: 'ui-monospace, monospace', fontSize: '0.78rem', fontWeight: 700, wordBreak: 'break-all', textAlign: 'right' }}>
                {llm.active_model || '—'}
              </Typography>
            </InfoRow>
            <InfoRow label="Provider priority">
              <Chip label={llm.provider_priority} size="small" variant="outlined"
                sx={{ fontSize: '0.68rem', fontWeight: 700, maxWidth: 220 }} />
            </InfoRow>
            <InfoRow label="Reasoning effort">
              {llm.is_gpt_oss ? (
                <TextField
                  select size="small" value={llm.reasoning_effort}
                  onChange={(e) => setEffort.mutate(e.target.value as 'low' | 'medium' | 'high')}
                  disabled={setEffort.isPending}
                  sx={{ width: 130 }}
                  SelectProps={{ sx: { fontSize: '0.8rem', textTransform: 'capitalize' } }}
                >
                  {llm.reasoning_effort_options.map((o) => (
                    <MenuItem key={o} value={o} sx={{ fontSize: '0.8rem', textTransform: 'capitalize' }}>{o}</MenuItem>
                  ))}
                </TextField>
              ) : (
                <Chip label="n/a" size="small" variant="outlined" sx={{ fontSize: '0.68rem' }} />
              )}
            </InfoRow>
            <InfoRow label="Claude (Bedrock)">
              <Tooltip title={llm.claude_note} arrow>
                <Chip
                  icon={<PsychologyRounded sx={{ fontSize: '13px !important' }} />}
                  label={llm.claude_active ? 'Active' : 'Billing-blocked'}
                  size="small"
                  color={llm.claude_active ? 'success' : 'default'}
                  variant={llm.claude_active ? 'filled' : 'outlined'}
                  sx={{ fontSize: '0.68rem', fontWeight: 700 }}
                />
              </Tooltip>
            </InfoRow>

            {!llm.claude_active && (
              <Box sx={{
                mt: 1.75, p: 1.25, borderRadius: '8px', display: 'flex', gap: 1,
                bgcolor: alpha(theme.palette.info.main, isDark ? 0.1 : 0.06),
                border: `1px solid ${alpha(theme.palette.info.main, 0.25)}`,
              }}>
                <InfoOutlined sx={{ fontSize: 16, color: theme.palette.info.main, mt: '1px', flexShrink: 0 }} />
                <Typography variant="caption" color="text.secondary" sx={{ fontSize: '0.72rem', lineHeight: 1.5 }}>
                  {llm.claude_note}
                </Typography>
              </Box>
            )}

            {/* Agent orchestration budget — adaptive depth toggle + manual ceiling.
                Re-mount to re-seed on server change (key-reset pattern). */}
            {data?.agent && (
              <AgentBudgetEditor
                key={`${data.agent.max_iterations}-${data.agent.adaptive}-${data.agent.adaptive_llm}-${data.agent.verify_completion}`}
                initialIters={data.agent.max_iterations}
                initialAdaptive={data.agent.adaptive}
                initialAdaptiveLlm={data.agent.adaptive_llm}
                initialVerify={data.agent.verify_completion}
              />
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

/* Agent depth control: an "Adaptive" toggle (auto-pick rounds by complexity) plus the
   manual iterations slider. In adaptive mode the slider is the CEILING; otherwise it's a
   fixed round count. Both are always editable — commits on release / on toggle. */
function AgentBudgetEditor({ initialIters, initialAdaptive, initialAdaptiveLlm, initialVerify }: {
  initialIters: number; initialAdaptive: boolean; initialAdaptiveLlm: boolean; initialVerify: boolean;
}) {
  const { theme } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();
  const [iters, setIters] = useState(initialIters);
  const [adaptive, setAdaptive] = useState(initialAdaptive);
  const [adaptiveLlm, setAdaptiveLlm] = useState(initialAdaptiveLlm);
  const [verify, setVerify] = useState(initialVerify);

  const save = useMutation({
    mutationFn: (patch: RuntimeConfigUpdate) => configApi.updateRuntime(patch),
    onSuccess: (fresh) => queryClient.setQueryData(['config', 'runtime'], fresh),
    onError: (e: Error) => enqueueSnackbar(`Update failed: ${e.message}`, { variant: 'error' }),
  });

  return (
    <Box sx={{ mt: 2, pt: 1.75, borderTop: (t) => `1px solid ${t.palette.divider}` }}>
      {/* Adaptive toggle */}
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1 }}>
        <Tooltip title="Auto-pick how many think → act rounds to use per question: snappy for simple asks, deeper for complex / multi-step ones — never above the ceiling below." placement="top-start" arrow>
          <Typography variant="body2" sx={{ fontSize: '0.82rem', fontWeight: 500, cursor: 'help' }}>
            Adaptive depth
          </Typography>
        </Tooltip>
        <Switch
          size="small" checked={adaptive}
          onChange={(e) => {
            setAdaptive(e.target.checked);
            save.mutate({ agent_adaptive_iterations: e.target.checked });
            enqueueSnackbar(`Adaptive depth ${e.target.checked ? 'on' : 'off'}`, { variant: 'success' });
          }}
        />
      </Box>

      {/* AI complexity check — nested, only relevant when adaptive is on */}
      {adaptive && (
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, mt: 0.5, pl: 1.5 }}>
          <Tooltip title="Use a tiny, fast LLM call to judge each request's complexity instead of keyword heuristics — smarter routing, but adds one quick call before the answer starts. Falls back to heuristics if it's slow." placement="top-start" arrow>
            <Typography variant="body2" sx={{ fontSize: '0.78rem', fontWeight: 500, color: 'text.secondary', cursor: 'help' }}>
              AI complexity check <Box component="span" sx={{ color: 'text.disabled' }}>(smarter, slightly slower)</Box>
            </Typography>
          </Tooltip>
          <Switch
            size="small" checked={adaptiveLlm}
            onChange={(e) => {
              setAdaptiveLlm(e.target.checked);
              save.mutate({ agent_adaptive_llm: e.target.checked });
              enqueueSnackbar(`AI complexity check ${e.target.checked ? 'on' : 'off'}`, { variant: 'success' });
            }}
          />
        </Box>
      )}

      {/* Persist until satisfied — self-check the answer at finish, keep going if a
          concrete part of the request is still unmet (bounded). */}
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, mt: 1 }}>
        <Tooltip title="After the agent tries to finish, a quick self-check confirms your request is FULLY answered. If a concrete, fixable part is still missing, the agent keeps working and retries (bounded) instead of stopping early. Adds one fast LLM call at finish for research / data tasks." placement="top-start" arrow>
          <Typography variant="body2" sx={{ fontSize: '0.82rem', fontWeight: 500, cursor: 'help' }}>
            Persist until satisfied <Box component="span" sx={{ color: 'text.disabled', fontWeight: 400 }}>(verify &amp; retry)</Box>
          </Typography>
        </Tooltip>
        <Switch
          size="small" checked={verify}
          onChange={(e) => {
            setVerify(e.target.checked);
            save.mutate({ agent_verify_completion: e.target.checked });
            enqueueSnackbar(`Persist until satisfied ${e.target.checked ? 'on' : 'off'}`, { variant: 'success' });
          }}
        />
      </Box>

      {/* Manual iterations — ceiling in adaptive mode, fixed count otherwise */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', mb: 0.5, mt: 1.25 }}>
        <Tooltip title={adaptive
          ? 'Upper bound adaptive mode may reach for a complex task.'
          : 'Fixed number of think → act rounds the agent runs before it must answer.'}
          placement="top-start" arrow>
          <Typography variant="body2" sx={{ fontSize: '0.82rem', fontWeight: 500, cursor: 'help' }}>
            {adaptive ? 'Max iterations (ceiling)' : 'Agent max iterations'}
          </Typography>
        </Tooltip>
        <Typography sx={{ fontFamily: 'ui-monospace, monospace', fontSize: '0.82rem', fontWeight: 700, color: theme.palette.primary.main }}>
          {iters}
        </Typography>
      </Box>
      <Slider
        size="small" value={iters} min={3} max={30} step={1}
        onChange={(_, v) => setIters(v as number)}
        onChangeCommitted={(_, v) => {
          save.mutate({ agent_max_iterations: v as number });
          enqueueSnackbar('Agent max iterations updated', { variant: 'success' });
        }}
        sx={{ py: 0.5 }}
      />
    </Box>
  );
}

/* ── Action confirmations: MCP auto-confirm toggle (security-relevant) ───────── */
export function ActionConfirmCard() {
  const { theme, isDark, cardSx, sectionHeaderSx } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();
  const { data, isLoading } = useRuntimeConfig();
  const auto = data?.mcp_auto_confirm;

  const setAuto = useMutation({
    mutationFn: (v: boolean) => configApi.updateRuntime({ mcp_auto_confirm: v }),
    onSuccess: (fresh) => {
      queryClient.setQueryData(['config', 'runtime'], fresh);
      enqueueSnackbar(`Auto-confirm ${fresh.mcp_auto_confirm ? 'enabled' : 'disabled'}`, { variant: 'success' });
    },
    onError: (e: Error) => enqueueSnackbar(`Update failed: ${e.message}`, { variant: 'error' }),
  });

  const accent = auto ? theme.palette.warning.main : theme.palette.success.main;

  return (
    <Card sx={cardSx}>
      <CardContent sx={{ p: 3 }}>
        <Typography variant="h6" sx={sectionHeaderSx}>
          <SecurityRounded sx={{ fontSize: 18, color: theme.palette.warning.main }} />
          Action Confirmations
        </Typography>

        {isLoading || typeof auto !== 'boolean' ? (
          <Typography variant="caption" color="text.disabled">Loading…</Typography>
        ) : (
          <>
            <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2 }}>
              <Box>
                <Typography variant="body2" sx={{ fontWeight: 600, fontSize: '0.85rem' }}>
                  Auto-confirm MCP actions
                </Typography>
                <Typography variant="caption" color="text.secondary" sx={{ fontSize: '0.76rem', lineHeight: 1.55, display: 'block', mt: 0.25 }}>
                  When ON, the agent runs sensitive actions (send email, post to Slack, upload / delete files)
                  without the confirmation modal. Turn OFF to be asked before every sensitive action.
                </Typography>
              </Box>
              <Switch checked={auto} color="warning" disabled={setAuto.isPending}
                onChange={(e) => setAuto.mutate(e.target.checked)} />
            </Box>
            <Box sx={{
              mt: 1.75, p: 1.25, borderRadius: '8px', display: 'flex', gap: 1,
              bgcolor: alpha(accent, isDark ? 0.1 : 0.06), border: `1px solid ${alpha(accent, 0.25)}`,
            }}>
              <InfoOutlined sx={{ fontSize: 16, color: accent, mt: '1px', flexShrink: 0 }} />
              <Typography variant="caption" color="text.secondary" sx={{ fontSize: '0.72rem', lineHeight: 1.5 }}>
                {auto
                  ? 'Actions run immediately with no prompt — convenient, but the agent can send / post / delete without asking.'
                  : 'You will be asked to confirm before any sensitive action runs.'}
              </Typography>
            </Box>
          </>
        )}
      </CardContent>
    </Card>
  );
}

/* ── Database schema context: include per-column example values in NL2SQL prompt ── */
export function SchemaContextCard() {
  const { theme, isDark, cardSx, sectionHeaderSx } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();
  const { data, isLoading } = useRuntimeConfig();
  const on = data?.database?.sample_values;
  const count = data?.database?.sample_values_count ?? 3;

  const save = useMutation({
    mutationFn: (patch: RuntimeConfigUpdate) => configApi.updateRuntime(patch),
    onSuccess: (fresh) => queryClient.setQueryData(['config', 'runtime'], fresh),
    onError: (e: Error) => enqueueSnackbar(`Update failed: ${e.message}`, { variant: 'error' }),
  });

  const accent = on ? theme.palette.info.main : theme.palette.text.disabled;

  return (
    <Card sx={cardSx}>
      <CardContent sx={{ p: 3 }}>
        <Typography variant="h6" sx={sectionHeaderSx}>
          <StorageRounded sx={{ fontSize: 18, color: theme.palette.info.main }} />
          Database Schema Context
        </Typography>

        {isLoading || typeof on !== 'boolean' ? (
          <Typography variant="caption" color="text.disabled">Loading…</Typography>
        ) : (
          <>
            <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2 }}>
              <Box>
                <Typography variant="body2" sx={{ fontWeight: 600, fontSize: '0.85rem' }}>
                  Include example values in the schema
                </Typography>
                <Typography variant="caption" color="text.secondary" sx={{ fontSize: '0.76rem', lineHeight: 1.55, display: 'block', mt: 0.25 }}>
                  Feeds a few REAL example values per column (e.g. <em>Status → shipped, pending</em>) into the schema
                  the SQL model reads, so it learns value formats, enums and join keys — more accurate SQL, charts and
                  dashboards. OFF = no sample queries run and no data values leave your database.
                </Typography>
              </Box>
              <Switch checked={on} color="info" disabled={save.isPending}
                onChange={(e) => {
                  save.mutate({ db_schema_sample_values: e.target.checked });
                  enqueueSnackbar(`Example values ${e.target.checked ? 'on' : 'off'}`, { variant: 'success' });
                }} />
            </Box>

            {on && <SampleCountEditor key={count} initial={count} />}

            <Box sx={{
              mt: 1.75, p: 1.25, borderRadius: '8px', display: 'flex', gap: 1,
              bgcolor: alpha(accent, isDark ? 0.1 : 0.06), border: `1px solid ${alpha(accent, 0.25)}`,
            }}>
              <InfoOutlined sx={{ fontSize: 16, color: accent, mt: '1px', flexShrink: 0 }} />
              <Typography variant="caption" color="text.secondary" sx={{ fontSize: '0.72rem', lineHeight: 1.5 }}>
                {on
                  ? 'Sampled once per table at schema load (a cheap LIMIT read). Applies to SQLite, CSV and MySQL sources.'
                  : 'The model sees only column names + types — it may guess value formats. Turn ON for best SQL accuracy.'}
              </Typography>
            </Box>
          </>
        )}
      </CardContent>
    </Card>
  );
}

/* Example-values-per-column slider (1–10). Commits on release; key-reset seeds from server. */
function SampleCountEditor({ initial }: { initial: number }) {
  const { theme } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();
  const [n, setN] = useState(initial);

  const save = useMutation({
    mutationFn: (patch: RuntimeConfigUpdate) => configApi.updateRuntime(patch),
    onSuccess: (fresh) => queryClient.setQueryData(['config', 'runtime'], fresh),
    onError: (e: Error) => enqueueSnackbar(`Update failed: ${e.message}`, { variant: 'error' }),
  });

  return (
    <Box sx={{ mt: 1.75 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', mb: 0.5 }}>
        <Typography variant="body2" sx={{ fontSize: '0.82rem', fontWeight: 500 }}>Example values per column</Typography>
        <Typography sx={{ fontFamily: 'ui-monospace, monospace', fontSize: '0.82rem', fontWeight: 700, color: theme.palette.primary.main }}>
          {n}
        </Typography>
      </Box>
      <Slider
        size="small" value={n} min={1} max={10} step={1}
        onChange={(_, v) => setN(v as number)}
        onChangeCommitted={(_, v) => {
          save.mutate({ db_schema_sample_values_count: v as number });
          enqueueSnackbar('Sample count updated', { variant: 'success' });
        }}
        sx={{ py: 0.5 }}
      />
    </Box>
  );
}

/* ── Deep-research budget card: sliders (cost vs. depth) ────────────────────── */
type Budget = RuntimeConfig['deep_research'];
// The numeric deep-research override keys (the sliders write only these — not the
// reasoning-effort / agent-iterations / auto-confirm fields on RuntimeConfigUpdate).
type NumField =
  | 'deep_research_max_subquestions'
  | 'deep_research_max_rounds'
  | 'deep_research_fetch_top'
  | 'deep_research_max_cited';

const SLIDERS: Array<{ key: keyof Budget; field: NumField; label: string; min: number; max: number; hint: string }> = [
  { key: 'max_subquestions', field: 'deep_research_max_subquestions', label: 'Sub-questions', min: 1, max: 12, hint: 'How many angles the planner decomposes into' },
  { key: 'max_rounds', field: 'deep_research_max_rounds', label: 'Reflection rounds', min: 1, max: 5, hint: 'Search → reflect loops before answering' },
  { key: 'fetch_top', field: 'deep_research_fetch_top', label: 'Pages read / run', min: 0, max: 20, hint: 'Top pages fully scraped (Firecrawl) per run' },
  { key: 'max_cited', field: 'deep_research_max_cited', label: 'Max citations', min: 1, max: 30, hint: 'Sources cited in the final answer' },
];

export function DeepResearchBudgetCard() {
  const { theme, cardSx, sectionHeaderSx } = useSectionStyles();
  const { data, isLoading } = useRuntimeConfig();
  const budget = data?.deep_research;

  return (
    <Card sx={cardSx}>
      <CardContent sx={{ p: 3 }}>
        <Typography variant="h6" sx={sectionHeaderSx}>
          <TravelExploreRounded sx={{ fontSize: 18, color: theme.palette.secondary.main }} />
          Deep Research Budget
        </Typography>

        {isLoading || !budget ? (
          <Typography variant="caption" color="text.disabled">Loading…</Typography>
        ) : (
          // Re-mount (re-init local slider state) whenever the server value changes,
          // instead of syncing via an effect — the idiomatic React "key reset" pattern.
          <BudgetEditor key={SLIDERS.map((s) => budget[s.key]).join(',')} initial={budget} />
        )}
      </CardContent>
    </Card>
  );
}

/* Inner editor: seeds its slider draft from `initial` once (via the key on the parent). */
function BudgetEditor({ initial }: { initial: Budget }) {
  const { theme } = useSectionStyles();
  const { enqueueSnackbar } = useSnackbar();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Budget>(initial);

  const save = useMutation({
    mutationFn: (patch: RuntimeConfigUpdate) => configApi.updateRuntime(patch),
    onSuccess: (fresh) => {
      queryClient.setQueryData(['config', 'runtime'], fresh);
      enqueueSnackbar('Research budget saved', { variant: 'success' });
    },
    onError: (e: Error) => enqueueSnackbar(`Save failed: ${e.message}`, { variant: 'error' }),
  });

  const dirty = SLIDERS.some((s) => draft[s.key] !== initial[s.key]);

  const onSave = () => {
    const patch: RuntimeConfigUpdate = {};
    SLIDERS.forEach((s) => { patch[s.field] = draft[s.key] as number; });
    save.mutate(patch);
  };

  return (
    <>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2, fontSize: '0.8rem', lineHeight: 1.6 }}>
        Tune the deep-research planner — higher values dig deeper but cost more tokens and time.
      </Typography>
      {SLIDERS.map((s) => (
        <Box key={s.key} sx={{ mb: 1.5 }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
            <Tooltip title={s.hint} placement="top-start" arrow>
              <Typography variant="body2" sx={{ fontSize: '0.8rem', fontWeight: 500, cursor: 'help' }}>
                {s.label}
              </Typography>
            </Tooltip>
            <Typography sx={{ fontFamily: 'ui-monospace, monospace', fontSize: '0.82rem', fontWeight: 700, color: theme.palette.primary.main }}>
              {draft[s.key]}
            </Typography>
          </Box>
          <Slider
            size="small" value={draft[s.key]} min={s.min} max={s.max} step={1}
            onChange={(_, v) => setDraft({ ...draft, [s.key]: v as number })}
            sx={{ py: 1 }}
          />
        </Box>
      ))}
      <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1, mt: 1 }}>
        <Button size="small" onClick={() => setDraft(initial)}
          disabled={!dirty} sx={{ fontSize: '0.75rem', borderRadius: '6px' }}>
          Reset
        </Button>
        <Button size="small" variant="contained" disableElevation onClick={onSave}
          disabled={!dirty || save.isPending} sx={{ fontSize: '0.75rem', borderRadius: '6px' }}>
          {save.isPending ? 'Saving…' : 'Save'}
        </Button>
      </Box>
    </>
  );
}
