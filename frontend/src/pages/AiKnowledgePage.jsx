import { useState } from 'react'
import { motion } from 'motion/react'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import DemoDataBadge from '../components/DemoDataBadge'
import PageHeader from '../components/PageHeader'
import { demoKnowledge } from '../data/demoData'
import { EASE_SMOOTH, fadeUpItem, staggerContainer } from '../utils/motion'

const TABS = [
  { id: 'businessInfo', label: 'Business Information' },
  { id: 'products', label: 'Products & Services' },
  { id: 'faqs', label: 'FAQs' },
]

export default function AiKnowledgePage() {
  const [activeTab, setActiveTab] = useState('businessInfo')
  const [knowledge, setKnowledge] = useState(demoKnowledge)
  const [editingId, setEditingId] = useState(null)
  const [formState, setFormState] = useState({ field1: '', field2: '', field3: '' })

  function resetForm() {
    setEditingId(null)
    setFormState({ field1: '', field2: '', field3: '' })
  }

  function handleTabChange(tabId) {
    setActiveTab(tabId)
    resetForm()
  }

  function handleStartEdit(item) {
    setEditingId(item.id)
    if (activeTab === 'businessInfo') {
      setFormState({ field1: item.title, field2: item.content, field3: '' })
    } else if (activeTab === 'products') {
      setFormState({ field1: item.name, field2: item.price, field3: item.description })
    } else {
      setFormState({ field1: item.question, field2: item.answer, field3: '' })
    }
  }

  function handleDelete(id) {
    setKnowledge((prev) => ({
      ...prev,
      [activeTab]: prev[activeTab].filter((item) => item.id !== id),
    }))
    if (editingId === id) resetForm()
  }

  function handleSubmit(e) {
    e.preventDefault()
    const f1 = formState.field1.trim()
    const f2 = formState.field2.trim()
    const f3 = formState.field3.trim()
    if (!f1 || !f2) return

    let newItem
    if (activeTab === 'businessInfo') {
      newItem = {
        id: editingId || `biz-${Date.now()}`,
        title: f1,
        content: f2,
        updatedAt: 'Today',
      }
    } else if (activeTab === 'products') {
      newItem = {
        id: editingId || `prod-${Date.now()}`,
        name: f1,
        price: f2,
        description: f3 || 'No description provided.',
        availability: 'In Stock',
      }
    } else {
      newItem = {
        id: editingId || `faq-${Date.now()}`,
        question: f1,
        answer: f2,
      }
    }

    setKnowledge((prev) => {
      const list = prev[activeTab]
      const updated = editingId
        ? list.map((item) => (item.id === editingId ? newItem : item))
        : [newItem, ...list]
      return { ...prev, [activeTab]: updated }
    })

    resetForm()
  }

  const items = knowledge[activeTab]

  return (
    <div>
      <PageHeader
        title="AI Knowledge Base"
        subtitle="Manage business details, products, and FAQs used to guide future AI replies."
        action={<DemoDataBadge label="LOCAL DEMO" />}
      />

      {/* Tabs */}
      <div
        className="mb-5 flex flex-wrap gap-2 border-b"
        style={{ borderColor: 'var(--border-subtle)' }}
      >
        {TABS.map((tab) => {
          const isActive = activeTab === tab.id
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => handleTabChange(tab.id)}
              className="relative px-3 py-2.5 text-sm font-medium transition-colors cursor-pointer"
              style={{
                color: isActive ? 'var(--text-primary)' : 'var(--text-muted)',
              }}
            >
              {tab.label}
              {isActive && (
                <motion.span
                  layoutId="knowledge-tab-underline"
                  transition={{ duration: 0.22, ease: EASE_SMOOTH }}
                  className="absolute inset-x-0 bottom-0 h-0.5"
                  style={{ backgroundColor: 'var(--bg-inverse)' }}
                />
              )}
            </button>
          )
        })}
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Add / Edit form */}
        <form
          onSubmit={handleSubmit}
          className="mj-surface space-y-3 self-start rounded-xl p-4 lg:col-span-4"
        >
          <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            {editingId ? 'Edit Item' : 'Add New Item'}
          </h2>

          <div>
            <label
              className="mb-1 block text-xs font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              {activeTab === 'businessInfo'
                ? 'Title'
                : activeTab === 'products'
                  ? 'Product / Service Name'
                  : 'Question'}
            </label>
            <input
              type="text"
              value={formState.field1}
              onChange={(e) => setFormState((s) => ({ ...s, field1: e.target.value }))}
              required
              className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
            />
          </div>

          <div>
            <label
              className="mb-1 block text-xs font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              {activeTab === 'businessInfo'
                ? 'Details'
                : activeTab === 'products'
                  ? 'Price'
                  : 'Answer'}
            </label>
            {activeTab === 'products' ? (
              <input
                type="text"
                value={formState.field2}
                onChange={(e) => setFormState((s) => ({ ...s, field2: e.target.value }))}
                placeholder="e.g. BDT 1,850"
                required
                className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
              />
            ) : (
              <textarea
                rows={3}
                value={formState.field2}
                onChange={(e) => setFormState((s) => ({ ...s, field2: e.target.value }))}
                required
                className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
              />
            )}
          </div>

          {activeTab === 'products' && (
            <div>
              <label
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Description
              </label>
              <textarea
                rows={2}
                value={formState.field3}
                onChange={(e) => setFormState((s) => ({ ...s, field3: e.target.value }))}
                className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
              />
            </div>
          )}

          <div className="flex items-center gap-2 pt-1">
            <motion.button
              type="submit"
              whileTap={{ scale: 0.97 }}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              {editingId ? 'Update' : 'Add Item'}
            </motion.button>
            {editingId && (
              <button
                type="button"
                onClick={resetForm}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
              >
                Cancel
              </button>
            )}
          </div>
        </form>

        {/* Knowledge items list */}
        <motion.div
          key={activeTab}
          variants={staggerContainer}
          initial="initial"
          animate="animate"
          className="space-y-3 lg:col-span-8"
        >
          {items.map((item) => (
            <motion.div
              key={item.id}
              variants={fadeUpItem}
              className="mj-surface flex items-start justify-between gap-4 rounded-xl p-4"
            >
              <div className="min-w-0">
                {activeTab === 'businessInfo' && (
                  <>
                    <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                      {item.title}
                    </p>
                    <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {item.content}
                    </p>
                    <p className="mt-1.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Updated {item.updatedAt}
                    </p>
                  </>
                )}
                {activeTab === 'products' && (
                  <>
                    <div className="flex items-center gap-2.5">
                      <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {item.name}
                      </p>
                      <span
                        className="rounded-md px-2 py-0.5 text-[11px] font-medium"
                        style={{
                          backgroundColor: 'var(--bg-subtle)',
                          color: 'var(--text-primary)',
                          border: '1px solid var(--border-subtle)',
                        }}
                      >
                        {item.price}
                      </span>
                    </div>
                    <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {item.description}
                    </p>
                  </>
                )}
                {activeTab === 'faqs' && (
                  <>
                    <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                      {item.question}
                    </p>
                    <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {item.answer}
                    </p>
                  </>
                )}
              </div>

              <div className="flex shrink-0 items-center gap-1">
                <button
                  type="button"
                  onClick={() => handleStartEdit(item)}
                  aria-label="Edit item"
                  className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
                >
                  <Pencil className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => handleDelete(item.id)}
                  aria-label="Delete item"
                  className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </motion.div>
          ))}
        </motion.div>
      </div>
    </div>
  )
}
