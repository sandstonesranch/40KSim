/**
 * Expand
 *
 * Builds default selections, applies choices, and expands unit compositions.
 */
import { childrenOf, resolve, requiredCount } from './definitions';
/**
 * Create a default selection tree for an entry
 */
export function defaultSelection(entryId, index, context) {
    const entry = index.definitions.get(entryId);
    if (!entry)
        return null;
    const base = buildDefault(entry, index, context);
    return base;
}
function buildDefault(definition, index, context) {
    const children = [];
    for (const child of childrenOf(definition, index)) {
        const childDef = child.definition;
        const target = resolve(childDef, index);
        const min = requiredCount(childDef, index, context);
        if (min > 0) {
            const count = context?.floor ? min : min;
            children.push({
                id: child.id,
                name: target.name ?? child.id,
                count,
                selections: target.type === 'model' || target.type === 'unit'
                    ? buildDefault(target, index, context).selections
                    : [],
            });
        }
    }
    return {
        id: definition.id,
        name: definition.name ?? definition.id,
        count: 1,
        selections: children,
    };
}
/**
 * Apply a unit choice to a selection
 */
export function withUnitChoice(selection, key, optionId, index, context) {
    const path = key.split('/');
    return applyChoiceAtPath(selection, path, optionId, index, context);
}
function applyChoiceAtPath(selection, path, optionId, index, context) {
    if (path.length === 0)
        return selection;
    const [head, ...tail] = path;
    const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
    if (childIndex === -1)
        return selection;
    let updatedChild = selection.selections[childIndex];
    if (tail.length > 0) {
        updatedChild = applyChoiceAtPath(updatedChild, tail, optionId, index, context);
    }
    else {
        // At the choice group - apply the option
        updatedChild = applyOptionToGroup(updatedChild, optionId, index, context);
    }
    return {
        ...selection,
        selections: [
            ...selection.selections.slice(0, childIndex),
            updatedChild,
            ...selection.selections.slice(childIndex + 1),
        ],
    };
}
function applyOptionToGroup(group, optionId, index, context) {
    // Find the option definition
    const optionDef = index.definitions.get(optionId);
    if (!optionDef)
        return group;
    const target = resolve(optionDef, index);
    const isModel = target.type === 'model';
    // Create the new selection for this option
    const newSelection = {
        id: optionId,
        name: target.name ?? optionId,
        count: 1,
        selections: isModel ? buildDefault(target, index, context).selections : [],
    };
    // Replace or add to group
    const existingIndex = group.selections?.findIndex((c) => c.id === optionId) ?? -1;
    const selections = group.selections ?? [];
    if (existingIndex >= 0) {
        selections[existingIndex] = newSelection;
    }
    else {
        selections.push(newSelection);
    }
    return { ...group, selections };
}
/**
 * Apply a spread (squad split counts) to a selection
 */
export function withUnitSpread(selection, key, counts, index, context) {
    const path = key.split('/');
    return applySpreadAtPath(selection, path, counts, index, context);
}
function applySpreadAtPath(selection, path, counts, index, context) {
    if (path.length === 0)
        return selection;
    const [head, ...tail] = path;
    const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
    if (childIndex === -1)
        return selection;
    let updatedChild = selection.selections[childIndex];
    if (tail.length > 0) {
        updatedChild = applySpreadAtPath(updatedChild, tail, counts, index, context);
    }
    else {
        updatedChild = applySpreadToGroup(updatedChild, counts);
    }
    return {
        ...selection,
        selections: [
            ...selection.selections.slice(0, childIndex),
            updatedChild,
            ...selection.selections.slice(childIndex + 1),
        ],
    };
}
function applySpreadToGroup(group, counts) {
    const selections = (group.selections ?? []).map((child) => {
        const newCount = counts[child.id];
        if (newCount === undefined)
            return child;
        return { ...child, count: newCount };
    });
    return { ...group, selections };
}
/**
 * Apply model count at path
 */
export function withModelCount(selection, path, count, index) {
    if (path.length === 0)
        return { ...selection, count };
    const [head, ...tail] = path;
    const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
    if (childIndex === -1)
        return selection;
    const updatedChild = withModelCount(selection.selections[childIndex], tail, count, index);
    return {
        ...selection,
        selections: [
            ...selection.selections.slice(0, childIndex),
            updatedChild,
            ...selection.selections.slice(childIndex + 1),
        ],
    };
}
/**
 * Apply model composition (resize to specific model count)
 */
export function withModelComposition(entryId, selection, requestedModels, chosenKeys, fit, index, context) {
    // Simplified: would resize the unit to the requested model count
    return selection;
}
/**
 * Refit selection to match constraints
 */
export function refit(selection, index, depth, context) {
    // Would adjust counts to meet min/max requirements
    return selection;
}
/**
 * Settle profile weapon swaps
 */
export function settleProfileWeaponSwaps(selection, index, context = {}) {
    // Would handle weapon profile swaps based on roster context
    return selection;
}
/**
 * Apply choices in dependency order (parent choices first)
 */
export function applyChoicesInOrder(selection, choices, index, context) {
    const sorted = Object.entries(choices).sort(([a], [b]) => a.split('/').length - b.split('/').length);
    return sorted.reduce((tree, [key, optionId]) => withUnitChoice(tree, key, optionId, index, context), selection);
}
/**
 * Apply spreads in order (model groups first)
 */
export function applySpreadsInOrder(selection, spreads, index, context) {
    const sorted = Object.entries(spreads).sort(([a], [b]) => {
        const aModels = a.split('/').length;
        const bModels = b.split('/').length;
        return aModels - bModels;
    });
    return sorted.reduce((tree, [key, counts]) => withUnitSpread(tree, key, counts, index, context), selection);
}
