import { useRef, useState, type FormEvent } from "react";
import { api, useApi } from "../api";
import { ImportMail } from "../parts/Sources";
import { plural } from "../text";
import type { AuditRow, Feature, ModelChoice, Overview, Settings as SettingsData } from "../types";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const MODELS: [ModelChoice, string, string][] = [
  ["ollama", "Local model", "Nothing leaves this computer. Needs Ollama."],
  ["anthropic", "Hosted model", "The text of relevant emails is sent to Anthropic. Needs an API key."],
  ["replay", "Recorded answers", "For the demo mailbox only. Needs no model."],
];
const GOOGLE: [Feature, string, string][] = [
  ["read", "Read Gmail", "Read only. Fine Print cannot change or delete your mail."],
  ["drafts", "Save drafts in Gmail", "Lets approved drafts appear in your Drafts folder. This permission cannot send."],
  ["calendar", "Add reminders to Google Calendar", "Uses its own “Fine Print reminders” calendar and cannot see your others."],
];

export function Settings({ overview, onChange }: { overview: Overview | null; onChange: () => void }) {
  const { data, error, set, reload } = useApi<SettingsData>("settings");
  const [trouble, setTrouble] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);

  const work = async (doing: () => Promise<string>) => {
    setBusy(true);
    setTrouble(null);
    setSaid("");
    try {
      setSaid(await doing());
      onChange();
    } catch (e) {
      setTrouble((e as Error).message);
    }
    setBusy(false);
  };
  const save = (body: Partial<SettingsData>) =>
    work(async () => {
      set(await api<SettingsData>("settings", "PATCH", body));
      return "Saved.";
    });
  if (error) return <p className="problem" role="alert">{error}</p>;
  if (!data) return <p role="status">Loading</p>;
  const { google } = data;
  return (
    <>
      <h1>Settings</h1>
      <p role="status" className="saved">{said}</p>
      {trouble && <p className="problem" role="alert">{trouble}</p>}

      <section>
        <h2>Your mail</h2>
        <p>{overview ? `${plural(overview.messages, "email")} stored on this computer.` : ""}</p>
        <ImportMail demo={overview?.demo ?? false} loaded={(overview?.messages ?? 0) > 0} onChange={onChange} />
      </section>

      {!overview?.demo && <section>
        <h2>Google</h2>
        {google.problem && <p className="problem">{google.problem}</p>}
        {!google.configured && !google.problem && <p className="small">To connect Gmail, add your own Google client file first. The README lists the steps.</p>}
        <ul className="grants">
          {GOOGLE.map(([feature, name, note]) => (
            <li key={feature}>
              <div><strong>{name}</strong><p className="small">{note}</p></div>
              {google.granted.includes(feature) ? (
                <span>On</span>
              ) : (
                <button type="button" disabled={busy || !google.configured}
                  onClick={() => work(async () => { await api(`google/${feature}`, "POST"); reload(); return `${name}: on.`; })}>
                  Turn on<span className="hidden">: {name}</span>
                </button>
              )}
            </li>
          ))}
        </ul>
        {google.granted.includes("read") && (
          <button type="button" disabled={busy}
            onClick={() => work(async () => { const got = await api<{ added: number }>("google-sync", "POST"); return `${plural(got.added, "new email")} from Gmail.`; })}>
            Get new mail
          </button>
        )}
      </section>}

      <fieldset disabled={busy}>
        <legend>Which model reads your mail</legend>
        {MODELS.map(([value, name, note]) => (
          <label key={value} className="choice">
            <input type="radio" name="model" checked={data.model === value} disabled={value === "anthropic" && !data.anthropic_key} onChange={() => save({ model: value })} />
            <span><strong>{name}</strong> {data.model_names[value]}<span className="small">{note}</span></span>
          </label>
        ))}
      </fieldset>

      <section>
        <h2>Reminders</h2>
        <label className="inline">Days before the last day to act
          <input type="number" min={0} max={30} key={data.reminder_days} defaultValue={data.reminder_days}
            onBlur={(e) => e.target.value !== "" && Number(e.target.value) !== data.reminder_days && save({ reminder_days: Number(e.target.value) })} />
        </label>
        <fieldset disabled={busy} className="days">
          <legend>Weekend, for counting working days</legend>
          {DAYS.map((name, i) => (
            <label key={name}>
              <input type="checkbox" checked={data.weekend.includes(i)}
                onChange={(e) => save({ weekend: e.target.checked ? [...data.weekend, i].toSorted() : data.weekend.filter((d) => d !== i) })} />
              {name}
            </label>
          ))}
        </fieldset>
      </section>

      <VoiceForm key={JSON.stringify(data.voice)} data={data} save={save} />

      <section>
        <h2>Terms and conditions</h2>
        <label className="choice">
          <input type="checkbox" checked={data.fetch_terms} disabled={busy} onChange={(e) => save({ fetch_terms: e.target.checked })} />
          <span>Fetch new terms that companies you use link to<span className="small">Only links from an email you received, and only on that company’s own site.</span></span>
        </label>
      </section>

      <section>
        <h2>Your data</h2>
        <p><a href="/api/export" download>Export everything</a> as one JSON file.</p>
        <DeleteAll onDeleted={() => { reload(); onChange(); }} />
        <Log />
      </section>
    </>
  );
}

