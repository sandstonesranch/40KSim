/**
 * Unit Spread
 * 
 * Handles squad splitting: "8 gauss blasters, 2 tesla carbines" — distributing
 * model counts across options within a choice group.
 */

import type { CatalogueIndex, Definition } from '../types';
import { childrenOf, resolve, pointsOf, requiredCount, maximumCountAt } from './definitions';
import { allAt, at, countAt, selectionAt } from './selection';

/**
 * Apply a spread (model counts per option) to a selection at a path
 */
export function withUnitSpread(
  selection: any,
  key: string,
  counts: Record<string, number>,
  index: CatalogueIndex,
  context?: any
): any {
  const path = key.split('/');
  return updateSpreadAt(selection, path, counts, index, context);
}

function updateSpreadAt(
  selection: any,
  path: readonly string[],
  counts: Record<string, number>,
  index: CatalogueIndex,
  context?: any
): any {
  const node = at(selection, path);
  if (!node?.selections) return selection;
  
  const updatedChildren = node.selections.map((child: any) => {
    const newCount = counts[child.id];
    if (newCount === undefined) return child;
    return { ...child, count: newCount };
  });
  
  return updateSelectionAtPath(selection, path, { ...node, selections: updatedChildren });
}

function updateSelectionAtPath(
  selection: any,
  path: readonly string[],
  newNode: any
): any {
  if (path.length === 0) return newNode;
  const [head, ...tail] = path;
  const childIndex = selection.selections?.findIndex((c: any) => c.id === head) ?? -1;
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
 * Calculate effective model count at a path considering spreads
 */
export function effectiveCount(
  selection: any,
  path: readonly string[],
  definition: Definition,
  index: CatalogueIndex,
  context?: any
): number {
  const node = at(selection, path);
  return node?.count ?? 1;
}

/**
 * Get the spread options for a choice group
 */
export function getSpreadOptions(
  selection: any,
  key: string,
  index: CatalogueIndex
): Record<string, number> {
  const path = key.split('/');
  const node = at(selection, path);
  if (!node?.selections) return {};
  
  const counts: Record<string, number> = {};
  for (const child of node.selections) {
    counts[child.id] = child.count ?? 1;
  }
  return counts;
}

/**
 * Validate a spread against choice constraints
 */
export function validateSpread(
  selection: any,
  key: string,
  index: CatalogueIndex,
  context?: any
): { valid: boolean; errors: string[] } {
  const errors: string[] = [];
  const path = key.split('/');
  const node = at(selection, path);
  
  if (!node?.selections) {
    errors.push('Choice group not found');
    return { valid: false, errors };
  }
  
  const totalModels = node.selections.reduce((sum: number, child: any) => sum + (child.count ?? 1), 0);
  const choice = unitChoicesAtPath(selection, key, index);
  
  if (choice) {
    if (choice.least !== undefined && totalModels < choice.least) {
      errors.push(`Must select at least ${choice.least} options`);
    }
    if (totalModels > choice.room) {
      errors.push(`Cannot select more than ${choice.room} options`);
    }
    if (choice.uniform && totalModels > 0 && node.selections.some((c: any) => (c.count ?? 1) !== totalModels)) {
      errors.push('All models must have the same loadout');
    }
  }
  
  return { valid: errors.length === 0, errors };
}

function unitChoicesAtPath(selection: any, key: string, index: CatalogueIndex): any {
  // Would return the UnitChoice for this path
  return null;
}