import type { MoveOption, PrereqCheck } from "./types";

export const needsReview = (check: PrereqCheck) =>
  check.status === "placement_assumed" || Boolean(check.warnings?.length);

export function timingIssue(check: PrereqCheck) {
  if (check.status === "missing_catalog" || check.status === "catalog_not_ok") return "Catalog data unavailable";
  if (check.status === "unparsed") return "Rule could not be read";
  const missing = check.missing_best_alternative;
  if (!missing?.length) return "Prerequisite timing conflict";
  const prefix = check.expression?.includes(" OR ") ? "One option needs " : "Needs ";
  return prefix + missing.join(" and ");
}

/** Used for both the comparison dialog and Strict drag-and-drop. */
export function moveConflict(option: MoveOption): string | undefined {
  if (option.duplicate) return option.check.code + " is already in this term";
  if (!option.check.ok) return timingIssue(option.check);
  if (option.blocked.length) {
    const verb = option.blocked.some((b) => b.already_blocked) ? "Adds conflicts for " : "Would block ";
    return verb + option.blocked.map(({ check }) => check.code).join(", ");
  }
  if (option.credits > option.cap) return "Over the " + option.cap + "-credit limit";
}
