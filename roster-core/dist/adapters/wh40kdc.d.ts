/**
 * WH40KDC Adapter
 *
 * Maps wh40kdc (Warhammer 40k Data Catalogue) data to roster-core types.
 * This allows using the community-maintained WH40K data with our roster builder.
 */
import type { CatalogueIndex, Selection, BuildContext, CombatInput, CombatOptions } from '../types';
export interface WH40KDCatalogue {
    factions: WH40KDFaction[];
    rules: WH40KDRule[];
    detachments: WH40KDDetachment[];
    enhancements: WH40KDEnhancement[];
    stratagems: WH40KDStratagem[];
}
export interface WH40KDFaction {
    id: string;
    name: string;
    subfactions: WH40KDSubfaction[];
    units: WH40KDUnit[];
}
export interface WH40KDSubfaction {
    id: string;
    name: string;
    units: WH40KDUnit[];
}
export interface WH40KDUnit {
    id: string;
    name: string;
    points: number;
    models: number;
    minModels: number;
    maxModels: number;
    keywords: string[];
    profiles: WH40KDProfile[];
    wargear: WH40KDWargear[];
    abilities: WH40KDAbility[];
    composition?: WH40KDComposition;
    transport?: WH40KDTransport;
    leader?: WH40KDLeader;
    bodyguard?: WH40KDBodyguard;
}
export interface WH40KDProfile {
    id: string;
    name: string;
    type: 'model' | 'weapon' | 'ability';
    characteristics: Record<string, number | string>;
}
export interface WH40KDWargear {
    id: string;
    name: string;
    points: number;
    profiles: WH40KDProfile[];
    options?: WH40KDWargearOption[];
}
export interface WH40KDWargearOption {
    id: string;
    name: string;
    points: number;
    replaces?: string;
}
export interface WH40KDAbility {
    id: string;
    name: string;
    description: string;
}
export interface WH40KDComposition {
    options: WH40KDCompositionOption[];
}
export interface WH40KDCompositionOption {
    id: string;
    name: string;
    modelCount: number;
    points: number;
}
export interface WH40KDTransport {
    capacity: number;
    keywords: string[];
}
export interface WH40KDLeader {
    unitId: string;
    keywords: string[];
}
export interface WH40KDBodyguard {
    unitId: string;
    keywords: string[];
}
export interface WH40KDRule {
    id: string;
    name: string;
    description: string;
}
export interface WH40KDDetachment {
    id: string;
    name: string;
    points: number;
    detachmentPoints: number;
    rules: string[];
    enhancements: string[];
}
export interface WH40KDEnhancement {
    id: string;
    name: string;
    description: string;
    cost: number;
    detachmentId: string;
}
export interface WH40KDStratagem {
    id: string;
    name: string;
    description: string;
    cost: number;
    detachmentId?: string;
}
/**
 * Convert wh40kdc catalogue to roster-core CatalogueIndex
 */
export declare function createCatalogueIndex(wh40kdc: WH40KDCatalogue): CatalogueIndex;
/**
 * Build a CombatInput from a wh40kdc unit for the simulator
 */
export declare function buildCombatInput(unit: WH40KDUnit, options: CombatOptions, target: CombatInput['target']): CombatInput;
/**
 * Create a default BuildContext from wh40kdc data
 */
export declare function createBuildContext(wh40kdc: WH40KDCatalogue, roster?: Selection[]): BuildContext;
//# sourceMappingURL=wh40kdc.d.ts.map