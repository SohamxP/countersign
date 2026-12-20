import type { IncomingEmail, Party, Reply } from "../api/types";

/**
 * Bodies copied from backend/fixtures. The scripted backend matches them
 * exactly, so any other wording ends in "Needs clarification". A live backend
 * reads any wording. Reply suggestions for a deal come from replies.ts.
 */
export interface EmailScenario {
  key: string;
  title: string;
  outcome: string;
  sender: string;
  subject: string;
  body: string;
}

export interface ReplyScenario {
  key: string;
  role: Party;
  title: string;
  body: string;
}

export const EMAIL_SCENARIOS: EmailScenario[] = [
  {
    key: "complete",
    title: "Complete brief",
    outcome: "Matches a creator and drafts a pitch",
    sender: "partnerships@example.test",
    subject: "Fitness campaign",
    body: "USD 6000 gross for two Instagram Reels by 2030-06-01 UTC. Net 30. Organic only. No exclusivity.",
  },
  {
    key: "incomplete",
    title: "Incomplete brief",
    outcome: "Drafts a clarification request to the brand",
    sender: "partnerships@example.test",
    subject: "Fitness campaign",
    body: "We offer $5,000 for two Reels and three Stories.",
  },
];

export const REPLY_SCENARIOS: ReplyScenario[] = [
  {
    key: "creator-raise",
    role: "creator",
    title: "Asks for USD 6,500",
    body: "Could we raise the gross budget to USD 6500?",
  },
  {
    key: "creator-accept-6000",
    role: "creator",
    title: "Accepts USD 6,000",
    body: "I accept the original USD 6000 gross campaign with all terms unchanged.",
  },
  {
    key: "creator-accept-6500",
    role: "creator",
    title: "Accepts USD 6,500",
    body: "I accept USD 6500 gross with all other campaign terms unchanged.",
  },
  {
    key: "brand-accept-6500",
    role: "brand",
    title: "Approves USD 6,500",
    body: "We approve USD 6500 gross with all other campaign terms unchanged.",
  },
];

export function buildEmail(scenario: Pick<EmailScenario, "sender" | "subject" | "body">): IncomingEmail {
  return {
    event_id: newEventId("email"),
    sender: scenario.sender.trim(),
    subject: scenario.subject.trim(),
    body: scenario.body.trim(),
    received_at: new Date().toISOString(),
  };
}

export function buildReply(role: Party, body: string): Reply {
  return {
    event_id: newEventId(role),
    sender_role: role,
    body: body.trim(),
    received_at: new Date().toISOString(),
  };
}

/** Unique per workspace. The backend reserves the "simulated:" prefix. */
export function newEventId(kind: string) {
  return `ui-${kind}-${crypto.randomUUID()}`;
}
