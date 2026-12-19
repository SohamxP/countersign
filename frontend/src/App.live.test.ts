// @vitest-environment jsdom
import { VueQueryPlugin } from "@tanstack/vue-query";
import { cleanup, render, screen } from "@testing-library/vue";
import { createMemoryHistory, createRouter } from "vue-router";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { DealView } from "./api/types";
import { EMAIL_SCENARIOS, buildEmail } from "./lib/scenarios";
import { LIVE_TIMEOUT_MS, clientFor, liveTarget, settle, startSession } from "./test/live";

const WAIT = { timeout: 20_000 };
vi.setConfig({ testTimeout: 40_000 });

/** Renders every screen against a real backend, with one deal awaiting approval. */
describe.skipIf(!liveTarget)("screens", () => {
  let deal: DealView;

  beforeAll(async () => {
    const token = await startSession();
    const api = clientFor(token);
    deal = await settle(api, await api.ingest(buildEmail(EMAIL_SCENARIOS[0])));
    // The session module reads the token when it is first imported.
    sessionStorage.setItem("dealpilot.token", token);
  }, LIVE_TIMEOUT_MS);

  afterEach(cleanup);

  it("shows the pipeline on the dashboard", async () => {
    await open("/");
    expect(await screen.findByText("Pipeline", {}, WAIT)).toBeTruthy();
    expect((await screen.findAllByText("Fitness campaign", {}, WAIT)).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Needs approval").length).toBeGreaterThan(0);
  });

  it("shows campaign information in the inbox", async () => {
    await open("/inbox");
    expect(await screen.findByText(/Campaign: USD 6,000 · Two Instagram Reels/, {}, WAIT)).toBeTruthy();
  });

  it("shows the conversation, decision and matches for a deal", async () => {
    await open(`/deals/${deal.id}`);
    expect(await screen.findByText("Pitch to the creator", {}, WAIT)).toBeTruthy();
    expect(screen.getByText("Approve and send")).toBeTruthy();
    expect(screen.getByText(/USD 6000 gross for two Instagram Reels/)).toBeTruthy();
    expect(await screen.findByText("Creator nets USD 4,800", {}, WAIT)).toBeTruthy();
  });

  it("lists the pending action for approval", async () => {
    await open("/approvals");
    expect(await screen.findByText("Approve and send", {}, WAIT)).toBeTruthy();
    expect(screen.getByText("Reject")).toBeTruthy();
  });

  it("shows the roster and recommendations", async () => {
    await open("/creators");
    expect((await screen.findAllByText("Creator 001", {}, WAIT)).length).toBeGreaterThan(0);
    expect(await screen.findByText("Selected", {}, WAIT)).toBeTruthy();
  });

  it("renders recovery and activity without data", async () => {
    await open("/recovery");
    expect(await screen.findByText("No stalled deals", {}, WAIT)).toBeTruthy();
    cleanup();
    await open("/activity");
    expect(await screen.findByText("No jobs yet", {}, WAIT)).toBeTruthy();
  });
});

async function open(path: string) {
  const [{ default: App }, { routes }, { queryClient }] = await Promise.all([
    import("./App.vue"),
    import("./router"),
    import("./session"),
  ]);
  const router = createRouter({ history: createMemoryHistory(), routes });
  await router.push(path);
  render(App, { global: { plugins: [router, [VueQueryPlugin, { queryClient }]] } });
}
