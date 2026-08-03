/** Human-readable labels for the `plan_features`/`plan_limit_exceeded` enforcement vocabulary — see `docs/billing-architecture.md` §2.4. Labels only; the actual limits/prices always come from the API response, never from this file. */
export const FEATURE_LABELS: Record<string, string> = {
  workspaces: "Workspaces",
  users: "Team members",
  mailboxes: "Mailboxes",
  leads: "Leads",
  campaigns: "Campaigns",
  ai_emails_per_day: "AI emails per day",
  ai_research: "AI research",
  ai_personalization: "AI personalization",
  ai_followups: "AI follow-ups",
  calendar_integration: "Calendar integration",
  shared_inbox: "Shared inbox",
  api_access: "API access",
  webhooks: "Webhooks",
  white_label: "White-labeling",
  audit_logs: "Audit logs",
  sso: "Single sign-on",
  priority_support: "Priority support",
};

export function featureLabel(featureKey: string): string {
  return FEATURE_LABELS[featureKey] ?? featureKey;
}
