/** Mirrors backend/app/schemas. Money and scores arrive as decimal strings. */

export type DealState =
  | "RECEIVED"
  | "QUALIFIED"
  | "CREATOR_MATCHED"
  | "PENDING_APPROVAL"
  | "AWAITING_CREATOR"
  | "AWAITING_BRAND"
  | "NEGOTIATING"
  | "CLARIFICATION_REQUIRED"
  | "CONFIRMED"
  | "COMPLETED"
  | "REJECTED"
  | "CLOSED"
  | "LOST";

export type Role = "brand" | "creator" | "manager";
export type Party = "brand" | "creator";
export type JobState = "queued" | "running" | "completed" | "failed";
export type Check = "pass" | "conflict" | "unknown";

export interface DemoSession {
  access_token: string;
  token_type: "bearer";
  simulated: true;
}

export interface IncomingEmail {
  event_id: string;
  sender: string;
  subject: string;
  body: string;
  received_at: string;
}

export interface Reply {
  event_id: string;
  sender_role: Party;
  body: string;
  received_at: string;
}

export interface IngestAccepted {
  job_id: string;
  deal_id: string;
  status: "queued";
}

export interface CampaignTerms {
  budget: string | null;
  currency: string | null;
  deliverables: string[] | null;
  deadline: string | null;
  payment_terms: string | null;
  usage_rights: string | null;
  exclusivity_days: number | null;
}

export interface Proposal {
  action: "pitch" | "counteroffer" | "clarify" | "decline" | "rematch" | "escalate" | "follow_up";
  recipient: Role;
  proposed_budget: string | null;
  currency: string | null;
  max_exclusivity_days: number | null;
  reason: string;
  draft_message: string;
  requires_approval: true;
}

export interface Confirmation {
  action: "confirm";
  offer_version: number;
  creator_id: string;
  brand_event_id: string;
  creator_event_id: string;
  requires_approval: true;
}

export interface Action {
  id: string;
  status: "pending" | "approved" | "rejected" | "stale";
  deal_version: number;
  proposal: Proposal | Confirmation;
}

export interface Message {
  event_id: string;
  sender_role: Role;
  direction: "incoming" | "outgoing";
  content: string;
  occurred_at: string;
  simulated: boolean;
}

export interface InboxMessage extends Message {
  deal_id: string;
  sender: string | null;
  subject: string | null;
}

export interface Offer {
  version: number;
  status: "proposed" | "superseded" | "confirmed" | "rejected";
  amount: string;
  currency: string;
  terms: CampaignTerms;
}

export interface DealSummary {
  id: string;
  state: DealState;
  state_version: number;
  creator_id: string | null;
  stalled_at: string | null;
  last_activity: string;
}

export interface DealView {
  id: string;
  state: DealState;
  state_version: number;
  creator_id: string | null;
  stalled_at: string | null;
  campaign_terms: CampaignTerms;
  messages: Message[];
  actions: Action[];
  offers: Offer[];
  simulated: true;
}

export interface Dashboard {
  deals: number;
  pending_actions: number;
  creators: number;
  simulated: true;
}

export interface Candidate {
  creator_id: string;
  minimum_net: string | null;
  currency: string | null;
  niche: string | null;
  platforms: string[] | null;
  audience: string[] | null;
  engagement: string | null;
  preferred_niches: string[] | null;
  past_performance: string | null;
  available_from: string | null;
  max_exclusivity_days: number | null;
  blocked_brands: string[] | null;
  available: boolean | null;
}

export interface Feasibility {
  status: "feasible" | "shortfall" | "unknown" | "over_limit";
  currency: string | null;
  creator_net: string | null;
  required_gross: string | null;
  gross_shortfall: string | null;
  missing: string[];
}

export interface Match {
  creator_id: string;
  score: string;
  components: Record<string, string>;
  checks: Record<string, Check>;
  financial: Feasibility;
  evidence: string[];
  clarification: string[];
}

export interface Activity {
  provider: string;
  model: string;
  tools: string[];
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
  summary: string;
}

export interface JobStatus {
  job_id: string;
  deal_id: string;
  status: JobState;
  activity: Activity[];
}

export interface Decision {
  state_version: number;
  notes?: string;
  edited_draft?: string;
}
