import { useId, useState } from "react";
import { download } from "../api";
import { day } from "../text";
import type { Action, Draft, Payload, Reminder } from "../types";

const TITLES: Record<Action["kind"], string> = {
  reminder: "Calendar reminder",
  draft_keep_price: "Email asking to keep your current price",
  draft_cancel: "Email asking to cancel",
  review_plan: "Mark this plan for review",
};

const ORDER = Object.keys(TITLES);
export const inOrder = (actions: Action[]) => actions.toSorted((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind));

export type Decide = (action: Action, decision: "approve" | "reject", payload?: Payload) => Promise<boolean>;

export function ActionCard({ action, decide }: { action: Action; decide: Decide }) {
  const [draft, setDraft] = useState<Payload | null>(null);
  const [busy, setBusy] = useState(false);
  const heading = useId();
  const shown = draft ?? action.payload;
  const answer = async (decision: "approve" | "reject") => {
    setBusy(true);
    const ok = await decide(action, decision, decision === "approve" && draft ? draft : undefined);
    setBusy(false);
    if (!ok) return;
    setDraft(null);
    if (decision === "approve" && action.kind === "reminder") download(`actions/${action.id}/file`);
  };
  const open = action.status === "pending";
  return (
    <section className={`action ${action.status}`} aria-labelledby={heading}>
      <h4 id={heading}>{TITLES[action.kind]}</h4>
      {open && <p className="small">{action.why}</p>}
      {draft ? <Edit value={draft} onChange={setDraft} /> : <Preview value={shown} />}
      {open ? (
        <div className="row">
          <button type="button" className="primary" disabled={busy} onClick={() => answer("approve")}>
            {draft ? "Approve with edits" : "Approve"}
            <span className="hidden">: {TITLES[action.kind]}</span>
          </button>
          {action.kind !== "review_plan" && (
            <button type="button" disabled={busy} onClick={() => setDraft(draft ? null : action.payload)}>
              {draft ? "Undo edits" : "Edit"}
              <span className="hidden">: {TITLES[action.kind]}</span>
            </button>
          )}
          <button type="button" disabled={busy} onClick={() => answer("reject")}>
            Reject<span className="hidden">: {TITLES[action.kind]}</span>
          </button>
        </div>
      ) : (
        <Outcome action={action} />
      )}
    </section>
  );
}

function Preview({ value }: { value: Payload }) {
  if (value.kind === "reminder")
    return <p><strong>{day(value.day)}, 09:00</strong><br />{value.title}</p>;
  if (value.kind === "review_plan") return null;
  return (
    <details className="draft">
      <summary>{value.subject}</summary>
      <p className="small">To {value.to}</p>
      <pre>{value.body}</pre>
    </details>
  );
}

function Edit({ value, onChange }: { value: Payload; onChange: (v: Payload) => void }) {
  if (value.kind === "review_plan") return null;
  if (value.kind === "reminder") {
    const set = (more: Partial<Reminder>) => onChange({ ...value, ...more });
    return (
      <div className="form">
        <label>Day<input type="date" required value={value.day} onChange={(e) => set({ day: e.target.value })} /></label>
        <label>Title<input value={value.title} onChange={(e) => set({ title: e.target.value })} /></label>
        <label>Notes<textarea rows={4} value={value.notes} onChange={(e) => set({ notes: e.target.value })} /></label>
      </div>
    );
  }
  const set = (more: Partial<Draft>) => onChange({ ...value, ...more });
  return (
    <div className="form">
      <label>To<input type="email" value={value.to} onChange={(e) => set({ to: e.target.value })} /></label>
      <label>Subject<input value={value.subject} onChange={(e) => set({ subject: e.target.value })} /></label>
      <label>Message<textarea rows={11} value={value.body} onChange={(e) => set({ body: e.target.value })} /></label>
    </div>
  );
}

function Outcome({ action }: { action: Action }) {
  const { status, kind, result } = action;
  if (status === "rejected") return <p className="outcome">Rejected. Nothing was created.</p>;
  if (status === "failed") return <p className="outcome">Approved, but it could not be completed. Nothing was sent.</p>;
  if (status !== "done") return <p className="outcome">Approved.</p>;
  if (kind === "review_plan") return <p className="outcome">Marked in <a href="#/plans">My plans</a>.</p>;
  const file = <a href={`/api/actions/${action.id}/file`} download>{kind === "reminder" ? "Download the .ics file" : "Download the .eml file"}</a>;
  if (result?.problem) return <p className="outcome">{result.problem} Nothing has been sent. {file}</p>;
  if (kind === "reminder")
    return <p className="outcome">{result?.calendar_event ? "Added to your “Fine Print reminders” calendar. " : "Reminder ready. Open the file to add it to your calendar. "}{file}</p>;
  return <p className="outcome">{result?.gmail_draft ? "Saved in your Gmail drafts. " : "Draft ready. "}Nothing has been sent. {file}</p>;
}
