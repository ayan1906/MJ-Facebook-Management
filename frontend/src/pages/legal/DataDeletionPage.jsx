import { Link, useSearchParams } from 'react-router-dom'
import LegalLayout from '../../components/LegalLayout'

const CONTACT_EMAIL = 'adasr0099@gmail.com'

function Section({ title, children }) {
  return (
    <section className="space-y-2.5">
      <h2 className="text-base font-semibold" style={{ color: 'var(--text-primary)' }}>
        {title}
      </h2>
      <div className="space-y-2 text-[13px]" style={{ color: 'var(--text-secondary)' }}>
        {children}
      </div>
    </section>
  )
}

export default function DataDeletionPage() {
  const [searchParams] = useSearchParams()
  const confirmationCode = (searchParams.get('code') || '').trim()
  const isValidCode = /^mj-del-[a-f0-9]{16}$/i.test(confirmationCode)

  return (
    <LegalLayout
      title="Data Deletion Instructions"
      subtitle="How to disconnect Facebook Pages and request deletion of your MJ account and stored Facebook data."
      updatedAt="December 28, 2026"
    >
      {isValidCode && (
        <div
          role="status"
          className="rounded-xl border p-4 text-[13px] space-y-1.5"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <p className="font-medium">Data deletion request received</p>
          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
            Confirmation code:{' '}
            <code className="font-mono font-medium" style={{ color: 'var(--text-primary)' }}>
              {confirmationCode}
            </code>
          </p>
          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
            Your Meta signed deletion request has been logged for verification and cleanup. To
            follow up directly, email{' '}
            <a
              href={`mailto:${CONTACT_EMAIL}?subject=MJ%20Data%20Deletion%20${encodeURIComponent(confirmationCode)}`}
              className="font-medium underline"
              style={{ color: 'var(--text-primary)' }}
            >
              {CONTACT_EMAIL}
            </a>{' '}
            with this confirmation code.
          </p>
        </div>
      )}

      <Section title="Option 1: Immediately Disconnect a Facebook Page in MJ">
        <p>You can remove a Page&apos;s stored access token immediately without waiting for support:</p>
        <ol className="list-decimal pl-5 space-y-1.5">
          <li>Sign in to your MJ account.</li>
          <li>Open <strong>Facebook Pages</strong> (<code>/facebook-pages</code>).</li>
          <li>Click <strong>Disconnect</strong> on the Page you want to remove and confirm.</li>
        </ol>
        <p>
          Disconnecting immediately clears the encrypted Page access token and token metadata from
          our database and pauses automation for that Page.
        </p>
      </Section>

      <Section title="Option 2: Revoke Access Directly on Facebook">
        <ol className="list-decimal pl-5 space-y-1.5">
          <li>Open your Facebook account settings.</li>
          <li>Go to <strong>Settings &amp; Privacy → Settings → Business Integrations</strong>.</li>
          <li>Locate <strong>MJ</strong> and click <strong>Remove</strong>.</li>
        </ol>
        <p>
          Removing MJ in Facebook revokes our app&apos;s access to your Facebook Pages immediately.
          When Meta sends a signed deauthorization or data deletion request to our callback
          endpoint, MJ verifies the HMAC-SHA256 signature and records a confirmation code for review
          and account data cleanup.
        </p>
      </Section>

      <Section title="Option 3: Request Full Account &amp; Data Deletion">
        <p>
          To delete your MJ account and all associated workspace data (including profile details,
          Facebook Page records, stored comments, Messenger threads, contacts, scheduled posts,
          keyword rules, reply logs, and temporary OAuth sessions), send an email request from the
          email address registered with your MJ account:
        </p>
        <div
          className="mj-surface-subtle rounded-xl p-4 space-y-1.5 text-xs"
          style={{ color: 'var(--text-secondary)' }}
        >
          <p>
            <strong>To:</strong>{' '}
            <a
              href={`mailto:${CONTACT_EMAIL}?subject=MJ%20Data%20Deletion%20Request`}
              className="font-medium underline"
              style={{ color: 'var(--text-primary)' }}
            >
              {CONTACT_EMAIL}
            </a>
          </p>
          <p>
            <strong>Subject:</strong> MJ Data Deletion Request
          </p>
          <p>
            <strong>Include:</strong> Your MJ account email address and the name or ID of any
            connected Facebook Page(s) you want deleted.
          </p>
        </div>
        <p>
          Full workspace deletion requests are processed after verifying account ownership.
        </p>
      </Section>

      <Section title="What Data Is Deleted">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>Your MJ user profile and authentication record.</li>
          <li>Your workspace record, team invitations, AI credentials, and reply settings.</li>
          <li>Connected Facebook Page records, encrypted tokens, and webhook subscription metadata.</li>
          <li>Stored Facebook comments, Messenger conversations/messages, captured customer contacts, scheduled posts, keyword reply rules, and reply audit logs.</li>
          <li>Any temporary OAuth session records associated with your account.</li>
        </ul>
      </Section>

      <Section title="Related Policies">
        <p>
          Review how we collect and safeguard information in our{' '}
          <Link to="/privacy-policy" className="font-medium underline" style={{ color: 'var(--text-primary)' }}>
            Privacy Policy
          </Link>{' '}
          and{' '}
          <Link to="/terms" className="font-medium underline" style={{ color: 'var(--text-primary)' }}>
            Terms of Service
          </Link>
          .
        </p>
      </Section>
    </LegalLayout>
  )
}
