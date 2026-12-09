/**
 * Roster Core Types
 * 
 * Clean TypeScript types for Warhammer 40k army roster building.
 * Inspired by Praetorium's data structures, reimplemented for 40Ksim.
 */

// ============================================================================
// CATALOGUE TYPES (minimal interface for our algorithms)
// ============================================================================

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

// ============================================================================
// ROSTER TYPES (what gets saved)
// ============================================================================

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
  carrierGuessed?: { item: string; kind: string };
}

// ============================================================================
// BUILT UNIT TYPES (runtime, with full selection tree)
// ============================================================================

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
  replaces?: { name: string; count: number; points: number }[];
  /** Caps at unit size: { choices[], max, each, perModels? } */
  caps?: { choices: string[]; max: number; each: number; perModels?: number }[];
  /** Joint limits on named wargear shared with other options */
  joint?: { choices: string[]; max: number }[];
  /** This choice sets the squad size (composition choice) */
  bundlesModels?: true;
  /** For bundle choices: option to hold at each size */
  bundleBySize?: Record<number, string>;
  /** Squad must answer uniformly (all models same) */
  uniform: boolean;
  /** Options available */
  options: UnitChoiceOption[];
  /** Specific model this choice belongs to (sergeant, etc.) */
  owner: { id: string; name: string; profile: string | null } | null;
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
  size: UnitSize & { path: string[] };
  options: Record<string, Record<string, number>>;
  enhancement?: string;
  allegiance?: string;
  warlord?: string;
}

// ============================================================================
// VALIDATION TYPES
// ============================================================================

export interface RosterAllowance {
  limit: number;
  pointsBudget?: number | null;
  waivedRules?: readonly string[];
}

export interface PricedRosterLegality {
  points: number;
  detachmentError: string | null;
  errors: readonly { entryName: string; message: string }[];
}

export interface RosterProblem {
  kind: 'over-limit' | 'not-legal';
  message: string;
}

// ============================================================================
// EXCHANGE TYPES (import/export)
// ============================================================================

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

// ============================================================================
// COMBAT TYPES (for simulator integration)
// ============================================================================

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
  feelNoPainSources?: { unit: string; value: number }[];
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
  outcomes: { min: number; max: number; damage: DiceExpression }[];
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

// ============================================================================
// UTILITY TYPES
// ============================================================================

export type CombatPhase = 'ranged' | 'melee';

export const COMBAT_PHASES: readonly CombatPhase[] = ['ranged', 'melee'] as const;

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
  // Extended options for choice generation
}

// ============================================================================
// MISSING TYPES (referenced by other modules)
// ============================================================================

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
  calibration: { lists: 'tournament' | 'drawn'; since: string; until: string };
  tournament: TournamentComparison | null;
  disposition?: { name: string; missionFit: 'not scored' };
  notGraded?: { entry: number; name: string }[];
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
  without?: { name: string; removes: Partial<Record<ReferenceTargetKey, number | null>>; volleyLoss?: number | null }[];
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
  per100Points?: { removes: Partial<Record<ReferenceTargetKey, number>>; durability: number | null };
  rules?: CombatRuleRecord;
  entries?: GradedEntry[];
  wargearLeftOut?: WargearLeftOut[];
}

