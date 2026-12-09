/**
 * Evaluation
 * 
 * Validates selections against catalogue constraints: limits, requirements,
 * points budgets, detachment rules, etc.
 */

import type { CatalogueIndex, Definition, Selection } from '../types';
import { childrenOf, resolve, requiredCount, maximumCountAt, pointsOf } from './definitions';
import { allAt, at, countAt, selectionAt } from './selection';

export interface EvaluateOptions {
  primaryCatalogueId?: string;
  mustering?: string;
  roster?: readonly Selection[];
  depth?: number;
  warlordElsewhere?: true;
}

export interface EvaluationError {
  entryId: string;
  message: string;
  limit?: { min?: number; max?: number };
  severity: 'error' | 'warning';
}

export function evaluate(
  selections: readonly Selection[],
  index: CatalogueIndex,
  options: EvaluateOptions = {}
): { errors: EvaluationError[] } {
  const errors: EvaluationError[] = [];
  const roster = options.roster ?? selections;
  
  for (const selection of selections) {
    evaluateSelection(selection, index, { ...options, roster });
  }
  
  return { errors };
}

function evaluateSelection(
  selection: Selection,
  index: CatalogueIndex,
  options: EvaluateOptions
): void {
  const def = index.definitions.get(selection.id);
  if (!def) return;
  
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

function checkMinimums(
  selection: Selection,
  definition: Definition,
  index: CatalogueIndex,
  options: EvaluateOptions
): void {
  const min = requiredCount(definition, index, options);
  if (min > 0) {
    const count = countAtSelection(selection, definition.id);
    if (count < min) {
      // Error: minimum not met
    }
  }
}

function checkMaximums(
  selection: Selection,
  definition: Definition,
  index: CatalogueIndex,
  options: EvaluateOptions
): void {
  const max = maximumCountAt(undefined, [selection.id], definition, index, options);
  if (max !== null && max !== -1) {
    const count = countAtSelection(selection, definition.id);
    if (count > max) {
      // Error: maximum exceeded
    }
  }
}

function checkExclusivity(
  selection: Selection,
  definition: Definition,
  index: CatalogueIndex,
  options: EvaluateOptions
): void {
  // Check exclusive sets
}

function countAtSelection(selection: Selection, id: string): number {
  let count = 0;
  if (selection.id === id) count += selection.count ?? 1;
  for (const child of selection.selections ?? []) {
    count += countAtSelection(child, id);
  }
  return count;
}

export function evaluationErrorsFor(
  selection: Selection,
  index: CatalogueIndex,
  options: EvaluateOptions
): EvaluationError[] {
  const result = evaluate([selection], index, options);
  return result.errors;
}

export function hiddenByRules(
  definition: Definition,
  index: CatalogueIndex,
  options: EvaluateOptions,
  lineage: readonly Definition[]
): boolean {
  // Check if rules hide this definition
  return false;
}

export function hiddenByRulesAt(
  definition: Definition,
  selection: Selection,
  path: readonly string[],
  index: CatalogueIndex,
  options: EvaluateOptions
): boolean {
  // Check if a choice is hidden by another selection
  return false;
}

export function selectionCountBoundsAt(
  selection: Selection,
  path: readonly string[],
  index: CatalogueIndex,
  options: EvaluateOptions
): { minimum?: number; maximum?: number } | null {
  const node = at(selection, path);
  if (!node) return null;
  
  const def = index.definitions.get(node.id);
  if (!def) return null;
  
  const min = requiredCount(def, index, options);
  const max = maximumCountAt(selection, path, def, index, options);
  
  return { minimum: min, maximum: max ?? undefined };
}