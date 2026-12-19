import { ApiClient } from "../api/client";
import type { DealView, IngestAccepted } from "../api/types";

/**
 * Helpers for tests that need a real backend. They are skipped unless
 * DEALPILOT_API_TARGET is set. DEALPILOT_DEMO_KEY is optional for a local
 * backend. Each session leaves one synthetic workspace behind.
 */
export const liveTarget = process.env.DEALPILOT_API_TARGET;
export const LIVE_TIMEOUT_MS = 120_000;

const nodeFetch = globalThis.fetch;

/** Creates a demo session and returns its token. Resolves "/api" against the target. */
export async function startSession() {
  globalThis.fetch = (input, init) => nodeFetch(new URL(String(input), liveTarget), init);
  const session = await ApiClient.createSession(process.env.DEALPILOT_DEMO_KEY ?? "");
  return session.access_token;
}

export async function connect() {
  return clientFor(await startSession());
}

export function clientFor(token: string) {
  return new ApiClient(token, () => {
    throw new Error("Session rejected");
  });
}

/** Polls the job as the UI does, then reads the deal. */
export async function settle(api: ApiClient, receipt: IngestAccepted): Promise<DealView> {
  for (;;) {
    const job = await api.job(receipt.job_id);
    if (job.status === "failed") throw new Error("Job failed");
    if (job.status === "completed") return api.deal(receipt.deal_id);
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
}
