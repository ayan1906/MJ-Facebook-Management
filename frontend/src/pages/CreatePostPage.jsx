import { useState } from 'react'
import LimitReachedModal from '../components/LimitReachedModal'
import PageHeader from '../components/PageHeader'
import PostComposer from '../components/PostComposer'
import StatusBadge from '../components/StatusBadge'

export default function CreatePostPage() {
  const [callerRole, setCallerRole] = useState('OWNER')
  const [limitError, setLimitError] = useState(null)
  const isViewer = callerRole === 'VIEWER'

  return (
    <div className="space-y-5">
      <PageHeader
        title="Create Post"
        subtitle="Publish immediately to your connected Facebook Page or save as a draft/scheduled post."
        action={
          <StatusBadge
            status={isViewer ? 'neutral' : 'connected'}
            label={`Role: ${callerRole}`}
          />
        }
      />

      <PostComposer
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
