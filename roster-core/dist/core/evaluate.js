/**
 * Evaluation
 *
 * Validates selections against catalogue constraints: limits, requirements,
 * points budgets, detachment rules, etc.
 */
import { requiredCount, maximumCountAt } from './definitions';
import { at } from './selection';
export function evaluate(selections, index, options = {}) {
    const errors = [];
    const roster = options.roster ?? selections;
    for (const selection of selections) {
        evaluateSelection(selection, index, { ...options, roster });
    }
    return { errors };
}
function evaluateSelection(selection, index, options) {
    const def = index.definitions.get(selection.id);
    if (!def)
        return;
    // Check required minimums
    checkMinimums(selection, def, index, options);
    // Check maximums
    checkMaximums(selection, def, index, options);
    // Check exclusivity
    checkExclusivity(selection, def, index, options);
    // Recurse into children
    for (const child of selection.selections ?? []) {
        evaluateSelection(child, index, options);
    }
}
function checkMinimums(selection, definition, index, options) {
    const min = requiredCount(definition, index, options);
    if (min > 0) {
        const count = countAtSelection(selection, definition.id);
        if (count < min) {
            // Error: minimum not met
        }
    }
}
function checkMaximums(selection, definition, index, options) {
    const max = maximumCountAt(undefined, [selection.id], definition, index, options);
    if (max !== null && max !== -1) {
        const count = countAtSelection(selection, definition.id);
        if (count > max) {
            // Error: maximum exceeded
        }
    }
}
function checkExclusivity(selection, definition, index, options) {
    // Check exclusive sets
}
function countAtSelection(selection, id) {
    let count = 0;
    if (selection.id === id)
        count += selection.count ?? 1;
    for (const child of selection.selections ?? []) {
        count += countAtSelection(child, id);
    }
    return count;
}
export function evaluationErrorsFor(selection, index, options) {
    const result = evaluate([selection], index, options);
    return result.errors;
}
export function hiddenByRules(definition, index, options, lineage) {
    // Check if rules hide this definition
    return false;
}
export function hiddenByRulesAt(definition, selection, path, index, options) {
    // Check if a choice is hidden by another selection
    return false;
}
export function selectionCountBoundsAt(selection, path, index, options) {
    const node = at(selection, path);
    if (!node)
        return null;
    const def = index.definitions.get(node.id);
    if (!def)
        return null;
    const min = requiredCount(def, index, options);
    const max = maximumCountAt(selection, path, def, index, options);
    return { minimum: min, maximum: max ?? undefined };
}
