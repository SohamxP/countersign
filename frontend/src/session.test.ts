// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";

const token = "x".repeat(43);
async function open(origin: string, value: string, accept: boolean) {
  vi.resetModules();
  sessionStorage.setItem("dealpilot.token", "previous");
  sessionStorage.setItem("dealpilot.jobs", '[{"dealId":"old"}]');
  const path = "/deals/test";
  history.replaceState(null, "", path + "#token=" + value);
  vi.stubGlobal("location", { origin, pathname: path, search: "", hash: window.location.hash });
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(accept);
  await import("./session");
  expect(history.replaceState).toHaveBeenCalledWith(null, "", path);
  return confirm;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

it.each([
  ["http://localhost:5173", token, true, true],
  ["http://localhost:5173", token, false, true],
  ["https://example.test", token, false, false],
  ["http://localhost:5173", "bad", false, false],
])("checks CRM handoff on %s", async (origin, value, accept, prompt) => {
  vi.spyOn(history, "replaceState");
  const confirm = await open(origin, value, accept);
  expect(confirm).toHaveBeenCalledTimes(prompt ? 1 : 0);
  expect(sessionStorage.getItem("dealpilot.token")).toBe(accept ? token : "previous");
  expect(sessionStorage.getItem("dealpilot.jobs")).toBe(accept ? "[]" : '[{"dealId":"old"}]');
});
