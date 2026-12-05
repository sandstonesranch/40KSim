/**
 * Battle Types
 *
 * Core types for battle tracking: detachments, points budgets, force dispositions, rules.
 */
export declare const POINTS_BUDGET_MIN = 500;
export declare const POINTS_BUDGET_MAX = 10000;
export declare const DETACHMENTS_MAX = 3;
export declare const ROSTER_NAME_MAX_LENGTH = 100;
export declare const FORMAT_RULE_IDS: readonly ["points-limit", "max-detachments", "detachment-points"];
export declare const OPTIONAL_RULE_IDS: readonly ["battle-tactics", "characters", "fortifications"];
export declare function pointsBudgetError(limit: number, pointsBudget?: number | null): boolean;
export declare function customPointsBudget(limit: number, pointsBudget?: number | null): number | null;
export declare function enforces(waivedRules: readonly string[] | undefined, ruleId: string): boolean;
export declare function isKotcLimit(limit: number): boolean;
export interface DetachmentBudget {
    id: string;
    name: string;
    points: number;
    detachmentPoints: number;
}
/**
 * Calculate total detachment points for a roster
 */
export declare function totalDetachmentPoints(detachments: readonly DetachmentBudget[]): number;
/**
 * Check if detachment combination is valid
 */
export declare function validateDetachmentCombination(detachments: readonly DetachmentBudget[], limit: number): {
    valid: boolean;
    errors: string[];
};
//# sourceMappingURL=battle.d.ts.map