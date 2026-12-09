/**
 * Roster Legality
 *
 * Validates roster against points limits, detachment rules, and other constraints.
 */
/**
 * Check all legality problems for a priced roster
 */
export function rosterProblems(priced, roster) {
    const budget = pointsBudgetOf(roster);
    const overLimit = priced.points > budget && enforces(roster.waivedRules, 'points-limit');
    return [
        ...(overLimit ? [{ kind: 'over-limit', message: `roster has ${priced.points} points, over its ${budget}-point limit` }] : []),
        ...[priced.detachmentError, ...priced.errors.map(e => `${e.entryName}: ${e.message}`)]
            .filter((m) => Boolean(m))
            .map(message => ({ kind: 'not-legal', message })),
    ];
}
/**
 * Get the single most important legality problem (for battle/sealed event/library)
 */
export function rosterUseProblem(priced, roster) {
    return rosterProblems(priced, roster)[0] ?? null;
}
/**
 * Get the error message string for the primary problem
 */
export function rosterUseError(priced, roster) {
    return rosterUseProblem(priced, roster)?.message ?? null;
}
/**
 * Calculate the points budget for a roster allowance
 */
export function pointsBudgetOf(roster) {
    return roster.pointsBudget ?? roster.limit;
}
/**
 * Check if a waived rule enforces a particular constraint
 */
export function enforces(waivedRules, ruleId) {
    return !waivedRules?.includes(ruleId);
}
/**
 * Validate detachment composition
 */
export function validateDetachments(detachmentIds, limit, waivedRules) {
    const errors = [];
    // Max 3 detachments for Strike Force
    if (detachmentIds.length > 3 && !enforces(waivedRules, 'max-detachments')) {
        errors.push('Cannot have more than 3 detachments');
    }
    // Points budget checks would go here
    return { valid: errors.length === 0, errors };
}
