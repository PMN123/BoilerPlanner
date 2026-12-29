import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import "./CourseSearch.css";

interface Result { code: string; title?: string; credits?: number }
export interface Picked { code: string; title: string; credits: number }

// Expand common Purdue shorthand without rewriting transfer designations.
function normalizeCode(raw: string): string | null {
  const text = raw.trim().toUpperCase().replace(/-/g, " ").replace(/\s+/g, " ");
  if (/^[A-Z]{2,6} (IB|AP)$/.test(text)) return text;
  const m = text.match(/^([A-Z]+)\s*(\d[0-9A-Z]{1,5}|[A-Z]\d{4})$/);
  if (!m) return null;
  let [, subj, num] = m;
  if (/^\d{3}$/.test(num)) num += "00";
  else if (/^\d+$/.test(num) && num.length < 5) num = num.padStart(5, "0");
  return `${subj} ${num}`;
}

export function CourseSearch({
  placeholder, onPick, filterCodes, allowFreeform, defaultCredits = 3,
}: {
  placeholder: string;
  onPick: (c: Picked) => void;
  filterCodes?: string[]; // if given, restrict suggestions to these codes (slot options)
  allowFreeform?: boolean; // let the user add a typed course code that isn't in the catalog
  defaultCredits?: number; // credits to use for a freeform add (catalog hits keep their own)
}) {
  const [q, setQ] = useState("");
  const [local, setLocal] = useState<Result[] | null>(null);
  const [lookup, setLookup] = useState<Picked | "pending" | "failed" | null>(null);
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const live = useRef<AbortController>();
  const code = normalizeCode(q);
  const results: Result[] | null = filterCodes
    ? filterCodes.filter((c) => c === code || c.toLowerCase().includes(q.trim().toLowerCase())).map((code) => ({ code }))
    : local;
  const missing = !filterCodes && results && code && !results.some((r) => r.code === code) ? code : null;
  // Keep partial two- and four-digit numbers available for local prefix matching.
  const canLookup = missing && /^[A-Z]{2,6} [0-9A-Z]{3,6}$/.test(missing) &&
    !/^[A-Z]+[\s-]*(?:\d{2}|\d{4})$/i.test(q.trim());

  useEffect(() => {
    if (filterCodes || !q.trim()) return;
    const request = new AbortController();
    const timer = window.setTimeout(async () => {
      const timeout = window.setTimeout(() => request.abort(), 5_000);
      try {
        const hits = await api.courseSearch(code ? q.replace(/-/g, " ") : q, request.signal);
        if (input.current?.value === q) setLocal(hits);
      } catch {
        if (input.current?.value === q) setLocal([]);
      } finally {
        window.clearTimeout(timeout);
      }
    }, 160);
    return () => {
      request.abort();
      window.clearTimeout(timer);
      live.current?.abort();
      live.current = undefined;
    };
  }, [q, filterCodes, code]);

  const changeQuery = (text: string) => {
    setQ(text);
    setLookup(null);
    setLocal(null);
  };
  const pick = (r: Result) => {
    onPick({ code: r.code, title: r.title || "", credits: r.credits ?? 3 });
    changeQuery("");
    setOpen(false);
  };

  const lookUp = async () => {
    if (!missing || !canLookup || live.current) return;
    input.current?.focus();
    const request = new AbortController();
    live.current = request;
    const timeout = window.setTimeout(() => request.abort(), 30_000);
    setLookup("pending");
    try {
      const { ok, course } = await api.lookupCourse(missing, request.signal);
      if (!ok || course?.code !== missing || !course.title?.trim() ||
          !Number.isFinite(course.credits) || course.credits < 0 || course.credits > 40) {
        throw new Error("No matching course");
      }
      if (live.current === request) setLookup(course);
    } catch {
      if (live.current === request) setLookup("failed");
    } finally {
      window.clearTimeout(timeout);
      if (live.current === request) live.current = undefined;
    }
  };

  return (
    <div className="course-search"
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}
      onKeyDown={(e) => { if (e.key === "Escape") { input.current?.focus(); setOpen(false); } }}>
      <input
        ref={input}
        className="course-input"
        value={q}
        placeholder={placeholder}
        aria-label={placeholder}
        onChange={(e) => { changeQuery(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
      />
      {open && results && (results.length > 0 || canLookup || (allowFreeform && missing)) && (
        <div className="search-pop" onMouseDown={(e) => e.preventDefault()}>
          {canLookup && (lookup && typeof lookup === "object" ? (
            <button type="button" className="search-item course-match" onClick={() => pick(lookup)}>
              <span className="si-code">{lookup.code}</span>
              <span className="si-title">{lookup.title}</span>
              <span className="si-cr">{lookup.credits}cr</span>
            </button>
          ) : (
            <button type="button" className="search-item course-lookup" disabled={lookup === "pending"} onClick={lookUp}>
              Look up at Purdue <span className="si-code">{missing}</span>
            </button>
          ))}
          {canLookup && <div className="lookup-status" role="status">
            {lookup === "pending" ? "Checking Purdue…" : lookup === "failed" ? "Couldn’t verify this course. Check the code or try again."
              : lookup ? "Select the course to add it." : ""}
          </div>}
          {results.slice(0, 30).map((r) => (
            <button type="button" key={r.code} className="search-item" onClick={() => pick(r)}>
              <span className="si-code">{r.code}</span>
              <span className="si-title">{r.title || ""}</span>
              {r.credits != null && <span className="si-cr">{r.credits}cr</span>}
            </button>
          ))}
          {allowFreeform && missing && (
            <button type="button" className="search-item freeform"
              onClick={() => pick({ code: missing, credits: defaultCredits })}>
              <span className="si-code">+ {missing}</span>
              <span className="si-title">Add manually (transfer / AP / IB)</span>
              <span className="si-cr">{defaultCredits}cr</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
