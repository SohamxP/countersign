import type { Activity } from "../api/types";

export type AiMode = "scripted" | "live" | "unknown";

/** Values the backend records when no real model ran or the adapter did not name one. */
const SCRIPTED_PROVIDER = "local-demo";
const UNNAMED = new Set(["injected-adapter", "unreported", "unknown", ""]);

/** The backend has no mode endpoint. Each agent run says which kind of adapter handled it. */
export function aiModeOf(activity: Activity[]): AiMode {
  const latest = activity[activity.length - 1];
  if (!latest) return "unknown";
  return latest.provider === SCRIPTED_PROVIDER ? "scripted" : "live";
}

/** Who did the work, in words. Names the provider and model only when the backend reports them. */
export function agentLabel(activity: Activity) {
  if (activity.provider === SCRIPTED_PROVIDER) return "Scripted demo, no AI model";
  const provider = UNNAMED.has(activity.provider) ? "Live AI" : activity.provider;
  const model = UNNAMED.has(activity.model) ? "model not reported" : activity.model;
  return `${provider} · ${model}`;
}

export const MODE_LABELS: Record<AiMode, string> = {
  scripted: "Scripted demo",
  live: "Live AI",
  unknown: "Simulation",
};