/** Attached unit share for grading */
export interface AttachedShare {
  name: string;
  targets: { target: string; with: number; without: number }[];
  volley?: { lostWith: number; lostWithout: number };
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
  staples: { name: string; lists: number }[];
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

export const REFERENCE_TARGETS: readonly ReferenceTarget[] = [
  { key: 'horde', label: 'Clear hordes', target: '20 Termagants', many: 'squads of 20 Termagants', copies: 1, faction: 'tyranids', unit: 'Termagants', models: 20 },
  { key: 'elite', label: 'Kill elite infantry', target: 'a Chaos Terminator Squad', many: 'Chaos Terminator Squads', copies: 3, faction: 'chaos-space-marines', unit: 'Chaos Terminator Squad', models: 5 },
  { key: 'vehicle', label: 'Kill vehicles', target: 'a Rhino', many: 'Rhinos', copies: 3, faction: 'space-marines', unit: 'Rhino' },
  { key: 'heavyVehicle', label: 'Kill heavy armour', target: 'a Leman Russ Battle Tank', many: 'Leman Russ Battle Tanks', copies: 3, faction: 'astra-militarum', unit: 'Leman Russ Battle Tank' },
  { key: 'monster', label: 'Kill monsters', target: 'a Carnifex', many: 'Carnifexes', copies: 3, faction: 'tyranids', unit: 'Carnifexes', models: 1 },
];

export const REFERENCE_ATTACKERS = [
  { key: 'intercessors', label: '10 Intercessors', faction: 'space-marines', unit: 'Intercessor Squad', models: 10 },
  { key: 'eradicators', label: '3 Eradicators with melta rifles', faction: 'space-marines', unit: 'Eradicator Squad with Melta Rifles', models: 3 },
] as const;

export const SQUAD_OC = 10;

export function screenPoints(limit: number): number {
  return Math.floor(limit * 0.05);
}

export function holds(unit: { objectiveControl: number | null }): boolean {
  return unit.objectiveControl !== null && unit.objectiveControl >= SQUAD_OC;
}

export function isCheap(unit: { points: number; objectiveControl: number | null }, limit: number): boolean {
  return unit.points > 0 && unit.points <= screenPoints(limit);
}

export function takesHalf(unit: { removes: Partial<Record<ReferenceTargetKey, number | null>> }, key: ReferenceTargetKey): boolean {
  return (unit.removes[key] ?? 0) >= 0.5;
}

export function deploymentGap(limit: number): number {
  return limit === 600 ? 20 : 24;
}

export function advances(unit: { fixedAdvance?: number }): number[] {
  return unit.fixedAdvance ? [unit.fixedAdvance] : [1, 2, 3, 4, 5, 6];
}

export function meanOver(values: readonly number[], chance: (value: number) => number): number {
  return values.reduce((sum, v) => sum + chance(v), 0) / values.length;
}

export function byPoints(units: readonly any[], value: (unit: any) => number): number {
  const total = units.reduce((sum, u) => sum + u.points, 0);
  return total ? units.reduce((sum, u) => sum + u.points * value(u), 0) / total : 0;
}

export function display(percentile: number | null): number | null {
  return percentile === null ? null : Math.round(scaled(percentile));
}

export function scaled(percentile: number): number {
  return piecewise(percentile, [
    [0, 0],
    [10, 40],
    [50, 70],
    [90, 90],
    [100, 100],
  ]);
}

export function gradeOf(score: number | null): Grade | null {
  return score === null ? null : score >= 85 ? 'A' : score >= 65 ? 'B' : score >= 40 ? 'C' : 'D';
}

function piecewise(value: number, points: readonly (readonly [number, number])[]): number {
  const at = Math.min(Math.max(value, points[0][0]), points[points.length - 1][0]);
  const after = Math.max(1, points.findIndex(([x]) => x >= at));
  const [x0, y0] = points[after - 1];
  const [x1, y1] = points[after];
  return y0 + ((at - x0) / (x1 - x0)) * (y1 - y0);
}

export function percentileOf(value: number, quantiles: readonly number[]): number {
  const step = 100 / (quantiles.length - 1);
  const first = quantiles.findIndex(q => q >= value);
  if (first === -1) return 100;
  if (quantiles[first] === value) {
    let last = first;
    for (let i = first + 1; i < quantiles.length; i++) {
      if (quantiles[i] === value) last = i;
    }
    return ((first + last) / 2) * step;
  }
  if (first === 0) return 0;
  const below = quantiles[first - 1]!;
  return (first - 1 + (value - below) / (quantiles[first]! - below)) * step;
}

export function twoDice(needed: number): number {
  if (needed <= 2) return 1;
  let ways = 0;
  for (let a = 1; a <= 6; a++) for (let b = 1; b <= 6; b++) if (a + b >= needed) ways++;
  return ways / 36;
}

export function reachChance(
  unit: { move: number; deepStrike: boolean; infiltrators: boolean; scouts: number; chargeBonus: number; fixedAdvance?: number; advanceAndCharge?: boolean },
  gap: number
): number {
  const start = Math.min(gap - unit.scouts, unit.infiltrators ? 9 : gap) - unit.chargeBonus;
  
  const charge = (moved: number) => 
    unit.advanceAndCharge 
      ? meanOver(advances(unit), advance => twoDice(start - moved - advance))
      : twoDice(start - moved);
  
  const firstRound = charge(unit.move);
  const secondRound = meanOver(advances(unit), advance => charge(2 * unit.move + advance));
  const walking = Math.max(firstRound, secondRound);
  
  return unit.deepStrike ? Math.max(walking, twoDice(9 - unit.chargeBonus)) : walking;
}

export function deploysEarly(unit: { deepStrike: boolean; infiltrators: boolean; scouts: number }): boolean {
  return unit.deepStrike || unit.infiltrators || unit.scouts > 0;
}

export function colosseumCapped(limit: number, key: string): boolean {
  return limit === 600 && key === 'heavyVehicle';
}

export const CATEGORIES: readonly { key: string; label: string; metrics: readonly MetricKey[] }[] = [
  { key: 'control', label: 'Board control', metrics: ['presence', 'hold', 'screens', 'generation'] },
  { key: 'mobility', label: 'Charge & deployment', metrics: ['reach', 'deployment'] },
  { key: 'damage', label: 'Damage', metrics: ['horde', 'elite', 'vehicle', 'heavyVehicle', 'monster'] },
  { key: 'durability', label: 'Durability', metrics: ['survive', 'spread'] },
];

export const METRIC_LABELS: Record<string, string> = {
  presence: 'Unit count',
  hold: 'Hold objectives',
  screens: 'Screens and actions',
  reach: 'Charge reach',
  deployment: 'Early deployment',
  horde: 'Clear hordes',
  elite: 'Kill elite infantry',
  vehicle: 'Kill vehicles',
  heavyVehicle: 'Kill heavy armour',
  monster: 'Kill monsters',
  survive: 'Survive shooting',
  spread: 'Damage spread',
  generation: 'Unit generation',
};

export const MIN_WINNING_LISTS = 10;
export const STAPLE_SHARE = 0.3;

export function tournamentComparison(
  picks: readonly { entryId: string; name: string; points: number }[],
  winning: { lists: number; units: Readonly<Record<string, number>>; cohort: StapleCohort },
  nameOf: (entryId: string) => string
): TournamentComparison | null {
  if (winning.lists < MIN_WINNING_LISTS) return null;
  
  const staples = Object.entries(winning.units)
    .filter(([, count]) => count / winning.lists >= STAPLE_SHARE)
    .map(([entryId, lists]) => ({ entryId, name: nameOf(entryId), lists }))
    .sort((a, b) => b.lists - a.lists || a.name.localeCompare(b.name));
  
  const fielded = new Set(picks.map(p => p.entryId));
  const isStaple = new Set(staples.map(s => s.entryId));
  const total = picks.reduce((sum, p) => sum + p.points, 0);
  
  return {
    lists: winning.lists,
    cohort: winning.cohort,
    stapleShare: total ? picks.filter(p => isStaple.has(p.entryId)).reduce((sum, p) => sum + p.points, 0) / total : 0,
    staples: staples.map(({ name, lists }) => ({ name, lists })),
    leftOut: staples.filter(s => !fielded.has(s.entryId)).map(s => s.name),
    unproven: [...new Set(picks.filter(p => !winning.units[p.entryId]).map(p => p.name))],
  };
}
