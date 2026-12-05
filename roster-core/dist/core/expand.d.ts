/**
 * Expand
 *
 * Builds default selections, applies choices, and expands unit compositions.
 */
import type { CatalogueIndex, Selection, BuildContext } from '../types';
/**
 * Create a default selection tree for an entry
 */
export declare function defaultSelection(entryId: string, index: CatalogueIndex, context?: BuildContext): Selection | null;
/**
 * Apply a unit choice to a selection
 */
export declare function withUnitChoice(selection: Selection, key: string, optionId: string, index: CatalogueIndex, context?: BuildContext): Selection;
/**
 * Apply a spread (squad split counts) to a selection
 */
export declare function withUnitSpread(selection: Selection, key: string, counts: Record<string, number>, index: CatalogueIndex, context?: BuildContext): Selection;
/**
 * Apply model count at path
 */
export declare function withModelCount(selection: Selection, path: readonly string[], count: number, index: CatalogueIndex): Selection;
/**
 * Apply model composition (resize to specific model count)
 */
export declare function withModelComposition(entryId: string, selection: Selection, requestedModels: number, chosenKeys: Set<string>, fit: (tree: Selection) => Selection, index: CatalogueIndex, context?: BuildContext): Selection;
/**
 * Refit selection to match constraints
 */
export declare function refit(selection: Selection, index: CatalogueIndex, depth: number, context?: BuildContext): Selection;
/**
 * Settle profile weapon swaps
 */
export declare function settleProfileWeaponSwaps(selection: Selection, index: CatalogueIndex, context?: BuildContext): Selection;
/**
 * Apply choices in dependency order (parent choices first)
 */
export declare function applyChoicesInOrder(selection: Selection, choices: Record<string, string>, index: CatalogueIndex, context?: BuildContext): Selection;
/**
 * Apply spreads in order (model groups first)
 */
export declare function applySpreadsInOrder(selection: Selection, spreads: Record<string, Record<string, number>>, index: CatalogueIndex, context?: BuildContext): Selection;
//# sourceMappingURL=expand.d.ts.map