/**
 * Unit Size
 * 
 * Calculates model counts, min/max bounds, and composition paths for units.
 * Handles squad resizing, composition choices, and bounded groups.
 */

import type { CatalogueIndex, Definition, Option, UnitSize } from '../types';
import {
  childrenOf,
  resolve,
  getModelCount,
  isUnitCompositionChoice,
  maximumCountAt,
  requiredCount,
  selectionCountBoundsAt,
} from './definitions';
import { countAt, selectionAt, withUnitChoice, withUnitSpread } from './selection';
import { unitChoices } from './unitChoices';

/**
 * Calculate the size of a unit from its selection tree
 */
export function sizeOf(selection: any, index: CatalogueIndex): UnitSize {
  const models = modelCountOf(selection, index);
  
  // Find composition choice to get min/max/options
  const composition = findCompositionChoice(selection, index);
  if (composition) {
    const options = getCompositionOptions(composition, index);
    return {
      models,
      min: Math.min(...options),
      max: Math.max(...options),
      options,
      path: composition.path,
    };
  }
  
  return { models, min: models, max: models, path: [] };
}

/**
 * Find the unit composition choice in a selection
 */
function findCompositionChoice(selection: any, index: CatalogueIndex): { path: string[]; definition: Definition } | null {
  function walk(node: any, path: string[]): { path: string[]; definition: Definition } | null {
    const def = index.definitions.get(node.id);
    if (def && isUnitCompositionChoice({ name: def.name, options: childrenOf(def, index).map(c => ({ name: c.definition.name })) })) {
      return { path, definition: def };
    }
    for (const child of node.selections ?? []) {
      const found = walk(child, [...path, child.id]);
      if (found) return found;
    }
    return null;
  }
  return walk(selection, []);
}

/**
 * Get the model count options from a composition choice
 */
function getCompositionOptions(composition: { path: string[]; definition: Definition }, index: CatalogueIndex): number[] {
  const options = childrenOf(composition.definition, index)
    .map(opt => getModelCount(opt.definition, index))
    .filter(n => n > 0);
  return [...new Set(options)].sort((a, b) => a - b);
}

/**
 * Groups that have fixed sizes (composition choices)
 */
export function boundedGroups(
  selection: any,
  index: CatalogueIndex
): Array<{ adjust: string[]; min: number; max: number; total: number }> {
  const groups: Array<{ adjust: string[]; min: number; max: number; total: number }> = [];
  
  function walk(node: any, path: string[]) {
    const def = index.definitions.get(node.id);
    if (def && def.modifiers?.some(m => m.field === 'bounded-group')) {
      const total = countAt(selection, path);
      const min = requiredCount(def, index);
      const max = maximumCountAt(selection, path, def, index) ?? min;
      groups.push({ adjust: path, min, max, total });
    }
    for (const child of node.selections ?? []) {
      walk(child, [...path, child.id]);
    }
  }
  
  walk(selection, []);
  return groups;
}

/**
 * Find companion groups that grow when the main squad grows
 */
export function companionGroups(
  groups: ReturnType<typeof boundedGroups>,
  own: ReturnType<typeof boundedGroups>[0]
): ReturnType<typeof boundedGroups> {
  if (!own) return [];
  return groups.filter(g => g !== own && g.min > 0);
}

/**
 * Resize a squad, passing overflow to companions
 */
export function withSquadResized(
  selection: any,
  squad: readonly string[],
  change: number,
  index: CatalogueIndex
): any {
  const groups = boundedGroups(selection, index);
  const own = groups.find(g => g.adjust.join('/') === squad.join('/'));
  const companions = own ? companionGroups(groups, own) : [];
  
  const clamped = (group: { min: number; max: number; total: number }, wanted: number) =>
    Math.min(group.max, Math.max(group.min, group.total + wanted)) - group.total;
  
  const resize = (tree: any, path: readonly string[], by: number) =>
    withModelCount(tree, path, Math.max(0, countAt(tree, path) + by), index);
  
  const taken = own && companions.length ? clamped(own, change) : change;
  let left = change - taken;
  
  let result = resize(selection, squad, taken);
  for (const group of companions) {
    const by = clamped(group, left);
    left -= by;
    if (by) result = resize(result, group.adjust, by);
  }
  
  return result;
}

/**
 * Grow companion groups when squad has spare capacity
 */
export function grownCompanions(
  selection: any,
  squad: readonly string[],
  spare: number,
  index: CatalogueIndex,
  context?: any
): any {
  const modelPaths = (node: any, trail: string[]): string[][] =>
    (node.selections ?? []).flatMap((child: any) => {
      const here = [...trail, child.id];
      const def = index.definitions.get(child.id);
      const isModel = def && resolve(def, index).type === 'model';
      return [...(isModel ? [here] : []), ...modelPaths(child, here)];
    });
  
  let grown = selection;
  let left = spare;
  
  for (const path of modelPaths(selection, [])) {
    const def = index.definitions.get(path[path.length - 1]!);
    if (!def) continue;
    const resolved = resolve(def, index);
    if (resolved.type !== 'model') continue;
    
    const count = countAt(grown, path);
    if (left <= 0 || path.join('/') === squad.join('/')) continue;
    
    const most = maximumCountAt(grown, path, def, index, context) ?? count;
    if (most === count || most === -1) continue;
    
    const opened = Math.min(left, Math.max(0, most - count));
    if (!opened) continue;
    
    grown = withModelCount(grown, path, count + opened, index);
    left -= opened;
  }
  
  return grown;
}

