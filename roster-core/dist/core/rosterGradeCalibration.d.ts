/**
 * Roster Grade Calibration
 *
 * Tournament list calibration data for grading rosters vs meta.
 */
export interface CalibratedSize {
    limit: number;
    lists: 'tournament' | 'drawn';
    since: string;
    until: string;
    faction: string;
    quantiles: Record<string, number[]>;
}
export interface Peers {
    faction: string;
    size: CalibratedSize;
}
export declare const EXPECTED_TOOLS: readonly ["calibration", "quantiles", "peers"];
export declare const PEERS: Peers[];
export declare const CALIBRATED: CalibratedSize[];
export declare function calibratedSize(limit: number): CalibratedSize;
export declare function gradedTargets(limit: number): ({
    key: "horde";
    label: string;
} | {
    key: "elite";
    label: string;
} | {
    key: "vehicle";
    label: string;
} | {
    key: "heavyVehicle";
    label: string;
} | {
    key: "monster";
    label: string;
})[];
export declare const REFERENCE_TARGETS: readonly [{
    readonly key: "horde";
    readonly label: "Clear hordes";
    readonly target: "20 Termagants";
    readonly many: "squads of 20 Termagants";
    readonly copies: 1;
    readonly faction: "tyranids";
    readonly unit: "Termagants";
    readonly models: 20;
}, {
    readonly key: "elite";
    readonly label: "Kill elite infantry";
    readonly target: "a Chaos Terminator Squad";
    readonly many: "Chaos Terminator Squads";
    readonly copies: 3;
    readonly faction: "chaos-space-marines";
    readonly unit: "Chaos Terminator Squad";
    readonly models: 5;
}, {
    readonly key: "vehicle";
    readonly label: "Kill vehicles";
    readonly target: "a Rhino";
    readonly many: "Rhinos";
    readonly copies: 3;
    readonly faction: "space-marines";
    readonly unit: "Rhino";
}, {
    readonly key: "heavyVehicle";
    readonly label: "Kill heavy armour";
    readonly target: "a Leman Russ Battle Tank";
    readonly many: "Leman Russ Battle Tanks";
    readonly copies: 3;
    readonly faction: "astra-militarum";
    readonly unit: "Leman Russ Battle Tank";
}, {
    readonly key: "monster";
    readonly label: "Kill monsters";
    readonly target: "a Carnifex";
    readonly many: "Carnifexes";
    readonly copies: 3;
    readonly faction: "tyranids";
    readonly unit: "Carnifexes";
    readonly models: 1;
}];
export declare const REFERENCE_ATTACKERS: readonly [{
    readonly key: "intercessors";
    readonly label: "10 Intercessors";
    readonly faction: "space-marines";
    readonly unit: "Intercessor Squad";
    readonly models: 10;
}, {
    readonly key: "eradicators";
    readonly label: "3 Eradicators with melta rifles";
    readonly faction: "space-marines";
    readonly unit: "Eradicator Squad with Melta Rifles";
    readonly models: 3;
}];
export declare const SQUAD_OC = 10;
export declare function screenPoints(limit: number): number;
export declare function holds(unit: {
    objectiveControl: number | null;
}): boolean;
export declare function isCheap(unit: {
    points: number;
    objectiveControl: number | null;
}, limit: number): boolean;
export declare function takesHalf(unit: {
    removes: Record<string, number | null>;
}, key: string): boolean;
export declare function deploymentGap(limit: number): number;
export declare function advances(unit: {
    fixedAdvance?: number;
}): number[];
export declare function meanOver(values: readonly number[], chance: (value: number) => number): number;
export declare function byPoints(units: readonly any[], value: (unit: any) => number): number;
export declare function display(percentile: number | null): number | null;
export declare function scaled(percentile: number): number;
export declare function gradeOf(score: number | null): 'A' | 'B' | 'C' | 'D' | null;
export declare function percentileOf(value: number, quantiles: readonly number[]): number;
export declare function twoDice(needed: number): number;
export declare function reachChance(unit: {
    move: number;
    deepStrike: boolean;
    infiltrators: boolean;
    scouts: number;
    chargeBonus: number;
    fixedAdvance?: number;
    advanceAndCharge?: boolean;
}, gap: number): number;
export declare function deploysEarly(unit: {
    deepStrike: boolean;
    infiltrators: boolean;
    scouts: number;
}): boolean;
export declare function colosseumCapped(limit: number, key: string): boolean;
export declare const CATEGORIES: readonly [{
    readonly key: "control";
    readonly label: "Board control";
    readonly metrics: readonly ["presence", "hold", "screens", "generation"];
}, {
    readonly key: "mobility";
    readonly label: "Charge & deployment";
    readonly metrics: readonly ["reach", "deployment"];
}, {
    readonly key: "damage";
    readonly label: "Damage";
    readonly metrics: readonly ["horde", "elite", "vehicle", "heavyVehicle", "monster"];
}, {
    readonly key: "durability";
    readonly label: "Durability";
    readonly metrics: readonly ["survive", "spread"];
}];
export declare const METRIC_LABELS: {
    presence: string;
    hold: string;
    screens: string;
    reach: string;
    deployment: string;
    horde: string;
    elite: string;
    vehicle: string;
    heavyVehicle: string;
    monster: string;
    survive: string;
    spread: string;
    generation: string;
};
export declare const MIN_WINNING_LISTS = 10;
export declare const STAPLE_SHARE = 0.3;
export declare function tournamentComparison(picks: readonly {
    entryId: string;
    name: string;
    points: number;
}[], winning: {
    lists: number;
    units: Readonly<Record<string, number>>;
    cohort: 'detachments' | 'detachment' | 'faction';
}, nameOf: (entryId: string) => string): {
    lists: number;
    cohort: 'detachments' | 'detachment' | 'faction';
    stapleShare: number;
    staples: {
        name: string;
        lists: number;
    }[];
    leftOut: string[];
    unproven: string[];
} | null;
//# sourceMappingURL=rosterGradeCalibration.d.ts.map