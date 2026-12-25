import { useState } from 'react'
import { motion } from 'motion/react'
import { Bot, Send } from 'lucide-react'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { demoConversations } from '../data/demoData'
import { TRANSITION_FAST } from '../utils/motion'

export default function MessengerInboxPage() {
  const [conversations, setConversations] = useState(demoConversations)
  const [selectedId, setSelectedId] = useState(demoConversations[0]?.id || null)
  const [messageInput, setMessageInput] = useState('')

  const activeConversation =
    conversations.find((c) => c.id === selectedId) || conversations[0] || null

  function handleSendMessage(e) {
    e.preventDefault()
    const trimmed = messageInput.trim()
    if (!trimmed || !activeConversation) return

    const newMsg = {
      id: `m-${Date.now()}`,
      sender: 'agent',
      text: trimmed,
      timestamp: 'Just now',
      status: 'sent',
    }

    setConversations((prev) =>
      prev.map((conv) =>
        conv.id === activeConversation.id
          ? {
              ...conv,
              status: 'replied',
              unread: false,
              lastMessageAt: 'Just now',
              messages: [...conv.messages, newMsg],
            }
          : conv,
      ),
    )
    setMessageInput('')
  }

  function handleToggleAi(convId) {
    setConversations((prev) =>
      prev.map((conv) =>
        conv.id === convId
          ? { ...conv, aiAutoReplyEnabled: !conv.aiAutoReplyEnabled }
          : conv,
      ),
    )
  }

  return (
    <div>
      <PageHeader
        title="Messenger Inbox"
        subtitle="Manage customer Messenger conversations and AI auto-reply status."
      />

      <div className="mj-surface grid min-h-[540px] grid-cols-1 overflow-hidden rounded-xl lg:grid-cols-12">
        {/* Left column: conversation list */}
        <aside
          className="border-b lg:col-span-4 lg:border-b-0 lg:border-r"
          style={{ borderColor: 'var(--border-subtle)' }}
        >
          <div
            className="border-b px-4 py-3"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <p
              className="text-[11px] font-semibold uppercase tracking-wider"
              style={{ color: 'var(--text-muted)' }}
            >
              Conversations ({conversations.length})
            </p>
          </div>
          <ul className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
            {conversations.map((conv) => {
              const lastMsg = conv.messages[conv.messages.length - 1]
              const isSelected = activeConversation?.id === conv.id
              return (
                <li key={conv.id} style={{ borderColor: 'var(--border-subtle)' }}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(conv.id)}
                    className="w-full px-4 py-3 text-left transition-colors cursor-pointer"
                    style={{
                      backgroundColor: isSelected ? 'var(--bg-surface-hover)' : 'transparent',
                    }}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className="truncate text-sm font-medium"
                        style={{ color: 'var(--text-primary)' }}
                      >
                        {conv.customerName}
                      </span>
                      <span
                        className="shrink-0 text-[11px]"
                        style={{ color: 'var(--text-muted)' }}
                      >
                        {conv.lastMessageAt}
                      </span>
                    </div>
                    <p
                      className="mt-1 line-clamp-1 text-xs"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      {lastMsg ? lastMsg.text : ''}
                    </p>
                    <div className="mt-2 flex items-center justify-between gap-2">
                      <span
                        className="truncate text-[11px]"
                        style={{ color: 'var(--text-muted)' }}
                      >
                        {conv.pageName}
                      </span>
                      <StatusBadge status={conv.status} />
                    </div>
                  </button>
                </li>
              )
            })}
          </ul>
        </aside>

        {/* Right column: selected conversation */}
        <section className="flex flex-col lg:col-span-8">
          {activeConversation ? (
            <>
              <div
                className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                <div>
                  <h2
                    className="text-sm font-semibold"
                    style={{ color: 'var(--text-primary)' }}
                  >
                    {activeConversation.customerName}
                  </h2>
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    {activeConversation.pageName}
                  </p>
                </div>

                <motion.button
                  type="button"
                  whileTap={{ scale: 0.97 }}
                  onClick={() => handleToggleAi(activeConversation.id)}
                  className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium cursor-pointer transition-colors"
                  style={
                    activeConversation.aiAutoReplyEnabled
                      ? {
                          backgroundColor: 'var(--bg-inverse)',
                          color: 'var(--text-inverse)',
                          borderColor: 'var(--bg-inverse)',
                        }
                      : {
                          backgroundColor: 'var(--bg-subtle)',
                          color: 'var(--text-secondary)',
                          borderColor: 'var(--border-subtle)',
                        }
                  }
                >
                  <Bot className="h-3.5 w-3.5" />
                  AI Auto-Reply: {activeConversation.aiAutoReplyEnabled ? 'On' : 'Off'}
                </motion.button>
              </div>

              <div
                className="flex-1 space-y-3 overflow-y-auto p-4"
                style={{ backgroundColor: 'var(--bg-app)' }}
              >
                {activeConversation.messages.map((msg) => {
                  const isCustomer = msg.sender === 'customer'
                  const isFailed = msg.status === 'failed'
                  return (
                    <motion.div
                      key={msg.id}
                      initial={{ opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={TRANSITION_FAST}
                      className={`flex flex-col ${isCustomer ? 'items-start' : 'items-end'}`}
                    >
                      <div
                        className="max-w-[80%] rounded-xl px-3.5 py-2.5 text-sm"
                        style={
                          isCustomer
                            ? {
                                backgroundColor: 'var(--bg-surface)',
                                color: 'var(--text-primary)',
                                border: '1px solid var(--border-subtle)',
                              }
                            : isFailed
                              ? {
                                  backgroundColor: 'var(--bg-offwhite)',
                                  color: 'var(--text-on-offwhite)',
                                  border: '1px solid var(--border-strong)',
                                }
                              : {
                                  backgroundColor: 'var(--bg-inverse)',
                                  color: 'var(--text-inverse)',
                                }
                        }
                      >
                        <p>{msg.text}</p>
                      </div>
                      <span className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {msg.sender === 'ai'
                          ? 'AI Auto-Reply'
                          : msg.sender === 'agent'
                            ? 'You'
                            : activeConversation.customerName}{' '}
                        · {msg.timestamp}
                      </span>
                    </motion.div>
                  )
                })}
              </div>

              <form
                onSubmit={handleSendMessage}
                className="flex items-center gap-2 border-t p-3"
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  borderColor: 'var(--border-subtle)',
                }}
              >
                <input
                  type="text"
                  value={messageInput}
                  onChange={(e) => setMessageInput(e.target.value)}
                  placeholder="Type a message..."
                  className="mj-input flex-1 rounded-lg px-3 py-2 text-sm"
                />
                <motion.button
                  type="submit"
                  whileTap={{ scale: 0.97 }}
                  className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium cursor-pointer"
                >
                  <Send className="h-4 w-4" />
                  Send
                </motion.button>
              </form>
            </>
          ) : (
            <div
              className="flex flex-1 items-center justify-center p-8 text-sm"
              style={{ color: 'var(--text-muted)' }}
            >
              Select a conversation to view messages.
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
