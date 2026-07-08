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
  Button, Tooltip, alpha,
} from '@mui/material';
import {
  MemoryRounded, TravelExploreRounded, InfoOutlined, PsychologyRounded,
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
          </>
        )}
      </CardContent>
    </Card>
  );
}

/* ── Deep-research budget card: sliders (cost vs. depth) ────────────────────── */
type Budget = RuntimeConfig['deep_research'];
// The numeric override keys (excludes the string reasoning-effort field).
type NumField = Exclude<keyof RuntimeConfigUpdate, 'bedrock_reasoning_effort'>;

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
