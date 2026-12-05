/**
 * Selection Utilities
 * 
 * Core operations on the Selection tree structure.
 * Pure functions, no dependencies.
 */

import type { Selection } from '../types';

/**
 * Get all selections at a given path
 */
export function allAt(selection: Selection, path: readonly string[]): Selection[] {
  const node = at(selection, path);
  return node?.selections ?? [];
}

/**
 * Navigate to a node by path
 */
export function at(selection: Selection, path: readonly string[]): Selection | undefined {
  let current: Selection | undefined = selection;
  for (const segment of path) {
    current = current?.selections?.find((child) => child.id === segment);
    if (!current) return undefined;
  }
  return current;
}

/**
 * Count models at a path
 */
export function countAt(selection: Selection, path: readonly string[]): number {
  const node = at(selection, path);
  if (!node) return 0;
  return node.selections?.reduce((sum, child) => sum + (child.count ?? 1), 0) ?? 0;
}

/**
 * Replace a selection at path with new count
 */
export function withCounts(
  selection: Selection,
  updates: readonly { path: readonly string[]; count: number }[]
): Selection {
  let result = { ...selection };
  for (const { path, count } of updates) {
    result = updateCountAt(result, path, count);
  }
  return result;
}

function updateCountAt(selection: Selection, path: readonly string[], count: number): Selection {
  if (path.length === 0) {
    return { ...selection, count };
  }
  const [head, ...tail] = path;
  const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
  if (childIndex === -1) return selection;
  const updatedChild = updateCountAt(selection.selections![childIndex]!, tail, count);
  return {
    ...selection,
    selections: [
      ...selection.selections!.slice(0, childIndex),
      updatedChild,
      ...selection.selections!.slice(childIndex + 1),
    ],
  };
}

/**
 * Get selection at path (alias for at)
 */
export function selectionAt(selection: Selection, path: readonly string[]): Selection | undefined {
  return at(selection, path);
}

/**
 * Update a selection with a unit choice
 */
export function withUnitChoice(
  selection: Selection,
  key: string,
  optionId: string,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  // This is a simplified version - full implementation would traverse the tree
  // and apply the choice, handling replacements, limits, etc.
  const path = key.split('/');
  return updateSelection(selection, path, optionId, index, context);
}

/**
 * Update a selection with a unit spread (squad split counts)
 */
export function withUnitSpread(
  selection: Selection,
  key: string,
  counts: Record<string, number>,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  const path = key.split('/');
  return updateSpreadAt(selection, path, counts, index, context);
}

/**
 * Apply spreads to a selection at path
 */
function updateSpreadAt(
  selection: Selection,
  path: readonly string[],
  counts: Record<string, number>,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  const node = at(selection, path);
  if (!node?.selections) return selection;
  
  const updatedChildren = node.selections.map((child) => {
    const newCount = counts[child.id];
    if (newCount === undefined) return child;
    return { ...child, count: newCount };
  });
  
  return updateSelectionAtPath(selection, path, { ...node, selections: updatedChildren });
}

/**
 * Update a node at a specific path
 */
function updateSelectionAtPath(
  selection: Selection,
  path: readonly string[],
  newNode: Selection
): Selection {
  if (path.length === 0) return newNode;
  const [head, ...tail] = path;
  const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
  if (childIndex === -1) return selection;
  return {
    ...selection,
    selections: [
      ...selection.selections!.slice(0, childIndex),
      updateSelectionAtPath(selection.selections![childIndex]!, tail, newNode),
      ...selection.selections!.slice(childIndex + 1),
    ],
  };
}

/**
 * Generic selection update (used by withUnitChoice)
 */
function updateSelection(
  selection: Selection,
  path: readonly string[],
  optionId: string,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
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
export function withModelCount(
  selection: Selection,
  path: readonly string[],
  count: number,
  index: CatalogueIndex
): Selection {
  if (path.length === 0) return { ...selection, count };
  
  const [head, ...tail] = path;
  const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
  if (childIndex === -1) return selection;
  
  const updatedChild = withModelCount(selection.selections![childIndex]!, tail, count, index);
  return {
    ...selection,
    selections: [
      ...selection.selections!.slice(0, childIndex),
      updatedChild,
      ...selection.selections!.slice(childIndex + 1),
    ],
  };
}

// Re-export types needed by this module
import type { CatalogueIndex, Definition, UnitSize, BuildContext } from '../types';

/**
 * Count total models in a selection tree
 */
export function modelCountOf(selection: Selection, index: CatalogueIndex): number {
  function count(node: Selection): number {
    const base = node.count ?? 1;
    const children = node.selections?.reduce((sum, child) => sum + count(child), 0) ?? 0;
    return base + children;
  }
  return count(selection);
}

/**
 * Get unit size info from selection
 */
export function sizeOf(selection: Selection, index: CatalogueIndex): UnitSize {
  const models = modelCountOf(selection, index);
  // In full implementation, would walk the composition choice to get min/max/options
  return { models, min: models, max: models, path: [] };
}

/**
 * Find bounded groups (composition choices with fixed sizes)
 */
export function boundedGroups(selection: Selection, index: CatalogueIndex): Array<{
  adjust: string[];
  min: number;
  max: number;
  total: number;
}> {
  // Simplified - would find composition choices in the selection
  return [];
}

/**
 * Find companion groups that grow with the squad
 */
export function companionGroups(
  groups: ReturnType<typeof boundedGroups>,
  own: ReturnType<typeof boundedGroups>[0]
): ReturnType<typeof boundedGroups> {
  // Groups that are required to grow when the main squad grows
  return groups.filter((g) => g !== own);
}

/**
 * Get model owner info from path
 */
export function modelOwnerOf(
  trail: readonly string[],
  index: CatalogueIndex
): { id: string; name: string; profile: string | null } | null {
  // Would find the parent model definition
  return null;
}

/**
 * Get model profile name from definition
 */
export function modelProfileOf(definition: Definition, index: CatalogueIndex): string | null {
  return definition.profiles?.[0]?.name ?? null;
}

/**
 * Check if a definition replaces a squadmate
 */
export function replacesSquadmate(
  definition: Definition,
  siblings: readonly { definition: Definition; id: string }[],
  index: CatalogueIndex
): boolean {
  // Specialist models that replace a generic squad member
  const modifier = definition.modifiers?.find((m) => m.field === 'replaces-squadmate');
  return typeof modifier?.value === 'boolean' && modifier.value === true;
}

/**
 * Check if a choice is a roster toggle (Warlord, etc.)
 */
export function isRosterToggle(name: string): boolean {
  return name.toLowerCase().includes('warlord');
}

/**
 * Get repeated model carrier path
 */
export function repeatedModelOn(
  trail: readonly string[],
  index: CatalogueIndex
): { path: readonly string[]; definition: Definition } | null {
  // For upgrades that can be taken multiple times on repeated models
  return null;
}

/**
 * Get repeated carrier path
 */
export function repeatedCarrierOn(
  path: readonly string[],
  index: CatalogueIndex
): { path: readonly string[]; definition: Definition } | null {
  return null;
}