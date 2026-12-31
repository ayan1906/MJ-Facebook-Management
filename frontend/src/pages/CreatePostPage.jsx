import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import LimitReachedModal from '../components/LimitReachedModal'
import PageHeader from '../components/PageHeader'
import PostComposer from '../components/PostComposer'
import StatusBadge from '../components/StatusBadge'

export default function CreatePostPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const draftId = searchParams.get('draft') || ''
  const [callerRole, setCallerRole] = useState('OWNER')
  const [limitError, setLimitError] = useState(null)
  const isViewer = callerRole === 'VIEWER'

  function handleClearDraft() {
    const next = new URLSearchParams(searchParams)
    next.delete('draft')
    setSearchParams(next, { replace: true })
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title={draftId ? 'Edit Draft' : 'Create Post'}
        subtitle={
          draftId
            ? 'Update, schedule, or publish your saved Facebook post draft.'
            : 'Publish immediately to your connected Facebook Page or save as a draft/scheduled post.'
        }
        action={
          <StatusBadge
            status={isViewer ? 'neutral' : 'connected'}
            label={`Role: ${callerRole}`}
          />
        }
      />

      <PostComposer
        draftId={draftId}
        onClearDraft={handleClearDraft}
        onRoleChange={setCallerRole}
        onLimitError={setLimitError}
      />

      <LimitReachedModal
        open={Boolean(limitError)}
        limitError={limitError}
        onClose={() => setLimitError(null)}
      />
    </div>
  )
}
