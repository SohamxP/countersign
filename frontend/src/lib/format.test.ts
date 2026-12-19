import { describe, expect, it } from "vitest";
import { readDetails } from "../api/client";
import { ago, initials, money, termsSummary, words } from "./format";
import { REPLY_SCENARIOS, newEventId } from "./scenarios";
import { dealProgress, waitingOn } from "./states";

describe("money", () => {
  it("drops empty cents and keeps real ones", () => {
    expect(money("6500.00", "USD")).toBe("USD 6,500");
    expect(money("5625.50", "USD")).toBe("USD 5,625.50");
  });

  it("marks a missing amount", () => {
    expect(money(null, "USD")).toBe("Not stated");
  });
});

describe("format helpers", () => {
  it("writes relative times", () => {
    const now = Date.parse("2026-12-19T12:00:00Z");
    expect(ago("2026-12-19T11:57:00Z", now)).toBe("3 minutes ago");
    expect(ago("2026-12-19T11:59:50Z", now)).toBe("just now");
  });

  it("turns keys into words", () => {
    expect(words("past_performance")).toBe("Past performance");
  });

  it("makes avatar initials from identifiers and addresses", () => {
    expect(initials("creator_001")).toBe("C1");
    expect(initials("partnerships@example.test")).toBe("PA");
    expect(initials("Demo Manager")).toBe("DR");
  });

  it("summarises terms, including empty ones", () => {
    const empty = {
      budget: null,
      currency: null,
      deliverables: null,
      deadline: null,
      payment_terms: null,
      usage_rights: null,
      exclusivity_days: null,
    };
    expect(termsSummary(empty)).toBe("Terms not extracted yet");
    expect(termsSummary({ ...empty, budget: "6000.00", currency: "USD", deliverables: ["Two Reels"] })).toBe(
      "USD 6,000 · Two Reels",
    );
  });
});

describe("workflow rules", () => {
  it("knows whose reply a deal waits for", () => {
    expect(waitingOn("AWAITING_BRAND")).toBe("brand");
    expect(waitingOn("AWAITING_CREATOR")).toBe("creator");
    expect(waitingOn("PENDING_APPROVAL")).toBeNull();
  });

  it("places a deal on the progress track", () => {
    expect(dealProgress("PENDING_APPROVAL", false)).toEqual({ step: 1, outcome: "open" });
    expect(dealProgress("AWAITING_BRAND", true)).toEqual({ step: 3, outcome: "open" });
    expect(dealProgress("REJECTED", true)).toEqual({ step: 3, outcome: "ended" });
    expect(dealProgress("CONFIRMED", true)).toEqual({ step: 4, outcome: "won" });
  });

  it("never reuses or reserves an event identifier", () => {
    expect(newEventId("email")).not.toBe(newEventId("email"));
    expect(newEventId("email").startsWith("simulated:")).toBe(false);
  });

  it("offers a scripted reply for both parties", () => {
    expect(new Set(REPLY_SCENARIOS.map((scenario) => scenario.role))).toEqual(
      new Set(["creator", "brand"]),
    );
  });
});

describe("readDetails", () => {
  it("accepts every FastAPI error shape", () => {
    expect(readDetails("Stale or already reviewed action")).toEqual(["Stale or already reviewed action"]);
    expect(readDetails(["Budget exceeds policy"])).toEqual(["Budget exceeds policy"]);
    expect(readDetails([{ loc: ["body"], msg: "Field required" }])).toEqual(["Field required"]);
    expect(readDetails(undefined)).toEqual([]);
  });
});
