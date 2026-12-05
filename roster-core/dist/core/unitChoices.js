/**
 * Unit Choices
 *
 * Extracts all player decisions from a datasheet: wargear, upgrades, model composition,
 * enhancements, attachments, etc.
 * Pure functions for reading choices from the catalogue definition tree.
 */
import { childrenOf, resolve, getModelCount, isUnitCompositionChoice, pointsOf, requiredCount, maximumCountAt, maximumCount, exclusiveSets } from './definitions';
import { allAt, at, countAt, modelOwnerOf, modelProfileOf, replacesSquadmate, isRosterToggle, repeatedModelOn, repeatedCarrierOn } from './selection';
import { scaleOf } from './collective';
/** Local stub for selection count bounds */
function selectionCountBoundsAt(selection, path, index, options) {
    return null;
}
const MODEL_COUNT = /^\d+\s+models?$/i;
const CACHE_LIMIT = 4096;
const CACHE_KEY_LIMIT = 2048;
const memos = new WeakMap();
function memoFor(index) {
    if (!memos.has(index)) {
        memos.set(index, { choices: new Map(), toggles: new Map() });
    }
    return memos.get(index);
}
function memoKey(entryId, selection, options) {
    return JSON.stringify([entryId, selection, options.primaryCatalogueId, options.mustering, options.depth]);
}
function memoized(store, key, compute) {
    if (key.length > CACHE_KEY_LIMIT)
        return compute();
    if (store.has(key))
        return store.get(key);
    const result = compute();
    if (store.size >= CACHE_LIMIT) {
        const firstKey = store.keys().next().value;
        if (firstKey)
            store.delete(firstKey);
    }
    store.set(key, result);
    return result;
}
export function unitChoices(entryId, selection, index, options = {}) {
    return memoized(memoFor(index).choices, memoKey(entryId, selection, options), () => collectUnitChoices(entryId, selection, index, options));
}
export function unitToggles(entryId, selection, index, options = {}) {
    return memoized(memoFor(index).toggles, memoKey(entryId, selection, options), () => collectUnitToggles(entryId, selection, index, options));
}
function collectUnitChoices(entryId, selection, index, options) {
    const depth = options.depth ?? 10;
    const roster = [...(options.roster ?? []), selection];
    const entry = index.definitions.get(entryId);
    if (!entry)
        return [];
    const minima = new Map();
    const visible = (definition, lineage, path) => offered(entryId, definition, selection, path, lineage, index, options, roster);
    const minimum = (definition) => minima.has(definition) ? minima.get(definition) : minima.set(definition, requiredCount(definition, index, {
        primaryCatalogueId: options.primaryCatalogueId,
        mustering: options.mustering,
        roster,
    })).get(definition);
    const unitSize = sizeOf(selection, index);
    const resizingPath = unitSize.path;
    const resizingGroup = resizingPath.slice(0, -1);
    const forbidden = exclusiveSetsIn(entry, depth + 1, index);
    const choices = [];
    const walk = (definition, trail, left, seen, carriers, lineage) => {
        const target = resolve(definition, index);
        if (left <= 0 || seen.has(target.id))
            return;
        const visited = new Set(seen).add(target.id);
        const enclosing = [...lineage, definition];
        for (const child of childrenOf(definition, index)) {
            const here = [...trail, child.id];
            if (!visible(child.definition, enclosing, here))
                continue;
            const inner = resolve(child.definition, index);
            const repeatingEntry = inner.type === 'upgrade' ? repeatedModelOn(trail, index) : null;
            const lower = minimum(child.definition);
            const upperBound = inner.type === 'upgrade'
                ? (selectionCountBoundsAt(selection, here, index, options)?.maximum ?? maximumCount(child.definition, index))
                : null;
            const single = inner.type === 'upgrade' && lower === 0 && upperBound === 1;
            const boundedUpgrade = single || (inner.type === 'upgrade' && upperBound !== null && upperBound > Math.max(lower, 1));
            const onRepeatedModel = Boolean(repeatingEntry && repeatingEntry.path.length === trail.length);
            if (repeatingEntry && onRepeatedModel && single) {
                const room = effectiveCount(selection, repeatingEntry.path, repeatingEntry.definition, index, options);
                const count = allAt(selection, repeatingEntry.path).reduce((total, model) => total + (at(model, here.slice(repeatingEntry.path.length)) ? (model.count ?? 1) : 0), 0);
                choices.push({
                    key: here.join('/'),
                    name: inner.name ?? child.id,
                    chosen: count ? child.id : '',
                    optional: true,
                    room,
                    options: [{ id: child.id, name: inner.name ?? child.id, points: pointsOf(child.definition, index), count, min: 0, max: room }],
                    uniform: false,
                    carried: true,
                    owner: modelOwnerOf(trail, index),
                });
            }
            if (boundedUpgrade && upperBound !== null && !onRepeatedModel && target.type !== undefined && !isRosterToggle(inner.name ?? child.definition.name)) {
                const count = countAt(selection, here);
                choices.push({
                    key: here.join('/'),
                    name: inner.name ?? child.id,
                    chosen: count ? child.id : '',
                    optional: lower === 0,
                    room: upperBound,
                    options: [{ id: child.id, name: inner.name ?? child.id, points: pointsOf(child.definition, index), count, min: lower, max: upperBound }],
                    uniform: false,
                    carried: false,
                    owner: modelOwnerOf(trail, index),
                });
            }
            if (inner.type === 'model' && target.type !== undefined && lower === 0 && replacesSquadmate(child.definition, childrenOf(definition, index), index)) {
                const count = countAt(selection, here);
                const most = maximumCountAt(selection, here, child.definition, index) ?? maximumCount(child.definition, index);
                if (most !== null && most !== -1 && Math.max(most, count) > 0) {
                    choices.push({
                        key: here.join('/'),
                        name: inner.name ?? child.id,
                        chosen: count ? child.id : '',
                        optional: true,
                        room: Math.max(most, count),
                        options: [{
                                id: child.id,
                                name: inner.name ?? child.id,
                                points: pointsOf(child.definition, index),
                                count,
                                min: 0,
                                max: Math.max(most, count),
                                profile: modelProfileOf(child.definition, index),
                            }],
                        uniform: false,
                        carried: false,
                        owner: modelOwnerOf(trail, index),
                    });
                }
            }
            if (inner.type === undefined) {
                const choosable = childrenOf(child.definition, index).filter((option) => visible(option.definition, [...enclosing, child.definition], [...here, option.id]) &&
                    resolve(option.definition, index).type !== undefined);
                const repeating = repeatedCarrierOn(here, index);
                const scale = repeating
                    ? effectiveCount(selection, repeating.path, repeating.definition, index, options)
                    : scaleOf(child.definition, definition, index, carriers);
                const capacity = maximumCountAt(selection, here, child.definition, index, options);
                const owner = modelOwnerOf(trail, index);
                const computedMultiplePerModel = owner &&
                    capacity !== null &&
                    capacity !== -1 &&
                    capacity > 1 &&
                    choosable.every((option) => resolve(option.definition, index).type === 'upgrade');
                if (choosable.length === 0)
                    continue;
                const choiceName = child.definition.name ?? child.id;
                const room = single || boundedUpgrade ? upperBound : capacity === -1 ? choosable.length : capacity ?? choosable.length;
                const least = lower > 0 ? lower : undefined;
                const choiceOptions = choosable.map((option) => {
                    const opt = resolve(option.definition, index);
                    const optCount = countAt(selection, [...here, option.id]);
                    return {
                        id: option.id,
                        name: opt.name ?? option.id,
                        points: pointsOf(option.definition, index),
                        count: optCount,
                        min: 0,
                        max: maximumCountAt(selection, [...here, option.id], option.definition, index, options) ?? 1,
                        default: optCount > 0 || opt.modifiers?.some((m) => m.field === 'default'),
                        mutableMin: opt.modifiers?.some((m) => m.field === 'mutable-min'),
                        wholeSquad: opt.modifiers?.some((m) => m.field === 'whole-squad'),
                        profile: opt.profiles?.[0]?.name ?? null,
                    };
                });
                const uniform = child.definition.modifiers?.some((m) => m.field === 'uniform');
                const replaces = child.definition.modifiers
                    ?.filter((m) => m.field === 'replaces')
                    .map((m) => (typeof m.value === 'object' && m.value !== null && !Array.isArray(m.value) ? m.value : { name: '', count: 0, points: 0 })) ?? [];
                const caps = child.definition.modifiers
                    ?.filter((m) => m.field === 'cap')
                    .map((m) => (typeof m.value === 'object' && m.value !== null && !Array.isArray(m.value) ? m.value : { choices: [], max: 0, each: 0 })) ?? [];
                const joint = child.definition.modifiers
                    ?.filter((m) => m.field === 'joint-limit')
                    .map((m) => (typeof m.value === 'object' && m.value !== null && !Array.isArray(m.value) ? m.value : { choices: [], max: 0 })) ?? [];
                const bundlesModels = isUnitCompositionChoice({ name: choiceName, options: choosable.map((o) => ({ name: o.definition.name })) });
                const bundleBySize = {};
                if (bundlesModels) {
                    for (const opt of choosable) {
                        const mc = getModelCount(opt.definition, index);
                        if (mc > 0)
                            bundleBySize[mc] = opt.id;
                    }
                }
                const slotLabel = child.definition.modifiers?.find((m) => m.field === 'slot-label')?.value;
                const oneWith = child.definition.modifiers
                    ?.filter((m) => m.field === 'one-with')
                    .map((m) => m.value) ?? [];
                const addsOnly = child.definition.modifiers?.some((m) => m.field === 'adds-only') ? true : undefined;
                const ownSlot = child.definition.modifiers?.some((m) => m.field === 'own-slot') ? true : undefined;
                const multiplePerModel = computedMultiplePerModel ? true : undefined;
                const carried = Boolean(owner);
                choices.push({
                    key: here.join('/'),
                    name: choiceName,
                    chosen: selectionAt(selection, here)?.id ?? '',
                    optional: least === undefined || least === 0,
                    carried,
                    room,
                    least,
                    multiplePerModel,
                    ownSlot,
                    addsOnly,
                    oneWith,
                    slotLabel,
                    replaces,
                    caps,
                    joint,
                    bundlesModels: bundlesModels ? true : undefined,
                    bundleBySize,
                    uniform: uniform ?? false,
                    options: choiceOptions,
                    owner,
                });
            }
            walk(child.definition, here, left - 1, visited, carriers + (inner.type === 'model' ? 1 : 0), enclosing);
        }
    };
    walk(entry, [], depth, new Set(), 0, []);
    return choices;
}
function collectUnitToggles(entryId, selection, index, options) {
    const depth = options.depth ?? 10;
    const roster = [...(options.roster ?? []), selection];
    const entry = index.definitions.get(entryId);
    if (!entry)
        return [];
    const visible = (definition, lineage, path) => offered(entryId, definition, selection, path, lineage, index, options, roster);
    const toggles = [];
    const walk = (definition, trail, left, seen, lineage) => {
        const target = resolve(definition, index);
        if (left <= 0 || seen.has(target.id))
            return;
        const visited = new Set(seen).add(target.id);
        const enclosing = [...lineage, definition];
        for (const child of childrenOf(definition, index)) {
            const here = [...trail, child.id];
            if (!visible(child.definition, enclosing, here))
                continue;
            const inner = resolve(child.definition, index);
            if (isRosterToggle(inner.name ?? child.definition.name)) {
                const selected = countAt(selection, here) > 0;
                toggles.push({
                    key: here.join('/'),
                    name: inner.name ?? child.id,
                    selected,
                    required: inner.modifiers?.some((m) => m.field === 'required-warlord') === true ? true : undefined,
                });
            }
            walk(child.definition, here, left - 1, visited, enclosing);
        }
    };
    walk(entry, [], depth, new Set(), []);
    return toggles;
}
function offered(entryId, definition, selection, path, lineage, index, options, roster) {
    return (!hiddenByRules(definition, index, { ...options, roster }, lineage) &&
        !hiddenByRulesAt(definition, selection, path, index, options));
}
const offeredAnswers = new WeakMap();
const NO_ROSTER = [];
function hiddenByRules(definition, index, options, lineage) {
    // Simplified: would check rule conditions against roster
    return false;
}
function hiddenByRulesAt(definition, selection, path, index, options) {
    // Simplified: would check if a choice is hidden by another selection
    return false;
}
function effectiveCount(selection, path, definition, index, options) {
    const node = at(selection, path);
    return node?.count ?? 1;
}
function exclusiveSetsIn(entry, depth, index) {
    const forbidden = [];
    const gather = (definition, left, seen) => {
        const target = resolve(definition, index);
        if (left <= 0 || seen.has(target.id))
            return;
        const visited = new Set(seen).add(target.id);
        forbidden.push(...exclusiveSets({ definition, target }));
        for (const child of childrenOf(definition, index))
            gather(child.definition, left - 1, visited);
    };
    gather(entry, depth, new Set());
    return forbidden;
}
function selectionAt(selection, path) {
    return at(selection, path);
}
function sizeOf(selection, index) {
    return { models: 0, min: 0, max: 0, path: [] };
}
