/**
 * Battle Types
 * 
 * Core types for battle tracking: detachments, points budgets, force dispositions, rules.
 */

export const POINTS_BUDGET_MIN = 500;
export const POINTS_BUDGET_MAX = 10_000;
export const DETACHMENTS_MAX = 3;
export const ROSTER_NAME_MAX_LENGTH = 100;

export const FORMAT_RULE_IDS = ['points-limit', 'max-detachments', 'detachment-points'] as const;
export const OPTIONAL_RULE_IDS = ['battle-tactics', 'characters', 'fortifications'] as const;

export function pointsBudgetError(limit: number, pointsBudget?: number | null): boolean {
  if (pointsBudget === undefined || pointsBudget === null) return false;
  if (limit <= 500) return pointsBudget !== limit;
  if (limit <= 1000) return pointsBudget < limit || pointsBudget > limit + 50;
  return pointsBudget < limit - 50 || pointsBudget > limit + 100;
}

export function customPointsBudget(limit: number, pointsBudget?: number | null): number | null {
  if (pointsBudget === undefined || pointsBudget === null) return null;
  if (pointsBudget === limit) return null;
  return pointsBudget;
}

export function enforces(waivedRules: readonly string[] | undefined, ruleId: string): boolean {
  return !waivedRules?.includes(ruleId);
}

export function isKotcLimit(limit: number): boolean {
  return limit === 600;
}

export interface DetachmentBudget {
  id: string;
  name: string;
  points: number;
  detachmentPoints: number;
}

/**
 * Calculate total detachment points for a roster
 */
export function totalDetachmentPoints(detachments: readonly DetachmentBudget[]): number {
  return detachments.reduce((sum, d) => sum + d.detachmentPoints, 0);
}

/**
 * Check if detachment combination is valid
 */
export function validateDetachmentCombination(
  detachments: readonly DetachmentBudget[],
  limit: number
): { valid: boolean; errors: string[] } {
  const errors: string[] = [];
  
  if (detachments.length > DETACHMENTS_MAX) {
    errors.push(`Cannot have more than ${DETACHMENTS_MAX} detachments`);
  }
  
  const totalDP = totalDetachmentPoints(detachments);
  const maxDP = limit <= 1000 ? 1 : limit <= 2000 ? 3 : 5;
  
  if (totalDP > maxDP) {
    errors.push(`Total detachment points (${totalDP}) exceeds maximum (${maxDP}) for ${limit}-point game`);
  }
  
  return { valid: errors.length === 0, errors };
}