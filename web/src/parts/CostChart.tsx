import { useId, useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { month } from "../text";
import type { Point } from "../types";

const H = 210;
const PAD = { left: 52, right: 84, top: 16, bottom: 26 };

/** Draw at the real width, so the text keeps its size on a phone. */
function useWidth() {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  useLayoutEffect(() => {
    if (!box.current || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(([entry]) => entry && entry.contentRect.width > 0 && setWidth(entry.contentRect.width));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  return [box, width] as const;
}

/** A clean step for about four gridlines: 1, 2 or 5 times a power of ten. */
export function niceStep(max: number): number {
  const rough = Math.max(max, 1) / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  return power * ([1, 2, 5, 10].find((m) => m * power >= rough) ?? 10);
}

/** What the subscriptions cost a year, month by month. One series, so the title names it. */
export function CostChart({ currency, points }: { currency: string; points: Point[] }) {
  const [at, setAt] = useState<number | null>(null);
  const title = useId();
  const [box, W] = useWidth();
  const [last] = points.slice(-1);
  if (!last || points.length < 2) return null;
  const digits = new Intl.NumberFormat("en", { style: "currency", currency }).resolvedOptions().maximumFractionDigits ?? 2;
  const major = (p: Point) => p.minor / 10 ** digits;
  const step = niceStep(Math.max(...points.map(major)));
  const top = Math.ceil(Math.max(...points.map(major)) / step) * step || step;
  const x = (i: number) => PAD.left + (i * (W - PAD.left - PAD.right)) / (points.length - 1);
  const y = (v: number) => H - PAD.bottom - (v / top) * (H - PAD.top - PAD.bottom);
  const line = points.map((p, i) => (i === 0 ? `M${x(0)},${y(major(p))}` : `H${x(i)}V${y(major(p))}`)).join("");
  const area = `${line}V${y(0)}H${x(0)}Z`;
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  const every = Math.ceil(points.length / Math.max(2, Math.floor((W - PAD.left - PAD.right) / 90)));
  const shown = at === null ? null : points[at];
  const move = (e: PointerEvent<HTMLInputElement>) => {
    const plot = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - plot.left) / plot.width) * (points.length - 1));
    setAt(Math.min(points.length - 1, Math.max(0, i)));
  };
  return (
    <figure className="chart" aria-labelledby={title}>
      <figcaption id={title}>
        <strong>Yearly cost over time ({currency})</strong>
        <span className="small">The first months climb partly because each plan is added when its first email appears.</span>
      </figcaption>
      <div className="plot" ref={box}>
        <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
          {ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} />
              <text className="tick" x={PAD.left - 8} y={y(t) + 4} textAnchor="end">{t.toLocaleString("en")}</text>
            </g>
          ))}
          {points.map((p, i) => i % every === 0 && points.length - 1 - i >= every / 2 && (
            <text key={p.month} className="tick" x={x(i)} y={H - 6} textAnchor="middle">{month(p.month)}</text>
          ))}
          <path className="wash" d={area} />
          <path className="series" d={line} />
          {shown && at !== null && <line className="cross" x1={x(at)} x2={x(at)} y1={PAD.top} y2={y(0)} />}
          {shown && at !== null && <circle className="dot" cx={x(at)} cy={y(major(shown))} r={5} />}
          <circle className="dot" cx={x(points.length - 1)} cy={y(major(last))} r={5} />
          <text className="end" x={x(points.length - 1) + 10} y={y(major(last)) + 4}>{last.text}</text>
        </svg>
        {/* An invisible slider over the plot: the mouse, a finger and the arrow keys all move through the months. */}
        <input type="range" aria-label="Month" min={0} max={points.length - 1} value={at ?? points.length - 1}
          aria-valuetext={`${month((shown ?? last).month)}: ${(shown ?? last).text} a year`}
          style={{ left: `${(PAD.left / W) * 100}%`, right: `${(PAD.right / W) * 100}%` }}
          onChange={(e) => setAt(Number(e.target.value))} onFocus={() => setAt(at ?? points.length - 1)}
          onPointerMove={move} onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)} />
        {shown && at !== null && (
          <p className="tip" style={{ left: `${(x(at) / W) * 100}%` }}><strong>{shown.text}</strong> {month(shown.month)}</p>
        )}
      </div>
      <details>
        <summary>Show as a table</summary>
        <table>
          <thead><tr><th>Month</th><th className="num">Yearly cost</th></tr></thead>
          <tbody>{points.map((p) => <tr key={p.month}><th scope="row">{month(p.month)}</th><td className="num">{p.text}</td></tr>)}</tbody>
        </table>
      </details>
    </figure>
  );
}
