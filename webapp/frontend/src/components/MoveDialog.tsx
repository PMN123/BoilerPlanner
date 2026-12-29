import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { isMoveDemo } from "../moveDemo";
import { moveConflict, reviewMove, reviewReason, timingIssue } from "../moveRules";
import { useStore } from "../store";
import type { Course, MoveOption, MovePreview } from "../types";
import "./MoveDialog.css";

const refreshMessages = {
  idle: "",
  fetching: "Checking Purdue for this course…",
  checking: "Rechecking the plan and term options…",
  done: "Comparison and plan audit updated.",
  failed: "Couldn’t refresh from Purdue. The previous comparison is still shown.",
  unlisted: "Purdue’s latest course catalog doesn’t list this code. Confirm the course before relying on an older rule.",
  stale: "Couldn’t recheck the plan after the update. Refresh again before moving this course.",
};
type RefreshState = keyof typeof refreshMessages;

function Source({ preview, phase, refresh }: {
  preview: MovePreview; phase: RefreshState; refresh: () => void;
}) {
  const { source } = preview;
  const label = source?.label || preview.catalog_term || source?.term;
  const archive = source?.kind === "archive";
  const name = archive ? "Purdue archive" : source?.kind === "banner" ? "Purdue Banner" : "Catalog";
  const stamp = Date.parse(source?.checked_at || "");
  const url = source?.url && /^https:\/\/(?:[a-z0-9-]+\.)+purdue\.edu\//i.test(source.url) ? source.url : undefined;
  return (
    <section className="move-source" aria-label="Prerequisite source">
      <div>
        <strong>{source?.kind === "missing" ? "No catalog record" : [name, label].filter(Boolean).join(" · ")}</strong>
        <div className="move-provenance">
          {Number.isFinite(stamp) && <time dateTime={source.checked_at}>
            {archive ? "Snapshot" : "Checked"} {new Date(stamp).toLocaleDateString("en-US", {
              timeZone: "UTC", month: "short", day: "numeric", year: "numeric",
            })} UTC
          </time>}
          {url && <a href={url} target="_blank" rel="noreferrer"
            aria-label={`View prerequisites for ${preview.code} at Purdue (opens a new tab)`}>
            View prerequisites <span aria-hidden="true">↗</span>
          </a>}
        </div>
      </div>
      <button className="ghost-btn" disabled={phase === "fetching" || phase === "checking"} onClick={refresh}>
        Refresh from Purdue
      </button>
      <p role="status" className={["failed", "unlisted", "stale"].includes(phase) ? "move-caution" : ""}>
        {refreshMessages[phase]}
      </p>
    </section>
  );
}

// runAudit is debounced and returns immediately. A move must wait for the new audit.
function recheckBoard(signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    signal.throwIfAborted();
    const cancel = () => { unsubscribe(); reject(signal.reason); };
    const unsubscribe = useStore.subscribe((state, prior) => {
      if (state.auditFailed) reject(new Error("Audit failed"));
      else if (state.audit && state.audit !== prior.audit) resolve();
      else return;
      signal.removeEventListener("abort", cancel);
      unsubscribe();
    });
    signal.addEventListener("abort", cancel, { once: true });
    useStore.getState().runAudit();
  });
}

function status(option: MoveOption) {
  if (option.duplicate) return "Already scheduled";
  if (!option.check.ok) return option.check.status === "unsatisfied" ? "Prerequisites" : "Unknown";
  if (option.blocked.length > 1) return option.blocked.length + " affected courses";
  if (option.blocked.length) return (option.blocked[0].already_blocked ? "Worsens " : "Blocks ") + option.blocked[0].check.code;
  if (option.credits > option.cap) return "Over limit";
  if (reviewMove(option)) return "Review";
  return "Fits";
}

