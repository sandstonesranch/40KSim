/**
 * Roster Core - Main Entry Point
 *
 * Warhammer 40k army roster building logic.
 * Pure TypeScript, no React dependencies.
 */

// Types
export type {
  CatalogueIndex,
  Definition,
  Modifier,
  Selection,
  UnitSize,
  BuildContext,
  CombatRuleRecord,
  Grade,
  ReferenceTargetKey,
  MetricKey,
  GradeRow,
  GradeCategory,
  RosterGrades,
  GradeWeights,
  GradedUnit,
  GradedUnitJobs,
  UnitGeneration,
  WargearLeftOut,
  TournamentComparison,
  StapleCohort,
  Option,
  ChoiceOptions,
  UnitChoice,
  UnitChoiceOption,
  UnitToggle,
} from './types';

// Re-exports from specific modules to avoid ambiguity
export { MIN_WINNING_LISTS, STAPLE_SHARE } from './core/rosterGrades';
export { REFERENCE_TARGETS, REFERENCE_ATTACKERS } from './core/rosterGradeCalibration';
export { enforces, rosterProblems, rosterUseProblem, rosterUseError, pointsBudgetOf, validateDetachments } from './core/rosterLegality';
export { tournamentComparison } from './core/rosterGrades';
export { gradeRoster } from './core/rosterGrades';

// Core modules
export {
  allAt, at, countAt, selectionAt, withCounts, withModelCount,
  boundedGroups, companionGroups, modelCountOf, sizeOf,
  withUnitChoice, withUnitSpread,
} from './core/selection';
export {
  childrenOf, resolve, getOptions, bundlesModels, getModelCount, keywordsOf,
  isUnitCompositionChoice, pointsOf, requiredCount, maximumCountAt, maximumCount,
  closedBy, exclusiveSets, selectionCountBoundsAt,
} from './core/definitions';
export * from './core/collective';
export * from './core/unitChoices';
export * from './core/unitSize';
export * from './core/unitSpread';
export * from './core/evaluate';
export * from './core/expand';
export * from './core/roster';
export * from './core/rosterExchange';
export * from './core/rosterSetup';
export * from './core/attachedUnits';
export * from './core/battle';
export * from './core/rosterGradeCalibration';

// Adapters
export * from './adapters/wh40kdc';
