const ERROR_CATEGORY_INFO = {
  outside_window: {
    title: 'Outside 24-hour messaging window',
    description:
      "Meta does not allow replies more than 24 hours after the customer's last message. Wait for the customer to message again.",
    actionLabel: null,
    actionTo: null,
  },
  missing_credential: {
    title: 'AI API key missing',
    description: 'Save an API key for the active AI provider before using AI Reply.',
    actionLabel: 'Open AI Settings',
    actionTo: '/ai-settings',
  },
  missing_model: {
    title: 'AI model not selected',
    description: 'Choose a model for your active AI provider to generate replies.',
    actionLabel: 'Select Model in AI Settings',
    actionTo: '/ai-settings',
  },
  rate_limit: {
    title: 'AI provider rate limit reached',
    description: 'The AI provider temporarily limited requests. Try again shortly or check your provider quota.',
    actionLabel: 'Check AI Settings',
    actionTo: '/ai-settings',
  },
  timeout: {
    title: 'AI provider timed out',
    description: 'The AI provider took too long to respond. No reply was sent.',
    actionLabel: 'Check AI Settings',
    actionTo: '/ai-settings',
  },
  invalid_key: {
    title: 'Invalid AI API key',
    description: 'The saved API key was rejected or could not be decrypted. Update your credential.',
    actionLabel: 'Update Key in AI Settings',
    actionTo: '/ai-settings',
  },
  model_not_found: {
    title: 'AI model unavailable',
    description: 'The selected model was not found or is unavailable for your provider account.',
    actionLabel: 'Change Model in AI Settings',
    actionTo: '/ai-settings',
  },
  workspace_mismatch: {
    title: 'Workspace verification failed',
    description: 'Sending was blocked because the Facebook Page does not match this workspace.',
    actionLabel: null,
    actionTo: null,
  },
}

const SECRET_LIKE_PATTERNS = [
  /\bsk-[A-Za-z0-9_-]{8,}\b/g,
  /\bAIza[A-Za-z0-9_-]{12,}\b/g,
  /(bearer\s+)[A-Za-z0-9._~+/=-]{8,}/gi,
]

function redactDisplayText(text) {
  let safe = String(text || '').trim()
  if (!safe) return ''
  // Hide accidental multiline tracebacks
  if (safe.includes('Traceback (most recent call last)')) {
    return 'An unexpected error occurred while processing this reply.'
  }
  safe = safe.replace(SECRET_LIKE_PATTERNS[0], '[REDACTED]')
  safe = safe.replace(SECRET_LIKE_PATTERNS[1], '[REDACTED]')
  safe = safe.replace(SECRET_LIKE_PATTERNS[2], '$1[REDACTED]')
  return safe.length > 320 ? `${safe.slice(0, 317)}...` : safe
}

export function parseAiError(rawError) {
  const safeRaw = redactDisplayText(rawError)
  if (!safeRaw) return null

  const match = safeRaw.match(/^\[([a-z0-9_]+)\]\s*(.*)$/i)
  const category = match ? match[1].toLowerCase() : null
  const detailText = match ? match[2].trim() : safeRaw

  if (category && ERROR_CATEGORY_INFO[category]) {
    return {
      category,
      ...ERROR_CATEGORY_INFO[category],
      detail: detailText,
    }
  }

  const lower = safeRaw.toLowerCase()
  if (lower.includes('24-hour') || lower.includes('24 hour')) {
    return {
      category: 'outside_window',
      ...ERROR_CATEGORY_INFO.outside_window,
      detail: detailText,
    }
  }
  if (lower.includes('global comment auto-reply') || lower.includes('no matching keyword rule')) {
    return {
      category: category || null,
      title: 'Auto-reply rule configuration',
      description: detailText,
      actionLabel: 'Open Reply Settings',
      actionTo: '/reply-settings',
      detail: detailText,
    }
  }

  return {
    category,
    title: 'Reply could not be processed',
    description: detailText || 'An error occurred while processing this reply.',
    actionLabel: null,
    actionTo: null,
    detail: detailText,
  }
}

export function formatReplyModeLabel(mode, matchedRuleName = null) {
  if (mode === 'ai_reply') return 'AI Reply'
  if (mode === 'auto_reply' || mode === 'auto') {
    return matchedRuleName ? `MJ Auto Reply (${matchedRuleName})` : 'MJ Auto Reply'
  }
  if (mode === 'manual') return 'Manual Reply'
  return mode ? `Reply (${mode})` : 'Reply'
}

export function formatAiMeta(provider, model) {
  const parts = []
  if (provider && String(provider).trim()) parts.push(String(provider).trim())
  if (model && String(model).trim()) parts.push(String(model).trim())
  return parts.join(' · ')
}

export function formatDeliveryStatusLabel(status) {
  const key = String(status || '').toLowerCase()
  if (key === 'sent') return 'Delivered'
  if (key === 'failed') return 'Failed'
  if (key === 'pending') return 'Pending'
  if (key === 'processing') return 'Processing'
  if (key === 'received') return 'Received'
  return key ? key.charAt(0).toUpperCase() + key.slice(1) : ''
}

export function canRetryMessengerMessage(msg, withinWindow) {
  if (!msg || !withinWindow) return false
  if (msg.delivery_status !== 'failed') return false
  if (msg.meta_message_id) return false
  if (msg.reply_mode === 'ai_reply' && !String(msg.body || '').trim()) return false
  return true
}

export function canRetryComment(comment) {
  if (!comment || comment.is_deleted) return false
  if (comment.reply_status !== 'failed') return false
  if (comment.reply_status === 'processing') return false
  if (comment.meta_reply_id) return false
  if (comment.reply_mode === 'ai_reply' && !String(comment.reply_text || '').trim()) return false
  return true
}
