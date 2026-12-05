/**
 * Roster Legality
 * 
 * Validates roster against points limits, detachment rules, and other constraints.
 */

import type { RosterAllowance, PricedRosterLegality, RosterProblem } from '../types';

/**
 * Check all legality problems for a priced roster
 */
export function rosterProblems(
  priced: PricedRosterLegality,
  roster: RosterAllowance
): RosterProblem[] {
  const budget = pointsBudgetOf(roster);
  const overLimit = priced.points > budget && enforces(roster.waivedRules, 'points-limit');
  
  return [
    ...(overLimit ? [{ kind: 'over-limit' as const, message: `roster has ${priced.points} points, over its ${budget}-point limit` }] : []),
    ...[priced.detachmentError, ...priced.errors.map(e => `${e.entryName}: ${e.message}`)]
      .filter((m): m is string => Boolean(m))
      .map(message => ({ kind: 'not-legal' as const, message })),
  ];
}

/**
 * Get the single most important legality problem (for battle/sealed event/library)
 */
export function rosterUseProblem(
  priced: PricedRosterLegality,
  roster: RosterAllowance
): RosterProblem | null {
  return rosterProblems(priced, roster)[0] ?? null;
}

/**
 * Get the error message string for the primary problem
 */
export function rosterUseError(
  priced: PricedRosterLegality,
  roster: RosterAllowance
): string | null {
  return rosterUseProblem(priced, roster)?.message ?? null;
}

/**
 * Calculate the points budget for a roster allowance
 */
export function pointsBudgetOf(roster: RosterAllowance): number {
  return roster.pointsBudget ?? roster.limit;
}

/**
 * Check if a waived rule enforces a particular constraint
 */
export function enforces(waivedRules: readonly string[] | undefined, ruleId: string): boolean {
  return !waivedRules?.includes(ruleId);
}

/**
 * Validate detachment composition
 */
export function validateDetachments(
  detachmentIds: readonly string[],
  limit: number,
  waivedRules?: readonly string[]
): { valid: boolean; errors: string[] } {
  const errors: string[] = [];
  
  // Max 3 detachments for Strike Force
  if (detachmentIds.length > 3 && !enforces(waivedRules, 'max-detachments')) {
    errors.push('Cannot have more than 3 detachments');
  }
  
  // Points budget checks would go here
  
  return { valid: errors.length === 0, errors };
}