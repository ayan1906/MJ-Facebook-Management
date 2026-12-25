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

export default function PrivacyPolicyPage() {
  return (
    <LegalLayout
      title="Privacy Policy"
      subtitle="How MJ collects, protects, uses, and deletes account and Facebook Page data."
      updatedAt="December 25, 2026"
    >
      <Section title="1. Overview">
        <p>
          MJ Page Management Platform (&ldquo;MJ&rdquo;, &ldquo;we&rdquo;, &ldquo;our&rdquo;) helps
          businesses connect Facebook Pages and manage post comment responses inside a dedicated
          workspace. This Privacy Policy explains what information we handle when you use MJ or
          connect a Facebook Page through Meta OAuth.
        </p>
      </Section>

      <Section title="2. Information We Collect">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>
            <strong>Account &amp; Workspace Information:</strong> Email address, full name, optional
            profile details you submit (phone number, business name, address, bio, avatar URL), and
            workspace name.
          </li>
          <li>
            <strong>Facebook OAuth &amp; Page Metadata:</strong> When you connect Facebook, Meta
            provides your accessible Page ID, Page name, category, profile picture URL, granted
            permissions, available Page tasks, and token validity metadata (such as token type and
            data access expiration timestamp).
          </li>
          <li>
            <strong>Page Access Tokens:</strong> Short-lived authorization codes are exchanged
            server-side for long-lived tokens and Page access tokens. These tokens are encrypted at
            rest on the backend and are never exposed in your browser or frontend storage.
          </li>
          <li>
            <strong>Facebook Comments &amp; Replies:</strong> When your connected Page is subscribed
            to Page <code>feed</code> webhook events, MJ processes comment IDs, post IDs, comment
            message text, sender name/ID (only when provided by Meta), event timestamps, matched
            reply rules, reply text, Meta reply IDs, and processing statuses/errors.
          </li>
          <li>
            <strong>Messenger Data:</strong> Automated Messenger processing is <strong>not</strong>{' '}
            currently active. Although the <code>pages_messaging</code> permission may be listed
            during OAuth setup for planned functionality, MJ does not actively read, store, or reply
            to Messenger conversations at this time.
          </li>
        </ul>
      </Section>

      <Section title="3. How We Use Information">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>Authenticate you into your MJ workspace and enforce workspace isolation.</li>
          <li>Discover, connect, synchronize, and monitor the health of your Facebook Pages.</li>
          <li>Subscribe connected Pages to Meta webhook events when authorized.</li>
          <li>Evaluate your configured keyword rules or fallback default reply for incoming comments.</li>
          <li>Post replies to Facebook comments via the official Meta Graph API when automation is enabled or when you send a manual reply.</li>
          <li>Display real database-backed analytics, reply history, and error logs inside your workspace dashboard.</li>
        </ul>
        <p>
          We do <strong>not</strong> sell your personal data, use Facebook data for advertising
          targeting, or share customer workspace data with other tenants.
        </p>
      </Section>

      <Section title="4. Data Storage &amp; Security Measures">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>
            Application records are stored in PostgreSQL hosted on Supabase, and authentication is
            handled through Supabase Auth.
          </li>
          <li>
            Facebook Page access tokens are encrypted at rest using Fernet symmetric authenticated
            encryption with a server-side key and decrypted only on the backend when calling Meta
            Graph API.
          </li>
          <li>
            Incoming Meta webhook requests are validated using HMAC-SHA256 signature verification
            (<code>X-Hub-Signature-256</code>) against our server-side App Secret.
          </li>
          <li>
            Every customer API request enforces server-side authentication and workspace isolation.
          </li>
        </ul>
        <p>
          While we apply these technical safeguards, no online service can guarantee absolute
          security, and MJ does not claim third-party security certifications such as SOC 2 or
          ISO 27001.
        </p>
      </Section>

      <Section title="5. Data Sharing &amp; Service Providers">
        <p>We share data only as necessary to operate the service:</p>
        <ul className="list-disc pl-5 space-y-1.5">
          <li>
            <strong>Meta Platforms (Facebook Graph API):</strong> To authenticate Pages, verify
            tokens, manage webhook subscriptions, read eligible comment details, and post replies.
          </li>
          <li>
            <strong>Supabase:</strong> For database hosting and user authentication.
          </li>
        </ul>
      </Section>

      <Section title="6. Data Retention &amp; Disconnection">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>
            When you disconnect a Facebook Page in MJ, its encrypted Page access token and webhook
            subscription metadata are immediately cleared, and automation is paused.
          </li>
          <li>
            Connected Page authorization remains subject to Meta&apos;s security checks, permission
            revocations, and data access expiration windows.
          </li>
          <li>
            Account, comment, rule, and reply log records remain in your workspace until removed by
            your deletion request.
          </li>
        </ul>
      </Section>

      <Section title="7. Your Rights &amp; Data Deletion">
        <p>
          You may access and update your profile details, disconnect connected Facebook Pages at any
          time, revoke MJ&apos;s access from your Facebook settings, or request deletion of your MJ
          account and associated Facebook data. Full instructions are available on our{' '}
          <Link to="/data-deletion" className="font-medium underline" style={{ color: 'var(--text-primary)' }}>
            Data Deletion page
          </Link>
          .
        </p>
      </Section>

      <Section title="8. Policy Updates &amp; Contact">
        <p>
          We may update this Privacy Policy as MJ features evolve. Any changes will be reflected by
          the &ldquo;Last updated&rdquo; date above. For privacy questions or data requests, contact:{' '}
          <a
            href={`mailto:${CONTACT_EMAIL}`}
            className="font-medium underline"
            style={{ color: 'var(--text-primary)' }}
          >
            {CONTACT_EMAIL}
          </a>
          .
        </p>
      </Section>
    </LegalLayout>
  )
}
