import { useState } from 'react'
import { AlertTriangle, Check, KeyRound, Sparkles, Trash2 } from 'lucide-react'
import DemoDataBadge from '../components/DemoDataBadge'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { DEMO_AI_PROVIDERS } from '../data/saasDemoData'

export default function AiSettingsPage() {
  const [providers, setProviders] = useState(() =>
    DEMO_AI_PROVIDERS.map((p) => ({
      ...p,
      apiKeyInput: '',
      maskedKey: '',
      selectedModel: p.models[0],
      customModel: '',
      configured: false,
    })),
  )
  const [selectedId, setSelectedId] = useState('gemini')
  const [activeProviderId, setActiveProviderId] = useState(null)
  const [commentAiEnabled, setCommentAiEnabled] = useState(false)
  const [messengerAiEnabled, setMessengerAiEnabled] = useState(false)
  const [commentInstruction, setCommentInstruction] = useState(
    'You are a concise, polite customer support assistant. Reply briefly and invite complex inquiries to Messenger.',
  )
  const [messengerInstruction, setMessengerInstruction] = useState(
    'You are a friendly Facebook Messenger assistant. Keep responses short, clear, and helpful.',
  )
  const [statusNotice, setStatusNotice] = useState(null)

  const current = providers.find((p) => p.id === selectedId) || providers[0]

  function updateCurrent(patch) {
    setProviders((prev) => prev.map((p) => (p.id === current.id ? { ...p, ...patch } : p)))
  }

  function handleSaveProvider(e) {
    e.preventDefault()
    const key = current.apiKeyInput.trim()
    if (!key && !current.configured) {
      setStatusNotice({
        type: 'error',
        text: 'Enter an API key before saving (stored only in local demo memory, never sent or persisted).',
      })
      return
    }
    const last4 = key ? key.slice(-4) : current.maskedKey.slice(-4)
    updateCurrent({
      configured: true,
      maskedKey: `••••${last4}`,
      apiKeyInput: '',
    })
    setActiveProviderId(current.id)
    setStatusNotice({
      type: 'info',
      text: `${current.name} UI state updated locally (demo only — backend AI API is not wired yet).`,
    })
  }

  function handleRemoveCredential() {
    updateCurrent({ configured: false, maskedKey: '', apiKeyInput: '' })
    if (activeProviderId === current.id) setActiveProviderId(null)
    setStatusNotice({ type: 'info', text: `${current.name} credential cleared from local UI state.` })
  }

  function handleTestConnection() {
    setStatusNotice({
      type: 'error',
      text: `Cannot test live ${current.name} connection in UI demo mode. Backend AI endpoints are not connected yet.`,
    })
  }

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader
        title="AI Settings"
        subtitle="Configure BYOK AI providers, models, and separate system instructions for Comments and Messenger."
        action={<DemoDataBadge label="DEMO UI ONLY" note="No API keys are saved or sent to any server." />}
      />

      {statusNotice && (
        <div
          className="flex items-start gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={
            statusNotice.type === 'error'
              ? { backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)', borderColor: 'var(--border-strong)' }
              : { backgroundColor: 'var(--bg-subtle)', color: 'var(--text-primary)', borderColor: 'var(--border-strong)' }
          }
        >
          {statusNotice.type === 'error' ? (
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <Check className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <span>{statusNotice.text}</span>
        </div>
      )}

      {/* Provider Selector Grid */}
      <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {providers.map((prov) => {
          const isSelected = prov.id === selectedId
          const isActive = prov.id === activeProviderId
          return (
            <button
              key={prov.id}
              type="button"
              onClick={() => {
                setSelectedId(prov.id)
                setStatusNotice(null)
              }}
              className="rounded-xl border p-4 text-left transition-colors cursor-pointer space-y-2"
              style={{
                backgroundColor: isSelected ? 'var(--bg-surface-elevated)' : 'var(--bg-surface)',
                borderColor: isSelected ? 'var(--border-focus)' : 'var(--border-subtle)',
              }}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {prov.name}
                </span>
                <Sparkles className="h-3.5 w-3.5" style={{ color: 'var(--text-secondary)' }} />
              </div>
              <StatusBadge
                status={isActive ? 'connected' : 'pending'}
                label={isActive ? 'Active (Demo)' : prov.configured ? `Set ${prov.maskedKey}` : 'Not configured'}
              />
            </button>
          )
        })}
      </section>

      {/* Active Provider Form */}
      <form onSubmit={handleSaveProvider} className="mj-surface space-y-4 rounded-xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              {current.name} Configuration
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              {current.subtitle}
            </p>
          </div>
          {current.configured && (
            <button
              type="button"
              onClick={handleRemoveCredential}
              className="mj-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs cursor-pointer"
            >
              <Trash2 className="h-3 w-3" />
              Remove Key
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
              <KeyRound className="h-3.5 w-3.5" />
              <span>API Key {current.configured ? `(Saved: ${current.maskedKey})` : ''}</span>
            </label>
            <input
              type="password"
              autoComplete="off"
              value={current.apiKeyInput}
              onChange={(e) => updateCurrent({ apiKeyInput: e.target.value })}
              placeholder={current.placeholder}
              className="mj-input w-full rounded-lg px-3 py-2 text-sm"
            />
            <p className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
              Demo UI only — never stored in localStorage or transmitted.
            </p>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
              Model
            </label>
            <select
              value={current.selectedModel}
              onChange={(e) => updateCurrent({ selectedModel: e.target.value })}
              className="mj-input w-full rounded-lg px-3 py-2 text-sm"
            >
              {current.models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={current.customModel}
              onChange={(e) => updateCurrent({ customModel: e.target.value })}
              placeholder="Or enter custom vendor/model ID..."
              className="mj-input mt-2 w-full rounded-lg px-3 py-1.5 text-xs"
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-2 pt-1">
          <button type="submit" className="mj-btn-primary rounded-lg px-4 py-2 text-xs font-medium cursor-pointer">
            Save Configuration (Demo)
          </button>
          <button
            type="button"
            onClick={handleTestConnection}
            className="mj-btn-secondary rounded-lg px-4 py-2 text-xs font-medium cursor-pointer"
          >
            Test Connection
          </button>
        </div>
      </form>

      {/* Channel Instructions */}
      <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="mj-surface space-y-3 rounded-xl p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Facebook Comments AI
            </h3>
            <button
              type="button"
              role="switch"
              aria-checked={commentAiEnabled}
              onClick={() => setCommentAiEnabled((v) => !v)}
              className="relative inline-flex h-5 w-9 rounded-full border cursor-pointer"
              style={{
                backgroundColor: commentAiEnabled ? 'var(--bg-inverse)' : 'var(--bg-subtle)',
                borderColor: 'var(--border-strong)',
              }}
            >
              <span
                className={`inline-block h-4 w-4 transform rounded-full transition-transform ${
                  commentAiEnabled ? 'translate-x-4' : 'translate-x-0.5'
                }`}
                style={{
                  marginTop: '1px',
                  backgroundColor: commentAiEnabled ? 'var(--text-inverse)' : 'var(--text-secondary)',
                }}
              />
            </button>
          </div>
          <textarea
            rows={5}
            value={commentInstruction}
            onChange={(e) => setCommentInstruction(e.target.value)}
            className="mj-input w-full rounded-lg px-3 py-2 text-xs leading-relaxed"
          />
        </div>

        <div className="mj-surface space-y-3 rounded-xl p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Facebook Messenger AI
            </h3>
            <button
              type="button"
              role="switch"
              aria-checked={messengerAiEnabled}
              onClick={() => setMessengerAiEnabled((v) => !v)}
              className="relative inline-flex h-5 w-9 rounded-full border cursor-pointer"
              style={{
                backgroundColor: messengerAiEnabled ? 'var(--bg-inverse)' : 'var(--bg-subtle)',
                borderColor: 'var(--border-strong)',
              }}
            >
              <span
                className={`inline-block h-4 w-4 transform rounded-full transition-transform ${
                  messengerAiEnabled ? 'translate-x-4' : 'translate-x-0.5'
                }`}
                style={{
                  marginTop: '1px',
                  backgroundColor: messengerAiEnabled ? 'var(--text-inverse)' : 'var(--text-secondary)',
                }}
              />
            </button>
          </div>
          <textarea
            rows={5}
            value={messengerInstruction}
            onChange={(e) => setMessengerInstruction(e.target.value)}
            className="mj-input w-full rounded-lg px-3 py-2 text-xs leading-relaxed"
          />
        </div>
      </section>
    </div>
  )
}
