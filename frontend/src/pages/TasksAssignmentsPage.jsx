import { useState } from 'react'
import { Plus } from 'lucide-react'
import DemoDataBadge from '../components/DemoDataBadge'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { DEMO_TASKS, DEMO_TEAM_MEMBERS } from '../data/saasDemoData'

const COLUMNS = [
  { id: 'todo', label: 'To Do' },
  { id: 'in_progress', label: 'In Progress' },
  { id: 'completed', label: 'Completed' },
]

export default function TasksAssignmentsPage() {
  const [tasks, setTasks] = useState(DEMO_TASKS)
  const [openCreate, setOpenCreate] = useState(false)
  const [form, setForm] = useState({
    title: '',
    assignee: DEMO_TEAM_MEMBERS[0].name,
    priority: 'medium',
    dueDate: '2026-12-30',
    relatedCustomer: '',
  })

  function moveTask(taskId, nextStatus) {
    setTasks((prev) => prev.map((t) => (t.id === taskId ? { ...t, status: nextStatus } : t)))
  }

  function handleCreate() {
    if (!form.title.trim()) return
    setTasks((prev) => [
      {
        id: `tsk-${Date.now()}`,
        title: form.title.trim(),
        status: 'todo',
        priority: form.priority,
        assignee: form.assignee,
        dueDate: form.dueDate,
        relatedCustomer: form.relatedCustomer.trim() || 'General',
      },
      ...prev,
    ])
    setForm({
      title: '',
      assignee: DEMO_TEAM_MEMBERS[0].name,
      priority: 'medium',
      dueDate: '2026-12-30',
      relatedCustomer: '',
    })
    setOpenCreate(false)
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Tasks & Assignments"
        subtitle="Track customer follow-ups and campaign tasks across your team."
        action={
          <div className="flex items-center gap-2">
            <DemoDataBadge />
            <button
              type="button"
              onClick={() => setOpenCreate(true)}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>New Task</span>
            </button>
          </div>
        }
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {COLUMNS.map((col) => {
          const colTasks = tasks.filter((t) => t.status === col.id)
          return (
            <section key={col.id} className="mj-surface-subtle rounded-xl p-3 space-y-3">
              <div className="flex items-center justify-between px-1">
                <h2 className="text-xs font-semibold uppercase tracking-wider" style={{ color: 'var(--text-secondary)' }}>
                  {col.label}
                </h2>
                <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold" style={{ backgroundColor: 'var(--bg-surface)', color: 'var(--text-muted)' }}>
                  {colTasks.length}
                </span>
              </div>

              <div className="space-y-2.5">
                {colTasks.length === 0 ? (
                  <p className="rounded-lg border border-dashed p-4 text-center text-xs" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                    No tasks here
                  </p>
                ) : (
                  colTasks.map((task) => (
                    <div key={task.id} className="mj-surface rounded-xl p-3.5 space-y-2.5">
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-xs font-semibold leading-snug" style={{ color: 'var(--text-primary)' }}>
                          {task.title}
                        </p>
                        <StatusBadge
                          status={task.priority === 'high' ? 'failed' : 'pending'}
                          label={task.priority}
                        />
                      </div>
                      <div className="space-y-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        <p>Assignee: {task.assignee}</p>
                        <p>Customer: {task.relatedCustomer}</p>
                        <p>Due: {task.dueDate}</p>
                      </div>
                      <div className="flex flex-wrap gap-1 border-t pt-2" style={{ borderColor: 'var(--border-subtle)' }}>
                        {COLUMNS.filter((c) => c.id !== col.id).map((target) => (
                          <button
                            key={target.id}
                            type="button"
                            onClick={() => moveTask(task.id, target.id)}
                            className="mj-btn-secondary rounded px-2 py-0.5 text-[10px] cursor-pointer"
                          >
                            Move to {target.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </section>
          )
        })}
      </div>

      <Modal
        open={openCreate}
        onClose={() => setOpenCreate(false)}
        title="Create Task (Demo)"
        footer={
          <>
            <button type="button" onClick={() => setOpenCreate(false)} className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Cancel
            </button>
            <button type="button" onClick={handleCreate} className="mj-btn-primary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Create Task
            </button>
          </>
        }
      >
        <div className="space-y-3">
          <input type="text" value={form.title} onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))} placeholder="Task title" className="mj-input w-full rounded-lg px-3 py-2 text-sm" />
          <div className="grid grid-cols-2 gap-3">
            <select value={form.assignee} onChange={(e) => setForm((f) => ({ ...f, assignee: e.target.value }))} className="mj-input rounded-lg px-3 py-2 text-sm">
              {DEMO_TEAM_MEMBERS.map((m) => (
                <option key={m.id} value={m.name}>{m.name}</option>
              ))}
            </select>
            <select value={form.priority} onChange={(e) => setForm((f) => ({ ...f, priority: e.target.value }))} className="mj-input rounded-lg px-3 py-2 text-sm">
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
            </select>
          </div>
          <input type="text" value={form.relatedCustomer} onChange={(e) => setForm((f) => ({ ...f, relatedCustomer: e.target.value }))} placeholder="Related customer or campaign" className="mj-input w-full rounded-lg px-3 py-2 text-sm" />
          <input type="date" value={form.dueDate} onChange={(e) => setForm((f) => ({ ...f, dueDate: e.target.value }))} className="mj-input w-full rounded-lg px-3 py-2 text-sm" />
        </div>
      </Modal>
    </div>
  )
}
