import { useState } from "react";
import { api, useApi } from "../api";
import { ActionCard, inOrder, type Decide } from "../parts/Actions";
import { Email } from "../parts/Email";
import { Facts } from "../parts/Facts";
import { Notice, TermsDiff } from "../parts/TermsDiff";
import { countdown, day, LABELS } from "../text";
import type { Change, Detail } from "../types";

export function ChangePage({ id, onChange }: { id: string; onChange: () => void }) {
  const { data, error, set, reload } = useApi<Detail>(`changes/${id}`);
  const [active, setActive] = useState<string | null>(null);
  const [trouble, setTrouble] = useState<string | null>(null);
  const [said, setSaid] = useState("");

  const send = async (path: string, body: unknown): Promise<boolean> => {
    setTrouble(null);
    try {
      set(await api<Detail>(`changes/${id}/${path}`, "POST", body));
      onChange();
      return true;
    } catch (e) {
      setTrouble((e as Error).message);
      return false;
    }
  };
  const decide: Decide = async (action, decision, payload) => {
    const ok = await send(`actions/${action.id}`, { decision, payload });
    if (ok) setSaid(decision === "approve" ? "Approved." : "Rejected. Nothing was created.");
    return ok;
  };
  const close = async () => {
    await api<Change>(`changes/${id}/close`, "POST");
    reload();
    onChange();
  };

  if (error) return <p className="problem" role="alert">{error}</p>;
  if (!data) return <p role="status">Loading</p>;
  const c = data.change;
  const left = countdown(c.days_left);
  return (
    <>
      <p><a href="#/">All changes</a></p>
      <h1>{c.headline}</h1>
      <p className="sub">
        {c.provider}{c.plan_name ? `, ${c.plan_name}` : ""}. {LABELS[c.label]} received {day(c.received)}.
        {c.act_by && <> <strong className={c.urgency}>{left ? `${left} to act, until ${day(c.act_by)}.` : `The last day to act was ${day(c.act_by)}.`}</strong></>}
      </p>
      {data.impact.per_year_formula && (
        <p className="sub">Over a year: {data.impact.per_year_formula}{data.impact.compared_with && `, compared with ${data.impact.compared_with === "the email" ? "the old price in the email" : data.impact.compared_with}`}.</p>
      )}
      <p className="hidden" role="status">{said}</p>
      {trouble && <p className="problem" role="alert">{trouble}</p>}

      {c.which_plan.length > 0 && (
        <section className="question">
          <h2>Which plan is this about?</h2>
          <p>The email fits more than one of your plans, so Fine Print has not guessed.</p>
          <div className="row">
            {data.plan_choices.map((p) => (
              <button key={p.id} type="button" onClick={() => send("plan", { plan_id: p.id })}>
                {p.name}{p.hint && `, ending ${p.hint}`}
              </button>
            ))}
            <button type="button" onClick={() => send("plan", { plan_id: "none" })}>None of these</button>
          </div>
        </section>
      )}

      {data.flags.length > 0 && (
        <section className="flagged-box">
          <h2>Suspicious text in this email</h2>
          <p>This part {reason(data.flags[0]!.reason)}. It was kept away from the model and changed nothing here.</p>
          {data.flags.map((f, i) => (
            <blockquote key={i} className="theirs">{f.text}{f.hidden && <span className="small"> (hidden in the original email)</span>}</blockquote>
          ))}
        </section>
      )}

      <div className="desk">
        <section aria-labelledby="facts">
          <h2 id="facts">What it says</h2>
          <Facts fields={data.extraction.fields} active={active} onActive={setActive} />
        </section>
        <section aria-labelledby="email">
          <h2 id="email">{c.subject}</h2>
          <Email body={data.body} fields={data.extraction.fields} flags={data.flags} active={active} onActive={setActive} />
          {data.forwarded && <p className="small">You received this as a forwarded email. The company is read from the original sender.</p>}
        </section>
      </div>

      {data.terms && (
        <section aria-labelledby="terms">
          <h2 id="terms">{data.terms.status === "compared" ? "What changed in the terms" : "The terms"}</h2>
          <TermsDiff terms={data.terms} />
          <Notice />
        </section>
      )}

      {data.actions.length > 0 && (
        <section>
          <h2>Suggestions</h2>
          <p>Nothing happens until you approve it. Emails are saved as drafts for you to send yourself.</p>
          <div className="actions">
            {inOrder(data.actions).map((a) => <ActionCard key={a.id} action={a} decide={decide} />)}
          </div>
        </section>
      )}
      <p className="row end">
        <button type="button" onClick={close}>{c.closed ? "Move back to changes" : "Done with this change"}</button>
        <span className="small">Matched by {data.match.reason || "nothing yet"}.</span>
      </p>
    </>
  );
}

const reason = (why: string) => (why === "talks to an AI" ? "talks to an AI instead of to you" : why);
