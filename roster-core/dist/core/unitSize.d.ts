/**
 * Unit Size
 *
 * Calculates model counts, min/max bounds, and composition paths for units.
 * Handles squad resizing, composition choices, and bounded groups.
 */
import type { CatalogueIndex, UnitSize } from '../types';
/**
 * Calculate the size of a unit from its selection tree
 */
export declare function sizeOf(selection: any, index: CatalogueIndex): UnitSize;
/**
 * Groups that have fixed sizes (composition choices)
 */
export declare function boundedGroups(selection: any, index: CatalogueIndex): Array<{
    adjust: string[];
    min: number;
    max: number;
    total: number;
}>;
/**
 * Find companion groups that grow when the main squad grows
 */
export declare function companionGroups(groups: ReturnType<typeof boundedGroups>, own: ReturnType<typeof boundedGroups>[0]): ReturnType<typeof boundedGroups>;
/**
 * Resize a squad, passing overflow to companions
 */
export declare function withSquadResized(selection: any, squad: readonly string[], change: number, index: CatalogueIndex): any;
/**
 * Grow companion groups when squad has spare capacity
 */
export declare function grownCompanions(selection: any, squad: readonly string[], spare: number, index: CatalogueIndex, context?: any): any;
/**
 * Update model count at a path
 */
export declare function withModelCount(selection: any, path: readonly string[], count: number, index: CatalogueIndex): any;
/**
 * Get fixed composition sizes and bundle key
 */
export declare function fixedComposition(entryId: string, selection: any, index: CatalogueIndex, context?: any): {
    sizes: number[];
    bundleKey: string | null;
};
/**
 * Fit model groups to squad size bounds
 */
export declare function withFittedModelGroups(entryId: string, selection: any, index: CatalogueIndex, context?: any): any;
/**
 * Get composition request for a spread key
 */
export declare function compositionRequest(selection: any, key: string, index: CatalogueIndex): {
    key: string;
    options: Map<string, string>;
} | null;
/**
 * Count total models in a selection tree
 */
export declare function modelCountOf(selection: any, index: CatalogueIndex): number;
//# sourceMappingURL=unitSize.d.ts.map