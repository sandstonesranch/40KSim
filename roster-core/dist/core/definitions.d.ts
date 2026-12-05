/**
 * Definitions Utilities
 *
 * Catalogue definition lookups, resolution, and constraints.
 * Pure functions for working with the definition tree.
 */
import type { CatalogueIndex, Definition } from '../types';
/**
 * Option shape for definition children
 */
export interface Option {
    definition: Definition;
    id: string;
}
/**
 * Resolve a definition to its final form (following redirects/aliases)
 */
export declare function resolve(definition: Definition, index: CatalogueIndex): Definition;
/**
 * Get definition and its resolved target
 */
export declare function definitionAndTarget(definition: Definition, index: CatalogueIndex): {
    definition: Definition;
    target: Definition;
};
/**
 * Get all children of a definition
 */
export declare function childrenOf(definition: Definition, index: CatalogueIndex): Option[];
/**
 * Get the scale factor for a definition (how many models it represents)
 */
export declare function scaleOf(childDef: Definition, parentDef: Definition, index: CatalogueIndex, carriers: number): number;
/**
 * Get maximum count of a definition
 */
export declare function maximumCount(definition: Definition, index: CatalogueIndex, context?: {
    roster?: readonly any[];
    mustering?: string;
}): number | null;
export declare const UNBOUNDED = -1;
/**
 * Get maximum count at a specific path in a selection
 */
export declare function maximumCountAt(selection: any, path: readonly string[], definition: Definition, index: CatalogueIndex, context?: any): number | null;
/**
 * Get required count (minimum) of a definition
 */
export declare function requiredCount(definition: Definition, index: CatalogueIndex, context?: {
    roster?: readonly any[];
    mustering?: string;
    primaryCatalogueId?: string;
}): number;
/**
 * Get points cost of a definition
 */
export declare function pointsOf(definition: Definition, index: CatalogueIndex): number;
/**
 * Check if a definition has dynamic selection limit
 */
export declare function hasDynamicSelectionLimit(definition: Definition): boolean;
/**
 * Check if a definition has mutable minimum
 */
export declare function hasMutableMinimum(definition: Definition): boolean;
/**
 * Get exclusive sets (mutually exclusive choices) from a definition
 */
export declare function exclusiveSets(definitionAndTarget: {
    definition: Definition;
    target: Definition;
}): string[][];
/**
 * Get closed-by relationships (choice A closes choice B)
 */
export declare function closedBy(definition: Definition, index: CatalogueIndex): string[];
/**
 * Check if a choice is a unit composition choice (model count options)
 */
export declare function isUnitCompositionChoice(choice: {
    name: string;
    options: readonly {
        name?: string;
    }[];
}): boolean;
/**
 * Get option by ID from a definition's children
 */
export declare function getOption(definition: Definition, optionId: string, index: CatalogueIndex): Definition | undefined;
/**
 * Get all options for a choice group
 */
export declare function getOptions(definition: Definition, index: CatalogueIndex): Definition[];
/**
 * Check if an option brings its own models (composition option)
 */
export declare function bundlesModels(option: Definition, index: CatalogueIndex): boolean;
/**
 * Get the model count for a composition option
 */
export declare function getModelCount(option: Definition, index: CatalogueIndex): number;
/**
 * Check if a definition is a Warlord toggle
 */
export declare function isWarlordToggle(definition: Definition): boolean;
/**
 * Get keywords for a definition
 */
export declare function keywordsOf(definition: Definition): readonly string[];
/**
 * Get model bounds for a unit (min/max models)
 */
export declare function modelBounds(selection: any, index: CatalogueIndex, context?: any): {
    min: number;
    max: number;
};
/**
 * Get model counts at each path
 */
export declare function modelCounts(selection: any, index: CatalogueIndex): Map<string, number>;
/**
 * Check if a definition is resizable (can have model count changed)
 */
export declare function isResizable(definition: Definition, index: CatalogueIndex): boolean;
/**
 * Get selection count bounds at a path
 */
export declare function selectionCountBoundsAt(selection: any, path: readonly string[], index: CatalogueIndex, context?: any): {
    minimum?: number;
    maximum?: number;
} | null;
//# sourceMappingURL=definitions.d.ts.map