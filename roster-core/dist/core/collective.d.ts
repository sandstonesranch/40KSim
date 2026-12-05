/**
 * Collective Utilities
 *
 * Scale factors, model ownership, and collective mechanics for units.
 */
import type { CatalogueIndex, Definition } from '../types';
/**
 * Get the scale factor for a child definition within a parent
 */
export declare function scaleOf(childDef: Definition, parentDef: Definition, index: CatalogueIndex, carriers: number): number;
/**
 * Get the carrier model that owns a given path
 */
export declare function modelOwnerOf(trail: readonly string[], index: CatalogueIndex): {
    id: string;
    name: string;
    profile: string | null;
} | null;
/**
 * Get the model profile name from a definition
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
/**
 * Check if a choice is a roster toggle (Warlord, etc.)
 */
export declare function isRosterToggle(name: string): boolean;
//# sourceMappingURL=collective.d.ts.map