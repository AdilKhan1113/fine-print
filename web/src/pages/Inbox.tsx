import { useId, useState } from "react";
import { useApi } from "../api";
import { Facts } from "../parts/Facts";
import { Empty } from "../parts/Sources";
import { Notice, TermsDiff } from "../parts/TermsDiff";
import { countdown, day, LABELS, plural } from "../text";
import type { Change, Detail, Digest, Overview } from "../types";

export function Inbox({ overview, onChange }: { overview: Overview | null; onChange: () => void }) {
  const running = overview?.progress.running;
  const done = overview?.progress.done ?? 0;
  // Reload the list as mail is read, a batch at a time.
  const changes = useApi<Change[]>(`changes?after=${running ? Math.floor(done / 25) : "all"}`);
  const [older, setOlder] = useState(false);
  if (!overview) return null;
  if (overview.messages === 0) return <Empty demo={overview.demo} onChange={onChange} />;
  const all = changes.data ?? [];
  const now = all.filter((c) => c.needs_attention);
  const ask = all.filter((c) => !c.needs_attention && c.which_plan.length > 0 && !c.closed);
  const rest = all.filter((c) => !now.includes(c) && !ask.includes(c));
  const cost = overview.totals.map((t) => t.text).join(" and ");
  return (
    <>
      <h1 className="lead">
        {now.length === 0 ? "Nothing needs your attention." : `${plural(now.length, "change")} ${now.length === 1 ? "needs" : "need"} your attention.`}
        {cost && <span>Your subscriptions cost <a href="#/plans">{cost} a year</a>.</span>}
      </h1>
      {changes.error && <p className="problem" role="alert">{changes.error}</p>}
      <ul className="cards" aria-label="Needs your attention">
        {now.map((c) => <Card key={c.id} change={c} />)}
      </ul>
      {ask.length > 0 && (
        <section>
          <h2>Which plan is this about?</h2>
          <ul className="lines">{ask.map((c) => <Line key={c.id} change={c} />)}</ul>
        </section>
      )}
      <Week />
      {rest.length > 0 && (
        <section>
          <h2>Earlier changes</h2>
          <ul className="lines">{(older ? rest : rest.slice(0, 8)).map((c) => <Line key={c.id} change={c} />)}</ul>
          {rest.length > 8 && (
            <button type="button" aria-expanded={older} onClick={() => setOlder(!older)}>
              {older ? "Show fewer" : `Show all ${rest.length}`}
            </button>
          )}
        </section>
      )}
    </>
  );
}

function Card({ change: c }: { change: Change }) {
  const [open, setOpen] = useState(false);
  const panel = useId();
  return (
    <li className={`card ${c.urgency}`}>
      <div className="card-main">
        <p className="small">{c.provider}{c.plan_name ? `, ${c.plan_name}` : ""}</p>
        <h2><a href={`#/change/${c.id}`}>{c.headline}</a></h2>
        <p className="subject theirs">{c.subject}</p>
        <p className="chips">
          <span>{LABELS[c.label]}</span>
          {c.clause_changes > 0 && <span>{plural(c.clause_changes, "change")} in the terms</span>}
          {c.flagged && <span className="warn">Suspicious text ignored</span>}
          {c.pending > 0 && <span>{plural(c.pending, "suggestion")} to review</span>}
        </p>
        <button type="button" className="plain" aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
          What changed<span className="hidden"> at {c.provider}</span>
        </button>
      </div>
      {c.act_by && (
        <p className="clock">
          <strong>{countdown(c.days_left)}</strong>
          <span>to act, until {day(c.act_by)}</span>
        </p>
      )}
      <div id={panel} className="card-more" hidden={!open}>{open && <More id={c.id} />}</div>
    </li>
  );
}

function More({ id }: { id: number }) {
  const { data, error } = useApi<Detail>(`changes/${id}`);
  if (error) return <p className="problem" role="alert">{error}</p>;
  if (!data) return <p role="status">Loading</p>;
  return (
    <>
      <Facts fields={data.extraction.fields} />
      {data.terms && <TermsDiff terms={data.terms} brief />}
      {data.terms && <Notice />}
      <a href={`#/change/${id}`}>See the email and your options</a>
    </>
  );
}

function Line({ change: c }: { change: Change }) {
  return (
    <li>
      <a href={`#/change/${c.id}`}>
        <span className="who">{c.provider}</span>
        <span className="what">{c.headline}{c.flagged && <em className="warn">Suspicious text ignored</em>}</span>
        <time dateTime={c.received}>{day(c.received)}</time>
      </a>
    </li>
  );
}

function Week() {
  const { data } = useApi<Digest>("digest");
  if (!data) return null;
  return (
    <details className="digest">
      <summary>Weekly digest</summary>
      <p>{data.total}</p>
      <h3>Decide soon</h3>
      <ul>{data.decide.length ? data.decide.map((d) => <li key={d}>{d}</li>) : <li>Nothing</li>}</ul>
      <h3>New this week</h3>
      <ul>{data.new.length ? data.new.map((d) => <li key={d}>{d}</li>) : <li>Nothing</li>}</ul>
      <a href="/api/digest.eml" download>Download as an email draft</a>
    </details>
  );
}
