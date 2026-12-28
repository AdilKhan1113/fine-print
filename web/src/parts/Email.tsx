import { useMemo } from "react";
import { segments } from "../text";
import type { Field, Flag } from "../types";

/** The email as it was received, with every value we used marked in place. */
export function Email({ body, fields, flags, active, onActive }: {
  body: string;
  fields: Record<string, Field>;
  flags: Flag[];
  active: string | null;
  onActive: (name: string | null) => void;
}) {
  const pieces = useMemo(() => segments(body, fields, flags), [body, fields, flags]);
  return (
    <div className="email theirs" dir="auto">
      {pieces.map((p, i) => {
        const on = active !== null && p.sentence.includes(active);
        const name = `${p.flagged ? "flagged " : ""}${on ? "sentence-on" : ""}`.trim() || undefined;
        if (p.value.length === 0) return <span key={i} className={name}>{p.text}</span>;
        return (
          // Hovering is a shortcut for the mouse. The same link works from the keyboard in the list of facts.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
          <mark key={i} id={p.anchor && `mark-${p.anchor}`} className={active !== null && p.value.includes(active) ? "on" : name}
            onMouseEnter={() => onActive(p.value[0]!)} onMouseLeave={() => onActive(null)}>
            {p.text}
          </mark>
        );
      })}
    </div>
  );
}