/**
 * Update model count at a path
 */
export function withModelCount(
  selection: any,
  path: readonly string[],
  count: number,
  index: CatalogueIndex
): any {
  if (path.length === 0) return { ...selection, count };
  
  const [head, ...tail] = path;
  const childIndex = selection.selections?.findIndex((c: any) => c.id === head) ?? -1;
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
 * Get fixed composition sizes and bundle key
 */
export function fixedComposition(
  entryId: string,
  selection: any,
  index: CatalogueIndex,
  context?: any
): { sizes: number[]; bundleKey: string | null } {
  const composition = findCompositionChoice(selection, index);
  if (!composition) return { sizes: [], bundleKey: null };
  
  const fielded = (tree: any) => modelCountOf(tree, index);
  const counts = [fielded(selection)];
  
  const compositionDef = composition.definition;
  const compositionOpts = childrenOf(compositionDef, index);
  
  for (const opt of compositionOpts) {
    const withChoice = withUnitChoice(selection, composition.path.join('/'), opt.id, index, context);
    counts.push(fielded(withChoice));
  }
  
  const sizes = [...new Set(counts)].sort((a, b) => a - b);
  const bundleKey = compositionDef.modifiers?.some(m => m.field === 'bundles-models') 
    ? composition.path.join('/') 
    : null;
  
  return { sizes, bundleKey };
}

/**
 * Fit model groups to squad size bounds
 */
export function withFittedModelGroups(
  entryId: string,
  selection: any,
  index: CatalogueIndex,
  context?: any
): any {
  return unitChoices(entryId, selection, index, context).reduce((tree, choice) => {
    if (choice.options.some(o => o.profile === undefined)) return tree;
    const held = choice.options.reduce((total, opt) => total + opt.count, 0);
    const bounds = selectionCountBoundsAt(tree, choice.key.split('/'), index, context);
    if (!bounds) return tree;
    const wanted = Math.min(bounds.maximum ?? held, Math.max(held, bounds.minimum ?? 0));
    if (wanted === held) return tree;
    
    const ordered = [...choice.options].sort((a, b) => b.count - a.count || (b.default ? 1 : 0) - (a.default ? 1 : 0));
    let left = wanted;
    const counts: Record<string, number> = {};
    for (const opt of ordered) {
      const kept = Math.min(opt.count, left);
      left -= kept;
      counts[opt.id] = kept;
    }
    counts[ordered[0]!.id]! += left;
    return withUnitSpread(tree, choice.key, counts, index, context);
  }, selection);
}

/**
 * Get composition request for a spread key
 */
export function compositionRequest(
  selection: any,
  key: string,
  index: CatalogueIndex
): { key: string; options: Map<string, string> } | null {
  const ids = key.split('/');
  let parent: Definition | undefined;
  let changed = false;
  let path: string[] = [];

  for (let at = 0; at < ids.length; at++) {
    const id = ids[at]!;
    if (!parent) {
      parent = index.definitions.get(id);
      path.push(id);
      continue;
    }
    const target = resolve(parent, index);
    const options = childrenOf(parent, index);
    const composition = target.type === undefined && isUnitCompositionChoice({
      name: target.name ?? '',
      options: options.map(o => ({ name: resolve(o.definition, index).name })),
    });

    const held = composition ? selectionAt(selection, path)?.selections?.filter(c => (c.count ?? 1) > 0) : undefined;
    const next: Option | undefined = held?.length === 1
      ? options.find(o => o.id === held[0]!.id)
      : changed
        ? equivalent(id, options, index)
        : options.find(o => o.id === id);

    if (!next) return null;
    changed = changed || next.id !== id;
    parent = next.definition;
    path.push(next.id);
  }

  return { key: path.join('/'), options: new Map() };
}

function equivalent(id: string, options: Option[], index: CatalogueIndex): Option | undefined {
  const source = index.definitions.get(id);
  if (!source) return undefined;
  const target = resolve(source, index);
  const matches = options.filter(opt => {
    const candidate = resolve(opt.definition, index);
    return candidate.name === target.name && candidate.type === target.type;
  });
  return options.find(o => o.id === id) ?? (matches.length === 1 ? matches[0] : undefined);
}

/**
 * Count total models in a selection tree
 */
export function modelCountOf(selection: any, index: CatalogueIndex): number {
  function count(node: any): number {
    return (node.count ?? 1) + (node.selections?.reduce((sum: number, child: any) => sum + count(child), 0) ?? 0);
  }
  return count(selection);
}
