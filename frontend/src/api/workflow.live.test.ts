import { describe, expect, it } from "vitest";
import { EMAIL_SCENARIOS, REPLY_SCENARIOS, buildEmail, buildReply } from "../lib/scenarios";
import { ApiClient, ApiError } from "./client";
import { LIVE_TIMEOUT_MS, connect, liveTarget, settle } from "../test/live";
import type { DealView } from "./types";

/** Runs the real client through full negotiations on a real backend. */
describe.skipIf(!liveTarget)("live workflow", () => {
  it(
    "negotiates from a complete brief to a confirmed deal",
    async () => {
      const api = await connect();
      const receipt = await api.ingest(buildEmail(scenario(EMAIL_SCENARIOS, "complete")));
      let deal = await settle(api, receipt);
      expect(deal.state).toBe("PENDING_APPROVAL");
      expect((await api.matches(deal.id))[0].creator_id).toBe(deal.creator_id);
      expect((await api.dashboard()).pending_actions).toBe(1);

      await expectStale(api, deal);
      deal = await approve(api, deal);
      expect(deal.state).toBe("AWAITING_CREATOR");

      deal = await answer(api, deal, "creator-raise");
      deal = await approve(api, deal);
      expect(deal.state).toBe("AWAITING_BRAND");

      deal = await answer(api, deal, "brand-accept-6500");
      deal = await approve(api, deal);
      deal = await answer(api, deal, "creator-accept-6500");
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
      let deal = await settle(api, await api.ingest(buildEmail(scenario(EMAIL_SCENARIOS, "complete"))));
      deal = await approve(api, deal);

      deal = await settle(api, await api.recover(deal.id));
      expect((await api.recovery()).map((row) => row.id)).toContain(deal.id);
      expect(pending(deal).proposal.action).toBe("follow_up");
      deal = await approve(api, deal);
      expect(deal).toMatchObject({ state: "AWAITING_CREATOR", stalled_at: null });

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

async function answer(api: ApiClient, deal: DealView, key: string) {
  const reply = scenario(REPLY_SCENARIOS, key);
  return settle(api, await api.reply(deal.id, buildReply(reply.role, reply.body)));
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
