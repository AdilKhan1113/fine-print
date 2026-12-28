import { CATEGORIES, day, plural, wordDiff, type Word } from "../text";
import type { ClauseChange, Terms } from "../types";

export function TermsDiff({ terms, brief = false }: { terms: Terms; brief?: boolean }) {
  const changes = terms.diff?.changes ?? [];
  const real = changes.filter((c) => c.substantive !== false);
  const same = changes.filter((c) => c.substantive === false);
  const { moved = [], renamed = [] } = terms.diff ?? {};
  return (
    <div className="terms">
      <p>{terms.status === "compared" && real.length === 0 ? "The wording changed, but nothing that affects your rights or costs did." : terms.message}</p>
      {real.map((c, i) => <Clause key={i} change={c} />)}
      {terms.highlights.map((h, i) => (
        <article key={i} className="clause">
          <h4>{CATEGORIES[h.category] ?? "Other"} <span className="small">{h.section}</span></h4>
          <blockquote className="theirs">{h.quote}</blockquote>
        </article>
      ))}
      {!brief && same.length > 0 && (
        <details>
          <summary>{plural(same.length, "sentence")} reworded with the same meaning</summary>
          {same.map((c, i) => <Clause key={i} change={c} />)}
        </details>
      )}
      {!brief && (moved.length > 0 || renamed.length > 0) && (
        <p className="small">
          {moved.length > 0 && `Moved without changes: ${moved.join(", ")}. `}
          {renamed.map(([from, to]) => `“${from}” is now called “${to}”.`).join(" ")}
        </p>
      )}
      {!brief && terms.previous_seen && <p className="small">Compared with the version we first saw on {day(terms.previous_seen)}.</p>}
    </div>
  );
}

function Clause({ change }: { change: ClauseChange }) {
  const pair = change.before && change.after ? wordDiff(change.before, change.after) : null;
  return (
    <article className="clause">
      <h4>
        {change.category ? (CATEGORIES[change.category] ?? "Other") : change.section}
        {change.category && <span className="small">{change.section}</span>}
      </h4>
      {change.summary && <p>{change.summary}</p>}
      {change.before && (
        <blockquote className="theirs removed">
          <b className="tag">Removed</b> {pair ? <Words of={pair.before} as="del" /> : change.before}
        </blockquote>
      )}
      {change.after && (
        <blockquote className="theirs added">
          <b className="tag">Added</b> {pair ? <Words of={pair.after} as="ins" /> : change.after}
        </blockquote>
      )}
    </article>
  );
}

function Words({ of, as: Tag }: { of: Word[]; as: "ins" | "del" }) {
  return <>{of.map((w, i) => (w.changed && w.text.trim() ? <Tag key={i}>{w.text}</Tag> : w.text))}</>;
}

export const Notice = () => (
  <p className="notice">This is a reading aid, not legal or financial advice. Check the company’s own wording before you decide.</p>
);
