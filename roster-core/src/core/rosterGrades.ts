/**
 * Roster Grades
 * 
 * Scores rosters 0-100 and grades A-D vs tournament meta.
 * Categories: Board Control, Mobility, Damage, Durability.
 */

import type { 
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
  CombatRuleRecord
} from '../types';
import { REFERENCE_TARGETS, REFERENCE_ATTACKERS, SQUAD_OC, screenPoints, gradedTargets, holds, isCheap, takesHalf, deploymentGap, advances, meanOver, byPoints, display, scaled, gradeOf, percentileOf, twoDice, reachChance, deploysEarly } from './rosterGradeCalibration';

const MIN_WINNING_LISTS = 10;
const STAPLE_SHARE = 0.3;

export type { 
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
  CombatRuleRecord
};

export { 
  MIN_WINNING_LISTS, 
  STAPLE_SHARE,
  REFERENCE_TARGETS,
  REFERENCE_ATTACKERS,
  SQUAD_OC,
  screenPoints,
  gradedTargets,
  holds,
  isCheap,
  takesHalf,
  deploymentGap,
  advances,
  meanOver,
  byPoints,
  display,
  scaled,
  gradeOf,
  percentileOf,
  twoDice,
  reachChance,
  deploysEarly
};

/**
 * Calculate roster grades from graded units
 */
export function gradeRoster(
  units: readonly GradedUnit[],
  limit: number,
  calibration: any,
  winningLists?: { lists: number; units: Record<string, number>; cohort: StapleCohort },
  nameOf: (entryId: string) => string = () => ''
): RosterGrades {
  const measures = gradeMeasures(units, limit);
  const categories = gradeCategories(measures, calibration, limit);
  
  const categoryScores = CATEGORIES.map(cat => cat.metrics.map(m => measures[m]?.score).filter(s => s !== null));
  const categoryMeans = categoryScores.map(scores => scores.length ? scores.reduce((a, b) => a + b!, 0) / scores.length : null);
  
  const overallScore = categoryMeans.filter(s => s !== null).length 
    ? categoryMeans.filter(s => s !== null).reduce((a, b) => a + b!, 0) / categoryMeans.filter(s => s !== null).length
    : null;
  
  const missing = REFERENCE_TARGETS
    .filter(t => gradedTargets(limit).some(gt => gt.key === t.key))
    .filter(t => !units.some(u => takesHalf(u, t.key)))
    .map(t => t.label);
  
  const unitsWithJobs = gradeUnitJobs(units, limit, measures);
  
  const tournament = winningLists ? tournamentComparison(
    unitsWithJobs.map(u => ({ entryId: u.name, name: u.name, points: u.points })),
    winningLists,
    nameOf
  ) : null;
  
  return {
    kind: 'coverage',
    weights: { categories: {}, measures: {}, overall: 'equal' },
    score: overallScore,
    grade: gradeOf(overallScore),
    categories,
    missing,
    units: unitsWithJobs,
    comparedWith: calibration.lists === 'tournament' ? calibration.faction : null,
    calibration: { lists: calibration.lists, since: calibration.since, until: calibration.until },
    tournament,
    disposition: { name: '', missionFit: 'not scored' },
  };
}

function gradeMeasures(units: readonly GradedUnit[], limit: number) {
  const gap = deploymentGap(limit);
  const measured = units.filter(u => u.volleyLoss !== null);
  const total = units.reduce((sum, u) => sum + u.points, 0);
  const [first = 0, second = 0] = units.map(u => u.points).sort((a, b) => b - a);
  
  const damageMetrics = Object.fromEntries(
    gradedTargets(limit).map(target => [
      target.key,
      { score: units.length ? byPoints(units, u => (u.removes[target.key] ?? 0) / 1) : null }
    ])
  );
  
  return {
    presence: { score: units.length },
    hold: { score: units.some(u => u.objectiveControl !== null) ? units.filter(holds).length : null },
    screens: { score: units.filter(u => isCheap(u, limit)).length },
    reach: { score: byPoints(units, u => reachChance(u, gap)) },
    deployment: { score: byPoints(units, u => deploysEarly(u) ? 1 : 0) },
    ...damageMetrics,
    survive: { score: units.length ? byPoints(measured, u => 1 - (u.volleyLoss ?? 0) / u.models) : null },
    spread: { score: null },
    generation: { score: null },
  } as any;
}

function gradeCategories(measures: any, calibration: any, limit: number): GradeCategory[] {
  return CATEGORIES.map(cat => {
    const rows: GradeRow[] = cat.metrics.map(key => {
      const score = measures[key]?.score;
      return {
        key,
        label: METRIC_LABELS[key] ?? key,
        score: score !== undefined ? score : null,
        grade: gradeOf(score),
        detail: '',
        units: [],
        notCalculated: [],
        notCalculatedEntries: [],
      };
    });
    const catScore = rows.filter(r => r.score !== null).length
      ? rows.filter(r => r.score !== null).reduce((a, b) => a + b.score!, 0) / rows.filter(r => r.score !== null).length
      : null;
    return {
      key: cat.key,
      label: cat.label,
      score: catScore,
      grade: gradeOf(catScore),
      rows,
    };
  });
}

function gradeUnitJobs(units: readonly GradedUnit[], limit: number, measures: any): GradedUnitJobs[] {
  return units.map(u => ({
    name: u.name,
    points: u.points,
    models: u.models,
    jobs: [],
    shares: {},
    per100Points: { removes: {}, durability: null },
    rules: u.rules,
    entries: u.entries,
    wargearLeftOut: u.wargearLeftOut,
  }));
}

const METRIC_LABELS: Record<string, string> = {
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

const CATEGORIES: readonly { key: string; label: string; metrics: readonly MetricKey[] }[] = [
  { key: 'control', label: 'Board control', metrics: ['presence', 'hold', 'screens', 'generation'] },
  { key: 'mobility', label: 'Charge & deployment', metrics: ['reach', 'deployment'] },
  { key: 'damage', label: 'Damage', metrics: ['horde', 'elite', 'vehicle', 'heavyVehicle', 'monster'] },
  { key: 'durability', label: 'Durability', metrics: ['survive', 'spread'] },
];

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