function VoiceForm({ data, save }: { data: SettingsData; save: (b: Partial<SettingsData>) => void }) {
  const [voice, setVoice] = useState(data.voice);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save({ voice });
  };
  return (
    <form className="form voice" onSubmit={submit}>
      <h2>How your drafts start and end</h2>
      <label>Greeting<input value={voice.greeting} onChange={(e) => setVoice({ ...voice, greeting: e.target.value })} /></label>
      <label>Closing<input value={voice.closing} onChange={(e) => setVoice({ ...voice, closing: e.target.value })} /></label>
      <label>Your name<input autoComplete="name" value={voice.name} onChange={(e) => setVoice({ ...voice, name: e.target.value })} /></label>
      <button type="submit">Save wording</button>
    </form>
  );
}

function DeleteAll({ onDeleted }: { onDeleted: () => void }) {
  const box = useRef<HTMLDialogElement>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const got = await api<{ rows_left: number }>("delete", "POST", { confirm: "delete everything" });
      setSaid(got.rows_left === 0 ? "Everything was deleted." : `${got.rows_left} records could not be deleted. Try again.`);
      onDeleted();
    } catch (e) {
      setSaid((e as Error).message);
    }
    setBusy(false);
    box.current?.close();
  };
  return (
    <>
      <button type="button" className="danger" onClick={() => box.current?.showModal()}>Disconnect and delete all my data</button>
      <p role="status">{said}</p>
      <dialog ref={box} aria-labelledby="delete-title">
        <h2 id="delete-title">Delete all your data?</h2>
        <p>This removes your mail, plans, changes, saved terms, search index, drafts, reminders, settings and Google sign-in from this computer. It cannot be undone.</p>
        <p>Drafts and events already in your Google account stay there.</p>
        <div className="row">
          <button type="button" className="danger" disabled={busy} onClick={run}>Delete everything</button>
          <button type="button" disabled={busy} onClick={() => box.current?.close()}>Keep my data</button>
        </div>
      </dialog>
    </>
  );
}

function Log() {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Activity log</summary>
      {open && <LogRows />}
    </details>
  );
}

function LogRows() {
  const { data, error } = useApi<AuditRow[]>("audit");
  if (error) return <p className="problem">{error}</p>;
  if (data?.length === 0) return <p>Nothing yet.</p>;
  return (
    <ul className="history">
      {data?.map((r, i) => <li key={i}><time dateTime={r.at}>{new Date(r.at).toLocaleString("en-GB")}</time> {r.event.replaceAll("_", " ")}</li>)}
    </ul>
  );
}
