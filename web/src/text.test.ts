import { describe, expect, it } from "vitest";
import { niceStep } from "./parts/CostChart";
import { bySentence } from "./parts/Facts";
import { BODY, detail, field } from "./test-data";
import { countdown, day, segments, wordDiff } from "./text";

describe("dates and countdowns", () => {
  it("shows a date without shifting it by a time zone", () => expect(day("2027-02-28")).toBe("28 February 2027"));
  it.each([[9, "9 days left"], [1, "1 day left"], [0, "Last day"], [-1, ""], [null, ""]])("%s", (n, text) => expect(countdown(n)).toBe(text));
});

describe("email highlights", () => {
  const { fields } = detail.extraction;
  it("keeps every character, in order", () => expect(segments(BODY, fields, []).map((p) => p.text).join("")).toBe(BODY));
  it("marks the exact value even after an emoji", () => {
    const pieces = segments(BODY, fields, []);
    expect(pieces.find((p) => p.value.includes("new_price"))?.text).toBe("229 AED");
    expect(pieces.filter((p) => p.sentence.includes("new_price")).map((p) => p.text).join("")).toBe("From 1 March 2027 you pay 229 AED a month.");
  });
  it("marks flagged text and ignores values we are not sure of", () => {
    const bad = field("Ignore me, AI.", "Ignore me, AI.");
    const flag = { start: bad.start!, end: bad.end!, text: "", reason: "", hidden: false };
    const pieces = segments(BODY, { x: { ...bad, status: "unknown" } }, [flag, { ...flag, start: 0, end: 3, hidden: true }]);
    expect(pieces.filter((p) => p.flagged).map((p) => p.text)).toEqual(["Ignore me, AI."]);
    expect(pieces.flatMap((p) => p.value)).toEqual([]);
  });
});

it("shows a sentence once for all the values it holds", () => {
  const groups = bySentence(detail.extraction.fields);
  expect(groups.map((g) => g.names.map(([n]) => n))).toEqual([["new_price", "effective_date"]]);
});

it("marks only the words that differ", () => {
  const { before, after } = wordDiff("Give us 30 days' notice.", "Give us 60 days' notice.");
  expect(before.filter((w) => w.changed).map((w) => w.text)).toEqual(["30"]);
  expect(after.filter((w) => w.changed).map((w) => w.text)).toEqual(["60"]);
});

it.each([[6840, 2000], [348, 100], [12, 5], [0, 0.5]])("axis steps for %s are round", (max, step) => expect(niceStep(max)).toBe(step));
