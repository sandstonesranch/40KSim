/**
 * Selection Utilities
 *
 * Core operations on the Selection tree structure.
 * Pure functions, no dependencies.
 */
import type { Selection } from '../types';
/**
 * Get all selections at a given path
 */
export declare function allAt(selection: Selection, path: readonly string[]): Selection[];
/**
 * Navigate to a node by path
 */
export declare function at(selection: Selection, path: readonly string[]): Selection | undefined;
/**
 * Count models at a path
 */
export declare function countAt(selection: Selection, path: readonly string[]): number;
/**
 * Replace a selection at path with new count
 */
export declare function withCounts(selection: Selection, updates: readonly {
    path: readonly string[];
    count: number;
}[]): Selection;
/**
 * Get selection at path (alias for at)
 */
export declare function selectionAt(selection: Selection, path: readonly string[]): Selection | undefined;
/**
 * Update a selection with a unit choice
 */
export declare function withUnitChoice(selection: Selection, key: string, optionId: string, index: CatalogueIndex, context?: BuildContext): Selection;
/**
 * Update a selection with a unit spread (squad split counts)
 */
export declare function withUnitSpread(selection: Selection, key: string, counts: Record<string, number>, index: CatalogueIndex, context?: BuildContext): Selection;
/**
 * Update model count at a path
 */
export declare function withModelCount(selection: Selection, path: readonly string[], count: number, index: CatalogueIndex): Selection;
import type { CatalogueIndex, Definition, UnitSize, BuildContext } from '../types';
/**
 * Count total models in a selection tree
 */
export declare function modelCountOf(selection: Selection, index: CatalogueIndex): number;
/**
 * Get unit size info from selection
 */
export declare function sizeOf(selection: Selection, index: CatalogueIndex): UnitSize;
/**
 * Find bounded groups (composition choices with fixed sizes)
 */
export declare function boundedGroups(selection: Selection, index: CatalogueIndex): Array<{
    adjust: string[];
    min: number;
    max: number;
    total: number;
}>;
/**
 * Find companion groups that grow with the squad
 */
export declare function companionGroups(groups: ReturnType<typeof boundedGroups>, own: ReturnType<typeof boundedGroups>[0]): ReturnType<typeof boundedGroups>;
/**
 * Get model owner info from path
 */
export declare function modelOwnerOf(trail: readonly string[], index: CatalogueIndex): {
    id: string;
    name: string;
    profile: string | null;
} | null;
/**
 * Get model profile name from definition
 */
export declare function modelProfileOf(definition: Definition, index: CatalogueIndex): string | null;
/**
 * Check if a definition replaces a squadmate
 */
export declare function replacesSquadmate(definition: Definition, siblings: readonly {
    definition: Definition;
    id: string;
}[], index: CatalogueIndex): boolean;
/**
 * Check if a choice is a roster toggle (Warlord, etc.)
 */
export declare function isRosterToggle(name: string): boolean;
/**
 * Get repeated model carrier path
 */
export declare function repeatedModelOn(trail: readonly string[], index: CatalogueIndex): {
    path: readonly string[];
    definition: Definition;
} | null;
/**
 * Get repeated carrier path
 */
export declare function repeatedCarrierOn(path: readonly string[], index: CatalogueIndex): {
    path: readonly string[];
    definition: Definition;
} | null;
//# sourceMappingURL=selection.d.ts.map