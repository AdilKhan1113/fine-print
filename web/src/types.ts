export type Label =
  | "price_change" | "terms_update" | "renewal_notice" | "trial_ending" | "billing_receipt"
  | "signup_confirmation" | "cancellation_confirmation" | "marketing" | "other";

export interface Change {
  id: number;
  message_id: string;
  label: Label;
  subject: string;
  provider: string;
  plan_id: string | null;
  plan_name: string | null;
  headline: string;
  urgency: "high" | "medium" | "low" | "past";
  days_left: number | null;
  act_by: string | null;
  received: string;
  pending: number;
  which_plan: string[];
  flagged: boolean;
  needs_attention: boolean;
  closed: boolean;
  confidence: "high" | "medium" | null;
  clause_changes: number;
}

export interface Field {
  status: "verified" | "unknown" | "not_stated";
  value: string | null;
  display: string | null;
  quote: string | null;
  start: number | null;
  end: number | null;
  quote_start: number | null;
  quote_end: number | null;
  confidence: "high" | "medium" | null;
  reason: string | null;
  note: string | null;
}

export interface Flag {
  start: number;
  end: number;
  text: string;
  reason: string;
  hidden: boolean;
}

export interface ClauseChange {
  kind: "changed" | "added" | "removed";
  before: string | null;
  after: string | null;
  section: string;
  category: string | null;
  substantive: boolean | null;
  summary: string | null;
  proof: string | null;
  new_section: boolean;
}

export interface Terms {
  status: "compared" | "first_version" | "same" | "not_available";
  title: string | null;
  url: string | null;
  message: string;
  previous_seen: string | null;
  snapshot_id: number | null;
  diff: { changes: ClauseChange[]; moved: string[]; renamed: [string, string][] } | null;
  highlights: { quote: string; section: string; category: string }[];
}

export interface Reminder { kind: "reminder"; title: string; day: string; notes: string }
export interface Draft { kind: "draft_keep_price" | "draft_cancel"; to: string; subject: string; body: string }
export interface ReviewPlan { kind: "review_plan"; plan_id: string; note: string }
export type Payload = Reminder | Draft | ReviewPlan;

export interface Action {
  id: string;
  kind: Payload["kind"];
  payload: Payload;
  why: string;
  status: "pending" | "approved" | "rejected" | "done" | "failed";
  decided_at: string | null;
  result: { file?: string; calendar_event?: string | null; gmail_draft?: string | null; problem?: string } | null;
}

export interface Plan {
  id: string;
  provider: string;
  name: string;
  hint: string | null;
  price: string | null;
  amount: string | null;
  currency: string | null;
  period: string | null;
  yearly: string | null;
  yearly_formula: string | null;
  renewal_date: string | null;
  status: "trial" | "active" | "cancelled";
  origin: "detected" | "manual";
  confirmed: boolean;
  needs_review: boolean;
}

export interface Total { currency: string; minor: number; text: string }
export interface Point { month: string; minor: number; text: string }
export interface PlanEvent {
  plan_id: string;
  day: string;
  kind: string;
  price: string | null;
  period: string | null;
  message_id: string | null;
}
export interface Plans {
  plans: Plan[];
  totals: Total[];
  history: Record<string, Point[]>;
  events: PlanEvent[];
}

export interface Detail {
  change: Change;
  body: string;
  forwarded: boolean;
  flags: Flag[];
  extraction: { fields: Record<string, Field>; notice_date: string };
  impact: { per_year_formula: string | null; compared_with: string | null; affects_user: boolean };
  match: { status: string; reason: string };
  terms: Terms | null;
  actions: Action[];
  plan_choices: Plan[];
  usage: { seconds: number; model_calls: number; cost_usd: number | null } | null;
}

export type ModelChoice = "replay" | "ollama" | "anthropic";
export interface Overview {
  today: string;
  demo: boolean;
  model: string;
  model_choice: ModelChoice;
  messages: number;
  attention: number;
  totals: Total[];
  progress: { running: boolean; done: number; total: number; failed: number; problem: string | null };
}

export interface Citation {
  quote: string;
  title: string;
  provider: string;
  day: string | null;
  kind: "message" | "terms" | "plans";
  message_id: string | null;
  snapshot_id: number | null;
}
export interface Answer {
  status: "answered" | "not_found" | "sources_only";
  text: string;
  citations: Citation[];
}
export interface Source {
  kind: "message" | "terms";
  title: string;
  provider: string;
  day: string;
  url: string | null;
  passages: { title: string; text: string }[];
}

export type Feature = "read" | "drafts" | "calendar";
export interface Voice { name: string; greeting: string; closing: string }
export interface Settings {
  model: ModelChoice;
  model_names: Record<ModelChoice, string>;
  anthropic_key: boolean;
  reminder_days: number;
  weekend: number[];
  fetch_terms: boolean;
  voice: Voice;
  google: { configured: boolean; granted: Feature[]; problem: string | null };
  timezone: string;
}
export interface Digest { title: string; decide: string[]; new: string[]; total: string }
export interface AuditRow { at: string; event: string; detail: Record<string, unknown> }
