import type { Constraints, Course, Semester } from "./types";

// A fresh, ephemeral board. Never read or write the user's saved plans in demo mode.
export const isMoveDemo = new URLSearchParams(location.search).get("demo") === "moves";

function course(code: string, title: string, credits: number): Course {
  return { uid: code, code, title, credits, satisfies: ["computer-science-bs"], locked: true };
}

export const samplePlan: {
  majors: string[]; minors: string[]; constraints: Constraints; completed: Course[]; semesters: Semester[];
} = {
  majors: ["computer-science-bs"], minors: [],
  constraints: { start_term: "Fall 2026", use_summers: true, max_credits: 16 },
  completed: [
    course("CS 18000", "Problem Solving and Object-Oriented Programming", 4),
    course("MA 16100", "Plane Analytic Geometry and Calculus I", 5),
  ],
  semesters: [
    { term: "Fall 2026", courses: [
      course("CS 18200", "Foundations of Computer Science", 3),
      course("CS 24000", "Programming in C", 3),
      course("CS 25100", "Data Structures and Algorithms", 3),
    ] },
    { term: "Spring 2027", courses: [course("CS 25000", "Computer Architecture", 4)] },
    { term: "Summer 2027", courses: [
      course("MA 16200", "Plane Analytic Geometry and Calculus II", 5),
      { uid: "elective", slot: true, slotKind: "open", label: "Open elective", credits: 3 },
    ] },
    { term: "Fall 2027", courses: [course("CS 25200", "Systems Programming", 4)] },
    { term: "Spring 2028", courses: [course("CS 35400", "Operating Systems", 3)] },
  ],
};
