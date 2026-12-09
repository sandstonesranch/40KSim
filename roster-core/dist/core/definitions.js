/**
 * Definitions Utilities
 *
 * Catalogue definition lookups, resolution, and constraints.
 * Pure functions for working with the definition tree.
 */
import { at, sizeOf } from './selection';
/**
 * Resolve a definition to its final form (following redirects/aliases)
 */
export function resolve(definition, index) {
    // If this definition points to another via a modifier, follow it
    const redirect = definition.modifiers?.find((m) => m.field === 'redirect');
    if (redirect && typeof redirect.value === 'string') {
        const target = index.definitions.get(redirect.value);
        if (target)
            return resolve(target, index);
    }
    return definition;
}
/**
 * Get definition and its resolved target
 */
export function definitionAndTarget(definition, index) {
    return { definition, target: resolve(definition, index) };
}
/**
 * Get all children of a definition
 */
export function childrenOf(definition, index) {
    return definition.children
        .map((id) => index.definitions.get(id))
        .filter((d) => d !== undefined)
        .map((d) => ({ definition: d, id: d.id }));
}
/**
 * Get the scale factor for a definition (how many models it represents)
 */
export function scaleOf(childDef, parentDef, index, carriers) {
    // Default scale is 1:1
    const modifier = childDef.modifiers?.find((m) => m.field === 'scale');
    if (modifier && typeof modifier.value === 'number') {
        return modifier.value;
    }
    return 1;
}
/**
 * Get maximum count of a definition
 */
export function maximumCount(definition, index, context) {
    const modifier = definition.modifiers?.find((m) => m.field === 'max');
    if (modifier && typeof modifier.value === 'number') {
        return modifier.value;
    }
    // Check for UNBOUNDED
    const unbounded = definition.modifiers?.find((m) => m.field === 'unbounded');
    if (unbounded)
        return UNBOUNDED;
    return null;
}
export const UNBOUNDED = -1;
/**
 * Get maximum count at a specific path in a selection
 */
export function maximumCountAt(selection, path, definition, index, context) {
    const node = at(selection, path);
    if (!node)
        return maximumCount(definition, index, context);
    // Check for context-dependent limits
    const limitModifier = definition.modifiers?.find((m) => m.field === 'limit' && m.conditions);
    if (limitModifier) {
        // Would evaluate conditions against context/roster
        return maximumCount(definition, index, context);
    }
    return maximumCount(definition, index, context);
}
/**
 * Get required count (minimum) of a definition
 */
export function requiredCount(definition, index, context) {
    const modifier = definition.modifiers?.find((m) => m.field === 'min');
    if (modifier && typeof modifier.value === 'number') {
        return modifier.value;
    }
    // Models are required by default
    if (definition.type === 'model')
        return 1;
    return 0;
}
/**
 * Get points cost of a definition
 */
export function pointsOf(definition, index) {
    if (definition.points !== undefined)
        return definition.points;
    // Check for points modifier
    const modifier = definition.modifiers?.find((m) => m.field === 'points');
    if (modifier && typeof modifier.value === 'number') {
        return modifier.value;
    }
    return 0;
}
/**
 * Check if a definition has dynamic selection limit
 */
export function hasDynamicSelectionLimit(definition) {
    return definition.modifiers?.some((m) => m.field === 'dynamic-limit') ?? false;
}
/**
 * Check if a definition has mutable minimum
 */
export function hasMutableMinimum(definition) {
    return definition.modifiers?.some((m) => m.field === 'mutable-min') ?? false;
}
/**
 * Get exclusive sets (mutually exclusive choices) from a definition
 */
export function exclusiveSets(definitionAndTarget) {
    const { target } = definitionAndTarget;
    const exclusives = [];
    // Look for exclusive-set modifiers
    for (const modifier of target.modifiers ?? []) {
        if (modifier.field === 'exclusive-set' && Array.isArray(modifier.value)) {
            exclusives.push(modifier.value);
        }
    }
    return exclusives;
}
/**
 * Get closed-by relationships (choice A closes choice B)
 */
export function closedBy(definition, index) {
    const closed = [];
    for (const modifier of definition.modifiers ?? []) {
        if (modifier.field === 'closes' && typeof modifier.value === 'string') {
            closed.push(modifier.value);
        }
    }
    return closed;
}
/**
 * Check if a choice is a unit composition choice (model count options)
 */
export function isUnitCompositionChoice(choice) {
    const MODEL_COUNT = /^\d+\s+models?$/i;
    return (choice.name.trim().toLowerCase() === 'unit composition' ||
        (choice.options.length > 0 && choice.options.every((opt) => MODEL_COUNT.test(opt.name?.trim() ?? ''))));
}
/**
 * Get option by ID from a definition's children
 */
export function getOption(definition, optionId, index) {
    return childrenOf(definition, index).find((opt) => opt.id === optionId)?.definition;
}
/**
 * Get all options for a choice group
 */
export function getOptions(definition, index) {
    return childrenOf(definition, index).map((opt) => opt.definition);
}
/**
 * Check if an option brings its own models (composition option)
 */
export function bundlesModels(option, index) {
    return option.modifiers?.some((m) => m.field === 'bundles-models') ?? false;
}
/**
 * Get the model count for a composition option
 */
export function getModelCount(option, index) {
    const modifier = option.modifiers?.find((m) => m.field === 'model-count');
    if (modifier && typeof modifier.value === 'number')
        return modifier.value;
    // Try parsing from name (e.g., "10 Models")
    const match = option.name.match(/^(\d+)\s+models?$/i);
    if (match)
        return parseInt(match[1], 10);
    return 0;
}
/**
 * Check if a definition is a Warlord toggle
 */
export function isWarlordToggle(definition) {
    return definition.name.toLowerCase().includes('warlord');
}
/**
 * Get keywords for a definition
 */
export function keywordsOf(definition) {
    return definition.keywords ?? [];
}
/**
 * Get model bounds for a unit (min/max models)
 */
export function modelBounds(selection, index, context) {
    const size = sizeOf(selection, index);
    return { min: size.min, max: size.max };
}
/**
 * Get model counts at each path
 */
export function modelCounts(selection, index) {
    const counts = new Map();
    function walk(node, path) {
        const key = path.join('/');
        counts.set(key, node.count ?? 1);
        for (const child of node.selections ?? []) {
            walk(child, [...path, child.id]);
        }
    }
    walk(selection, []);
    return counts;
}
/**
 * Check if a definition is resizable (can have model count changed)
 */
export function isResizable(definition, index) {
    return definition.type === 'unit' || definition.type === 'model';
}
/**
 * Get selection count bounds at a path
 */
export function selectionCountBoundsAt(selection, path, index, context) {
    const node = at(selection, path);
    if (!node)
        return null;
    const def = index.definitions.get(node.id);
    if (!def)
        return null;
    const min = requiredCount(def, index, context);
    const max = maximumCountAt(selection, path, def, index, context);
    return { minimum: min, maximum: max ?? undefined };
}
