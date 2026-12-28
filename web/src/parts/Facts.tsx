import { FIELDS } from "../text";
import type { Field } from "../types";

interface Group { quote: string | null; names: [string, string][] }

/** Values that come from the same sentence are shown together, with the sentence once. */
export function bySentence(fields: Record<string, Field>): Group[] {
  const groups: Group[] = [];
  for (const entry of FIELDS) {
    const f = fields[entry[0]];
    if (f?.status !== "verified") continue;
    const same = groups.find((g) => g.quote !== null && g.quote === f.quote);
    if (same) same.names.push(entry);
    else groups.push({ quote: f.quote, names: [entry] });
  }
  return groups;
}

/** Each value with how sure we are and the sentence it came from. */
export function Facts({ fields, active, onActive }: {
  fields: Record<string, Field>;
  active?: string | null;
  onActive?: (name: string | null) => void;
}) {
  const unsure = FIELDS.filter(([name]) => fields[name]?.status === "unknown");
  const absent = FIELDS.filter(([name]) => fields[name]?.status === "not_stated" && name !== "affects_user");
  return (
    <div className="facts">
      {bySentence(fields).map((group) => {
        const all = group.names.map(([name]) => fields[name]!);
        const whole = all.length === 1 && all[0]!.quote === all[0]!.display;
        return (
          <div key={group.names[0]![0]} className={group.names.some(([n]) => n === active) ? "source on" : "source"}>
            <dl>
              {group.names.map(([name, title]) => {
                const f = fields[name]!;
                const linked = onActive !== undefined && f.start !== null;
                return (
                  <div key={name} className={active === name ? "fact on" : "fact"}
                    onMouseEnter={linked ? () => onActive(name) : undefined} onMouseLeave={linked ? () => onActive(null) : undefined}>
                    <dt>{title}</dt>
                    <dd>
                      {linked ? (
                        <button type="button" className={whole ? "value long" : "value"} onFocus={() => onActive(name)} onBlur={() => onActive(null)}
                          onClick={() => document.getElementById(`mark-${name}`)?.scrollIntoView({ block: "center", behavior: "smooth" })}>
                          {f.display}
                        </button>
                      ) : (
                        <span className={whole ? "value long" : "value"}>{f.display}</span>
                      )}
                      <Sure field={f} />
                      {f.note && <>{" "}<span className="small">{f.note}</span></>}
                    </dd>
                  </div>
                );
              })}
            </dl>
            {!whole && group.quote && <q className="theirs">{group.quote}</q>}
          </div>
        );
      })}
      {unsure.length > 0 && (
        <dl className="source">
          {unsure.map(([name, title]) => (
            <div key={name} className="fact">
              <dt>{title}</dt>
              <dd>Not certain. <span className="small">Left blank because {fields[name]!.reason}.</span></dd>
            </div>
          ))}
        </dl>
      )}
      {absent.length > 0 && (
        <p className="small">Not in the email: {absent.map(([, title]) => title.toLowerCase()).join(", ")}.</p>
      )}
    </div>
  );
}

function Sure({ field }: { field: Field }) {
  if (!field.confidence) return null;
  const high = field.confidence === "high";
  return (
    <span className={high ? "sure" : "sure less"} title={high ? "Stated in the text" : "Worked out from the text"}>
      {high ? "High confidence" : "Medium confidence"}
    </span>
  );
}
