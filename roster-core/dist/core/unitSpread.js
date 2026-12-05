/**
 * Unit Spread
 *
 * Handles squad splitting: "8 gauss blasters, 2 tesla carbines" — distributing
 * model counts across options within a choice group.
 */
import { at } from './selection';
/**
 * Apply a spread (model counts per option) to a selection at a path
 */
export function withUnitSpread(selection, key, counts, index, context) {
    const path = key.split('/');
    return updateSpreadAt(selection, path, counts, index, context);
}
function updateSpreadAt(selection, path, counts, index, context) {
    const node = at(selection, path);
    if (!node?.selections)
        return selection;
    const updatedChildren = node.selections.map((child) => {
        const newCount = counts[child.id];
        if (newCount === undefined)
            return child;
        return { ...child, count: newCount };
    });
    return updateSelectionAtPath(selection, path, { ...node, selections: updatedChildren });
}
function updateSelectionAtPath(selection, path, newNode) {
    if (path.length === 0)
        return newNode;
    const [head, ...tail] = path;
    const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
    if (childIndex === -1)
        return selection;
    return {
        ...selection,
        selections: [
            ...selection.selections.slice(0, childIndex),
            updateSelectionAtPath(selection.selections[childIndex], tail, newNode),
            ...selection.selections.slice(childIndex + 1),
        ],
    };
}
/**
 * Calculate effective model count at a path considering spreads
 */
export function effectiveCount(selection, path, definition, index, context) {
    const node = at(selection, path);
    return node?.count ?? 1;
}
/**
 * Get the spread options for a choice group
 */
export function getSpreadOptions(selection, key, index) {
    const path = key.split('/');
    const node = at(selection, path);
    if (!node?.selections)
        return {};
    const counts = {};
    for (const child of node.selections) {
        counts[child.id] = child.count ?? 1;
    }
    return counts;
}
/**
 * Validate a spread against choice constraints
 */
export function validateSpread(selection, key, index, context) {
    const errors = [];
    const path = key.split('/');
    const node = at(selection, path);
    if (!node?.selections) {
        errors.push('Choice group not found');
        return { valid: false, errors };
    }
    const totalModels = node.selections.reduce((sum, child) => sum + (child.count ?? 1), 0);
    const choice = unitChoicesAtPath(selection, key, index);
    if (choice) {
        if (choice.least !== undefined && totalModels < choice.least) {
            errors.push(`Must select at least ${choice.least} options`);
        }
        if (totalModels > choice.room) {
            errors.push(`Cannot select more than ${choice.room} options`);
        }
        if (choice.uniform && totalModels > 0 && node.selections.some((c) => (c.count ?? 1) !== totalModels)) {
            errors.push('All models must have the same loadout');
        }
    }
    return { valid: errors.length === 0, errors };
}
function unitChoicesAtPath(selection, key, index) {
    // Would return the UnitChoice for this path
    return null;
}
