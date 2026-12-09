/**
 * Unit Choices
 *
 * Extracts all player decisions from a datasheet: wargear, upgrades, model composition,
 * enhancements, attachments, etc.
 * Pure functions for reading choices from the catalogue definition tree.
 */
import type { CatalogueIndex } from '../types';
export interface ChoiceOptions {
    depth?: number;
    roster?: readonly any[];
    primaryCatalogueId?: string;
    mustering?: string;
    warlordElsewhere?: true;
}
export interface UnitChoice {
    key: string;
    name: string;
    chosen: string;
    optional: boolean;
    carried: boolean;
    room: number;
    least?: number;
    multiplePerModel?: true;
    ownSlot?: true;
    addsOnly?: true;
    oneWith?: string[];
    slotLabel?: string;
    replaces?: {
        name: string;
        count: number;
        points: number;
    }[];
    caps?: {
        choices: string[];
        max: number;
        each: number;
        perModels?: number;
    }[];
    joint?: {
        choices: string[];
        max: number;
    }[];
    bundlesModels?: true;
    bundleBySize?: Record<number, string>;
    uniform: boolean;
    options: UnitChoiceOption[];
    owner: {
        id: string;
        name: string;
        profile: string | null;
    } | null;
}
export interface UnitChoiceOption {
    id: string;
    name: string;
    points: number;
    count: number;
    min: number;
    max: number;
    default?: boolean;
    mutableMin?: boolean;
    wholeSquad?: boolean;
    profile?: string | null;
}
export interface UnitToggle {
    key: string;
    name: string;
    selected: boolean;
    required?: true;
}
export declare function unitChoices(entryId: string, selection: any, index: CatalogueIndex, options?: ChoiceOptions): UnitChoice[];
export declare function unitToggles(entryId: string, selection: any, index: CatalogueIndex, options?: ChoiceOptions): UnitToggle[];
//# sourceMappingURL=unitChoices.d.ts.map