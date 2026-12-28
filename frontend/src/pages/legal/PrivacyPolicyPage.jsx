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
      updatedAt="December 28, 2026"
    >
      <Section title="1. Overview">
        <p>
          MJ Page Management Platform (&ldquo;MJ&rdquo;, &ldquo;we&rdquo;, &ldquo;our&rdquo;) helps
          businesses connect Facebook Pages and manage comments, Messenger conversations, scheduled
          posts, team collaboration, and workspace analytics inside an isolated workspace. This
          Privacy Policy explains what information we handle when you use MJ or connect a Facebook
          Page through Meta OAuth.
        </p>
      </Section>

      <Section title="2. Information We Collect">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>
            <strong>Account &amp; Workspace Information:</strong> Email address, full name, optional
            profile details you submit (phone number, business name, address, bio, avatar URL),
            workspace name, and team membership roles.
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
            to Page <code>feed</code> webhook events (or synchronized via Graph API), MJ processes
            comment IDs, post IDs, post caption context, comment message text, sender name/ID (when
            provided by Meta), timestamps, reply mode, matched rules, reply text, Meta reply IDs,
            and processing statuses/errors.
          </li>
          <li>
            <strong>Facebook Messenger Data:</strong> When <code>pages_messaging</code> is granted
            and subscribed, MJ processes conversation IDs, participant Page-scoped IDs (PSIDs),
            message text, attachments metadata, timestamps, 24-hour messaging window status, and
            delivery statuses strictly to display conversations and send replies from your Page.
          </li>
          <li>
            <strong>Customer Contact Details:</strong> When a customer voluntarily shares contact
            information (such as phone number or email) inside a comment or Messenger conversation,
            MJ may extract and store it inside that workspace&apos;s Audience &amp; Customers list.
          </li>
          <li>
            <strong>Posts &amp; Scheduling Data:</strong> Post titles, captions, optional media or
            link URLs, scheduled times (stored in UTC and accepted in Asia/Dhaka), publishing
            statuses, and returned Meta post IDs.
          </li>
          <li>
            <strong>BYOK AI Credentials &amp; Instructions:</strong> If you enable AI replies, you
            provide your own API key (Gemini, OpenAI, OpenRouter, or xKiro). API keys are encrypted
            at rest and never returned in full to the frontend.
          </li>
        </ul>
      </Section>

      <Section title="3. How We Use Information">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>Authenticate you into your MJ workspace and enforce strict workspace isolation.</li>
          <li>Discover, connect, synchronize, and monitor the health of your Facebook Pages.</li>
          <li>Subscribe connected Pages to Meta webhook events when authorized.</li>
          <li>Process incoming comments and Messenger messages and send manual, rule-based, or AI-assisted replies strictly within Meta&apos;s platform rules (including the 24-hour Messenger window).</li>
          <li>Publish or schedule posts to connected Facebook Pages when authorized with <code>pages_manage_posts</code>.</li>
          <li>Display real database-backed analytics, usage meters, reply history, and error logs inside your workspace dashboard.</li>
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
            Facebook Page access tokens and BYOK AI provider keys are encrypted at rest using Fernet
            symmetric authenticated encryption with a server-side key and decrypted only on the
            backend when calling authorized APIs.
          </li>
          <li>
            Incoming Meta webhooks and signed callbacks (<code>deauthorize</code> and{' '}
            <code>data-deletion</code>) are validated using HMAC-SHA256 signature verification
            against our server-side App Secret.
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
            tokens, manage webhook subscriptions, read eligible comment/message details, post
            replies, and publish authorized Page posts.
          </li>
          <li>
            <strong>Supabase:</strong> For database hosting and user authentication.
          </li>
          <li>
            <strong>Configured AI Providers (only if enabled by the workspace):</strong> Incoming
            message/comment context and your configured system instructions are sent to the AI
            provider you explicitly activate with your own API key.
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
            Workspace records remain stored until removed by your deletion request.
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
          the &ldquo;Last updated&rdquo; date above. Review our{' '}
          <Link to="/terms" className="font-medium underline" style={{ color: 'var(--text-primary)' }}>
            Terms of Service
          </Link>{' '}
          or contact us at:{' '}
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
