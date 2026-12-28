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

export default function TermsOfServicePage() {
  return (
    <LegalLayout
      title="Terms of Service"
      subtitle="Terms governing your use of MJ Page Management Platform and connected Facebook Pages."
      updatedAt="December 28, 2026"
    >
      <Section title="1. Acceptance of Terms">
        <p>
          By creating an account or accessing MJ Page Management Platform (&ldquo;MJ&rdquo;,
          &ldquo;the Service&rdquo;), you agree to these Terms of Service and our{' '}
          <Link to="/privacy-policy" className="font-medium underline" style={{ color: 'var(--text-primary)' }}>
            Privacy Policy
          </Link>
          . If you are connecting a Facebook Page on behalf of a business or client, you confirm that
          you have authorization to manage that Page.
        </p>
      </Section>

      <Section title="2. Service Description">
        <p>MJ provides workspace-scoped tools to manage connected Facebook Pages, including:</p>
        <ul className="list-disc pl-5 space-y-1.5">
          <li>Connecting Facebook Pages via official Meta OAuth authorization.</li>
          <li>Viewing and replying to Facebook post comments and Messenger conversations.</li>
          <li>Configuring manual, rule-based, or user-provided-key (BYOK) AI reply workflows.</li>
          <li>Creating, scheduling, and publishing posts to connected Facebook Pages.</li>
          <li>Collaborating with invited workspace team members under assigned roles.</li>
          <li>Reviewing workspace analytics, usage quotas, and subscription billing records.</li>
        </ul>
      </Section>

      <Section title="3. Account & Workspace Responsibilities">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>You are responsible for keeping your login credentials and workspace invitations confidential.</li>
          <li>Workspace owners control which Facebook Pages are connected and which team members receive access.</li>
          <li>Each Facebook Page may only be connected to one active MJ workspace at a time.</li>
          <li>You are responsible for any replies, messages, or posts published through your workspace.</li>
        </ul>
      </Section>

      <Section title="4. Meta Platform Compliance & Acceptable Use">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>You must comply with Meta&apos;s Platform Terms, Developer Policies, and Messenger 24-hour messaging rules.</li>
          <li>You may not use MJ to send spam, bulk unsolicited messages, deceptive content, or unlawful material.</li>
          <li>Automated replies and scheduled publishing depend on Meta API availability, valid permissions, and Page access tokens.</li>
          <li>If you revoke MJ&apos;s access in Facebook or disconnect a Page, publishing and automated reply features for that Page stop immediately.</li>
        </ul>
      </Section>

      <Section title="5. Bring-Your-Own-Key (BYOK) AI Providers">
        <p>
          If you configure an external AI provider key (such as Gemini, OpenAI, OpenRouter, or
          xKiro), you remain responsible for your agreement with that provider, usage charges, and
          the accuracy and appropriateness of AI-generated replies sent from your Pages. API keys
          are encrypted at rest and used only within your workspace.
        </p>
      </Section>

      <Section title="6. Subscriptions, Limits & Payments">
        <ul className="list-disc pl-5 space-y-1.5">
          <li>Workspaces are subject to the monthly pricing, Page counts, daily reply limits, team member seats, and scheduled post limits of their active plan.</li>
          <li>Paid monthly plans activate only after manual payment verification by an authorized MJ administrator.</li>
          <li>We may suspend or restrict workspaces that violate these terms, abuse platform quotas, or submit fraudulent payment references.</li>
        </ul>
      </Section>

      <Section title="7. Data Protection & Termination">
        <p>
          You may disconnect Facebook Pages or request account deletion at any time by following our{' '}
          <Link to="/data-deletion" className="font-medium underline" style={{ color: 'var(--text-primary)' }}>
            Data Deletion Instructions
          </Link>
          . We may terminate or suspend accounts that breach these Terms or create security risks
          for the platform or Meta users.
        </p>
      </Section>

      <Section title="8. Disclaimers & Limitation of Liability">
        <p>
          The Service is provided on an &ldquo;as is&rdquo; and &ldquo;as available&rdquo; basis.
          We do not guarantee uninterrupted uptime or uninterrupted access to third-party services
          such as Meta Graph API, Supabase, or AI providers. To the maximum extent permitted by law,
          MJ is not liable for indirect, incidental, or consequential damages arising from use of
          the Service.
        </p>
      </Section>

      <Section title="9. Updates & Contact">
        <p>
          We may update these Terms as features evolve; the latest revision date is displayed at the
          top of this page. For questions regarding these Terms, contact:{' '}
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
