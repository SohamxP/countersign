import { beforeAll, describe, expect, it, vi } from "vitest";
import type { Action, Activity, CampaignTerms, DealView, Proposal } from "../api/types";
import { agentLabel } from "./agent";
import { ApiClient } from "../api/client";
import { date } from "./format";
import { suggestReplies } from "./replies";
import { REPLY_SCENARIOS } from "./scenarios";

const TERMS: CampaignTerms = {
  budget: "6000.00",
  currency: "USD",
  deliverables: ["Two Instagram Reels"],
  deadline: "2030-06-01T00:00:00Z",
  payment_terms: "Net 30",
  usage_rights: "Organic only",
  exclusivity_days: 0,
};

describe("suggestReplies", () => {
  it("offers the creator the pitched budget and one raise", () => {
    const replies = suggestReplies(deal([approved(1, "pitch", "creator", "6000.00")]), "creator");
    expect(replies.map((reply) => reply.title)).toEqual(["Accepts USD 6,000", "Asks for USD 6,500", "Declines"]);
    expect(replies[0].body).toBe(fixture("creator-accept-6000"));
    expect(replies[1].body).toBe(fixture("creator-raise"));
    expect(replies.map((reply) => reply.scripted)).toEqual([true, true, false]);
  });

  it("follows the campaign's own budget and currency", () => {
    const terms = { ...TERMS, budget: "12000", currency: "EUR" };
    const replies = suggestReplies(deal([approved(1, "pitch", "creator", "12000", "EUR")], terms), "creator");
    expect(replies.map((reply) => reply.title)).toEqual(["Accepts EUR 12,000", "Asks for EUR 13,000", "Declines"]);
    expect(replies.every((reply) => !reply.body.includes("6500"))).toBe(true);
    expect(replies.some((reply) => reply.scripted)).toBe(false);
  });

  it("does not let the creator counter a second time", () => {
    const history = [
      approved(1, "pitch", "creator", "6000.00"),
      approved(2, "counteroffer", "brand", "6500.00"),
      approved(3, "counteroffer", "creator", "6500.00"),
    ];
    const replies = suggestReplies(deal(history), "creator");
    expect(replies.map((reply) => reply.title)).toEqual(["Accepts USD 6,500", "Declines"]);
    expect(replies[0].body).toBe(fixture("creator-accept-6500"));
  });

  it("lets the brand approve the counteroffer or hold at its budget", () => {
    const history = [approved(1, "pitch", "creator", "6000.00"), approved(2, "counteroffer", "brand", "6500.00")];
    const replies = suggestReplies(deal(history), "brand");
    expect(replies.map((reply) => reply.title)).toEqual(["Approves USD 6,500", "Holds at USD 6,000"]);
    expect(replies[0].body).toBe(fixture("brand-accept-6500"));
  });

  it("answers a clarification request with only the missing terms", () => {
    const terms = { ...TERMS, currency: null, deadline: null, budget: "5000" };
    const now = Date.parse("2026-12-20T00:00:00Z");
    const [reply] = suggestReplies(deal([approved(1, "clarify", "brand", null)], terms), "brand", now);
    expect(reply.body).toBe("The budget is USD 5000 gross. The deadline is 2027-02-18 UTC.");
  });

  it("keeps the offer on the table after a follow-up", () => {
    const history = [approved(1, "pitch", "creator", "6000.00"), approved(2, "follow_up", "creator", null)];
    expect(suggestReplies(deal(history), "creator")[0].title).toBe("Accepts USD 6,000");
  });

  it("suggests nothing before a message was approved", () => {
    const pending = { ...approved(1, "pitch", "creator", "6000.00"), status: "pending" as const };
    expect(suggestReplies(deal([pending]), "creator")).toEqual([]);
  });
});

describe("date", () => {
  beforeAll(() => {
    process.env.TZ = "America/Chicago";
  });

  it("keeps a UTC deadline on its own day west of UTC", () => {
    expect(new Date("2030-06-01T00:00:00Z").getDate()).toBe(31);
    expect(date("2030-06-01T00:00:00Z")).toBe("1 Jun 2030");
    expect(date("2030-06-01")).toBe("1 Jun 2030");
  });
});

describe("agent labels", () => {
  it("reads configuration before any jobs and tolerates older servers", async () => {
    const fetch = vi.spyOn(globalThis, "fetch");
    try {
      for (const mode of ["live", "scripted", undefined, "unrecognized"]) {
        fetch.mockResolvedValueOnce(Response.json({ status: "ok", ai_mode: mode }));
        expect(await ApiClient.aiMode()).toBe(mode === "live" || mode === "scripted" ? mode : "unknown");
      }
    } finally {
      fetch.mockRestore();
    }
  });

  it("names the provider and model only when they are reported", () => {
    expect(agentLabel(run("local-demo", "scripted"))).toBe("Scripted demo, no AI model");
    expect(agentLabel(run("injected-adapter", "unreported"))).toBe("Live AI · model not reported");
    expect(agentLabel(run("openrouter", "meta-llama/llama-3.3-70b"))).toBe("openrouter · meta-llama/llama-3.3-70b");
  });
});

function approved(
  version: number,
  action: Proposal["action"],
  recipient: Proposal["recipient"],
  budget: string | null,
  currency = "USD",
): Action {
  return {
    id: `action-${version}`,
    status: "approved",
    deal_version: version,
    proposal: {
      action,
      recipient,
      proposed_budget: budget,
      currency: budget == null ? null : currency,
      max_exclusivity_days: null,
      reason: "",
      draft_message: "",
      requires_approval: true,
    },
  };
}

function deal(actions: Action[], terms = TERMS): DealView {
  return {
    id: "deal",
    state: "AWAITING_CREATOR",
    state_version: actions.length + 1,
    creator_id: "creator_001",
    stalled_at: null,
    campaign_terms: terms,
    messages: [],
    actions,
    offers: [],
    simulated: true,
  };
}

function fixture(key: string) {
  return REPLY_SCENARIOS.find((scenario) => scenario.key === key)!.body;
}

function run(provider: string, model: string): Activity {
  return { provider, model, tools: [], latency_ms: 1, input_tokens: null, output_tokens: null, summary: "" };
}
