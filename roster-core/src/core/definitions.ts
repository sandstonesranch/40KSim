/**
 * Definitions Utilities
 * 
 * Catalogue definition lookups, resolution, and constraints.
 * Pure functions for working with the definition tree.
 */

import type { CatalogueIndex, Definition, Modifier, Characteristic } from '../types';
import { at, sizeOf } from './selection';

/**
 * Option shape for definition children
 */
export interface Option {
  definition: Definition;
  id: string;
}

/**
 * Resolve a definition to its final form (following redirects/aliases)
 */
export function resolve(definition: Definition, index: CatalogueIndex): Definition {
  // If this definition points to another via a modifier, follow it
  const redirect = definition.modifiers?.find((m) => m.field === 'redirect');
  if (redirect && typeof redirect.value === 'string') {
    const target = index.definitions.get(redirect.value);
    if (target) return resolve(target, index);
  }
  return definition;
}

/**
 * Get definition and its resolved target
 */
export function definitionAndTarget(
  definition: Definition,
  index: CatalogueIndex
): { definition: Definition; target: Definition } {
  return { definition, target: resolve(definition, index) };
}

/**
 * Get all children of a definition
 */
export function childrenOf(definition: Definition, index: CatalogueIndex): Option[] {
  return definition.children
    .map((id) => index.definitions.get(id))
    .filter((d): d is Definition => d !== undefined)
    .map((d) => ({ definition: d, id: d.id }));
}

/**
 * Get the scale factor for a definition (how many models it represents)
 */
export function scaleOf(
  childDef: Definition,
  parentDef: Definition,
  index: CatalogueIndex,
  carriers: number
): number {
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
export function maximumCount(
  definition: Definition,
  index: CatalogueIndex,
  context?: { roster?: readonly any[]; mustering?: string }
): number | null {
  const modifier = definition.modifiers?.find((m) => m.field === 'max');
  if (modifier && typeof modifier.value === 'number') {
    return modifier.value;
  }
  // Check for UNBOUNDED
  const unbounded = definition.modifiers?.find((m) => m.field === 'unbounded');
  if (unbounded) return UNBOUNDED;
  return null;
}

export const UNBOUNDED = -1;

/**
 * Get maximum count at a specific path in a selection
 */
export function maximumCountAt(
  selection: any,
  path: readonly string[],
  definition: Definition,
  index: CatalogueIndex,
  context?: any
): number | null {
  const node = at(selection, path);
  if (!node) return maximumCount(definition, index, context);
  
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
export function requiredCount(
  definition: Definition,
  index: CatalogueIndex,
  context?: { roster?: readonly any[]; mustering?: string; primaryCatalogueId?: string }
): number {
  const modifier = definition.modifiers?.find((m) => m.field === 'min');
  if (modifier && typeof modifier.value === 'number') {
    return modifier.value;
  }
  // Models are required by default
  if (definition.type === 'model') return 1;
  return 0;
}

/**
 * Get points cost of a definition
 */
export function pointsOf(definition: Definition, index: CatalogueIndex): number {
  if (definition.points !== undefined) return definition.points;
  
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
export function hasDynamicSelectionLimit(definition: Definition): boolean {
  return definition.modifiers?.some((m) => m.field === 'dynamic-limit') ?? false;
}

/**
 * Check if a definition has mutable minimum
 */
export function hasMutableMinimum(definition: Definition): boolean {
  return definition.modifiers?.some((m) => m.field === 'mutable-min') ?? false;
}

/**
 * Get exclusive sets (mutually exclusive choices) from a definition
 */
export function exclusiveSets(definitionAndTarget: { definition: Definition; target: Definition }): string[][] {
  const { target } = definitionAndTarget;
  const exclusives: string[][] = [];
  
  // Look for exclusive-set modifiers
  for (const modifier of target.modifiers ?? []) {
    if (modifier.field === 'exclusive-set' && Array.isArray(modifier.value)) {
      exclusives.push(modifier.value as string[]);
    }
  }
  
  return exclusives;
}

/**
 * Get closed-by relationships (choice A closes choice B)
 */
export function closedBy(definition: Definition, index: CatalogueIndex): string[] {
  const closed: string[] = [];
  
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
export function isUnitCompositionChoice(choice: { name: string; options: readonly { name?: string }[] }): boolean {
  const MODEL_COUNT = /^\d+\s+models?$/i;
  return (
    choice.name.trim().toLowerCase() === 'unit composition' ||
    (choice.options.length > 0 && choice.options.every((opt) => MODEL_COUNT.test(opt.name?.trim() ?? '')))
  );
}

/**
 * Get option by ID from a definition's children
 */
export function getOption(definition: Definition, optionId: string, index: CatalogueIndex): Definition | undefined {
  return childrenOf(definition, index).find((opt) => opt.id === optionId)?.definition;
}

/**
 * Get all options for a choice group
 */
export function getOptions(definition: Definition, index: CatalogueIndex): Definition[] {
  return childrenOf(definition, index).map((opt) => opt.definition);
}

/**
 * Check if an option brings its own models (composition option)
 */
export function bundlesModels(option: Definition, index: CatalogueIndex): boolean {
  return option.modifiers?.some((m) => m.field === 'bundles-models') ?? false;
}

/**
 * Get the model count for a composition option
 */
export function getModelCount(option: Definition, index: CatalogueIndex): number {
  const modifier = option.modifiers?.find((m) => m.field === 'model-count');
  if (modifier && typeof modifier.value === 'number') return modifier.value;
  
  // Try parsing from name (e.g., "10 Models")
  const match = option.name.match(/^(\d+)\s+models?$/i);
  if (match) return parseInt(match[1], 10);
  
  return 0;
}

/**
 * Check if a definition is a Warlord toggle
 */
export function isWarlordToggle(definition: Definition): boolean {
  return definition.name.toLowerCase().includes('warlord');
}

/**
 * Get keywords for a definition
 */
export function keywordsOf(definition: Definition): readonly string[] {
  return definition.keywords ?? [];
}

/**
 * Get model bounds for a unit (min/max models)
 */
export function modelBounds(
  selection: any,
  index: CatalogueIndex,
  context?: any
): { min: number; max: number } {
  const size = sizeOf(selection, index);
  return { min: size.min, max: size.max };
}

/**
 * Get model counts at each path
 */
export function modelCounts(
  selection: any,
  index: CatalogueIndex
): Map<string, number> {
  const counts = new Map<string, number>();
  
  function walk(node: any, path: string[]) {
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
export function isResizable(definition: Definition, index: CatalogueIndex): boolean {
  return definition.type === 'unit' || definition.type === 'model';
}

/**
 * Get selection count bounds at a path
 */
export function selectionCountBoundsAt(
  selection: any,
  path: readonly string[],
  index: CatalogueIndex,
  context?: any
): { minimum?: number; maximum?: number } | null {
  const node = at(selection, path);
  if (!node) return null;
  
  const def = index.definitions.get(node.id);
  if (!def) return null;
  
  const min = requiredCount(def, index, context);
  const max = maximumCountAt(selection, path, def, index, context);
  
  return { minimum: min, maximum: max ?? undefined };
}
