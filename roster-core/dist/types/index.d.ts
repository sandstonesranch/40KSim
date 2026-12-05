/**
 * Roster Core Types
 *
 * Clean TypeScript types for Warhammer 40k army roster building.
 * Inspired by Praetorium's data structures, reimplemented for 40Ksim.
 */
export interface CatalogueIndex {
    definitions: Map<string, Definition>;
    getDefinition(id: string): Definition | undefined;
}
export interface Definition {
    id: string;
    name: string;
    type: 'unit' | 'model' | 'upgrade' | 'group' | 'option' | undefined;
    children: string[];
    parent?: string;
    modifiers?: Modifier[];
    characteristics?: Record<string, Characteristic>;
    keywords?: string[];
    points?: number;
    rules?: Rule[];
    profiles?: Profile[];
    wargear?: Wargear[];
    composition?: CompositionOption[];
    enhancements?: Enhancement[];
}
export interface Modifier {
    field: string;
    conditions?: Condition[];
    value: number | string | boolean | string[] | DiceExpression;
}
export interface Condition {
    scope: string;
    field?: string;
    value?: string | number;
}
export interface Characteristic {
    name: string;
    value: number | string;
}
export interface Rule {
    name: string;
    description: string;
    source: string;
}
export interface Profile {
    id: string;
    name: string;
    typeName: string;
    characteristics: Record<string, number | string>;
}
export interface Wargear {
    id: string;
    name: string;
    profiles: Profile[];
    points: number;
    keywords: string[];
}
export interface CompositionOption {
    id: string;
    name: string;
    modelCount: number;
    points: number;
}
export interface Enhancement {
    id: string;
    name: string;
    description: string;
    points: number;
    detachmentId?: string;
}
export interface DiceExpression {
    dice: number;
    sides: 3 | 6;
    bonus: number;
}
export interface RosterPick {
    /** The catalogue entry ID (e.g., "intercessor-squad") */
    entryId: string;
    /** For allied units: which catalogue they come from */
    catalogueId?: string;
    /** Number of models in the unit */
    models?: number;
    /** Choices made: group key -> chosen option ID */
    choices?: Record<string, string>;
    /** Spreads: group key -> { optionId -> count } for squad splitting */
    spreads?: Record<string, Record<string, number>>;
    /** Optional toggles (Warlord, etc.): toggle key -> 0/1 */
    toggles?: Record<string, number>;
    /** Index of unit this one attaches to (leader/bodyguard) */
    attachedTo?: number;
    /** Index of transport this unit embarked in */
    embarkedIn?: number;
    /** Player's nickname for the unit */
    nickname?: string;
    /** Private preparation note */
    note?: string;
    /** Built at choice floor (cheapest options) */
    floor?: true;
    /** VS Data format (for import compatibility) */
    vs?: VsPick;
    /** Translated VS pick (legacy) */
    translatedVs?: VsPick;
    /** Rules version this pick was saved under */
    rulesVersion?: string;
}
export interface VsPick {
    models: Record<string, number>;
    options: Record<string, Record<string, number>>;
    enhancement?: string;
    allegiance?: string;
    warlord?: string;
    carrierGuessed?: {
        item: string;
        kind: string;
    };
}
export interface Selection {
    id: string;
    name: string;
    count?: number;
    selections?: Selection[];
    entryId?: string;
}
export interface UnitSize {
    models: number;
    min: number;
    max: number;
    options?: number[];
    path?: string[];
}
export interface UnitChoice {
    /** Path to the choice group */
    key: string;
    /** Display name */
    name: string;
    /** Currently chosen option ID (empty if nothing taken) */
    chosen: string;
    /** Whether the choice is optional (can be empty) */
    optional: boolean;
    /** Whether this choice hangs off a model that may not be present */
    carried: boolean;
    /** How many selections the group holds at once (1 = either/or, >1 = squad split) */
    room: number;
    /** Minimum selections required across all carriers */
    least?: number;
    /** Each model has multiple slots in this group */
    multiplePerModel?: true;
    /** Options only replace their own wargear (VS Data style) */
    ownSlot?: true;
    /** Option adds wargear on top of what model holds */
    addsOnly?: true;
    /** Other choice keys each model answers only one of with this one */
    oneWith?: string[];
    /** Slot label (e.g., "Sponsons") */
    slotLabel?: string;
    /** What each option replaces (for points calculation) */
    replaces?: {
        name: string;
        count: number;
        points: number;
    }[];
    /** Caps at unit size: { choices[], max, each, perModels? } */
    caps?: {
        choices: string[];
        max: number;
        each: number;
        perModels?: number;
    }[];
    /** Joint limits on named wargear shared with other options */
    joint?: {
        choices: string[];
        max: number;
    }[];
    /** This choice sets the squad size (composition choice) */
    bundlesModels?: true;
    /** For bundle choices: option to hold at each size */
    bundleBySize?: Record<number, string>;
    /** Squad must answer uniformly (all models same) */
    uniform: boolean;
    /** Options available */
    options: UnitChoiceOption[];
    /** Specific model this choice belongs to (sergeant, etc.) */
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
export interface BuiltUnit {
    selection?: Selection;
    size: UnitSize;
    choices: UnitChoice[];
    toggles: UnitToggle[];
    vs?: VsBuiltUnit;
}
export interface CatalogueUnit extends BuiltUnit {
    selection: Selection;
}
export interface VsBuiltUnit {
    size: UnitSize & {
        path: string[];
    };
    options: Record<string, Record<string, number>>;
    enhancement?: string;
    allegiance?: string;
    warlord?: string;
}
export interface RosterAllowance {
    limit: number;
    pointsBudget?: number | null;
    waivedRules?: readonly string[];
}
export interface PricedRosterLegality {
    points: number;
    detachmentError: string | null;
    errors: readonly {
        entryName: string;
        message: string;
    }[];
}
export interface RosterProblem {
    kind: 'over-limit' | 'not-legal';
    message: string;
}
export interface RosterExchange {
    name: string;
    catalogueId: string;
    detachmentIds: readonly string[];
    disposition: string | null;
    borrowedDetachmentId: string | null;
    limit: number;
    pointsBudget?: number | null;
    points: number | null;
    waivedRules: readonly string[];
    optionalRules: readonly string[];
    picks: readonly RosterPick[];
}
export interface CombatInput {
    target: {
        groups: CombatTargetGroup[];
        feelNoPain: number | null;
        psychicFeelNoPain?: number | null;
        mortalFeelNoPain?: number | null;
        damageDivisor?: number;
        damageReduction?: number;
        damage?: number;
        saveReroll?: 'none' | 'ones' | 'failed';
    };
    weapons: CombatWeapon[];
    mortalWounds?: CombatMortalWounds[];
    options: CombatOptions;
}
export interface CombatTargetGroup {
    models: number;
    toughness: number;
    save: number;
    invulnerable: number | null;
    wounds: number;
    feelNoPain: number | null;
    psychicFeelNoPain?: number | null;
    mortalFeelNoPain?: number | null;
    damageDivisor?: number;
    damageReduction?: number;
    damage?: number;
    bodyguard?: boolean;
    character?: boolean;
    unit?: string;
    feelNoPainSources?: {
        unit: string;
        value: number;
    }[];
}
export interface CombatWeapon {
    count: number;
    attacks: DiceExpression;
    skill: number;
    strength: number;
    ap: number;
    damage: DiceExpression;
    damageReroll?: 'ones' | 'any';
    torrent: boolean;
    lethal: boolean;
    sustained: DiceExpression | number;
    devastating: boolean;
    criticalWound: number;
    criticalHit?: number;
    successfulCriticalHit?: number;
    successfulCriticalWound?: number;
    allHitsCritical?: boolean;
    conversion?: 'criticalHit' | 'successfulCriticalHit';
    unmodifiedSix?: 'hit' | 'wound';
    criticalAp?: number;
    ignoreHitModifiers?: boolean;
    ignoreWoundModifiers?: boolean;
    ignoreSkillModifiers?: boolean;
    baseSkill?: number;
    positiveHitModifier?: number;
    positiveWoundModifier?: number;
    hitModifier?: number;
    woundModifier?: number;
    strongerWoundModifier?: number;
    notStrongerWoundModifier?: number;
    doubleStrengthWoundModifier?: number;
    hitReroll?: 'none' | 'ones' | 'failed';
    woundReroll?: 'none' | 'ones' | 'failed';
    twinLinked?: boolean;
    ignoresCover?: boolean;
    indirectFire?: boolean;
    psychic?: boolean;
    blast?: number;
    cleave?: number;
    oneShot?: boolean;
    rapidFire?: DiceExpression | number;
    melta?: DiceExpression | number;
    heavy?: boolean;
    lance?: boolean;
    range?: number;
}
export interface CombatMortalWounds {
    timing: 'before' | 'after';
    rolls: number;
    limit?: number;
    psychic?: boolean;
    outcomes: {
        min: number;
        max: number;
        damage: DiceExpression;
    }[];
}
export interface CombatOptions {
    phase: 'ranged' | 'melee';
    cover: boolean;
    indirectFire: 'direct' | 'unobserved' | 'spotted';
    halfRange: boolean;
    distance?: number;
    heavy: boolean;
    charged: boolean;
    hitModifier: number;
    psychicHitModifier?: number;
    positiveWoundModifier?: number;
    woundModifier: number;
    hitReroll: 'none' | 'ones' | 'failed';
    woundReroll: 'none' | 'ones' | 'failed';
    lethal: boolean;
    commandReroll?: 'attacks' | 'hit' | 'wound' | 'save' | 'damage';
    singleRerolls?: ('hit' | 'wound' | 'damage' | 'save')[];
}
export interface CombatResult {
    kills: number[];
    damage: number[];
    meanKills: number;
    meanDamage: number;
    wipe: number;
    uncappedKills?: number;
    uncappedDamage?: number;
}
export type CombatPhase = 'ranged' | 'melee';
export declare const COMBAT_PHASES: readonly CombatPhase[];
export interface BuildContext {
    floor?: boolean;
    spreads?: Readonly<Record<string, Record<string, number>>>;
    toggles?: Readonly<Record<string, number>>;
    roster?: readonly Selection[];
    primaryCatalogueId?: string;
    mustering?: string;
    depth?: number;
    warlordElsewhere?: true;
}
export interface ChoiceOptions extends BuildContext {
}
/** Option shape for definition children */
export interface Option {
    definition: Definition;
    id: string;
}
/** Grade for roster grading */
export type Grade = 'A' | 'B' | 'C' | 'D';
/** Reference target keys for grading */
export type ReferenceTargetKey = 'horde' | 'elite' | 'vehicle' | 'heavyVehicle' | 'monster';
/** Metric keys for grading */
export type MetricKey = 'presence' | 'hold' | 'screens' | 'generation' | 'reach' | 'deployment' | ReferenceTargetKey | 'survive' | 'spread';
/** Grade row for roster grades */
export interface GradeRow {
    key: MetricKey;
    label: string;
    score: number | null;
    grade: Grade | null;
    detail: string;
    units?: string[];
    notCalculated?: string[];
    notCalculatedEntries?: number[];
}
/** Grade category for roster grades */
export interface GradeCategory {
    key: string;
    label: string;
    score: number | null;
    grade: Grade | null;
    rows: GradeRow[];
}
/** Full roster grades result */
export interface RosterGrades {
    kind: 'coverage';
    weights: GradeWeights;
    score: number | null;
    grade: Grade | null;
    categories: GradeCategory[];
    missing: string[];
    units: GradedUnitJobs[];
    comparedWith: string | null;
    calibration: {
        lists: 'tournament' | 'drawn';
        since: string;
        until: string;
    };
    tournament: TournamentComparison | null;
    disposition?: {
        name: string;
        missionFit: 'not scored';
    };
    notGraded?: {
        entry: number;
        name: string;
    }[];
}
/** Grade weights */
export interface GradeWeights {
    categories: Record<string, number>;
    measures: Partial<Record<MetricKey, number>>;
    overall: string;
}
/** Graded unit for roster grades */
export interface GradedUnit {
    name: string;
    points: number;
    models: number;
    transport?: boolean;
    move: number;
    objectiveControl: number | null;
    deepStrike: boolean;
    infiltrators: boolean;
    scouts: number;
    chargeBonus: number;
    removes: Partial<Record<ReferenceTargetKey, number | null>>;
    shooting?: Partial<Record<ReferenceTargetKey, number | null>>;
    fixedAdvance?: number;
    advanceAndCharge?: boolean;
    without?: {
        name: string;
        removes: Partial<Record<ReferenceTargetKey, number | null>>;
        volleyLoss?: number | null;
    }[];
    volleyLoss: number | null;
    unitGeneration?: UnitGeneration[];
    movementTools?: string[];
    rules?: CombatRuleRecord;
    entries?: GradedEntry[];
    wargearLeftOut?: WargearLeftOut[];
    moveFrom?: MoveSource;
}
/** Graded unit jobs (what the unit does) */
export interface GradedUnitJobs {
    name: string;
    points: number;
    models: number;
    jobs: string[];
    attached?: AttachedShare[];
    shares?: Partial<Record<ReferenceTargetKey, number | null>>;
    per100Points?: {
        removes: Partial<Record<ReferenceTargetKey, number>>;
        durability: number | null;
    };
    rules?: CombatRuleRecord;
    entries?: GradedEntry[];
    wargearLeftOut?: WargearLeftOut[];
}
/** Attached unit share for grading */
export interface AttachedShare {
    name: string;
    targets: {
        target: string;
        with: number;
        without: number;
    }[];
    volley?: {
        lostWith: number;
        lostWithout: number;
    };
}
/** Graded entry */
export interface GradedEntry {
    entry: number;
    name: string;
    wargear: string[];
    defaultLoadout?: true;
}
/** Wargear left out */
export interface WargearLeftOut {
    wargear: string;
    changes: string[];
}
/** Unit generation */
export interface UnitGeneration {
    unit: string;
    trigger: 'shooting' | 'kill';
    shared: boolean;
}
/** Tournament comparison */
export interface TournamentComparison {
    lists: number;
    cohort: StapleCohort;
    stapleShare: number;
    staples: {
        name: string;
        lists: number;
    }[];
    leftOut: string[];
    unproven: string[];
}
/** Staple cohort */
export type StapleCohort = 'detachments' | 'detachment' | 'faction';
/** Combat rule record */
export interface CombatRuleRecord {
    applied: string[];
    off: string[];
    unsupported: string[];
}
/** Move source for grading */
export interface MoveSource {
    source: string;
    move: number;
    rules: string[];
}
/** Reference targets for grading */
export interface ReferenceTarget {
    key: ReferenceTargetKey;
    label: string;
    target: string;
    many: string;
    copies: number;
    faction: string;
    unit: string;
    models?: number;
}
export declare const REFERENCE_TARGETS: readonly ReferenceTarget[];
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
    removes: Partial<Record<ReferenceTargetKey, number | null>>;
}, key: ReferenceTargetKey): boolean;
export declare function deploymentGap(limit: number): number;
export declare function advances(unit: {
    fixedAdvance?: number;
}): number[];
export declare function meanOver(values: readonly number[], chance: (value: number) => number): number;
export declare function byPoints(units: readonly any[], value: (unit: any) => number): number;
export declare function display(percentile: number | null): number | null;
export declare function scaled(percentile: number): number;
export declare function gradeOf(score: number | null): Grade | null;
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
export declare const CATEGORIES: readonly {
    key: string;
    label: string;
    metrics: readonly MetricKey[];
}[];
export declare const METRIC_LABELS: Record<string, string>;
export declare const MIN_WINNING_LISTS = 10;
export declare const STAPLE_SHARE = 0.3;
export declare function tournamentComparison(picks: readonly {
    entryId: string;
    name: string;
    points: number;
}[], winning: {
    lists: number;
    units: Readonly<Record<string, number>>;
    cohort: StapleCohort;
}, nameOf: (entryId: string) => string): TournamentComparison | null;
//# sourceMappingURL=index.d.ts.map