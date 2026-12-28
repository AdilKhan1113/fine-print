import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, useApi } from "../api";
import { Notice } from "../parts/TermsDiff";
import { day } from "../text";
import type { Answer, Citation, Source } from "../types";

const EXAMPLES = [
  "What's my gym's cancellation fee?",
  "How much notice do I have to give Halyra to end my contract?",
  "What do all my subscriptions cost a year?",
];

export function Ask({ examples = EXAMPLES }: { examples?: string[] }) {
  const [text, setText] = useState("");
  const [asked, setAsked] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<Citation | null>(null);

  const ask = async (question: string) => {
    if (busy || question.trim().length < 3) return;
    setText(question);
    setAsked(question);
    setAnswer(null);
    setError(null);
    setBusy(true);
    try {
      setAnswer(await api<Answer>("ask", "POST", { question }));
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void ask(text);
  };
  return (
    <>
      <h1>Ask your mail</h1>
      <p className="sub">Answers come only from your emails, the terms you were sent, and your plans.</p>
      <form className="ask" onSubmit={submit}>
        <label htmlFor="question">Your question</label>
        <div className="row">
          <input id="question" value={text} maxLength={300} onChange={(e) => setText(e.target.value)} />
          <button type="submit" className="primary" disabled={busy}>Ask</button>
        </div>
      </form>
      {!asked && (
        <ul className="examples">
          {examples.map((q) => <li key={q}><button type="button" className="plain" onClick={() => ask(q)}>{q}</button></li>)}
        </ul>
      )}
      <div aria-live="polite">
        {busy && <p>Looking through your mail</p>}
        {error && <p className="problem">{error}</p>}
        {answer && (
          <article className="answer">
            <h2>{asked}</h2>
            <p className="said">
              {answer.text}
              {answer.status === "answered" && answer.citations.map((_, i) => <sup key={i}>{i + 1}</sup>)}
            </p>
            {answer.citations.length > 0 && (
              <ol className="sources" aria-label="Sources">
                {answer.citations.map((c, i) => (
                  <li key={i}>
                    <blockquote className="theirs">{c.quote}</blockquote>
                    {c.kind === "plans" ? (
                      <a href="#/plans">My plans</a>
                    ) : (
                      <button type="button" className="plain" onClick={() => setOpen(c)}>
                        {c.provider}: {c.title}{c.day && `, ${day(c.day)}`}
                      </button>
                    )}
                  </li>
                ))}
              </ol>
            )}
            {answer.citations.some((c) => c.kind === "terms") && <Notice />}
          </article>
        )}
      </div>
      {open && <SourceDialog citation={open} onClose={() => setOpen(null)} />}
    </>
  );
}

/** The whole email or document behind a citation, scrolled to the quoted line. */
function SourceDialog({ citation: c, onClose }: { citation: Citation; onClose: () => void }) {
  const path = c.kind === "terms" ? `source/terms/${c.snapshot_id}` : `source/message?id=${encodeURIComponent(c.message_id ?? "")}`;
  const { data, error } = useApi<Source>(path);
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => box.current?.showModal(), []);
  const hit = data?.passages.findIndex((p) => p.text.includes(c.quote));
  return (
    <dialog ref={box} onClose={onClose} aria-labelledby="source-title">
      <div className="row end">
        <h2 id="source-title">{data?.title ?? c.title}</h2>
        <button type="button" onClick={() => box.current?.close()}>Close</button>
      </div>
      {error && <p className="problem">{error}</p>}
      {data && <p className="small">{data.provider}, {data.kind === "terms" ? "first seen" : "received"} {day(data.day)}</p>}
      {data?.passages.map((p, i) => {
        const at = i === hit ? p.text.indexOf(c.quote) : -1;
        return (
          <section key={i} className="email theirs" dir="auto">
            {p.title && <h3>{p.title}</h3>}
            {at < 0 ? p.text : <>{p.text.slice(0, at)}<mark ref={(el) => el?.scrollIntoView({ block: "center" })} className="on">{c.quote}</mark>{p.text.slice(at + c.quote.length)}</>}
          </section>
        );
      })}
    </dialog>
  );
}
