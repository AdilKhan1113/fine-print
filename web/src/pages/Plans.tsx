import { useState, type FormEvent } from "react";
import { api, useApi } from "../api";
import { CostChart } from "../parts/CostChart";
import { day } from "../text";
import type { Plan, Plans as PlansData } from "../types";

const EMPTY = { provider: "", name: "", amount: "", currency: "AED", period: "monthly", renewal_date: "" };

export function Plans({ onChange }: { onChange: () => void }) {
  const { data, error, reload } = useApi<PlansData>("plans");
  const [trouble, setTrouble] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const act = async (work: Promise<unknown>): Promise<boolean> => {
    setTrouble(null);
    try {
      await work;
      reload();
      onChange();
      return true;
    } catch (e) {
      setTrouble((e as Error).message);
      return false;
    }
  };
  if (error) return <p className="problem" role="alert">{error}</p>;
  if (!data) return <p role="status">Loading</p>;
  const current = data.plans.filter((p) => p.status !== "cancelled");
  const gone = data.plans.filter((p) => p.status === "cancelled");
  const table = (plans: Plan[]) => (
    <div className="scroll">
      <table>
        <thead>
          <tr><th>Plan</th><th className="num">Price</th><th className="num">A year</th><th>Renews</th><th>Where from</th><th><span className="hidden">Change</span></th></tr>
        </thead>
        <tbody>{plans.map((p) => <Row key={p.id} plan={p} data={data} act={act} />)}</tbody>
      </table>
    </div>
  );
  return (
    <>
      <h1>My plans</h1>
      {trouble && <p className="problem" role="alert">{trouble}</p>}
      <div className="totals">
        {data.totals.map((t) => (
          <p key={t.currency} className="hero"><strong>{t.text}</strong><span>a year for your active plans</span></p>
        ))}
        {data.totals.length === 0 && <p>No active plans yet. Import your mail, or add a plan yourself.</p>}
      </div>
      {data.totals.map((t) => <CostChart key={t.currency} currency={t.currency} points={data.history[t.currency] ?? []} />)}
      {current.length > 0 && table(current)}
      {adding ? (
        <AddPlan onCancel={() => setAdding(false)} onAdd={async (body) => { if (await act(api("plans", "POST", body))) setAdding(false); }} />
      ) : (
        <button type="button" onClick={() => setAdding(true)}>Add a plan</button>
      )}
      {gone.length > 0 && (
        <details>
          <summary>Cancelled plans ({gone.length})</summary>
          {table(gone)}
        </details>
      )}
    </>
  );
}

function Row({ plan: p, data, act }: { plan: Plan; data: PlansData; act: (w: Promise<unknown>) => Promise<boolean> }) {
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState<string | null>(null);
  const patch = (body: object) => act(api(`plans/${p.id}`, "PATCH", body));
  const events = data.events.filter((e) => e.plan_id === p.id);
  return (
    <>
      <tr className={p.needs_review ? "review" : undefined}>
        <th scope="row">
          {p.name}
          <span className="small">{p.provider}{p.hint && `, ending ${p.hint}`}</span>
          {p.needs_review && <em className="warn">To review</em>}
          {p.status === "trial" && <em className="warn">Free trial</em>}
        </th>
        <td className="num">{p.price ?? "Not known"} <span className="small">{p.period}</span></td>
        <td className="num" title={p.yearly_formula ?? undefined}>{p.yearly ?? "Not known"}</td>
        <td>{p.renewal_date ? day(p.renewal_date) : <span className="small">Not known</span>}</td>
        <td>
          {p.origin === "manual" ? "Added by you" : p.confirmed ? "Found in your mail, confirmed" : "Found in your mail"}
          {!p.confirmed && p.status !== "cancelled" && (
            <button type="button" className="plain" onClick={() => patch({ confirmed: true })}>
              Confirm<span className="hidden"> {p.name}</span>
            </button>
          )}
        </td>
        <td>
          <button type="button" className="plain" aria-expanded={open} onClick={() => setOpen(!open)}>
            Details<span className="hidden"> of {p.name}</span>
          </button>
        </td>
      </tr>
      {open && (
        <tr className="more">
          <td colSpan={6}>
            {p.yearly_formula && <p>Yearly cost: {p.yearly_formula}</p>}
            <ul className="history">
              {events.map((e, i) => (
                <li key={i}><time dateTime={e.day}>{day(e.day)}</time> {e.kind}{e.price && `, ${e.price} ${e.period ?? ""}`}</li>
              ))}
            </ul>
            <div className="row">
              {amount === null ? (
                <button type="button" onClick={() => setAmount(p.amount ?? "")}>Correct the price</button>
              ) : (
                <form className="row" onSubmit={async (e) => { e.preventDefault(); if (await patch({ amount })) setAmount(null); }}>
                  <label className="inline">New price ({p.currency ?? "AED"})
                    <input inputMode="decimal" required value={amount} onChange={(e) => setAmount(e.target.value)} />
                  </label>
                  <button type="submit" className="primary">Save</button>
                  <button type="button" onClick={() => setAmount(null)}>Cancel</button>
                </form>
              )}
              {p.needs_review && <button type="button" onClick={() => patch({ needs_review: false })}>Reviewed</button>}
              <button type="button" onClick={() => patch({ status: p.status === "cancelled" ? "active" : "cancelled" })}>
                {p.status === "cancelled" ? "Still active" : "Mark as cancelled"}
              </button>
              <button type="button" className="danger" onClick={() => act(api(`plans/${p.id}`, "DELETE"))}>Remove from list</button>
            </div>
            <p className="small">This only updates your list here. It does not cancel anything with {p.provider}.</p>
          </td>
        </tr>
      )}
    </>
  );
}

function AddPlan({ onAdd, onCancel }: { onAdd: (body: object) => void; onCancel: () => void }) {
  const [form, setForm] = useState(EMPTY);
  const field = (name: keyof typeof EMPTY) => ({
    value: form[name],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [name]: e.target.value }),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onAdd({ ...form, renewal_date: form.renewal_date || null });
  };
  return (
    <form className="form add" onSubmit={submit} aria-label="Add a plan">
      <label>Company<input required {...field("provider")} /></label>
      <label>Plan name<input required {...field("name")} /></label>
      <label>Price<input required inputMode="decimal" pattern="\d+(\.\d{1,3})?" title="A number, such as 49.50" {...field("amount")} /></label>
      <label>Currency<input required pattern="[A-Za-z]{3}" title="Three letters, such as AED" {...field("currency")} /></label>
      <label>Billed
        <select {...field("period")}>
          {["weekly", "monthly", "quarterly", "yearly"].map((p) => <option key={p}>{p}</option>)}
        </select>
      </label>
      <label>Next renewal (optional)<input type="date" {...field("renewal_date")} /></label>
      <div className="row">
        <button type="submit" className="primary">Add plan</button>
        <button type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
