/**
 * Unit Spread
 *
 * Handles squad splitting: "8 gauss blasters, 2 tesla carbines" — distributing
 * model counts across options within a choice group.
 */
import type { CatalogueIndex, Definition } from '../types';
/**
 * Apply a spread (model counts per option) to a selection at a path
 */
export declare function withUnitSpread(selection: any, key: string, counts: Record<string, number>, index: CatalogueIndex, context?: any): any;
/**
 * Calculate effective model count at a path considering spreads
 */
export declare function effectiveCount(selection: any, path: readonly string[], definition: Definition, index: CatalogueIndex, context?: any): number;
/**
 * Get the spread options for a choice group
 */
export declare function getSpreadOptions(selection: any, key: string, index: CatalogueIndex): Record<string, number>;
/**
 * Validate a spread against choice constraints
 */
export declare function validateSpread(selection: any, key: string, index: CatalogueIndex, context?: any): {
    valid: boolean;
    errors: string[];
};
//# sourceMappingURL=unitSpread.d.ts.map