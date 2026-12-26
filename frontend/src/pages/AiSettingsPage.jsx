import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import {
  AlertTriangle,
  Check,
  KeyRound,
  MessageSquare,
  Inbox,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wand2,
  Zap,
} from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import EmptyState from '../components/EmptyState'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { aiApi } from '../services/aiApi'
import { toastVariants } from '../utils/motion'

const MAX_INSTRUCTION_CHARS = 4000
const MAX_PROFILE_CONTEXT_CHARS = 6000
const MAX_MODEL_CHARS = 160

const REPLY_MODE_OPTIONS = [
  {
    value: 'ai_reply',
    label: 'AI Reply',
    description: 'Uses the active AI provider, selected model, and channel AI instruction.',
  },
  {
    value: 'auto_reply',
    label: 'Auto Reply',
    description: 'Uses existing keyword/default rules and respects legacy Auto Reply toggles.',
  },
  {
    value: 'manual',
    label: 'Manual',
    description: 'Disables automatic replies for this channel; reply manually from the inbox.',
  },
]

function formatModeLabel(mode) {
  if (mode === 'ai_reply') return 'AI Reply'
  if (mode === 'auto_reply') return 'Auto Reply'
  if (mode === 'manual') return 'Manual'
  return mode || 'Unknown'
}

const PROVIDER_META = {
  gemini: {
    placeholder: 'AIza...',
    subtitle: 'Google Gemini API using server-side x-goog-api-key authentication.',
  },
  openai: {
    placeholder: 'sk-...',
    subtitle: 'OpenAI Chat Completions API with encrypted workspace credentials.',
  },
  openrouter: {
    placeholder: 'sk-or-...',
    subtitle: 'OpenRouter unified gateway across supported AI models.',
  },
  xkiro: {
    placeholder: 'Enter xKiro API key',
    subtitle: 'xKiro OpenAI-compatible API (vendor/model identifiers required).',
  },
}

