import { DndContext, DragOverlay, PointerSensor, useSensor, useSensors, type DragEndEvent, type DragStartEvent } from "@dnd-kit/core";
import { useRef, useState } from "react";
import { termCap, useStore } from "../store";
import { api } from "../api";
import { moveConflict } from "../moveRules";
import { isMoveDemo } from "../moveDemo";
import { MoveDialog } from "./MoveDialog";
import { TermColumn } from "./TermColumn";
import { DependencyLines } from "./DependencyLines";
import { SummaryRail } from "./SummaryRail";
import { TrackAddOn } from "./TrackAddOn";

export function Board() {
  const semesters = useStore((s) => s.semesters);
  const moveCourse = useStore((s) => s.moveCourse);
  const addSemester = useStore((s) => s.addSemester);
  const [previewUid, setPreviewUid] = useState<string | null>(isMoveDemo ? "CS 25100" : null);
  const preview = semesters.flatMap((s) => s.courses).find((c) => c.uid === previewUid);
  const dragVersion = useRef(0);
  const strict = useStore((s) => s.strict);
  const targetTerm = useStore((s) => s.constraints.target_term);
  const autoFix = useStore((s) => s.autoFix);
  const setToast = useStore((s) => s.setToast);
  const boardRef = useRef<HTMLDivElement>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(true);

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 5 } }));

  const activeCourse = semesters.flatMap((s) => s.courses).find((c) => c.uid === activeId);
  const populatedTerms = semesters.filter((s) => s.courses.length);
  const latestTerm = populatedTerms.length ? populatedTerms[populatedTerms.length - 1].term : undefined;
  const termKey = (term: string) => {
    const m = term.match(/(Spring|Summer|Fall)\s+(\d{4})/i);
    return m ? (+m[2] * 3) + ({ spring: 0, summer: 1, fall: 2 } as Record<string, number>)[m[1].toLowerCase()] : 0;
  };
  const targetOnTrack = !targetTerm || !latestTerm || termKey(latestTerm) <= termKey(targetTerm);

  const onDragStart = (e: DragStartEvent) => {
    dragVersion.current++;
    setActiveId(String(e.active.id));
  };
  const onDragEnd = async (e: DragEndEvent) => {
    setActiveId(null);
    const overId = e.over?.id ? String(e.over.id) : null;
    const uid = String(e.active.id);
    if (!overId) return;
    const overCourse = semesters.flatMap((s) => s.courses).find((c) => c.uid === overId);
    const overTerm = overCourse
      ? semesters.find((s) => s.courses.some((c) => c.uid === overId))?.term
      : overId.startsWith("term:") ? overId.slice(5) : null;
    if (!overTerm) return;
    const from = semesters.find((s) => s.courses.some((c) => c.uid === uid))?.term;
    const target = semesters.find((s) => s.term === overTerm);
    if (!target) return;
    if (strict && from !== overTerm) {
      const version = dragVersion.current;
      const { constraints, completed } = useStore.getState();
      const max = constraints.max_credits;
      const moving = semesters.flatMap((s) => s.courses).find((c) => c.uid === uid);
      if (!moving) return;
      const stale = () => {
        const state = useStore.getState();
        return version !== dragVersion.current || state.semesters !== semesters ||
          state.completed !== completed || state.constraints !== constraints || state.step !== "board";
      };
      if (moving.slot) {
        const load = target.courses.reduce((sum, c) => sum + c.credits, moving.credits);
        if (load > termCap(overTerm, max)) return setToast("Strict mode · This slot would exceed the credit limit.");
      } else {
        try {
          const result = await api.previewMove(uid, completed, semesters, max, overTerm);
          if (stale()) return;
          const reason = moveConflict(result.options[0]);
          if (reason) return setToast("Strict mode · " + reason);
        } catch {
          if (!stale()) setToast("Could not check this move. The course stayed in place.");
          return;
        }
      }
    }
    const toIndex = overCourse ? target.courses.findIndex((c) => c.uid === overId) : target.courses.length;
    moveCourse(uid, overTerm, toIndex);
  };

  return (
    <DndContext sensors={sensors} onDragStart={onDragStart} onDragCancel={() => setActiveId(null)} onDragEnd={onDragEnd}>
      <main className="board-layout">
        <div className="board-main">
          <div className="board-controls">
            {targetTerm && <div className={`target-pill${targetOnTrack ? " ok" : " late"}`}>
              Target {targetTerm} · {targetOnTrack ? "within horizon" : `currently ends ${latestTerm}`}
            </div>}
            <TrackAddOn />
            <label className="line-toggle">
              <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Show all dependency lines
            </label>
            <div className="legend">
              <span className="lg prereq">— prereq</span>
              <span className="lg coreq">— coreq</span>
              <span className="lg violated">— violated</span>
            </div>
            <button className="ghost-btn" onClick={() => autoFix()} title="Repack the full board using the dependency graph and credit limits">⚖ Auto-arrange</button>
            <button className="ghost-btn" onClick={addSemester}>+ Add term</button>
          </div>
          <div className="board" ref={boardRef}>
            <DependencyLines containerRef={boardRef} showAll={showAll} />
            <div className="term-row">
              {semesters.map((sem) => <TermColumn key={sem.term} sem={sem} onPreview={setPreviewUid} />)}
            </div>
          </div>
        </div>
        <SummaryRail />
      </main>
      {preview && <MoveDialog key={preview.uid} course={preview} onDismiss={() => setPreviewUid(null)} />}
      <DragOverlay dropAnimation={null}>
        {activeCourse ? (
          <div className="course-card dragging">
            <div className="cc-main">
              <span className="cc-code">{activeCourse.code || activeCourse.label}</span>
              <span className="cc-cr">{activeCourse.credits}</span>
            </div>
          </div>
        ) : null}
      </DragOverlay>
    </DndContext>
  );
}
