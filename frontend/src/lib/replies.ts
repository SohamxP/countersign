import type { Action, DealView, Party, Proposal } from "../api/types";
import { money } from "./format";
import { REPLY_SCENARIOS } from "./scenarios";

export interface Suggestion {
  key: string;
  title: string;
  body: string;
  /** True when the scripted backend recognises this exact wording. */
  scripted: boolean;
}

interface TableOffer {
  amount: string;
  currency: string;
  action: Proposal["action"];
}

const SCRIPTED_BODIES = new Set(REPLY_SCENARIOS.map((scenario) => scenario.body));
const RAISE_FACTOR = 1.05;
const SAMPLE_DEADLINE_DAYS = 60;
const DAY_MS = 86_400_000;

/** Replies the waiting party could plausibly send next, from the deal's own offers and history. */
export function suggestReplies(deal: DealView, role: Party, now = Date.now()): Suggestion[] {
  const request = lastRequestTo(deal, role);
  if (!request) return [];
  const offer = offerIn(request);
  if (!offer) return role === "brand" && request.action === "clarify" ? missingTerms(deal, now) : [];
  const replies = role === "creator" ? creatorReplies(deal, offer) : brandReplies(deal, offer);
  return replies.map((reply) => ({ ...reply, scripted: SCRIPTED_BODIES.has(reply.body) }));
}

function creatorReplies(deal: DealView, offer: TableOffer) {
  const sum = plain(offer);
  const accept =
    offer.action === "pitch"
      ? `I accept the original ${sum} gross campaign with all terms unchanged.`
      : `I accept ${sum} gross with all other campaign terms unchanged.`;
  const replies = [reply("accept", `Accepts ${label(offer)}`, accept)];
  if (!hasCountered(deal)) {
    const raise = { ...offer, amount: String(raised(Number(offer.amount))) };
    replies.push(
      reply("raise", `Asks for ${label(raise)}`, `Could we raise the gross budget to ${plain(raise)}?`),
    );
  }
  replies.push(reply("decline", "Declines", "Thank you, but I have to pass on this campaign."));
  return replies;
}

function brandReplies(deal: DealView, offer: TableOffer) {
  const replies = [
    reply(
      "approve",
      `Approves ${label(offer)}`,
      `We approve ${plain(offer)} gross with all other campaign terms unchanged.`,
    ),
  ];
  const budget = deal.campaign_terms.budget;
  if (budget != null && Number(budget) < Number(offer.amount)) {
    const cap = { ...offer, amount: budget };
    replies.push(
      reply("hold", `Holds at ${label(cap)}`, `We cannot go above ${plain(cap)} gross. The other terms stay as they are.`),
    );
  }
  return replies;
}

/** Answers a clarification request with only the terms the brief left out. */
function missingTerms(deal: DealView, now: number): Suggestion[] {
  const terms = deal.campaign_terms;
  const deadline = new Date(now + SAMPLE_DEADLINE_DAYS * DAY_MS).toISOString().slice(0, 10);
  const parts = [
    terms.currency == null && terms.budget != null ? `The budget is USD ${Number(terms.budget)} gross.` : null,
    terms.deadline == null ? `The deadline is ${deadline} UTC.` : null,
    terms.payment_terms == null ? "Payment is Net 30." : null,
    terms.usage_rights == null ? "Usage is organic only." : null,
    terms.exclusivity_days == null ? "No exclusivity." : null,
  ].filter(Boolean);
  if (!parts.length) return [];
  return [{ ...reply("terms", "Provides the missing terms", parts.join(" ")), scripted: false }];
}

/** The latest approved message to this party. Follow-ups repeat an earlier request, so they are skipped. */
function lastRequestTo(deal: DealView, role: Party) {
  return deal.actions
    .filter((action) => action.status === "approved")
    .sort((first, second) => second.deal_version - first.deal_version)
    .map(proposalOf)
    .find((proposal) => proposal?.recipient === role && proposal.action !== "follow_up");
}

function offerIn(proposal: Proposal): TableOffer | null {
  if (proposal.proposed_budget == null || proposal.currency == null) return null;
  return { amount: proposal.proposed_budget, currency: proposal.currency, action: proposal.action };
}

/** One counteroffer per deal: a second request would reopen terms the brand already answered. */
function hasCountered(deal: DealView) {
  return deal.actions.some(
    (action) => action.status !== "rejected" && proposalOf(action)?.action === "counteroffer",
  );
}

function proposalOf(action: Action) {
  return action.proposal.action === "confirm" ? null : action.proposal;
}

/** The next round figure at least five percent above the amount. */
function raised(amount: number) {
  const step = amount >= 2000 ? 500 : 50;
  return Math.ceil((amount * RAISE_FACTOR) / step) * step;
}

function plain(offer: { amount: string; currency: string }) {
  return `${offer.currency} ${Number(offer.amount)}`;
}

function label(offer: { amount: string; currency: string }) {
  return money(offer.amount, offer.currency);
}

function reply(key: string, title: string, body: string) {
  return { key, title, body };
}
