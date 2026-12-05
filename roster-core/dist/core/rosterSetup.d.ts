/**
 * Roster Setup
 *
 * Faction selection, battle size, detachments, and disposition setup.
 */
import type { CatalogueIndex } from '../types';
export interface RosterSetup {
    factionId: string;
    subfactionId?: string;
    limit: number;
    detachmentIds: string[];
    dispositionId?: string;
    pointsBudget?: number;
}
export interface FactionInfo {
    id: string;
    name: string;
    subfactions: SubfactionInfo[];
    detachments: DetachmentInfo[];
}
export interface SubfactionInfo {
    id: string;
    name: string;
}
export interface DetachmentInfo {
    id: string;
    name: string;
    points: number;
    detachmentPoints: number;
    rules: string[];
    enhancements: EnhancementInfo[];
}
export interface EnhancementInfo {
    id: string;
    name: string;
    description: string;
    cost: number;
}
/**
 * Get all factions from the catalogue
 */
export declare function getFactions(index: CatalogueIndex): FactionInfo[];
/**
 * Get subfactions for a faction
 */
export declare function getSubfactions(index: CatalogueIndex, factionId: string): SubfactionInfo[];
/**
 * Get available detachments for a faction/subfaction at a points limit
 */
export declare function getDetachments(index: CatalogueIndex, factionId: string, subfactionId: string | undefined, limit: number): DetachmentInfo[];
/**
 * Get force dispositions for a limit
 */
export declare function getDispositions(limit: number): DispositionInfo[];
export interface DispositionInfo {
    id: string;
    name: string;
    description: string;
    deployment: string;
    objectives: string;
}
/**
 * Validate a roster setup
 */
export declare function validateSetup(setup: RosterSetup, index: CatalogueIndex): {
    valid: boolean;
    errors: string[];
};
/**
 * Get default setup for a faction
 */
export declare function getDefaultSetup(factionId: string, limit?: number): RosterSetup;
//# sourceMappingURL=rosterSetup.d.ts.map