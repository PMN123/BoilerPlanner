import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { isMoveDemo } from "../moveDemo";
import { moveConflict, needsReview, timingIssue } from "../moveRules";
import { useStore } from "../store";
import type { Course, MoveOption, MovePreview } from "../types";
import "./MoveDialog.css";

function status(option: MoveOption) {
  if (option.duplicate) return "Already scheduled";
  if (!option.check.ok) return option.check.status === "unsatisfied" ? "Prerequisites" : "Unknown";
  if (option.blocked.length > 1) return option.blocked.length + " affected courses";
  if (option.blocked.length) return (option.blocked[0].already_blocked ? "Worsens " : "Blocks ") + option.blocked[0].check.code;
  if (option.credits > option.cap) return "Over limit";
  if (needsReview(option.check)) return "Review";
  return "Fits";
}

function Impact({ option, preview }: { option: MoveOption; preview: MovePreview }) {
  const { term, check, blocked, resolved, credits, cap } = option;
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
        : <p className="move-positive">{fixesSelf ? "✓ Resolves the " + preview.code + " conflict" :
            check.status === "no_prerequisites" ? "No prerequisites listed" : "✓ Timing works for " + preview.code}</p>}
      {check.expression && <p className="move-rule">{check.expression}</p>}
      {!!check.satisfied_by?.length && <p>Matched requirements · {check.satisfied_by.join(", ")}</p>}

      {!!check.warnings?.length && check.raw_prerequisites_text &&
        <p className="move-caution">Some catalog details could not be interpreted. Review the original wording below.</p>}

      <h4>Other courses</h4>
      {blocked.map(({ uid, check: c, already_blocked }) => (
        <p key={uid}><strong className="move-negative">{already_blocked ? "Adds a conflict for" : "Blocks"} {c.code} · {c.term}</strong><br />{timingIssue(c)}</p>
      ))}
      {resolved.map(({ uid, check: c }) => (
        <p className="move-positive" key={uid}>✓ Resolves {c.code} · {c.term}</p>
      ))}
      {!blocked.length && !resolved.length && <p>No new or resolved conflicts in other courses.</p>}
      {check.raw_prerequisites_text && <details key={term}>
        <summary>Catalog snapshot · {preview.catalog_term}</summary>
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

  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);

  useEffect(() => {
    const request = new AbortController();
    setPreview(undefined);
    setFailed(false);
    api.previewMove(course.uid, completed, semesters, max, undefined, request.signal).then((result) => {
      if (request.signal.aborted) return;
      const fit = result.options.find((o) => o.term !== result.from_term && !moveConflict(o) && !needsReview(o.check));
      select(fit?.term ?? result.from_term);
      setPreview(result);
    }).catch(() => { if (!request.signal.aborted) setFailed(true); });
    return () => request.abort();
  }, [course.uid, semesters, completed, max, attempt]);

  useEffect(() => {
    dialog.current?.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [preview, selected]);

  const choice = preview?.options.find((o) => o.term === selected);
  const isCurrent = choice && choice.term === preview?.from_term;
  const canApply = choice && !isCurrent && !moveConflict(choice);
  const fits = preview?.options.filter((o) => o.term !== preview.from_term && !moveConflict(o));
  const apply = () => {
    const state = useStore.getState();
    if (!canApply || state.semesters !== semesters || state.completed !== completed || state.constraints.max_credits !== max) return;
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
      {failed ? <div className="move-message" role="alert">
        Could not compare terms. Your plan is unchanged. <button className="ghost-btn" onClick={() => retry(attempt + 1)}>Try again</button>
      </div> : !preview || !choice ? <p className="move-message" role="status">Checking each term…</p> :
        <div className="move-body">
          <div className="move-list" role="group" aria-label="Destination term">
            <h3>Choose a term</h3>
            {preview.options.map((o) => (
              <button key={o.term} aria-pressed={o.term === selected} onClick={() => select(o.term)}>
                <span><strong>{o.term}</strong>{o.term === preview.from_term && <small>Current</small>}</span>
                <span><span className={moveConflict(o) ? "move-negative" : needsReview(o.check) ? "move-caution" : "move-positive"}>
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
