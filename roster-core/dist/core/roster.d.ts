/**
 * Roster Core
 *
 * Main roster building logic: buildUnit, buildVsUnit, catalogue tree management.
 */
import type { CatalogueIndex, CatalogueUnit, BuildContext } from '../types';
/**
 * Build a unit from a roster pick
 */
export declare function buildUnit(entryId: string, index: CatalogueIndex, models?: number, choices?: Readonly<Record<string, string>>, context?: BuildContext): CatalogueUnit | null;
//# sourceMappingURL=roster.d.ts.map