function Impact({ option, preview }: { option: MoveOption; preview: MovePreview }) {
  const { term, check, blocked, resolved, review, credits, cap } = option;
  const current = preview.options.find((o) => o.term === preview.from_term)!;
  const fixesSelf = check.ok && !current.check.ok;
  const over = +(credits - cap).toFixed(2);
  return (
    <section className="move-impact" aria-live="polite" aria-atomic="true">
      <h3>{term}</h3>
      <div className="move-load">
        <span>Term load</span>
        <strong className={credits > cap ? "move-negative" : ""}>{credits} / {cap} credits</strong>
      </div>
      <div className="move-bar" aria-hidden="true">
        <i style={{ width: Math.min(100, 100 * credits / cap) + "%", background: credits > cap ? "var(--negative)" : undefined }} />
      </div>
      {credits > cap && <p className="move-negative">Over the limit by {over} {over === 1 ? "credit" : "credits"}.</p>}

      {option.duplicate && <p className="move-negative">Another {check.code} is already scheduled in {term}.</p>}

      <h4>Prerequisite timing</h4>
      {!check.ok ? <p className="move-negative">{timingIssue(check)}</p>
        : check.status === "placement_assumed" ? <p>Placement assumed. Confirm your placement before relying on this term.</p>
        : check.status === "timing_assumed" ? <p className="move-caution">This term depends on an archived same-term permission.</p>
        : <p className="move-positive">{fixesSelf ? "✓ Resolves the " + preview.code + " conflict" :
            check.status === "no_prerequisites" ? "No prerequisites listed" : "✓ Timing works for " + preview.code}</p>}
      {check.expression && <p className="move-rule">{check.expression}</p>}
      {!!check.satisfied_by?.length && <p>Matched requirements · {check.satisfied_by.join(", ")}</p>}

      {!!check.warnings?.length && check.raw_prerequisites_text && check.status !== "ambiguous" &&
        <p className="move-caution">Some details could not be interpreted. Confirm the rule with Purdue.</p>}
      {preview.source?.notes?.map((note, i) => <p key={i} className="move-caution">{note}</p>)}

      <h4>Other courses</h4>
      {blocked.map(({ uid, check: c, already_blocked }) => (
        <p key={uid}><strong className="move-negative">{already_blocked ? "Adds a conflict for" : "Blocks"} {c.code} · {c.term}</strong><br />{timingIssue(c)}</p>
      ))}
      {resolved.map(({ uid, check: c }) => (
        <p className="move-positive" key={uid}>✓ Resolves {c.code} · {c.term}</p>
      ))}
      {review.map(({ uid, check: c }) => (
        <p key={uid} className="move-caution"><strong>Review {c.code} · {c.term}</strong><br />{reviewReason(c)}</p>
      ))}
      {!blocked.length && !resolved.length && !review.length && <p>No new or resolved conflicts in other courses.</p>}
      {check.raw_prerequisites_text && <details key={term}>
        <summary>Catalog rule · {preview.source?.label || preview.catalog_term}</summary>
        <p>{check.raw_prerequisites_text.replace(/\s+/g, " ")}</p>
      </details>}
    </section>
  );
}