function formatDateTime(iso) {
  if (!iso) return 'Never tested'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return 'Never tested'
  return dt.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function extractErrorMessage(err, fallback) {
  if (err?.code === 'ECONNABORTED') {
    return 'Request timed out while contacting the AI provider. Please try again.'
  }
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail.trim()
  return fallback
}

function getCardStatusBadge(prov) {
  if (prov.is_active) {
    return { status: 'connected', label: 'Active' }
  }
  if (prov.has_key) {
    return { status: 'replied', label: 'Configured' }
  }
  return { status: 'pending', label: 'Not Configured' }
}

function getTestStatusBadge(status) {
  if (status === 'ok') {
    return { status: 'success', label: 'Test Passed' }
  }
  if (status === 'failed') {
    return { status: 'failed', label: 'Test Failed' }
  }
  return { status: 'neutral', label: 'Not Tested' }
}

function InlineNotice({ notice, onDismiss }) {
  return (
    <AnimatePresence mode="wait">
      {notice && (
        <motion.div
          key={notice.text}
          variants={toastVariants}
          initial="initial"
          animate="animate"
          exit="exit"
          className="flex items-start justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs font-medium"
          style={
            notice.type === 'error'
              ? {
                  backgroundColor: 'var(--bg-offwhite)',
                  color: 'var(--text-on-offwhite)',
                  borderColor: 'var(--border-strong)',
                }
              : {
                  backgroundColor: 'var(--bg-subtle)',
                  color: 'var(--text-primary)',
                  borderColor: 'var(--border-strong)',
                }
          }
        >
          <div className="flex items-start gap-2 min-w-0">
            {notice.type === 'error' ? (
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            ) : (
              <Check className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            )}
            <span className="break-words">{notice.text}</span>
          </div>
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              className="shrink-0 rounded border border-current px-2 py-0.5 text-[10px] cursor-pointer"
            >
              Dismiss
            </button>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  )
}

export default function AiSettingsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [selectedProvider, setSelectedProvider] = useState('gemini')
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [statusNotice, setStatusNotice] = useState(null)
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)

  // Model selection draft (null = follow server selected_model for current provider)
  const [modelDraft, setModelDraft] = useState(null)
  const [customModelInput, setCustomModelInput] = useState('')
  const [modelNotice, setModelNotice] = useState(null)

  // Independent channel instruction drafts (null = follow server value)
  const [profileDraft, setProfileDraft] = useState(null)
  const [profileNotice, setProfileNotice] = useState(null)
  const [commentDraft, setCommentDraft] = useState(null)
  const [messengerDraft, setMessengerDraft] = useState(null)
  const [commentNotice, setCommentNotice] = useState(null)
  const [messengerNotice, setMessengerNotice] = useState(null)

  // Independent reply mode feedback
  const [commentModeNotice, setCommentModeNotice] = useState(null)
  const [messengerModeNotice, setMessengerModeNotice] = useState(null)

  const providersQueryKey = ['customer', user?.id, 'ai-providers']
  const settingsQueryKey = ['customer', user?.id, 'ai-settings']

  const providersQuery = useQuery({
    queryKey: providersQueryKey,
    queryFn: ({ signal }) => aiApi.getProviders({ signal }),
    enabled: Boolean(user?.id),
    staleTime: STALE_TIME.SETTINGS,
  })

  const settingsQuery = useQuery({
    queryKey: settingsQueryKey,
    queryFn: ({ signal }) => aiApi.getAISettings({ signal }),
    enabled: Boolean(user?.id),
    staleTime: STALE_TIME.SETTINGS,
  })

  const providers = providersQuery.data?.items || settingsQuery.data?.providers || []
  const settings = settingsQuery.data || {}
  const activeProviderKey = settings.active_ai_provider ?? providersQuery.data?.active_ai_provider ?? null
  const current =
    providers.find((p) => p.provider === selectedProvider) || providers[0] || null
  const meta = current ? PROVIDER_META[current.provider] || {} : {}
  const canLoadModels = Boolean(
    user?.id && current && (current.has_key || current.provider === 'xkiro'),
  )
  const modelsQueryKey = ['customer', user?.id, 'ai-models', current?.provider]

  const modelsQuery = useQuery({
    queryKey: modelsQueryKey,
    queryFn: ({ signal }) => aiApi.getProviderModels(current.provider, { signal }),
    enabled: canLoadModels,
    staleTime: STALE_TIME.SETTINGS,
  })

  const saveKeyMutation = useMutation({
    mutationFn: ({ provider, apiKey }) => aiApi.saveProvider(provider, { api_key: apiKey }),
    onSuccess: (saved) => {
      setApiKeyInput('')
      queryClient.invalidateQueries({ queryKey: providersQueryKey })
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      queryClient.invalidateQueries({ queryKey: modelsQueryKey })
      setStatusNotice({
        type: 'success',
        text: `${saved?.display_name || selectedProvider} API key saved securely (••••${saved?.key_last4 || ''}).`,
      })
    },
    onError: (err) => {
      setStatusNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to save AI provider API key.'),
      })
    },
  })

  const testMutation = useMutation({
    mutationFn: ({ provider }) => aiApi.testProvider(provider),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: providersQueryKey })
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      if (res?.ok) {
        const latency = typeof res.latency_ms === 'number' ? ` (${res.latency_ms} ms)` : ''
        setStatusNotice({
          type: 'success',
          text: `${res.message || 'Connection verified.'}${latency}`,
        })
      } else {
        const cat = res?.error_category ? `[${res.error_category}] ` : ''
        setStatusNotice({
          type: 'error',
          text: `${cat}${res?.message || 'Connection test failed.'}`,
        })
      }
    },
    onError: (err) => {
      queryClient.invalidateQueries({ queryKey: providersQueryKey })
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      setStatusNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Connection test failed.'),
      })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: ({ provider }) => aiApi.deleteProvider(provider),
    onSuccess: (res) => {
      setApiKeyInput('')
      setModelDraft(null)
      setCustomModelInput('')
      queryClient.invalidateQueries({ queryKey: providersQueryKey })
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      queryClient.invalidateQueries({ queryKey: modelsQueryKey })
      setStatusNotice({
        type: 'success',
        text: `Saved credential removed for ${res?.provider || selectedProvider}.`,
      })
    },
    onError: (err) => {
      setStatusNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to remove AI provider credential.'),
      })
    },
  })

  const activateMutation = useMutation({
    mutationFn: (providerKey) => aiApi.updateAISettings({ active_ai_provider: providerKey }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      queryClient.invalidateQueries({ queryKey: providersQueryKey })
      const label =
        providers.find((p) => p.provider === updated?.active_ai_provider)?.display_name ||
        updated?.active_ai_provider
      setStatusNotice({
        type: 'success',
        text: `${label} is now the active AI provider for your workspace.`,
      })
    },
    onError: (err) => {
      setStatusNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to activate AI provider.'),
      })
    },
  })

  const saveModelMutation = useMutation({
    mutationFn: (modelId) => aiApi.updateAISettings({ selected_model: modelId }),
    onSuccess: (updated) => {
      setModelDraft(null)
      setCustomModelInput('')
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      queryClient.invalidateQueries({ queryKey: providersQueryKey })
      setModelNotice({
        type: 'success',
        text: updated?.selected_model
          ? `Active model saved: ${updated.selected_model}`
          : 'Active model cleared.',
      })
    },
    onError: (err) => {
      setModelNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to save selected model.'),
      })
    },
  })

  const saveProfileContextMutation = useMutation({
    mutationFn: (contextText) =>
      aiApi.updateAISettings({ ai_profile_context: contextText }),
    onSuccess: () => {
      setProfileDraft(null)
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      setProfileNotice({
        type: 'success',
        text: 'Business & User Profile context saved. AI will use it when relevant questions arrive.',
      })
    },
    onError: (err) => {
      setProfileNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to save profile context.'),
      })
    },
  })

  const saveCommentInstructionMutation = useMutation({
    mutationFn: (instruction) =>
      aiApi.updateAISettings({ comment_ai_instruction: instruction }),
    onSuccess: () => {
      setCommentDraft(null)
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      setCommentNotice({
        type: 'success',
        text: 'Facebook Comment AI instruction saved.',
      })
    },
    onError: (err) => {
      setCommentNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to save Comment AI instruction.'),
      })
    },
  })

  const saveMessengerInstructionMutation = useMutation({
    mutationFn: (instruction) =>
      aiApi.updateAISettings({ messenger_ai_instruction: instruction }),
    onSuccess: () => {
      setMessengerDraft(null)
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      setMessengerNotice({
        type: 'success',
        text: 'Messenger AI instruction saved.',
      })
    },
    onError: (err) => {
      setMessengerNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to save Messenger AI instruction.'),
      })
    },
  })

  const saveCommentModeMutation = useMutation({
    mutationFn: (mode) => aiApi.updateAISettings({ comment_reply_mode: mode }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      setCommentModeNotice({
        type: 'success',
        text: `Comment reply mode updated to ${formatModeLabel(updated?.comment_reply_mode)}.`,
      })
    },
    onError: (err) => {
      setCommentModeNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to update Comment reply mode.'),
      })
    },
  })

  const saveMessengerModeMutation = useMutation({
    mutationFn: (mode) => aiApi.updateAISettings({ messenger_reply_mode: mode }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: settingsQueryKey })
      setMessengerModeNotice({
        type: 'success',
        text: `Messenger reply mode updated to ${formatModeLabel(updated?.messenger_reply_mode)}.`,
      })
    },
    onError: (err) => {
      setMessengerModeNotice({
        type: 'error',
        text: extractErrorMessage(err, 'Failed to update Messenger reply mode.'),
      })
    },
  })

  const enhanceMutation = useMutation({
    mutationFn: ({ target, draftText }) => aiApi.enhancePrompt(target, draftText),
    onSuccess: (res) => {
      const enhanced = String(res?.enhanced_text || '').trim()
      if (!enhanced) return
      if (res.target === 'profile') {
        setProfileDraft(enhanced)
        setProfileNotice({
          type: 'success',
          text: 'Profile structured with AI. Review and click Save Profile Details.',
        })
      } else if (res.target === 'comment') {
        setCommentDraft(enhanced)
        setCommentNotice({
          type: 'success',
          text: 'Comment instruction enhanced with AI. Review and click Save.',
        })
      } else if (res.target === 'messenger') {
        setMessengerDraft(enhanced)
        setMessengerNotice({
          type: 'success',
          text: 'Messenger instruction enhanced with AI. Review and click Save.',
        })
      }
    },
    onError: (err, vars) => {
      const notice = {
        type: 'error',
        text: extractErrorMessage(err, 'Unable to enhance prompt right now.'),
      }
      if (vars?.target === 'profile') setProfileNotice(notice)
      else if (vars?.target === 'comment') setCommentNotice(notice)
      else setMessengerNotice(notice)
    },
  })

  function handleEnhance(target, rawText) {
    const trimmed = String(rawText || '').trim()
    if (enhanceMutation.isPending) return
    if (trimmed.length < 3) {
      const notice = {
        type: 'error',
        text: 'Write a few rough details first (at least 3 characters), then click AI Enhance.',
      }
      if (target === 'profile') setProfileNotice(notice)
      else if (target === 'comment') setCommentNotice(notice)
      else setMessengerNotice(notice)
      return
    }
    if (target === 'profile') setProfileNotice(null)
    else if (target === 'comment') setCommentNotice(null)
    else setMessengerNotice(null)
    enhanceMutation.mutate({ target, draftText: trimmed })
  }

  const enhancingTarget = enhanceMutation.isPending ? enhanceMutation.variables?.target : null

  const isCredentialBusy =
    saveKeyMutation.isPending ||
    testMutation.isPending ||
    deleteMutation.isPending ||
    activateMutation.isPending

  const modelItems = modelsQuery.data?.items || []
  const isCurrentActive = Boolean(current && activeProviderKey === current.provider)
  const effectiveSelectedModel = modelDraft ?? (current?.selected_model || '')
  const profileContext = profileDraft ?? (settings.ai_profile_context || '')
  const profileChanged = profileDraft !== null && profileDraft !== (settings.ai_profile_context || '')
  const commentInstruction = commentDraft ?? (settings.comment_ai_instruction || '')
  const messengerInstruction = messengerDraft ?? (settings.messenger_ai_instruction || '')
  const commentChanged = commentDraft !== null && commentDraft !== (settings.comment_ai_instruction || '')
  const messengerChanged = messengerDraft !== null && messengerDraft !== (settings.messenger_ai_instruction || '')

  const commentReplyMode = settings.comment_reply_mode || 'auto_reply'
  const messengerReplyMode = settings.messenger_reply_mode || 'auto_reply'
  const activeProviderObj =
    providers.find((p) => p.provider === activeProviderKey) || null
  const aiMissingRequirements = []
  if (!activeProviderKey) {
    aiMissingRequirements.push('activate an AI provider')
  } else if (!activeProviderObj?.has_key) {
    aiMissingRequirements.push(`save an API key for ${activeProviderObj?.display_name || activeProviderKey}`)
  }
  if (!settings.selected_model) {
    aiMissingRequirements.push('select a model')
  }
  const isAiConfigReady = aiMissingRequirements.length === 0

  const isInitialLoading =
    (providersQuery.isLoading && !providersQuery.data) ||
    (settingsQuery.isLoading && !settingsQuery.data)
  const hasLoadError = providersQuery.isError || settingsQuery.isError

  function handleSelectProvider(providerKey) {
    if (providerKey === selectedProvider) return
    setSelectedProvider(providerKey)
    setApiKeyInput('')
    setModelDraft(null)
    setCustomModelInput('')
    setStatusNotice(null)
    setModelNotice(null)
  }

  function handleSaveKey(e) {
    e.preventDefault()
    if (!current || isCredentialBusy) return
    const trimmedKey = apiKeyInput.trim()
    if (!trimmedKey) {
      setStatusNotice({
        type: 'error',
        text: current.has_key
          ? 'Enter a new API key to replace the saved credential.'
          : 'Enter an API key before saving.',
      })
      return
    }
    setStatusNotice(null)
    saveKeyMutation.mutate({ provider: current.provider, apiKey: trimmedKey })
  }

  function handleTestConnection() {
    if (!current || !current.has_key || isCredentialBusy) return
    setStatusNotice(null)
    testMutation.mutate({ provider: current.provider })
  }

  function handleActivateProvider() {
    if (!current || !current.has_key || isCurrentActive || isCredentialBusy) return
    setStatusNotice(null)
    activateMutation.mutate(current.provider)
  }

  function handleConfirmDelete() {
    if (!current || !current.has_key || isCredentialBusy) return
    setStatusNotice(null)
    deleteMutation.mutate({ provider: current.provider })
  }

  function handleSaveModel(e) {
    e.preventDefault()
    if (!current || saveModelMutation.isPending) return
    if (!isCurrentActive) {
      setModelNotice({
        type: 'error',
        text: `Activate ${current.display_name} before setting its model as the workspace model.`,
      })
      return
    }
    const candidate = (customModelInput.trim() || effectiveSelectedModel.trim())
    if (!candidate) {
      setModelNotice({
        type: 'error',
        text: 'Select a model or enter a valid model ID.',
      })
      return
    }
    if (candidate.length > MAX_MODEL_CHARS) {
      setModelNotice({
        type: 'error',
        text: `Model ID must be ${MAX_MODEL_CHARS} characters or fewer.`,
      })
      return
    }
    if (current.provider === 'xkiro' && !candidate.includes('/')) {
      setModelNotice({
        type: 'error',
        text: "xKiro model IDs must include a vendor prefix (e.g. 'vendor/model').",
      })
      return
    }
    setModelNotice(null)
    saveModelMutation.mutate(candidate)
  }

  function handleSaveProfileContext(e) {
    e.preventDefault()
    if (saveProfileContextMutation.isPending) return
    if (profileContext.length > MAX_PROFILE_CONTEXT_CHARS) {
      setProfileNotice({
        type: 'error',
        text: `Profile context must be ${MAX_PROFILE_CONTEXT_CHARS} characters or fewer.`,
      })
      return
    }
    setProfileNotice(null)
    saveProfileContextMutation.mutate(profileContext)
  }

  function handleSaveCommentInstruction(e) {
    e.preventDefault()
    if (saveCommentInstructionMutation.isPending) return
    if (commentInstruction.length > MAX_INSTRUCTION_CHARS) {
      setCommentNotice({
        type: 'error',
        text: `Comment instruction must be ${MAX_INSTRUCTION_CHARS} characters or fewer.`,
      })
      return
    }
    setCommentNotice(null)
    saveCommentInstructionMutation.mutate(commentInstruction)
  }

  function handleSaveMessengerInstruction(e) {
    e.preventDefault()
    if (saveMessengerInstructionMutation.isPending) return
    if (messengerInstruction.length > MAX_INSTRUCTION_CHARS) {
      setMessengerNotice({
        type: 'error',
        text: `Messenger instruction must be ${MAX_INSTRUCTION_CHARS} characters or fewer.`,
      })
      return
    }
    setMessengerNotice(null)
    saveMessengerInstructionMutation.mutate(messengerInstruction)
  }

  function handleSelectCommentMode(nextMode) {
    if (saveCommentModeMutation.isPending || nextMode === commentReplyMode) return
    if (nextMode === 'ai_reply' && !isAiConfigReady) {
      setCommentModeNotice({
        type: 'error',
        text: `Complete AI configuration before enabling AI Reply: ${aiMissingRequirements.join(', ')}.`,
      })
      return
    }
    setCommentModeNotice(null)
    saveCommentModeMutation.mutate(nextMode)
  }

  function handleSelectMessengerMode(nextMode) {
    if (saveMessengerModeMutation.isPending || nextMode === messengerReplyMode) return
    if (nextMode === 'ai_reply' && !isAiConfigReady) {
      setMessengerModeNotice({
        type: 'error',
        text: `Complete AI configuration before enabling AI Reply: ${aiMissingRequirements.join(', ')}.`,
      })
      return
    }
    setMessengerModeNotice(null)
    saveMessengerModeMutation.mutate(nextMode)
  }

  function handleRefreshAll() {
    providersQuery.refetch()
    settingsQuery.refetch()
    if (canLoadModels) modelsQuery.refetch()
  }

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader
        title="AI Settings"
        subtitle="Manage encrypted BYOK credentials, select models, activate your provider, and configure channel-specific AI instructions."
        action={
          <button
            type="button"
            disabled={providersQuery.isFetching || settingsQuery.isFetching}
            onClick={handleRefreshAll}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${
                providersQuery.isFetching || settingsQuery.isFetching ? 'animate-spin' : ''
              }`}
            />
            <span>Refresh</span>
          </button>
        }
      />

      <InlineNotice notice={statusNotice} onDismiss={() => setStatusNotice(null)} />

      {isInitialLoading ? (
        <TableSkeleton rows={5} columns={3} />
      ) : hasLoadError ? (
        <div className="mj-surface rounded-xl p-6 text-center space-y-3">
          <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
            {extractErrorMessage(
              providersQuery.error || settingsQuery.error,
              'Unable to load AI settings right now.',
            )}
          </p>
          <button
            type="button"
            onClick={handleRefreshAll}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            Try Again
          </button>
        </div>
      ) : providers.length === 0 ? (
        <EmptyState
          icon={Sparkles}
          title="No AI providers available"
          description="Unable to retrieve supported AI providers from the backend."
        />
      ) : (
        <>
          {/* Workspace Active AI Summary */}
          <div className="mj-surface-subtle flex flex-col gap-2 rounded-xl px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span style={{ color: 'var(--text-secondary)' }}>Active Workspace Provider:</span>
              {activeProviderKey ? (
                <StatusBadge
                  status="connected"
                  label={
                    providers.find((p) => p.provider === activeProviderKey)?.display_name ||
                    activeProviderKey
                  }
                />
              ) : (
                <StatusBadge status="pending" label="None Activated" />
              )}
              {settings.selected_model && (
                <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
                  · Model: {settings.selected_model}
                </span>
              )}
            </div>
            {!activeProviderKey && (
              <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                Save an API key and click Activate Provider below.
              </span>
            )}
          </div>

          {/* Provider Status Cards Grid */}
          <section className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {providers.map((prov) => {
              const isSelected = current?.provider === prov.provider
              const cardBadge = getCardStatusBadge(prov)
              const testBadge = getTestStatusBadge(prov.last_test_status)
              return (
                <button
                  key={prov.provider}
                  type="button"
                  onClick={() => handleSelectProvider(prov.provider)}
                  className="rounded-xl border p-4 text-left transition-colors cursor-pointer space-y-3"
                  style={{
                    backgroundColor: isSelected
                      ? 'var(--bg-surface-elevated)'
                      : 'var(--bg-surface)',
                    borderColor: isSelected
                      ? 'var(--border-focus)'
                      : 'var(--border-subtle)',
                  }}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <span
                        className="block truncate text-sm font-semibold"
                        style={{ color: 'var(--text-primary)' }}
                      >
                        {prov.display_name}
                      </span>
                      <span
                        className="mt-0.5 block text-[11px]"
                        style={{ color: 'var(--text-muted)' }}
                      >
                        {prov.has_key
                          ? `Key saved: ••••${prov.key_last4 || ''}`
                          : 'No API key saved'}
                      </span>
                    </div>
                    <StatusBadge status={cardBadge.status} label={cardBadge.label} />
                  </div>

                  <div
                    className="grid grid-cols-2 gap-2 border-t pt-2.5 text-[11px]"
                    style={{ borderColor: 'var(--border-subtle)' }}
                  >
                    <div className="min-w-0">
                      <span className="block" style={{ color: 'var(--text-muted)' }}>
                        Selected Model
                      </span>
                      <span
                        className="mt-0.5 block truncate font-medium"
                        style={{ color: 'var(--text-secondary)' }}
                      >
                        {prov.selected_model || 'Not selected'}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <span className="block" style={{ color: 'var(--text-muted)' }}>
                        Last Test
                      </span>
                      <div className="mt-0.5 flex items-center gap-1.5">
                        <StatusBadge status={testBadge.status} label={testBadge.label} />
                      </div>
                    </div>
                  </div>

                  <div
                    className="flex items-center justify-between gap-2 text-[11px]"
                    style={{ color: 'var(--text-muted)' }}
                  >
                    <span>Tested: {formatDateTime(prov.last_tested_at)}</span>
                  </div>

                  {prov.last_test_status === 'failed' && prov.last_test_error && (
                    <p
                      className="line-clamp-2 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium"
                      style={{
                        backgroundColor: 'var(--bg-offwhite)',
                        color: 'var(--text-on-offwhite)',
                        borderColor: 'var(--border-strong)',
                      }}
                    >
                      {prov.last_test_error}
                    </p>
                  )}
                </button>
              )
            })}
          </section>

          {/* Selected Provider Credential Management Panel */}
          {current && (
            <form onSubmit={handleSaveKey} className="mj-surface space-y-4 rounded-xl p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2
                      className="text-sm font-semibold"
                      style={{ color: 'var(--text-primary)' }}
                    >
                      {current.display_name} Credentials
                    </h2>
                    <StatusBadge
                      status={getCardStatusBadge(current).status}
                      label={getCardStatusBadge(current).label}
                    />
                  </div>
                  <p className="mt-0.5 text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {meta.subtitle || 'Encrypted per-workspace API credential.'}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {current.has_key && !isCurrentActive && (
                    <motion.button
                      type="button"
                      whileTap={{ scale: 0.97 }}
                      disabled={isCredentialBusy}
                      onClick={handleActivateProvider}
                      className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                    >
                      <Check className="h-3.5 w-3.5" />
                      <span>
                        {activateMutation.isPending ? 'Activating...' : 'Activate Provider'}
                      </span>
                    </motion.button>
                  )}
                  {current.has_key && (
                    <button
                      type="button"
                      disabled={isCredentialBusy}
                      onClick={() => setConfirmDeleteOpen(true)}
                      className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      <span>{deleteMutation.isPending ? 'Removing...' : 'Remove Key'}</span>
                    </button>
                  )}
                </div>
              </div>

              <div className="space-y-2">
                <label
                  htmlFor={`ai-key-${current.provider}`}
                  className="flex items-center gap-1.5 text-xs font-medium"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  <span>
                    {current.has_key
                      ? `Replace API Key (Saved: ••••${current.key_last4 || ''})`
                      : 'API Key'}
                  </span>
                </label>
                <input
                  id={`ai-key-${current.provider}`}
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  disabled={isCredentialBusy}
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder={
                    current.has_key
                      ? `Leave blank to keep ••••${current.key_last4 || ''}, or paste a new key`
                      : meta.placeholder || 'Paste API key'
                  }
                  className="mj-input w-full rounded-lg px-3 py-2 text-sm disabled:opacity-60"
                />
                <p
                  className="flex items-center gap-1.5 text-[11px]"
                  style={{ color: 'var(--text-muted)' }}
                >
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    Keys are encrypted server-side per workspace and never stored in browser
                    storage or returned in full. Testing never activates a provider automatically.
                  </span>
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <motion.button
                  type="submit"
                  whileTap={{ scale: 0.97 }}
                  disabled={isCredentialBusy || !apiKeyInput.trim()}
                  className="mj-btn-primary rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
                >
                  {saveKeyMutation.isPending
                    ? 'Saving...'
                    : current.has_key
                      ? 'Update API Key'
                      : 'Save API Key'}
                </motion.button>

                <motion.button
                  type="button"
                  whileTap={{ scale: 0.97 }}
                  disabled={!current.has_key || isCredentialBusy}
                  onClick={handleTestConnection}
                  className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
                >
                  <Zap className="h-3.5 w-3.5" />
                  <span>{testMutation.isPending ? 'Testing...' : 'Test Connection'}</span>
                </motion.button>
              </div>
            </form>
          )}

          {/* Model Selection Panel */}
          {current && (
            <form onSubmit={handleSaveModel} className="mj-surface space-y-4 rounded-xl p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2
                      className="text-sm font-semibold"
                      style={{ color: 'var(--text-primary)' }}
                    >
                      Model Selection — {current.display_name}
                    </h2>
                    {isCurrentActive && <StatusBadge status="connected" label="Active Provider" />}
                  </div>
                  <p className="mt-0.5 text-xs" style={{ color: 'var(--text-secondary)' }}>
                    Models are fetched live from {current.display_name}. Exact model IDs are
                    preserved when saving.
                  </p>
                </div>

                <button
                  type="button"
                  disabled={!canLoadModels || modelsQuery.isFetching}
                  onClick={() => {
                    setModelNotice(null)
                    modelsQuery.refetch()
                  }}
                  className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${modelsQuery.isFetching ? 'animate-spin' : ''}`}
                  />
                  <span>Refresh Models</span>
                </button>
              </div>

              <InlineNotice notice={modelNotice} onDismiss={() => setModelNotice(null)} />

              {!canLoadModels ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  Save an API key for {current.display_name} to load available models.
                </p>
              ) : modelsQuery.isLoading && !modelsQuery.data ? (
                <TableSkeleton rows={2} columns={2} />
              ) : modelsQuery.isError ? (
                <div
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border px-3.5 py-2.5 text-xs"
                  style={{
                    backgroundColor: 'var(--bg-offwhite)',
                    color: 'var(--text-on-offwhite)',
                    borderColor: 'var(--border-strong)',
                  }}
                >
                  <span>
                    {extractErrorMessage(
                      modelsQuery.error,
                      `Unable to load models from ${current.display_name}.`,
                    )}
                  </span>
                  <button
                    type="button"
                    onClick={() => modelsQuery.refetch()}
                    className="rounded border border-current px-2.5 py-1 text-[11px] font-medium cursor-pointer"
                  >
                    Retry
                  </button>
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor={`ai-model-select-${current.provider}`}
                      className="mb-1 block text-xs font-medium"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      Available Models ({modelItems.length})
                    </label>
                    {modelItems.length === 0 ? (
                      <p
                        className="rounded-lg border px-3 py-2 text-xs"
                        style={{
                          borderColor: 'var(--border-subtle)',
                          color: 'var(--text-muted)',
                        }}
                      >
                        No models returned by {current.display_name}.
                      </p>
                    ) : (
                      <select
                        id={`ai-model-select-${current.provider}`}
                        disabled={!isCurrentActive || saveModelMutation.isPending}
                        value={effectiveSelectedModel}
                        onChange={(e) => {
                          setModelDraft(e.target.value)
                          setCustomModelInput('')
                          setModelNotice(null)
                        }}
                        className="mj-input w-full rounded-lg px-3 py-2 text-sm disabled:opacity-60"
                      >
                        <option value="">Select a model...</option>
                        {effectiveSelectedModel &&
                          !modelItems.some((m) => m.id === effectiveSelectedModel) && (
                            <option value={effectiveSelectedModel}>
                              {effectiveSelectedModel}
                            </option>
                          )}
                        {modelItems.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.display_name || m.id}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>

                  <div>
                    <label
                      htmlFor={`ai-model-custom-${current.provider}`}
                      className="mb-1 block text-xs font-medium"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      Custom Model ID (Optional)
                    </label>
                    <input
                      id={`ai-model-custom-${current.provider}`}
                      type="text"
                      maxLength={MAX_MODEL_CHARS}
                      disabled={!isCurrentActive || saveModelMutation.isPending}
                      value={customModelInput}
                      onChange={(e) => {
                        setCustomModelInput(e.target.value)
                        setModelNotice(null)
                      }}
                      placeholder={
                        current.provider === 'xkiro'
                          ? 'vendor/model-id (required format)'
                          : 'Enter exact model ID override'
                      }
                      className="mj-input w-full rounded-lg px-3 py-2 text-sm disabled:opacity-60"
                    />
                    {current.provider === 'xkiro' && (
                      <p className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        xKiro model IDs must include a vendor prefix (&quot;vendor/model&quot;).
                      </p>
                    )}
                  </div>
                </div>
              )}

              {canLoadModels && !isCurrentActive && (
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  {current.has_key
                    ? `Activate ${current.display_name} above to save a model as the active workspace model.`
                    : `Save an API key and activate ${current.display_name} to save a model.`}
                </p>
              )}

              <div className="flex flex-wrap items-center gap-2">
                <motion.button
                  type="submit"
                  whileTap={{ scale: 0.97 }}
                  disabled={!isCurrentActive || saveModelMutation.isPending}
                  className="mj-btn-primary rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
                >
                  {saveModelMutation.isPending ? 'Saving Model...' : 'Save Model'}
                </motion.button>
              </div>
            </form>
          )}

          {/* Workspace-Level Channel Reply Modes */}
          <section className="space-y-4">
            {!isAiConfigReady && (
              <div
                className="flex items-start gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  color: 'var(--text-on-offwhite)',
                  borderColor: 'var(--border-strong)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  AI Reply requires complete configuration: {aiMissingRequirements.join(', ')}.
                </span>
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {/* Facebook Comment Reply Mode */}
              <div className="mj-surface space-y-3 rounded-xl p-5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <MessageSquare className="h-4 w-4 shrink-0" style={{ color: 'var(--text-secondary)' }} />
                      <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                        Facebook Comment Reply Mode
                      </h3>
                    </div>
                    <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Workspace default for incoming Facebook post comments.
                    </p>
                  </div>
                  <StatusBadge
                    status={commentReplyMode === 'ai_reply' ? 'connected' : commentReplyMode === 'auto_reply' ? 'auto' : 'neutral'}
                    label={formatModeLabel(commentReplyMode)}
                  />
                </div>

                <div className="space-y-2" role="radiogroup" aria-label="Facebook Comment Reply Mode">
                  {REPLY_MODE_OPTIONS.map((opt) => {
                    const selected = commentReplyMode === opt.value
                    const disabled = saveCommentModeMutation.isPending
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        disabled={disabled}
                        onClick={() => handleSelectCommentMode(opt.value)}
                        className="w-full rounded-lg border px-3 py-2.5 text-left transition-colors cursor-pointer disabled:opacity-60"
                        style={{
                          backgroundColor: selected ? 'var(--bg-surface-elevated)' : 'var(--bg-subtle)',
                          borderColor: selected ? 'var(--border-focus)' : 'var(--border-subtle)',
                        }}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                            {opt.label}
                          </span>
                          {selected && <Check className="h-3.5 w-3.5" style={{ color: 'var(--text-primary)' }} />}
                        </div>
                        <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {opt.description}
                        </p>
                      </button>
                    )
                  })}
                </div>

                {commentReplyMode === 'auto_reply' && (
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Keyword rules, default replies, and legacy Auto Reply toggle are managed in{' '}
                    <Link to="/reply-settings" className="underline" style={{ color: 'var(--text-primary)' }}>
                      Reply Settings
                    </Link>
                    .
                  </p>
                )}
                {commentReplyMode === 'manual' && (
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Automatic comment replies are disabled. Reply manually from Comment Manager.
                  </p>
                )}

                <InlineNotice
                  notice={commentModeNotice}
                  onDismiss={() => setCommentModeNotice(null)}
                />
              </div>

              {/* Messenger Reply Mode */}
              <div className="mj-surface space-y-3 rounded-xl p-5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <Inbox className="h-4 w-4 shrink-0" style={{ color: 'var(--text-secondary)' }} />
                      <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                        Messenger Reply Mode
                      </h3>
                    </div>
                    <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Workspace default for incoming Facebook Messenger messages.
                    </p>
                  </div>
                  <StatusBadge
                    status={messengerReplyMode === 'ai_reply' ? 'connected' : messengerReplyMode === 'auto_reply' ? 'auto' : 'neutral'}
                    label={formatModeLabel(messengerReplyMode)}
                  />
                </div>

                <div className="space-y-2" role="radiogroup" aria-label="Messenger Reply Mode">
                  {REPLY_MODE_OPTIONS.map((opt) => {
                    const selected = messengerReplyMode === opt.value
                    const disabled = saveMessengerModeMutation.isPending
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        disabled={disabled}
                        onClick={() => handleSelectMessengerMode(opt.value)}
                        className="w-full rounded-lg border px-3 py-2.5 text-left transition-colors cursor-pointer disabled:opacity-60"
                        style={{
                          backgroundColor: selected ? 'var(--bg-surface-elevated)' : 'var(--bg-subtle)',
                          borderColor: selected ? 'var(--border-focus)' : 'var(--border-subtle)',
                        }}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                            {opt.label}
                          </span>
                          {selected && <Check className="h-3.5 w-3.5" style={{ color: 'var(--text-primary)' }} />}
                        </div>
                        <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {opt.description}
                        </p>
                      </button>
                    )
                  })}
                </div>

                {messengerReplyMode === 'auto_reply' && (
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Keyword rules, default replies, and legacy Auto Reply toggle are managed in{' '}
                    <Link to="/reply-settings" className="underline" style={{ color: 'var(--text-primary)' }}>
                      Reply Settings
                    </Link>
                    .
                  </p>
                )}
                {messengerReplyMode === 'manual' && (
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Automatic Messenger replies are disabled. Reply manually from Messenger Inbox.
                  </p>
                )}

                <InlineNotice
                  notice={messengerModeNotice}
                  onDismiss={() => setMessengerModeNotice(null)}
                />
              </div>
            </div>
          </section>

          {/* Shared Business / User Profile System Instruction */}
          <form
            onSubmit={handleSaveProfileContext}
            className="mj-surface space-y-3 rounded-xl p-5"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <Sparkles className="h-4 w-4 shrink-0" style={{ color: 'var(--text-secondary)' }} />
                  <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                    Business &amp; User Profile Details (System Instruction)
                  </h3>
                </div>
                <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Add details about yourself, your brand, products, prices, delivery charge,
                  location, or opening hours. Both Comment AI and Messenger AI will answer from
                  here when a relevant question arrives.
                </p>
              </div>
              <StatusBadge status="connected" label="Shared" />
            </div>

            <textarea
              id="ai-profile-context"
              rows={7}
              maxLength={MAX_PROFILE_CONTEXT_CHARS}
              disabled={saveProfileContextMutation.isPending}
              value={profileContext}
              onChange={(e) => {
                setProfileDraft(e.target.value)
                setProfileNotice(null)
              }}
              placeholder={
                'Example:\n- Name / Brand: ...\n- Location / Delivery area: ...\n- Delivery charge: Dhaka 60 BDT, outside Dhaka 120 BDT\n- Opening hours: ...\n- Products / Services / Pricing: ...\n- Contact / Order process: ...'
              }
              className="mj-input w-full rounded-lg px-3 py-2 text-xs leading-relaxed disabled:opacity-60"
            />

            <div
              className="flex items-center justify-between gap-2 text-[11px]"
              style={{ color: 'var(--text-muted)' }}
            >
              <span>
                {profileContext.length} / {MAX_PROFILE_CONTEXT_CHARS}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  title="Turn rough notes into a clean profile prompt with AI"
                  disabled={enhanceMutation.isPending || profileContext.trim().length < 3}
                  onClick={() => handleEnhance('profile', profileContext)}
                  className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                >
                  <Wand2 className={`h-3.5 w-3.5 ${enhancingTarget === 'profile' ? 'animate-spin' : ''}`} />
                  <span>{enhancingTarget === 'profile' ? 'Generating...' : 'AI Improve'}</span>
                </button>
                <motion.button
                  type="submit"
                  whileTap={{ scale: 0.97 }}
                  disabled={saveProfileContextMutation.isPending || !profileChanged}
                  className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                >
                  {saveProfileContextMutation.isPending ? 'Saving...' : 'Save Profile Details'}
                </motion.button>
              </div>
            </div>

            <InlineNotice notice={profileNotice} onDismiss={() => setProfileNotice(null)} />
          </form>

          {/* Separate Channel-Specific AI Instructions */}
          <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {/* Facebook Comment AI Instruction */}
            <form
              onSubmit={handleSaveCommentInstruction}
              className="mj-surface flex flex-col gap-3 rounded-xl p-5"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <MessageSquare className="h-4 w-4 shrink-0" style={{ color: 'var(--text-secondary)' }} />
                    <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                      Facebook Comment AI Instruction
                    </h3>
                  </div>
                  <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Applies independently to Facebook post comment AI replies.
                  </p>
                </div>
              </div>

              <textarea
                id="comment-ai-instruction"
                rows={6}
                maxLength={MAX_INSTRUCTION_CHARS}
                disabled={saveCommentInstructionMutation.isPending}
                value={commentInstruction}
                onChange={(e) => {
                  setCommentDraft(e.target.value)
                  setCommentNotice(null)
                }}
                placeholder="Write instructions for Facebook comment replies (e.g. tone, language, length)..."
                className="mj-input w-full flex-1 rounded-lg px-3 py-2 text-xs leading-relaxed disabled:opacity-60"
              />

              <div className="flex items-center justify-between gap-2 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                <span>
                  {commentInstruction.length} / {MAX_INSTRUCTION_CHARS}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    title="Turn rough notes into a polished Comment AI instruction"
                    disabled={enhanceMutation.isPending || commentInstruction.trim().length < 3}
                    onClick={() => handleEnhance('comment', commentInstruction)}
                    className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                  >
                    <Wand2 className={`h-3.5 w-3.5 ${enhancingTarget === 'comment' ? 'animate-spin' : ''}`} />
                    <span>{enhancingTarget === 'comment' ? 'Generating...' : 'AI Improve'}</span>
                  </button>
                  <motion.button
                    type="submit"
                    whileTap={{ scale: 0.97 }}
                    disabled={saveCommentInstructionMutation.isPending || !commentChanged}
                    className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                  >
                    {saveCommentInstructionMutation.isPending ? 'Saving...' : 'Save Comment Instruction'}
                  </motion.button>
                </div>
              </div>

              <InlineNotice notice={commentNotice} onDismiss={() => setCommentNotice(null)} />
            </form>

            {/* Messenger AI Instruction */}
            <form
              onSubmit={handleSaveMessengerInstruction}
              className="mj-surface flex flex-col gap-3 rounded-xl p-5"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <Inbox className="h-4 w-4 shrink-0" style={{ color: 'var(--text-secondary)' }} />
                    <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                      Messenger AI Instruction
                    </h3>
                  </div>
                  <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Applies independently to Facebook Messenger AI replies.
                  </p>
                </div>
              </div>

              <textarea
                id="messenger-ai-instruction"
                rows={6}
                maxLength={MAX_INSTRUCTION_CHARS}
                disabled={saveMessengerInstructionMutation.isPending}
                value={messengerInstruction}
                onChange={(e) => {
                  setMessengerDraft(e.target.value)
                  setMessengerNotice(null)
                }}
                placeholder="Write instructions for Messenger replies (e.g. helpful tone, concise answers)..."
                className="mj-input w-full flex-1 rounded-lg px-3 py-2 text-xs leading-relaxed disabled:opacity-60"
              />

              <div className="flex items-center justify-between gap-2 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                <span>
                  {messengerInstruction.length} / {MAX_INSTRUCTION_CHARS}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    title="Turn rough notes into a polished Messenger AI instruction"
                    disabled={enhanceMutation.isPending || messengerInstruction.trim().length < 3}
                    onClick={() => handleEnhance('messenger', messengerInstruction)}
                    className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                  >
                    <Wand2 className={`h-3.5 w-3.5 ${enhancingTarget === 'messenger' ? 'animate-spin' : ''}`} />
                    <span>{enhancingTarget === 'messenger' ? 'Generating...' : 'AI Improve'}</span>
                  </button>
                  <motion.button
                    type="submit"
                    whileTap={{ scale: 0.97 }}
                    disabled={saveMessengerInstructionMutation.isPending || !messengerChanged}
                    className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
                  >
                    {saveMessengerInstructionMutation.isPending ? 'Saving...' : 'Save Messenger Instruction'}
                  </motion.button>
                </div>
              </div>

              <InlineNotice notice={messengerNotice} onDismiss={() => setMessengerNotice(null)} />
            </form>
          </section>
        </>
      )}

      <ConfirmDialog
        open={confirmDeleteOpen}
        onClose={() => setConfirmDeleteOpen(false)}
        onConfirm={handleConfirmDelete}
        title={`Remove ${current?.display_name || 'provider'} API key?`}
        description="This permanently deletes the saved encrypted credential from your workspace. If this provider is currently active, it will be deactivated."
        confirmLabel="Remove Key"
        cancelLabel="Cancel"
      />
    </div>
  )
}
