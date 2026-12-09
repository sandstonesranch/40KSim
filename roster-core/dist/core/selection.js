/**
 * Selection Utilities
 *
 * Core operations on the Selection tree structure.
 * Pure functions, no dependencies.
 */
/**
 * Get all selections at a given path
 */
export function allAt(selection, path) {
    const node = at(selection, path);
    return node?.selections ?? [];
}
/**
 * Navigate to a node by path
 */
export function at(selection, path) {
    let current = selection;
    for (const segment of path) {
        current = current?.selections?.find((child) => child.id === segment);
        if (!current)
            return undefined;
    }
    return current;
}
/**
 * Count models at a path
 */
export function countAt(selection, path) {
    const node = at(selection, path);
    if (!node)
        return 0;
    return node.selections?.reduce((sum, child) => sum + (child.count ?? 1), 0) ?? 0;
}
/**
 * Replace a selection at path with new count
 */
export function withCounts(selection, updates) {
    let result = { ...selection };
    for (const { path, count } of updates) {
        result = updateCountAt(result, path, count);
    }
    return result;
}
function updateCountAt(selection, path, count) {
    if (path.length === 0) {
        return { ...selection, count };
    }
    const [head, ...tail] = path;
    const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
    if (childIndex === -1)
        return selection;
    const updatedChild = updateCountAt(selection.selections[childIndex], tail, count);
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
 * Get selection at path (alias for at)
 */
export function selectionAt(selection, path) {
    return at(selection, path);
}
/**
 * Update a selection with a unit choice
 */
export function withUnitChoice(selection, key, optionId, index, context) {
    // This is a simplified version - full implementation would traverse the tree
    // and apply the choice, handling replacements, limits, etc.
    const path = key.split('/');
    return updateSelection(selection, path, optionId, index, context);
}
/**
 * Update a selection with a unit spread (squad split counts)
 */
export function withUnitSpread(selection, key, counts, index, context) {
    const path = key.split('/');
    return updateSpreadAt(selection, path, counts, index, context);
}
/**
 * Apply spreads to a selection at path
 */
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
/**
 * Update a node at a specific path
 */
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
 * Generic selection update (used by withUnitChoice)
 */
function updateSelection(selection, path, optionId, index, context) {
    // Simplified: in full implementation, this would:
    // 1. Find the choice group at path
    // 2. Determine what the option replaces
    // 3. Apply the choice (add/remove/replace selections)
    // 4. Handle limits, exclusivity, etc.
    return selection; // Placeholder
}
/**
 * Update model count at a path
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
 * Count total models in a selection tree
 */
export function modelCountOf(selection, index) {
    function count(node) {
        const base = node.count ?? 1;
        const children = node.selections?.reduce((sum, child) => sum + count(child), 0) ?? 0;
        return base + children;
    }
    return count(selection);
}
/**
 * Get unit size info from selection
 */
export function sizeOf(selection, index) {
    const models = modelCountOf(selection, index);
    // In full implementation, would walk the composition choice to get min/max/options
    return { models, min: models, max: models, path: [] };
}
/**
 * Find bounded groups (composition choices with fixed sizes)
 */
export function boundedGroups(selection, index) {
    // Simplified - would find composition choices in the selection
    return [];
}
/**
 * Find companion groups that grow with the squad
 */
export function companionGroups(groups, own) {
    // Groups that are required to grow when the main squad grows
    return groups.filter((g) => g !== own);
}
/**
 * Get model owner info from path
 */
export function modelOwnerOf(trail, index) {
    // Would find the parent model definition
    return null;
}
/**
 * Get model profile name from definition
 */
export function modelProfileOf(definition, index) {
    return definition.profiles?.[0]?.name ?? null;
}
/**
 * Check if a definition replaces a squadmate
 */
export function replacesSquadmate(definition, siblings, index) {
    // Specialist models that replace a generic squad member
    const modifier = definition.modifiers?.find((m) => m.field === 'replaces-squadmate');
    return typeof modifier?.value === 'boolean' && modifier.value === true;
}
/**
 * Check if a choice is a roster toggle (Warlord, etc.)
 */
export function isRosterToggle(name) {
    return name.toLowerCase().includes('warlord');
}
/**
 * Get repeated model carrier path
 */
export function repeatedModelOn(trail, index) {
    // For upgrades that can be taken multiple times on repeated models
    return null;
}
/**
 * Get repeated carrier path
 */
export function repeatedCarrierOn(path, index) {
    return null;
}