export function MoveDialog({ course, onDismiss }: { course: Course; onDismiss: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const semesters = useStore((s) => s.semesters);
  const completed = useStore((s) => s.completed);
  const max = useStore((s) => s.constraints.max_credits);
  const [preview, setPreview] = useState<MovePreview>();
  const [selected, select] = useState("");
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  const [phase, setPhase] = useState<RefreshState>("idle");
  const refreshRequest = useRef<AbortController>();

  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);

  useEffect(() => {
    const request = new AbortController();
    setPreview(undefined);
    setFailed(false);
    setPhase("idle");
    api.previewMove(course.uid, completed, semesters, max, undefined, request.signal).then((result) => {
      if (request.signal.aborted) return;
      const fit = result.options.find((o) => o.term !== result.from_term && !moveConflict(o) && !reviewMove(o));
      select(fit?.term ?? result.from_term);
      setPreview(result);
    }).catch(() => { if (!request.signal.aborted) setFailed(true); });
    return () => {
      request.abort();
      refreshRequest.current?.abort();
      refreshRequest.current = undefined;
    };
  }, [course.uid, semesters, completed, max, attempt]);

  useEffect(() => {
    dialog.current?.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [preview, selected]);

  const choice = preview?.options.find((o) => o.term === selected);
  const isCurrent = choice && choice.term === preview?.from_term;
  const canApply = choice && !isCurrent && !moveConflict(choice) &&
    ["idle", "done", "failed"].includes(phase);
  const fits = preview?.options.filter((o) => o.term !== preview.from_term && !moveConflict(o));
  const sameBoard = () => {
    const state = useStore.getState();
    return state.step === "board" && state.semesters === semesters && state.completed === completed &&
      state.constraints.max_credits === max;
  };
  const refresh = async () => {
    if (!preview || refreshRequest.current || !sameBoard()) return;
    const request = new AbortController();
    refreshRequest.current = request;
    const timer = window.setTimeout(() => request.abort(), 30_000);
    let stale = phase === "stale" || phase === "unlisted";
    setPhase("fetching");
    try {
      const result = await api.refreshCourse(preview.code, request.signal);
      const code = result.course?.code ?? result.code;
      if (!result.ok || (code && code !== preview.code)) throw new Error("Course unavailable");
      if (!sameBoard() || refreshRequest.current !== request) return;
      stale = true;
      setPhase("checking");
      const [updated] = await Promise.all([
        api.previewMove(course.uid, completed, semesters, max, undefined, request.signal),
        recheckBoard(request.signal),
      ]);
      if (!sameBoard() || refreshRequest.current !== request) return;
      if (updated.uid !== preview.uid || updated.code !== preview.code ||
          !updated.options.some((o) => o.term === preview.from_term)) throw new Error("Invalid comparison");
      setPreview(updated);
      setPhase("done");
    } catch (error) {
      if (sameBoard() && refreshRequest.current === request) {
        if (error instanceof ApiError && error.status === 404) setPhase("unlisted");
        else setPhase(stale || request.signal.aborted ? "stale" : "failed");
      }
    } finally {
      window.clearTimeout(timer);
      request.abort();
      if (refreshRequest.current === request) refreshRequest.current = undefined;
    }
  };
  const apply = () => {
    const state = useStore.getState();
    if (!canApply || refreshRequest.current || !sameBoard()) return;
    state.moveCourse(course.uid, selected, semesters.find((s) => s.term === selected)!.courses.length);
    state.setToast(`Moved ${course.code} to ${selected}`);
    onDismiss();
  };

  return (
    <dialog className="move-dialog" ref={dialog} aria-labelledby="move-title" onCancel={onDismiss}>
      <header>
        <div>
          <div className="move-kicker">Compare terms{isMoveDemo && " · Sample plan"}</div>
          <h2 id="move-title">{course.code}{course.title && <span> · {course.title}</span>}</h2>
        </div>
        <button aria-label="Close comparison" className="icon-btn" onClick={onDismiss}>✕</button>
      </header>
      {preview && <Source preview={preview} phase={phase} refresh={refresh} />}
      {failed ? <div className="move-message" role="alert">
        Could not compare terms. Your plan is unchanged. <button className="ghost-btn" onClick={() => retry(attempt + 1)}>Try again</button>
      </div> : !preview || !choice ? <p className="move-message" role="status">Checking each term…</p> :
        <div className="move-body">
          <div className="move-list" role="group" aria-label="Destination term">
            <h3>Choose a term</h3>
            {preview.options.map((o) => (
              <button key={o.term} aria-pressed={o.term === selected} onClick={() => select(o.term)}>
                <span><strong>{o.term}</strong>{o.term === preview.from_term && <small>Current</small>}</span>
                <span><span className={moveConflict(o) ? "move-negative" : reviewMove(o) ? "move-caution" : "move-positive"}>
                  {status(o)}</span>{o.credits} / {o.cap} cr</span>
              </button>
            ))}
            {!fits?.length && <p>No alternative fits. Check the rules or add a term to the board.</p>}
          </div>
          <Impact preview={preview} option={choice} />
        </div>}
      <footer>
        <p>Checks timing and credit limits only. Confirm grades, availability and eligibility with Purdue.</p>
        <button className="move-submit" disabled={!canApply} onClick={apply}>
          {isCurrent ? "Current term" : choice ? "Move to " + choice.term : "Move course"}
        </button>
      </footer>
    </dialog>
  );
}
