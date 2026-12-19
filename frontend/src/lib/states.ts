import type { DealState, DealView, Party } from "../api/types";

export type Tone = "neutral" | "info" | "warn" | "good" | "bad";

/** frappe-ui theme names for each tone. */
export const THEMES = { neutral: "gray", info: "blue", warn: "amber", good: "green", bad: "red" } as const;

interface StateMeta {
  label: string;
  tone: Tone;
}

/** In pipeline order. */
export const STATES: Record<DealState, StateMeta> = {
  RECEIVED: { label: "Received", tone: "neutral" },
  QUALIFIED: { label: "Qualified", tone: "info" },
  CREATOR_MATCHED: { label: "Creator matched", tone: "info" },
  PENDING_APPROVAL: { label: "Needs approval", tone: "warn" },
  AWAITING_CREATOR: { label: "Waiting on creator", tone: "neutral" },
  AWAITING_BRAND: { label: "Waiting on brand", tone: "neutral" },
  NEGOTIATING: { label: "Agent working", tone: "info" },
  CLARIFICATION_REQUIRED: { label: "Needs clarification", tone: "warn" },
  CONFIRMED: { label: "Confirmed", tone: "good" },
  COMPLETED: { label: "Completed", tone: "good" },
  REJECTED: { label: "Rejected", tone: "bad" },
  CLOSED: { label: "Closed", tone: "neutral" },
  LOST: { label: "Lost", tone: "bad" },
};

export const PIPELINE = Object.keys(STATES) as DealState[];

/** Whose reply the deal is waiting for, if any. */
export function waitingOn(state: DealState): Party | null {
  if (state === "AWAITING_CREATOR") return "creator";
  if (state === "AWAITING_BRAND") return "brand";
  return null;
}

export const STEPS = ["Received", "Qualified", "Creator matched", "Negotiation", "Confirmed"];
const NEGOTIATION = 3;
const ENDED: DealState[] = ["REJECTED", "CLOSED", "LOST"];

export interface Progress {
  step: number;
  outcome: "open" | "won" | "ended";
}

/** Where a deal sits on the five-step track. States alone do not say if a creator was matched. */
export function dealProgress(state: DealState, hasCreator: boolean): Progress {
  if (state === "CONFIRMED" || state === "COMPLETED") return { step: STEPS.length - 1, outcome: "won" };
  const outcome = ENDED.includes(state) ? "ended" : "open";
  if (state === "RECEIVED") return { step: 0, outcome };
  if (state === "CREATOR_MATCHED") return { step: 2, outcome };
  return { step: hasCreator ? NEGOTIATION : 1, outcome };
}

/** The one action a manager can decide on, if any. */
export function pendingAction(deal: DealView) {
  return deal.actions.find((action) => action.status === "pending");
}
