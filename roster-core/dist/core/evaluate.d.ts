/**
 * Evaluation
 *
 * Validates selections against catalogue constraints: limits, requirements,
 * points budgets, detachment rules, etc.
 */
import type { CatalogueIndex, Definition, Selection } from '../types';
export interface EvaluateOptions {
    primaryCatalogueId?: string;
    mustering?: string;
    roster?: readonly Selection[];
    depth?: number;
    warlordElsewhere?: true;
}
export interface EvaluationError {
    entryId: string;
    message: string;
    limit?: {
        min?: number;
        max?: number;
    };
    severity: 'error' | 'warning';
}
export declare function evaluate(selections: readonly Selection[], index: CatalogueIndex, options?: EvaluateOptions): {
    errors: EvaluationError[];
};
export declare function evaluationErrorsFor(selection: Selection, index: CatalogueIndex, options: EvaluateOptions): EvaluationError[];
export declare function hiddenByRules(definition: Definition, index: CatalogueIndex, options: EvaluateOptions, lineage: readonly Definition[]): boolean;
export declare function hiddenByRulesAt(definition: Definition, selection: Selection, path: readonly string[], index: CatalogueIndex, options: EvaluateOptions): boolean;
export declare function selectionCountBoundsAt(selection: Selection, path: readonly string[], index: CatalogueIndex, options: EvaluateOptions): {
    minimum?: number;
    maximum?: number;
} | null;
//# sourceMappingURL=evaluate.d.ts.map