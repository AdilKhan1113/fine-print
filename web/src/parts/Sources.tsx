import { useState, type ChangeEvent } from "react";
import { api } from "../api";
import { plural } from "../text";

interface Imported { read: number; added: number; repeated: number }

export function ImportMail({ demo, loaded = false, onChange }: { demo: boolean; loaded?: boolean; onChange: () => void }) {
  const [said, setSaid] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (work: Promise<Imported>) => {
    setBusy(true);
    setError(null);
    try {
      const got = await work;
      setSaid(`Read ${plural(got.read, "email")}: ${got.added} new.`);
      onChange();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  };
  const pick = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) void run(api<Imported>(`import?name=${encodeURIComponent(file.name)}`, "POST", file));
    e.target.value = "";
  };
  return (
    <>
      {demo ? (
        <>
          {!loaded && <button type="button" disabled={busy} onClick={() => run(api<Imported>("demo", "POST"))}>Load the demo mailbox</button>}
          <p className="small">This is the demo. To read your own mail or connect Gmail, start Fine Print without the demo option.</p>
        </>
      ) : (
        <label className="button">
          Import an .mbox or .eml file
          <input type="file" accept=".mbox,.eml" className="hidden" disabled={busy} onChange={pick} />
        </label>
      )}
      <p role="status">{busy ? "Reading the file" : said}</p>
      {error && <p className="problem" role="alert">{error}</p>}
    </>
  );
}

export function Empty({ demo, onChange }: { demo: boolean; onChange: () => void }) {
  return (
    <section className="empty">
      <h1>See what changed in your subscriptions</h1>
      <p>Fine Print reads emails about prices, renewals and new terms, and shows what they mean for you, with the sentence behind every figure.</p>
      <ImportMail demo={demo} onChange={onChange} />
      <p className="small">Mail stays on this computer.{!demo && <> You can also connect Gmail, read only, in <a href="#/settings">Settings</a>.</>}</p>
    </section>
  );
}
