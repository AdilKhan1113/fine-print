import type { Change, Field, Flag } from "./types";

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
const MONTH = new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });

/** "2027-02-28" as "28 February 2027". Dates have no time zone, so none is applied. */
export const day = (iso: string): string => DAY.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
export const month = (iso: string): string => MONTH.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));

export const plural = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;

export function countdown(days: number | null): string {
  if (days === null || days < 0) return "";
  if (days === 0) return "Last day";
  return `${plural(days, "day")} left`;
}

export const LABELS: Record<Change["label"], string> = {
  price_change: "Price change",
  terms_update: "New terms",
  renewal_notice: "Renewal",
  trial_ending: "Trial ending",
  billing_receipt: "Receipt",
  signup_confirmation: "Sign-up",
  cancellation_confirmation: "Cancellation",
  marketing: "Marketing",
  other: "Other",
};

export const FIELDS: [name: string, title: string][] = [
  ["new_price", "New price"],
  ["old_price", "Old price"],
  ["billing_period", "Billed"],
  ["effective_date", "Starts"],
  ["renewal_date", "Renews"],
  ["trial_end", "Trial ends"],
  ["deadline", "Last day to act"],
  ["if_nothing", "If you do nothing"],
  ["how_to_cancel", "How to cancel"],
  ["affects_user", "Applies to you"],
  ["plan_name", "Plan"],
  ["account_hint", "Account"],
  ["provider", "Company"],
];

export const CATEGORIES: Record<string, string> = {
  price_fees: "Price and fees",
  auto_renewal: "Auto-renewal",
  cancellation_refunds: "Cancellation and refunds",
  notice_periods: "Notice periods",
  data_privacy: "Data sharing and privacy",
  disputes: "Dispute resolution",
  service_changes: "Service changes",
  other: "Other",
};

export interface Segment {
  text: string;
  /** Facts whose sentence covers this piece. */
  sentence: string[];
  /** Facts whose exact value is this piece. */
  value: string[];
  flagged: boolean;
  /** Set on the first piece of a value, so other parts of the page can scroll to it. */
  anchor: string | undefined;
}

/**
 * Cut an email into pieces at every sentence, value and flag boundary.
 * Offsets come from Python, which counts characters; JavaScript counts UTF-16 units, so an emoji
 * would shift every highlight after it. Splitting into code points first keeps them aligned.
 */
export function segments(body: string, fields: Record<string, Field>, flags: Flag[]): Segment[] {
  const points = Array.from(body);
  const cuts = new Set([0, points.length]);
  const add = (...at: (number | null)[]) => at.forEach((n) => n !== null && cuts.add(Math.min(n, points.length)));
  const shown = Object.entries(fields).filter(([, f]) => f.status === "verified");
  shown.forEach(([, f]) => add(f.start, f.end, f.quote_start, f.quote_end));
  flags.filter((f) => !f.hidden).forEach((f) => add(f.start, f.end));
  const edges = [...cuts].toSorted((a, b) => a - b);
  const inside = (at: number, from: number | null, to: number | null) => from !== null && to !== null && from <= at && at < to;
  return edges.slice(0, -1).map((from, i) => ({
    text: points.slice(from, edges[i + 1]).join(""),
    anchor: shown.find(([, f]) => f.start === from)?.[0],
    sentence: shown.filter(([, f]) => inside(from, f.quote_start ?? f.start, f.quote_end ?? f.end)).map(([k]) => k),
    value: shown.filter(([, f]) => inside(from, f.start, f.end)).map(([k]) => k),
    flagged: flags.some((f) => !f.hidden && inside(from, f.start, f.end)),
  }));
}

export interface Word { text: string; changed: boolean }

/** Mark the words that differ between two sentences (longest common subsequence). */
export function wordDiff(before: string, after: string): { before: Word[]; after: Word[] } {
  const a = before.split(/(\s+)/).filter(Boolean);
  const b = after.split(/(\s+)/).filter(Boolean);
  const table = Array.from({ length: a.length + 1 }, () => Array<number>(b.length + 1).fill(0));
  const at = (i: number, j: number) => table[i]?.[j] ?? 0;
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      table[i]![j] = a[i] === b[j] ? at(i + 1, j + 1) + 1 : Math.max(at(i + 1, j), at(i, j + 1));
  const left = a.map((text) => ({ text, changed: true }));
  const right = b.map((text) => ({ text, changed: true }));
  for (let i = 0, j = 0; i < a.length && j < b.length; ) {
    if (a[i] === b[j]) {
      left[i++]!.changed = false;
      right[j++]!.changed = false;
    } else if (at(i + 1, j) >= at(i, j + 1)) i++;
    else j++;
  }
  return { before: left, after: right };
}
