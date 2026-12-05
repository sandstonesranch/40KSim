/**
 * Roster Grade Calibration
 *
 * Tournament list calibration data for grading rosters vs meta.
 */
export const EXPECTED_TOOLS = ['calibration', 'quantiles', 'peers'];
export const PEERS = [];
export const CALIBRATED = [
    // 600pt (King of the Colosseum)
    {
        limit: 600,
        lists: 'drawn',
        since: '2026-01-01',
        until: '2026-12-31',
        faction: 'all',
        quantiles: {},
    },
    // 1000pt (Incursion)
    {
        limit: 1000,
        lists: 'drawn',
        since: '2026-01-01',
        until: '2026-12-31',
        faction: 'all',
        quantiles: {},
    },
    // 2000pt (Strike Force)
    {
        limit: 2000,
        lists: 'tournament',
        since: '2026-01-01',
        until: '2026-12-31',
        faction: 'all',
        quantiles: {},
    },
    // 3000pt (Onslaught)
    {
        limit: 3000,
        lists: 'drawn',
        since: '2026-01-01',
        until: '2026-12-31',
        faction: 'all',
        quantiles: {},
    },
];
export function calibratedSize(limit) {
    const isKotc = limit === 600;
    const sizes = isKotc ? [600] : [1000, 2000, 3000];
    const nearest = sizes.reduce((nearest, size) => Math.abs(size - limit) < Math.abs(nearest - limit) ? size : nearest);
    const calibrated = CALIBRATED.find(c => c.limit === nearest);
    return calibrated ?? CALIBRATED[0];
}
export function gradedTargets(limit) {
    const isKotc = limit === 600;
    const targets = [
        { key: 'horde', label: 'Clear hordes' },
        { key: 'elite', label: 'Kill elite infantry' },
        { key: 'vehicle', label: 'Kill vehicles' },
        { key: 'heavyVehicle', label: 'Kill heavy armour' },
        { key: 'monster', label: 'Kill monsters' },
    ];
    return isKotc ? targets.filter(t => t.key !== 'heavyVehicle') : targets;
}
export const REFERENCE_TARGETS = [
    { key: 'horde', label: 'Clear hordes', target: '20 Termagants', many: 'squads of 20 Termagants', copies: 1, faction: 'tyranids', unit: 'Termagants', models: 20 },
    { key: 'elite', label: 'Kill elite infantry', target: 'a Chaos Terminator Squad', many: 'Chaos Terminator Squads', copies: 3, faction: 'chaos-space-marines', unit: 'Chaos Terminator Squad', models: 5 },
    { key: 'vehicle', label: 'Kill vehicles', target: 'a Rhino', many: 'Rhinos', copies: 3, faction: 'space-marines', unit: 'Rhino' },
    { key: 'heavyVehicle', label: 'Kill heavy armour', target: 'a Leman Russ Battle Tank', many: 'Leman Russ Battle Tanks', copies: 3, faction: 'astra-militarum', unit: 'Leman Russ Battle Tank' },
    { key: 'monster', label: 'Kill monsters', target: 'a Carnifex', many: 'Carnifexes', copies: 3, faction: 'tyranids', unit: 'Carnifexes', models: 1 },
];
export const REFERENCE_ATTACKERS = [
    { key: 'intercessors', label: '10 Intercessors', faction: 'space-marines', unit: 'Intercessor Squad', models: 10 },
    { key: 'eradicators', label: '3 Eradicators with melta rifles', faction: 'space-marines', unit: 'Eradicator Squad with Melta Rifles', models: 3 },
];
export const SQUAD_OC = 10;
export function screenPoints(limit) {
    return Math.floor(limit * 0.05);
}
export function holds(unit) {
    return unit.objectiveControl !== null && unit.objectiveControl >= SQUAD_OC;
}
export function isCheap(unit, limit) {
    return unit.points > 0 && unit.points <= screenPoints(limit);
}
export function takesHalf(unit, key) {
    return (unit.removes[key] ?? 0) >= 0.5;
}
export function deploymentGap(limit) {
    return limit === 600 ? 20 : 24;
}
export function advances(unit) {
    return unit.fixedAdvance ? [unit.fixedAdvance] : [1, 2, 3, 4, 5, 6];
}
export function meanOver(values, chance) {
    return values.reduce((sum, v) => sum + chance(v), 0) / values.length;
}
export function byPoints(units, value) {
    const total = units.reduce((sum, u) => sum + u.points, 0);
    return total ? units.reduce((sum, u) => sum + u.points * value(u), 0) / total : 0;
}
export function display(percentile) {
    return percentile === null ? null : Math.round(scaled(percentile));
}
export function scaled(percentile) {
    return piecewise(percentile, [
        [0, 0],
        [10, 40],
        [50, 70],
        [90, 90],
        [100, 100],
    ]);
}
export function gradeOf(score) {
    return score === null ? null : score >= 85 ? 'A' : score >= 65 ? 'B' : score >= 40 ? 'C' : 'D';
}
function piecewise(value, points) {
    const at = Math.min(Math.max(value, points[0][0]), points[points.length - 1][0]);
    const after = Math.max(1, points.findIndex(([x]) => x >= at));
    const [x0, y0] = points[after - 1];
    const [x1, y1] = points[after];
    return y0 + ((at - x0) / (x1 - x0)) * (y1 - y0);
}
export function percentileOf(value, quantiles) {
    const step = 100 / (quantiles.length - 1);
    const first = quantiles.findIndex(q => q >= value);
    if (first === -1)
        return 100;
    if (quantiles[first] === value) {
        // findLastIndex not available on readonly array, implement manually
        let last = first;
        for (let i = first + 1; i < quantiles.length; i++) {
            if (quantiles[i] === value)
                last = i;
        }
        return ((first + last) / 2) * step;
    }
    if (first === 0)
        return 0;
    const below = quantiles[first - 1];
    return (first - 1 + (value - below) / (quantiles[first] - below)) * step;
}
export function twoDice(needed) {
    if (needed <= 2)
        return 1;
    let ways = 0;
    for (let a = 1; a <= 6; a++)
        for (let b = 1; b <= 6; b++)
            if (a + b >= needed)
                ways++;
    return ways / 36;
}
export function reachChance(unit, gap) {
    const start = Math.min(gap - unit.scouts, unit.infiltrators ? 9 : gap) - unit.chargeBonus;
    const charge = (moved) => unit.advanceAndCharge
        ? meanOver(advances(unit), advance => twoDice(start - moved - advance))
        : twoDice(start - moved);
    const firstRound = charge(unit.move);
    const secondRound = meanOver(advances(unit), advance => charge(2 * unit.move + advance));
    const walking = Math.max(firstRound, secondRound);
    return unit.deepStrike ? Math.max(walking, twoDice(9 - unit.chargeBonus)) : walking;
}
export function deploysEarly(unit) {
    return unit.deepStrike || unit.infiltrators || unit.scouts > 0;
}
export function colosseumCapped(limit, key) {
    return limit === 600 && key === 'heavyVehicle';
}
export const CATEGORIES = [
    { key: 'control', label: 'Board control', metrics: ['presence', 'hold', 'screens', 'generation'] },
    { key: 'mobility', label: 'Charge & deployment', metrics: ['reach', 'deployment'] },
    { key: 'damage', label: 'Damage', metrics: ['horde', 'elite', 'vehicle', 'heavyVehicle', 'monster'] },
    { key: 'durability', label: 'Durability', metrics: ['survive', 'spread'] },
];
export const METRIC_LABELS = {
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
export function tournamentComparison(picks, winning, nameOf) {
    if (winning.lists < 10)
        return null;
    const staples = Object.entries(winning.units)
        .filter(([, count]) => count / winning.lists >= 0.3)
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
