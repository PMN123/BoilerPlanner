import type { Audit, Course, MovePreview, ProgramMeta, Semester } from "./types";

export class ApiError extends Error {
  constructor(url: string, readonly status: number) {
    super(`${url} -> ${status}`);
  }
}

async function jget<T>(url: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(url, { signal });
  if (!r.ok) throw new ApiError(url, r.status);
  return r.json();
}
async function jpost<T>(url: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const r = await fetch(url, {
    method: "POST", signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new ApiError(url, r.status);
  return r.json();
}

export const api = {
  meta: () => jget<{ catalog_courses: number; catalog_term: string; programs: number }>("/api/meta"),

  programs: (type?: string, q?: string, limit = 0) => {
    const p = new URLSearchParams();
    if (type) p.set("type", type);
    if (q) p.set("q", q);
    if (limit) p.set("limit", String(limit));
    return jget<{ programs: ProgramMeta[] }>(`/api/programs?${p}`).then((r) => r.programs);
  },

  program: (id: string) => jget<any>(`/api/programs/${encodeURIComponent(id)}`),

  courseSearch: (q: string, signal?: AbortSignal) =>
    jget<{ results: { code: string; title?: string; credits?: number }[] }>(
      `/api/courses/search?q=${encodeURIComponent(q)}`, signal
    ).then((r) => r.results),

  scaffold: (programs: string[], completed: Course[], constraints: unknown) =>
    jpost<{ semesters: Semester[]; source: string; notes: string[] }>("/api/plan/scaffold", {
      programs,
      completed,
      constraints,
    }),

  audit: (programs: string[], completed: Course[], semesters: Semester[]) =>
    jpost<Audit>("/api/audit", { programs, completed, semesters }),

  previewMove: (uid: string, completed: Course[], semesters: Semester[], maxCredits: number,
                toTerm?: string, signal?: AbortSignal) =>
    jpost<MovePreview>("/api/plan/preview-move", {
      uid, max_credits: maxCredits, to_term: toTerm,
      completed: completed.map(({ code }) => ({ code })),
      semesters: semesters.map(({ term, courses }) => ({
        term, courses: courses.map(({ uid, code, credits, slot }) => ({ uid, code, credits, slot })),
      })),
    }, signal),

  lookupCourse: (code: string, signal: AbortSignal) =>
    jpost<{ ok: boolean; course?: { code: string; title: string; credits: number } }>(
      "/api/courses/ensure", { code }, signal
    ),

  refreshCourse: (code: string, signal: AbortSignal) =>
    jpost<{ ok: boolean; code?: string; course?: { code: string } }>(
      "/api/courses/ensure", { code, refresh: true, term: "latest" }, signal
    ),

  ensureBatch: (codes: string[]) =>
    jpost<{ added: string[]; failed: string[]; already_cached: number }>("/api/courses/ensure-batch", { codes }),
};
