import { useEffect, useRef, useSyncExternalStore } from "react";
import { api, useApi } from "./api";
import { Ask } from "./pages/Ask";
import { ChangePage } from "./pages/ChangePage";
import { Inbox } from "./pages/Inbox";
import { Plans } from "./pages/Plans";
import { Settings } from "./pages/Settings";
import { day, plural } from "./text";
import type { Overview } from "./types";

const PAGES = [
  ["", "Changes"],
  ["plans", "My plans"],
  ["ask", "Ask"],
  ["settings", "Settings"],
] as const;

function useRoute(): string[] {
  const hash = useSyncExternalStore(
    (told) => {
      window.addEventListener("hashchange", told);
      return () => window.removeEventListener("hashchange", told);
    },
    () => window.location.hash,
  );
  return hash.replace(/^#\/?/, "").split("/");
}

export function App() {
  const [page = "", id = ""] = useRoute();
  const overview = useApi<Overview>("overview");
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  const { data, reload } = overview;
  const running = data?.progress.running ?? false;

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(reload, 1500);
    return () => clearInterval(timer);
  }, [running, reload]);

  // Moving between pages puts the keyboard and screen reader at the top of the new page.
  useEffect(() => {
    if (first.current) first.current = false;
    else main.current?.focus();
    window.scrollTo(0, 0);
    // oxlint-disable-next-line react/exhaustive-effect-dependencies -- runs when the page changes
  }, [page, id]);

  const current = page === "change" ? "" : page;
  return (
    <>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>
        Skip to content
      </a>
      <header className="top">
        <a className="brand" href="#/">
          Fine <span>Print</span>
        </a>
        <nav aria-label="Main">
          {PAGES.map(([to, name]) => (
            <a key={to} href={`#/${to}`} aria-current={current === to ? "page" : undefined}>
              {name}
              {to === "" && data && data.attention > 0 && (
                <span className="count" aria-label={`${data.attention} need your attention`}>{data.attention}</span>
              )}
            </a>
          ))}
        </nav>
      </header>
      {data?.demo && (
        <p className="demo-note">
          Demo with synthetic mail from made-up companies. Today is set to {day(data.today)}.
        </p>
      )}
      <main id="main" ref={main} tabIndex={-1}>
        {overview.error && <p className="problem" role="alert">{overview.error}</p>}
        {data?.progress.running && (
          <p className="working" role="status">
            Reading your mail: {data.progress.done} of {data.progress.total}
            <progress value={data.progress.done} max={data.progress.total || 1} aria-label="Mail read" />
          </p>
        )}
        {data && !running && (data.progress.failed > 0 || data.progress.problem) && (
          <div className="problem" role="status">
            <p>
              {data.progress.failed > 0 && `${plural(data.progress.failed, "email")} could not be read yet. `}
              {data.progress.problem && `The reason: ${data.progress.problem}. `}
              Check the model in <a href="#/settings">Settings</a>, then try again.
            </p>
            <button type="button" onClick={() => void api("process", "POST").then(reload)}>Try again</button>
          </div>
        )}
        {page === "" && <Inbox overview={data} onChange={reload} />}
        {page === "change" && <ChangePage key={id} id={id} onChange={reload} />}
        {page === "plans" && <Plans onChange={reload} />}
        {page === "ask" && <Ask />}
        {page === "settings" && <Settings overview={data} onChange={reload} />}
      </main>
      <footer>Fine Print runs on this computer. It is not legal or financial advice.</footer>
    </>
  );
}
