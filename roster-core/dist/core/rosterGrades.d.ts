/**
 * Roster Grades
 *
 * Scores rosters 0-100 and grades A-D vs tournament meta.
 * Categories: Board Control, Mobility, Damage, Durability.
 */
import type { Grade, ReferenceTargetKey, MetricKey, GradeRow, GradeCategory, RosterGrades, GradeWeights, GradedUnit, GradedUnitJobs, UnitGeneration, WargearLeftOut, TournamentComparison, StapleCohort, CombatRuleRecord } from '../types';
import { REFERENCE_TARGETS, REFERENCE_ATTACKERS, SQUAD_OC, screenPoints, gradedTargets, holds, isCheap, takesHalf, deploymentGap, advances, meanOver, byPoints, display, scaled, gradeOf, percentileOf, twoDice, reachChance, deploysEarly } from './rosterGradeCalibration';
declare const MIN_WINNING_LISTS = 10;
declare const STAPLE_SHARE = 0.3;
export type { Grade, ReferenceTargetKey, MetricKey, GradeRow, GradeCategory, RosterGrades, GradeWeights, GradedUnit, GradedUnitJobs, UnitGeneration, WargearLeftOut, TournamentComparison, StapleCohort, CombatRuleRecord };
export { MIN_WINNING_LISTS, STAPLE_SHARE, REFERENCE_TARGETS, REFERENCE_ATTACKERS, SQUAD_OC, screenPoints, gradedTargets, holds, isCheap, takesHalf, deploymentGap, advances, meanOver, byPoints, display, scaled, gradeOf, percentileOf, twoDice, reachChance, deploysEarly };
/**
 * Calculate roster grades from graded units
 */
export declare function gradeRoster(units: readonly GradedUnit[], limit: number, calibration: any, winningLists?: {
    lists: number;
    units: Record<string, number>;
    cohort: StapleCohort;
}, nameOf?: (entryId: string) => string): RosterGrades;
export declare function tournamentComparison(picks: readonly {
    entryId: string;
    name: string;
    points: number;
}[], winning: {
    lists: number;
    units: Readonly<Record<string, number>>;
    cohort: StapleCohort;
}, nameOf: (entryId: string) => string): TournamentComparison | null;
//# sourceMappingURL=rosterGrades.d.ts.map