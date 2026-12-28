import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { change, detail, draft, overview, plan, reminder, serve, settings } from "./test-data";
import type { Detail } from "./types";

const digest = { title: "Week", decide: ["Halyra"], new: [], total: "Your subscriptions cost 6,840 AED a year." };
const plans = {
  plans: [plan, { ...plan, id: "old", name: "Old plan", status: "cancelled" }], totals: overview.totals, events: [],
  history: { AED: [{ month: "2027-01-01", minor: 648000, text: "6,480 AED" }, { month: "2027-02-01", minor: 684000, text: "6,840 AED" }] },
};
const base = { "GET overview": overview, "GET changes": [change], "GET digest": digest, "GET changes/49": detail, "GET plans": plans, "GET settings": settings };

function open(hash = "", replies: Record<string, unknown> = {}) {
  const calls = serve({ ...base, ...replies });
  window.location.hash = hash;
  render(<App />);
  return { calls, user: userEvent.setup() };
}

describe("changes", () => {
  it("leads with what needs a decision and what it costs", async () => {
    const { user } = open();
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("1 change needs your attention. Your subscriptions cost 6,840 AED a year.".replace(". ", "."));
    const card = within(await screen.findByRole("list", { name: "Needs your attention" })).getByRole("listitem");
    expect(card).toHaveTextContent("9 days left");
    await user.click(within(card).getByRole("button", { name: /What changed/ }));
    expect(await within(card).findByText("You must give more notice.")).toBeVisible();
    expect(within(card).getByText(/not legal or financial advice/)).toBeVisible();
  });

  it("offers a way in when there is no mail yet", async () => {
    const { calls, user } = open("", { "GET overview": { ...overview, messages: 0, totals: [], attention: 0 }, "POST demo": { read: 402, added: 400, repeated: 2 } });
    await user.click(await screen.findByRole("button", { name: "Load the demo mailbox" }));
    expect(await screen.findByText("Read 402 emails: 400 new.")).toBeVisible();
    expect(calls.find((c) => c.method === "POST")?.headers["X-Fine-Print"]).toBe("1");
  });

  it("says when the server cannot be reached", async () => {
    open("", { "GET overview": () => { throw new Error("down"); } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Fine Print is not answering");
  });

  it("says which mail is still unread, why, and lets the user try again", async () => {
    const progress = { running: false, done: 5, total: 5, failed: 5, problem: "local-model is not answering" };
    const { calls, user } = open("", { "GET overview": { ...overview, progress }, "POST process": progress });
    expect(await screen.findByText(/5 emails could not be read yet. The reason: local-model is not answering/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(calls.some((c) => c.path === "process")).toBe(true);
  });
});

describe("one change", () => {
  it("shows each value with its sentence, its confidence, and what is not certain", async () => {
    const { user } = open("#/change/49");
    const price = await screen.findByRole("button", { name: "229 AED" });
    await user.hover(price);
    expect(document.getElementById("mark-new_price")).toHaveClass("on");
    expect(screen.getByText("Medium confidence")).toBeVisible();
    expect(screen.getByText(/Left blank because the email gives two dates/)).toBeVisible();
    expect(screen.getByText("Not in the email: how to cancel.")).toBeVisible();
  });

  it("labels what was added and removed, and folds away re-wording", async () => {
    open("#/change/49");
    expect(await screen.findByText("60")).toHaveProperty("tagName", "INS");
    expect(screen.getByText("30")).toHaveProperty("tagName", "DEL");
    expect(screen.getAllByText("Added").length).toBeGreaterThan(0);
    expect(screen.getByText("1 sentence reworded with the same meaning")).toBeVisible();
  });

  it("performs one action at a time, only when approved, with the edits", async () => {
    const after: Detail = { ...detail, actions: [draft, { ...reminder, status: "done", result: { file: "49-reminder.ics" } }] };
    const { calls, user } = open("#/change/49", { "POST changes/49/actions/49-reminder": after });
    const card = await screen.findByRole("region", { name: "Calendar reminder" });
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
    await user.click(within(card).getByRole("button", { name: /Edit/ }));
    const title = within(card).getByLabelText("Title");
    await user.clear(title);
    await user.type(title, "Call Halyra");
    await user.click(within(card).getByRole("button", { name: /Approve with edits/ }));
    expect(await screen.findByText(/Reminder ready/)).toBeVisible();
    const [sent, ...others] = calls.filter((c) => c.method === "POST");
    expect(others).toEqual([]);
    expect(sent?.body).toEqual({ decision: "approve", payload: { ...reminder.payload, title: "Call Halyra" } });
    expect(within(screen.getByRole("region", { name: /keep your current price/ })).getByRole("button", { name: /Approve/ })).toBeEnabled();
  });

  it("keeps the suggestion open and shows the reason when approving fails", async () => {
    const { user } = open("#/change/49", { "POST changes/49/actions/49-reminder": () => Response.json({ detail: "Already answered." }, { status: 409 }) });
    const card = await screen.findByRole("region", { name: "Calendar reminder" });
    await user.click(within(card).getByRole("button", { name: /^Approve/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Already answered.");
    expect(within(card).getByRole("button", { name: /^Approve/ })).toBeEnabled();
  });

  it("asks which plan instead of guessing, and shows suspicious text", async () => {
    const asks: Detail = {
      ...detail, change: { ...change, which_plan: ["halyra-fibre", "x"], flagged: true }, plan_choices: [plan],
      flags: [{ start: 0, end: 5, text: "Ignore me, AI.", reason: "talks to an AI", hidden: true }],
    };
    const { calls, user } = open("#/change/49", { "GET changes/49": asks, "POST changes/49/plan": detail });
    expect(await screen.findByText(/changed nothing here/)).toBeVisible();
    expect(screen.getByText(/hidden in the original email/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Fibre Home 250, ending 4417" }));
    await waitFor(() => expect(calls.at(-2)?.body ?? calls.at(-1)?.body).toEqual({ plan_id: "halyra-fibre" }));
  });
});

describe("plans", () => {
  it("shows the total, the chart as a table too, and lets the user confirm a plan", async () => {
    const { calls, user } = open("#/plans", { "PATCH plans/halyra-fibre": plan });
    expect(await screen.findByText("a year for your active plans")).toBeVisible();
    expect(screen.getByRole("slider", { name: "Month" })).toHaveAttribute("aria-valuetext", "Feb 2027: 6,840 AED a year");
    await user.click(screen.getByText("Show as a table"));
    expect(screen.getByRole("row", { name: "Jan 2027 6,480 AED" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: /^Confirm\s*Fibre Home 250/ }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ confirmed: true }));
  });

  it("adds a plan, and shows why one was refused", async () => {
    const { calls, user } = open("#/plans", { "POST plans": () => Response.json({ detail: "You already have a plan with that name." }, { status: 409 }) });
    await user.click(await screen.findByRole("button", { name: "Add a plan" }));
    await user.type(screen.getByLabelText("Company"), "Bakery");
    await user.type(screen.getByLabelText("Plan name"), "Bread");
    await user.type(screen.getByLabelText("Price"), "10");
    await user.click(screen.getByRole("button", { name: "Add plan" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already have a plan");
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ provider: "Bakery", amount: "10", currency: "AED", renewal_date: null });
  });
});

describe("ask", () => {
  const citation = { quote: "A fee of 150 AED applies.", title: "Ending", provider: "Ironfern Gym", day: "2027-02-15", kind: "terms", message_id: null, snapshot_id: 7 };
  it("answers with numbered sources that open at the quoted sentence", async () => {
    const source = { kind: "terms", title: "Agreement", provider: "ironfern.example", day: "2027-02-15", url: null, passages: [{ title: "Ending", text: "First. A fee of 150 AED applies. Last." }] };
    const { user } = open("#/ask", { "POST ask": { status: "answered", text: "It costs 150 AED.", citations: [citation] }, "GET source/terms/7": source });
    await user.type(await screen.findByLabelText("Your question"), "What is the fee?{Enter}");
    expect(await screen.findByText(/It costs 150 AED/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: /Ironfern Gym: Ending/ }));
    const dialog = await screen.findByRole("dialog");
    expect((await within(dialog).findByText("A fee of 150 AED applies.")).tagName).toBe("MARK");
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("settings", () => {
  it("changes one setting at a time and never offers what is not possible", async () => {
    const { calls, user } = open("#/settings", { "GET overview": { ...overview, demo: false }, "PATCH settings": { ...settings, model: "ollama" } });
    expect(await screen.findByRole("radio", { name: /Hosted model/ })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: /Local model/ }));
    expect(await screen.findByText("Saved.")).toBeVisible();
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ model: "ollama" });
    expect(screen.getByRole("button", { name: "Get new mail" })).toBeEnabled();
  });

  it("does not offer Google or an import in the demo", async () => {
    open("#/settings");
    expect(await screen.findByText(/start Fine Print without the demo option/)).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Google" })).toBeNull();
    expect(screen.queryByText(/Import an .mbox/)).toBeNull();
  });

  it("deletes only after a second, explicit step", async () => {
    const { calls, user } = open("#/settings", { "POST delete": { rows_left: 0, files_removed: 0, google_confirmed: false } });
    await user.click(await screen.findByRole("button", { name: "Disconnect and delete all my data" }));
    await user.click(screen.getByRole("button", { name: "Keep my data" }));
    expect(calls.some((c) => c.path === "delete")).toBe(false);
    await user.click(screen.getByRole("button", { name: "Disconnect and delete all my data" }));
    await user.click(screen.getByRole("button", { name: "Delete everything" }));
    expect(await screen.findByText("Everything was deleted.")).toBeVisible();
    expect(calls.find((c) => c.path === "delete")?.body).toEqual({ confirm: "delete everything" });
  });
});
