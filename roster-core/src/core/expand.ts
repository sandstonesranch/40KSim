/**
 * Expand
 * 
 * Builds default selections, applies choices, and expands unit compositions.
 */

import type { CatalogueIndex, Definition, Selection, UnitSize, BuildContext } from '../types';
import { childrenOf, resolve, requiredCount, maximumCount, pointsOf, getModelCount, isUnitCompositionChoice } from './definitions';
import { allAt, at, countAt, withCounts } from './selection';
import { scaleOf } from './collective';

/**
 * Create a default selection tree for an entry
 */
export function defaultSelection(
  entryId: string,
  index: CatalogueIndex,
  context?: BuildContext
): Selection | null {
  const entry = index.definitions.get(entryId);
  if (!entry) return null;
  
  const base = buildDefault(entry, index, context);
  return base;
}

function buildDefault(
  definition: Definition,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  const children: Selection[] = [];
  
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
export function withUnitChoice(
  selection: Selection,
  key: string,
  optionId: string,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  const path = key.split('/');
  return applyChoiceAtPath(selection, path, optionId, index, context);
}

function applyChoiceAtPath(
  selection: Selection,
  path: readonly string[],
  optionId: string,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  if (path.length === 0) return selection;
  
  const [head, ...tail] = path;
  const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
  if (childIndex === -1) return selection;
  
  let updatedChild = selection.selections![childIndex];
  if (tail.length > 0) {
    updatedChild = applyChoiceAtPath(updatedChild, tail, optionId, index, context);
  } else {
    // At the choice group - apply the option
    updatedChild = applyOptionToGroup(updatedChild, optionId, index, context);
  }
  
  return {
    ...selection,
    selections: [
      ...selection.selections!.slice(0, childIndex),
      updatedChild,
      ...selection.selections!.slice(childIndex + 1),
    ],
  };
}

function applyOptionToGroup(
  group: Selection,
  optionId: string,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  // Find the option definition
  const optionDef = index.definitions.get(optionId);
  if (!optionDef) return group;
  
  const target = resolve(optionDef, index);
  const isModel = target.type === 'model';
  
  // Create the new selection for this option
  const newSelection: Selection = {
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
  } else {
    selections.push(newSelection);
  }
  
  return { ...group, selections };
}

/**
 * Apply a spread (squad split counts) to a selection
 */
export function withUnitSpread(
  selection: Selection,
  key: string,
  counts: Record<string, number>,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  const path = key.split('/');
  return applySpreadAtPath(selection, path, counts, index, context);
}

function applySpreadAtPath(
  selection: Selection,
  path: readonly string[],
  counts: Record<string, number>,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  if (path.length === 0) return selection;
  
  const [head, ...tail] = path;
  const childIndex = selection.selections?.findIndex((c) => c.id === head) ?? -1;
  if (childIndex === -1) return selection;
  
  let updatedChild = selection.selections![childIndex];
  if (tail.length > 0) {
    updatedChild = applySpreadAtPath(updatedChild, tail, counts, index, context);
  } else {
    updatedChild = applySpreadToGroup(updatedChild, counts);
  }
  
  return {
    ...selection,
    selections: [
      ...selection.selections!.slice(0, childIndex),
      updatedChild,
      ...selection.selections!.slice(childIndex + 1),
    ],
  };
}

function applySpreadToGroup(group: Selection, counts: Record<string, number>): Selection {
  const selections = (group.selections ?? []).map((child) => {
    const newCount = counts[child.id];
    if (newCount === undefined) return child;
    return { ...child, count: newCount };
  });
  return { ...group, selections };
}

/**
 * Apply model count at path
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

/**
 * Apply model composition (resize to specific model count)
 */
export function withModelComposition(
  entryId: string,
  selection: Selection,
  requestedModels: number,
  chosenKeys: Set<string>,
  fit: (tree: Selection) => Selection,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  // Simplified: would resize the unit to the requested model count
  return selection;
}

/**
 * Refit selection to match constraints
 */
export function refit(
  selection: Selection,
  index: CatalogueIndex,
  depth: number,
  context?: BuildContext
): Selection {
  // Would adjust counts to meet min/max requirements
  return selection;
}

/**
 * Settle profile weapon swaps
 */
export function settleProfileWeaponSwaps(
  selection: Selection,
  index: CatalogueIndex,
  context: BuildContext = {}
): Selection {
  // Would handle weapon profile swaps based on roster context
  return selection;
}

/**
 * Apply choices in dependency order (parent choices first)
 */
export function applyChoicesInOrder(
  selection: Selection,
  choices: Record<string, string>,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  const sorted = Object.entries(choices).sort(([a], [b]) => 
    a.split('/').length - b.split('/').length
  );
  
  return sorted.reduce((tree, [key, optionId]) => 
    withUnitChoice(tree, key, optionId, index, context), selection);
}

/**
 * Apply spreads in order (model groups first)
 */
export function applySpreadsInOrder(
  selection: Selection,
  spreads: Record<string, Record<string, number>>,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  const sorted = Object.entries(spreads).sort(([a], [b]) => {
    const aModels = a.split('/').length;
    const bModels = b.split('/').length;
    return aModels - bModels;
  });
  
  return sorted.reduce((tree, [key, counts]) => 
    withUnitSpread(tree, key, counts, index, context), selection);
}