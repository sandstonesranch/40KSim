/**
 * Roster Legality
 *
 * Validates roster against points limits, detachment rules, and other constraints.
 */
import type { RosterAllowance, PricedRosterLegality, RosterProblem } from '../types';
/**
 * Check all legality problems for a priced roster
 */
export declare function rosterProblems(priced: PricedRosterLegality, roster: RosterAllowance): RosterProblem[];
/**
 * Get the single most important legality problem (for battle/sealed event/library)
 */
export declare function rosterUseProblem(priced: PricedRosterLegality, roster: RosterAllowance): RosterProblem | null;
/**
 * Get the error message string for the primary problem
 */
export declare function rosterUseError(priced: PricedRosterLegality, roster: RosterAllowance): string | null;
/**
 * Calculate the points budget for a roster allowance
 */
export declare function pointsBudgetOf(roster: RosterAllowance): number;
/**
 * Check if a waived rule enforces a particular constraint
 */
export declare function enforces(waivedRules: readonly string[] | undefined, ruleId: string): boolean;
/**
 * Validate detachment composition
 */
export declare function validateDetachments(detachmentIds: readonly string[], limit: number, waivedRules?: readonly string[]): {
    valid: boolean;
    errors: string[];
};
//# sourceMappingURL=rosterLegality.d.ts.map