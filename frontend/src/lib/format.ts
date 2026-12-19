import type { CampaignTerms } from "../api/types";

const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
/** Calendar dates from the backend are UTC. The viewer's zone must not move them a day. */
const DATE = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", 86_400_000],
  ["hour", 3_600_000],
  ["minute", 60_000],
];
const RELATIVE = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

/** Display only. Amounts stay decimal strings everywhere else. */
export function money(amount: string | null | undefined, currency?: string | null) {
  if (amount == null) return "Not stated";
  const value = Number(amount);
  const digits = Number.isInteger(value) ? 0 : 2;
  const text = value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: 2,
  });
  return currency ? `${currency} ${text}` : text;
}

export function dateTime(iso: string) {
  return DATE_TIME.format(new Date(iso));
}

export function date(iso: string) {
  return DATE.format(new Date(iso));
}

export function ago(iso: string, now = Date.now()) {
  const elapsed = new Date(iso).getTime() - now;
  for (const [unit, size] of UNITS) {
    if (Math.abs(elapsed) >= size) return RELATIVE.format(Math.round(elapsed / size), unit);
  }
  return "just now";
}

export function percent(fraction: string | null) {
  return fraction == null ? "Unknown" : `${(Number(fraction) * 100).toFixed(1)}%`;
}

export function words(key: string) {
  const text = key.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function shortId(id: string) {
  return id.length > 10 ? id.slice(0, 8) : id;
}

export function termsSummary(terms: CampaignTerms) {
  const parts = [
    terms.budget == null ? null : money(terms.budget, terms.currency),
    terms.deliverables?.join(", ") ?? null,
  ];
  return parts.filter(Boolean).join(" · ") || "Terms not extracted yet";
}

/** Two letters for an avatar, from an identifier or an email address. */
export function initials(name: string) {
  const parts = name.split("@")[0].split(/[^a-zA-Z0-9]+/).filter(Boolean);
  const text = parts.length > 1 ? parts[0][0] + parts[parts.length - 1].slice(-1) : name.slice(0, 2);
  return text.toUpperCase();
}
