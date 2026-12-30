import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Calendar,
  Check,
  Edit2,
  Plus,
  RefreshCw,
  Trash2,
  User as UserIcon,
} from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DatePicker from '../components/DatePicker'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { tasksApi } from '../services/tasksApi'
import { teamApi } from '../services/teamApi'

const COLUMNS = [
  { id: 'todo', label: 'To Do' },
  { id: 'in_progress', label: 'In Progress' },
  { id: 'completed', label: 'Completed' },
]

function priorityBadgeType(priority) {
  if (priority === 'high') return 'failed'
  if (priority === 'medium') return 'pending'
  return 'neutral'
}

function formatDueDate(isoDate) {
  if (!isoDate) return 'No due date'
  const parts = String(isoDate).split('-').map(Number)
  if (parts.length !== 3 || parts.some(Number.isNaN)) return isoDate
  return new Date(parts[0], parts[1] - 1, parts[2]).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  return fallback
}

const EMPTY_FORM = {
  title: '',
  description: '',
  assignee_user_id: '',
  priority: 'medium',
  status: 'todo',
  due_date: '',
  related_customer: '',
}

export default function TasksAssignmentsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [search, setSearch] = useState('')
  const [priorityFilter, setPriorityFilter] = useState('all')
  const [assigneeFilter, setAssigneeFilter] = useState('all')
  const [modalOpen, setModalOpen] = useState(false)
  const [editingTask, setEditingTask] = useState(null)
  const [form, setForm] = useState(EMPTY_FORM)
  const [formError, setFormError] = useState('')
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [notice, setNotice] = useState('')
  const [actionError, setActionError] = useState('')

  const teamOverviewQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-overview'],
    queryFn: ({ signal }) => teamApi.getOverview({ signal }),
    staleTime: 30_000,
  })

  const membersQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-members'],
    queryFn: ({ signal }) => teamApi.listMembers({ signal }),
    staleTime: 30_000,
  })

  const tasksQuery = useQuery({
    queryKey: ['customer', user?.id, 'tasks', priorityFilter, assigneeFilter],
    queryFn: ({ signal }) =>
      tasksApi.list(
        {
          ...(priorityFilter !== 'all' ? { priority: priorityFilter } : {}),
          ...(assigneeFilter !== 'all' ? { assignee_user_id: assigneeFilter } : {}),
        },
        { signal },
      ),
    staleTime: 5_000,
    refetchInterval: 10_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
  })

  const callerRole = teamOverviewQuery.data?.role || 'OWNER'
  const isViewer = callerRole === 'VIEWER'

  const memberOptions = useMemo(() => {
    const raw = membersQuery.data?.items || membersQuery.data || []
    const list = Array.isArray(raw) ? raw : []
    const seen = new Set()
    const out = []
    for (const m of list) {
      const uid = m.user_id || m.id
      if (!uid || seen.has(uid)) continue
      seen.add(uid)
      out.push({
        value: String(uid),
        label: m.full_name || m.name || m.email || 'Team Member',
      })
    }
    if (user?.id && !seen.has(user.id)) {
      out.unshift({
        value: String(user.id),
        label: user.full_name || user.email || 'You',
      })
    }
    return out
  }, [membersQuery.data, user])

  function invalidateTasks() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'tasks'] })
  }

  const createMutation = useMutation({
    mutationFn: (payload) => tasksApi.create(payload),
    onSuccess: () => {
      setFormError('')
      setActionError('')
      setModalOpen(false)
      setEditingTask(null)
      setForm(EMPTY_FORM)
      setNotice('Task created.')
      invalidateTasks()
    },
    onError: (err) => setFormError(formatApiError(err, 'Unable to create task.')),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }) => tasksApi.update(id, payload),
    onSuccess: (_res, vars) => {
      setFormError('')
      setActionError('')
      if (modalOpen) {
        setModalOpen(false)
        setEditingTask(null)
        setForm(EMPTY_FORM)
        setNotice('Task updated.')
      } else if (vars.payload?.status) {
        const label = COLUMNS.find((c) => c.id === vars.payload.status)?.label || vars.payload.status
        setNotice(`Moved to ${label}.`)
      }
      invalidateTasks()
    },
    onError: (err) => {
      const msg = formatApiError(err, 'Unable to update task.')
      if (modalOpen) setFormError(msg)
      else setActionError(msg)
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => tasksApi.remove(id),
    onSuccess: () => {
      setActionError('')
      setDeleteTarget(null)
      setNotice('Task deleted.')
      invalidateTasks()
    },
    onError: (err) => setActionError(formatApiError(err, 'Unable to delete task.')),
  })

  const tasks = useMemo(() => {
    const raw = tasksQuery.data?.items || []
    const q = search.trim().toLowerCase()
    if (!q) return raw
    return raw.filter(
      (t) =>
        String(t.title || '').toLowerCase().includes(q) ||
        String(t.description || '').toLowerCase().includes(q) ||
        String(t.related_customer || '').toLowerCase().includes(q) ||
        String(t.assignee_name || '').toLowerCase().includes(q),
    )
  }, [tasksQuery.data, search])

  function openCreateModal() {
    setEditingTask(null)
    setForm({ ...EMPTY_FORM })
    setFormError('')
    setModalOpen(true)
  }

  function openEditModal(task) {
    setEditingTask(task)
    setForm({
      title: task.title || '',
      description: task.description || '',
      assignee_user_id: task.assignee_user_id || '',
      priority: task.priority || 'medium',
      status: task.status || 'todo',
      due_date: task.due_date || '',
      related_customer: task.related_customer || '',
    })
    setFormError('')
    setModalOpen(true)
  }

  function handleSave(e) {
    e.preventDefault()
    if (!form.title.trim()) {
      setFormError('Task title is required.')
      return
    }
    setFormError('')
    const payload = {
      title: form.title.trim(),
      description: form.description.trim() || null,
      assignee_user_id: form.assignee_user_id || null,
      priority: form.priority,
      status: form.status,
      due_date: form.due_date || null,
      related_customer: form.related_customer.trim() || null,
    }
    if (editingTask) {
      updateMutation.mutate({ id: editingTask.id, payload })
    } else {
      createMutation.mutate(payload)
    }
  }

  const saving = createMutation.isPending || updateMutation.isPending

  return (
    <div className="space-y-5">
      <PageHeader
        title="Tasks & Assignments"
        subtitle="Real-time customer follow-ups and campaign tasks synced across your workspace team."
        action={
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={tasksQuery.isFetching}
              onClick={() => tasksQuery.refetch()}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium cursor-pointer disabled:opacity-60"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${tasksQuery.isFetching ? 'animate-spin' : ''}`}
                aria-hidden="true"
              />
              <span>Refresh</span>
            </button>
            {!isViewer && (
              <button
                type="button"
                onClick={openCreateModal}
                className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>New Task</span>
              </button>
            )}
          </div>
        }
      />

      {isViewer && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>VIEWER role is read-only. Ask an Owner/Admin for MODERATOR access to manage tasks.</span>
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <span>{actionError}</span>
          <button type="button" onClick={() => setActionError('')} className="text-[11px] underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      {notice && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <span className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
            {notice}
          </span>
          <button type="button" onClick={() => setNotice('')} className="text-[11px] underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      <div className="mj-surface flex flex-wrap items-center gap-2.5 rounded-xl p-3">
        <SearchInput
          value={search}
          onChange={setSearch}
          placeholder="Search tasks, customers, or assignees..."
          className="min-w-[200px] flex-1"
        />
        <FilterDropdown
          value={priorityFilter}
          onChange={setPriorityFilter}
          ariaLabel="Filter by priority"
          options={[
            { value: 'all', label: 'All Priorities' },
            { value: 'high', label: 'High' },
            { value: 'medium', label: 'Medium' },
            { value: 'low', label: 'Low' },
          ]}
        />
        <FilterDropdown
          value={assigneeFilter}
          onChange={setAssigneeFilter}
          ariaLabel="Filter by assignee"
          options={[
            { value: 'all', label: 'All Assignees' },
            ...memberOptions,
          ]}
        />
      </div>

      {tasksQuery.isLoading && !tasksQuery.data ? (
        <TableSkeleton rows={5} columns={3} />
      ) : tasksQuery.isError ? (
        <div className="mj-surface space-y-3 rounded-xl p-6 text-center">
          <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
            Unable to load tasks right now.
          </p>
          <button
            type="button"
            onClick={() => tasksQuery.refetch()}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            Try Again
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          {COLUMNS.map((col) => {
            const colTasks = tasks.filter((t) => t.status === col.id)
            return (
              <section key={col.id} className="mj-surface-subtle space-y-3 rounded-xl p-3">
                <div className="flex items-center justify-between px-1">
                  <h2
                    className="text-xs font-semibold uppercase tracking-wider"
                    style={{ color: 'var(--text-secondary)' }}
                  >
                    {col.label}
                  </h2>
                  <span
                    className="rounded px-1.5 py-0.5 text-[10px] font-semibold tabular-nums"
                    style={{ backgroundColor: 'var(--bg-surface)', color: 'var(--text-muted)' }}
                  >
                    {colTasks.length}
                  </span>
                </div>

                <div className="space-y-2.5">
                  {colTasks.length === 0 ? (
                    <p
                      className="rounded-lg border border-dashed p-5 text-center text-xs"
                      style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                    >
                      No tasks here
                    </p>
                  ) : (
                    colTasks.map((task) => (
                      <article key={task.id} className="mj-surface space-y-2.5 rounded-xl p-3.5">
                        <div className="flex items-start justify-between gap-2">
                          <p
                            className="text-xs font-semibold leading-snug"
                            style={{ color: 'var(--text-primary)' }}
                          >
                            {task.title}
                          </p>
                          <StatusBadge
                            status={priorityBadgeType(task.priority)}
                            label={task.priority}
                          />
                        </div>

                        {task.description && (
                          <p
                            className="line-clamp-2 whitespace-pre-wrap text-[11px] leading-relaxed"
                            style={{ color: 'var(--text-secondary)' }}
                          >
                            {task.description}
                          </p>
                        )}

                        <div className="space-y-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          <p className="flex items-center gap-1.5">
                            <UserIcon className="h-3 w-3 shrink-0" aria-hidden="true" />
                            <span className="truncate">{task.assignee_name || 'Unassigned'}</span>
                          </p>
                          {task.related_customer && (
                            <p className="truncate">Customer: {task.related_customer}</p>
                          )}
                          <p className="flex items-center gap-1.5 tabular-nums">
                            <Calendar className="h-3 w-3 shrink-0" aria-hidden="true" />
                            <span>{formatDueDate(task.due_date)}</span>
                          </p>
                        </div>

                        {!isViewer && (
                          <div
                            className="flex flex-wrap items-center justify-between gap-1.5 border-t pt-2"
                            style={{ borderColor: 'var(--border-subtle)' }}
                          >
                            <div className="flex flex-wrap gap-1">
                              {COLUMNS.filter((c) => c.id !== col.id).map((target) => (
                                <button
                                  key={target.id}
                                  type="button"
                                  disabled={updateMutation.isPending}
                                  onClick={() =>
                                    updateMutation.mutate({
                                      id: task.id,
                                      payload: { status: target.id },
                                    })
                                  }
                                  className="mj-btn-secondary rounded px-2 py-0.5 text-[10px] cursor-pointer disabled:opacity-50"
                                >
                                  Move to {target.label}
                                </button>
                              ))}
                            </div>
                            <div className="flex items-center gap-1">
                              <button
                                type="button"
                                onClick={() => openEditModal(task)}
                                aria-label={`Edit ${task.title}`}
                                className="rounded p-1 cursor-pointer hover:opacity-75"
                                style={{ color: 'var(--text-muted)' }}
                              >
                                <Edit2 className="h-3 w-3" aria-hidden="true" />
                              </button>
                              <button
                                type="button"
                                onClick={() => setDeleteTarget(task)}
                                aria-label={`Delete ${task.title}`}
                                className="rounded p-1 cursor-pointer hover:opacity-75"
                                style={{ color: 'var(--text-muted)' }}
                              >
                                <Trash2 className="h-3 w-3" aria-hidden="true" />
                              </button>
                            </div>
                          </div>
                        )}
                      </article>
                    ))
                  )}
                </div>
              </section>
            )
          })}
        </div>
      )}

      <Modal
        open={modalOpen}
        onClose={() => {
          setModalOpen(false)
          setEditingTask(null)
          setFormError('')
        }}
        title={editingTask ? 'Edit Task' : 'Create Task'}
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleSave} className="space-y-3 text-xs">
          {formError && (
            <div
              role="alert"
              className="rounded-lg px-3 py-2 text-[11px] font-medium"
              style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
            >
              {formError}
            </div>
          )}

          <div>
            <label htmlFor="task-title" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
              Task Title
            </label>
            <input
              id="task-title"
              type="text"
              required
              maxLength={200}
              value={form.title}
              onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
              placeholder="e.g. Follow up with order inquiry"
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>

          <div>
            <label htmlFor="task-desc" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
              Details (optional)
            </label>
            <textarea
              id="task-desc"
              rows={3}
              maxLength={2000}
              value={form.description}
              onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
              placeholder="Notes, instructions, or links..."
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Assignee
              </label>
              <FilterDropdown
                value={form.assignee_user_id}
                onChange={(val) => setForm((f) => ({ ...f, assignee_user_id: val }))}
                ariaLabel="Task assignee"
                className="w-full"
                options={[
                  { value: '', label: 'Unassigned' },
                  ...memberOptions,
                ]}
              />
            </div>
            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Priority
              </label>
              <FilterDropdown
                value={form.priority}
                onChange={(val) => setForm((f) => ({ ...f, priority: val }))}
                ariaLabel="Task priority"
                className="w-full"
                options={[
                  { value: 'low', label: 'Low' },
                  { value: 'medium', label: 'Medium' },
                  { value: 'high', label: 'High' },
                ]}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Status
              </label>
              <FilterDropdown
                value={form.status}
                onChange={(val) => setForm((f) => ({ ...f, status: val }))}
                ariaLabel="Task status"
                className="w-full"
                options={COLUMNS.map((c) => ({ value: c.id, label: c.label }))}
              />
            </div>
            <div>
              <label htmlFor="task-due" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
                Due Date (optional)
              </label>
              <DatePicker
                id="task-due"
                value={form.due_date}
                onChange={(val) => setForm((f) => ({ ...f, due_date: val }))}
              />
            </div>
          </div>

          <div>
            <label htmlFor="task-customer" className="mb-1 block font-medium" style={{ color: 'var(--text-secondary)' }}>
              Related Customer / Campaign (optional)
            </label>
            <input
              id="task-customer"
              type="text"
              maxLength={160}
              value={form.related_customer}
              onChange={(e) => setForm((f) => ({ ...f, related_customer: e.target.value }))}
              placeholder="e.g. Rahim Store or Eid Campaign"
              className="mj-input w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => {
                setModalOpen(false)
                setEditingTask(null)
              }}
              className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
            >
              {saving ? 'Saving...' : editingTask ? 'Save Changes' : 'Create Task'}
            </button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Task?"
        description={`Delete "${deleteTarget?.title || 'this task'}" permanently?`}
        confirmLabel={deleteMutation.isPending ? 'Deleting...' : 'Delete'}
        onConfirm={() => deleteTarget?.id && deleteMutation.mutate(deleteTarget.id)}
      />
    </div>
  )
}
