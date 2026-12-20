import { describe, expect, it } from "vitest";
import { suggestReplies } from "../lib/replies";
import { EMAIL_SCENARIOS, buildEmail, buildReply } from "../lib/scenarios";
import { ApiClient, ApiError } from "./client";
import { LIVE_TIMEOUT_MS, connect, liveTarget, settle } from "../test/live";
import type { DealView, Party } from "./types";

/** Runs the real client through full negotiations on a real backend, replying only with the suggestions the UI offers. */
describe.skipIf(!liveTarget)("live workflow", () => {
  it(
    "negotiates from a complete brief to a confirmed deal",
    async () => {
      const api = await connect();
      expect(await ApiClient.aiMode()).toBe("scripted");
      const receipt = await api.ingest(buildEmail(scenario(EMAIL_SCENARIOS, "complete")));
      let deal = await settle(api, receipt);
      expect(deal.state).toBe("PENDING_APPROVAL");
      expect((await api.matches(deal.id))[0].creator_id).toBe(deal.creator_id);
      expect((await api.dashboard()).pending_actions).toBe(1);

      await expectStale(api, deal);
      deal = await approve(api, deal);
      expect(deal.state).toBe("AWAITING_CREATOR");

      expect(keys(deal, "creator")).toEqual(["accept", "raise", "decline"]);
      deal = await answer(api, deal, "creator", "raise");
      deal = await approve(api, deal);
      expect(deal.state).toBe("AWAITING_BRAND");

      expect(keys(deal, "brand")).toEqual(["approve", "hold"]);
      deal = await answer(api, deal, "brand", "approve");
      deal = await approve(api, deal);
      expect(keys(deal, "creator")).toEqual(["accept", "decline"]);
      deal = await answer(api, deal, "creator", "accept");
      expect(pending(deal).proposal.action).toBe("confirm");
      deal = await approve(api, deal);

      expect(deal.state).toBe("CONFIRMED");
      expect(deal.offers.at(-1)).toMatchObject({ status: "confirmed", amount: "6500.00" });
      expect((await api.inbox()).length).toBe(4);
      expect((await api.deals())[0].id).toBe(deal.id);
    },
    LIVE_TIMEOUT_MS,
  );

  it(
    "recovers a stalled deal and rejects a clarification",
    async () => {
      const api = await connect();
      expect(await ApiClient.aiMode()).toBe("scripted");
      const receipt = await api.ingest(buildEmail(scenario(EMAIL_SCENARIOS, "complete")));
      let deal = await settle(api, receipt);
      expect((await api.job(receipt.job_id)).activity[0].provider).toBe("local-demo");
      deal = await approve(api, deal);

      deal = await settle(api, await api.recover(deal.id));
      expect((await api.recovery()).map((row) => row.id)).toContain(deal.id);
      expect(pending(deal).proposal.action).toBe("follow_up");
      deal = await approve(api, deal);
      expect(deal).toMatchObject({ state: "AWAITING_CREATOR", stalled_at: null });
      expect(keys(deal, "creator")).toEqual(["accept", "raise", "decline"]);

      let vague = await settle(api, await api.ingest(buildEmail(scenario(EMAIL_SCENARIOS, "incomplete"))));
      expect(pending(vague).proposal.action).toBe("clarify");
      await api.reject(pending(vague).id, { state_version: vague.state_version, notes: "Not a fit" });
      vague = await api.deal(vague.id);
      expect(vague.state).toBe("REJECTED");
    },
    LIVE_TIMEOUT_MS,
  );
});

async function approve(api: ApiClient, deal: DealView) {
  await api.approve(pending(deal).id, { state_version: deal.state_version });
  return api.deal(deal.id);
}

async function answer(api: ApiClient, deal: DealView, role: Party, key: string) {
  const reply = scenario(suggestReplies(deal, role), key);
  return settle(api, await api.reply(deal.id, buildReply(role, reply.body)));
}

function keys(deal: DealView, role: Party) {
  return suggestReplies(deal, role).map((reply) => reply.key);
}

async function expectStale(api: ApiClient, deal: DealView) {
  const stale = api.approve(pending(deal).id, { state_version: deal.state_version - 1 });
  await expect(stale).rejects.toSatisfy((error) => error instanceof ApiError && error.isConflict);
}

function pending(deal: DealView) {
  const action = deal.actions.find((item) => item.status === "pending");
  if (!action) throw new Error(`No pending action in state ${deal.state}`);
  return action;
}

function scenario<T extends { key: string }>(list: T[], key: string) {
  const found = list.find((item) => item.key === key);
  if (!found) throw new Error(`Unknown scenario ${key}`);
  return found;
}
