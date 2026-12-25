import { Link } from 'react-router-dom'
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
  return (
    <LegalLayout
      title="Data Deletion Instructions"
      subtitle="How to disconnect Facebook Pages and request deletion of your MJ account and stored Facebook data."
      updatedAt="December 25, 2026"
    >
      <Section title="Option 1: Immediately Disconnect a Facebook Page in MJ">
        <p>You can remove a Page&apos;s stored access token immediately without waiting for support:</p>
        <ol className="list-decimal pl-5 space-y-1.5">
          <li>Sign in to your MJ account.</li>
          <li>Open <strong>Facebook Pages</strong> (<code>/pages</code>).</li>
          <li>Click <strong>Disconnect</strong> on the Page you want to remove and confirm.</li>
        </ol>
        <p>
          Disconnecting immediately clears the encrypted Page access token and token metadata from
          our database and pauses comment automation for that Page.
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
        </p>
      </Section>

      <Section title="Option 3: Request Full Account &amp; Data Deletion">
        <p>
          To delete your MJ account and all associated workspace data (including profile details,
          Facebook Page records, stored comments, keyword rules, reply logs, and temporary OAuth
          sessions), send an email request from the email address registered with your MJ account:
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
          We do not offer an automated self-service full-account deletion button or automated Meta
          signed-request deletion callback yet. Deletion requests are handled manually after
          verifying account ownership, and we do not display fake deletion confirmation codes.
        </p>
      </Section>

      <Section title="What Data Is Deleted">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>Your MJ user profile and authentication record.</li>
          <li>Your workspace record and reply settings.</li>
          <li>Connected Facebook Page records, encrypted tokens, and webhook subscription metadata.</li>
          <li>Stored Facebook comment records, keyword reply rules, and reply audit logs.</li>
          <li>Any temporary OAuth session records associated with your account.</li>
        </ul>
      </Section>

      <Section title="Related Policy">
        <p>
          Review how we collect and safeguard information in our{' '}
          <Link to="/privacy-policy" className="font-medium underline" style={{ color: 'var(--text-primary)' }}>
            Privacy Policy
          </Link>
          .
        </p>
      </Section>
    </LegalLayout>
  )
}
