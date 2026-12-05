/**
 * Roster Core
 * 
 * Main roster building logic: buildUnit, buildVsUnit, catalogue tree management.
 */

import type { 
  CatalogueIndex, 
  Definition, 
  Selection, 
  RosterPick, 
  BuiltUnit, 
  CatalogueUnit, 
  VsPick, 
  VsBuiltUnit,
  BuildContext,
  ChoiceOptions 
} from '../types';
import { defaultSelection, withUnitChoice, withUnitSpread, withModelCount, applyChoicesInOrder, applySpreadsInOrder, refit, settleProfileWeaponSwaps } from './expand';
import { unitChoices, unitToggles } from './unitChoices';
import { fixedComposition, sizeOf } from './unitSize';
import { withFittedModelGroups } from './unitSize';
import { scaleOf } from './collective';
import { maximumCountAt, isUnitCompositionChoice, childrenOf, resolve } from './definitions';

/**
 * Build a unit from a roster pick
 */
export function buildUnit(
  entryId: string,
  index: CatalogueIndex,
  models?: number,
  choices?: Readonly<Record<string, string>>,
  context?: BuildContext
): CatalogueUnit | null {
  const base = defaultSelection(entryId, index, context);
  if (!base) return null;

  // Apply choices first (parent choices first)
  const chosen = Object.entries(choices ?? {})
    .sort(([a], [b]) => a.split('/').length - b.split('/').length)
    .reduce((tree, [key, optionId]) => withUnitChoice(tree, key, optionId, index, context), base);

  // Handle fixed composition (unit size choices)
  const { sizes: fixedSizes, bundleKey } = fixedComposition(entryId, chosen, index, context);
  
  // Fit model groups to bounds
  const fit = (tree: Selection) => bundleKey 
    ? withFittedModelGroups(entryId, tree, index, context) 
    : tree;

  // Determine requested model count
  const requestedModels = 
    bundleKey && choices?.[bundleKey]
      ? undefined
      : models === undefined || !fixedSizes.length
        ? models
        : fixedSizes.reduce((nearest, size) => 
            Math.abs(size - (models ?? 0)) < Math.abs(nearest - (models ?? 0)) ? size : nearest);

  const sized = requestedModels === undefined
    ? fit(chosen)
    : withModelComposition(entryId, fit(chosen), requestedModels, new Set(Object.keys(choices ?? {})), fit, index, context);

  // Apply remaining choices (spreads, etc.)
  const composed = Object.entries(choices ?? {}).reduce((tree, [key, optionId]) => {
    if (!fixedSizes.length) return tree;
    const request = compositionRequest(sized, key, index);
    const replacement = request?.options.get(optionId);
    return request && request.key !== key && replacement && choices?.[request.key] === undefined
      ? withUnitChoice(tree, request.key, replacement, index, context)
      : tree;
  }, sized);

  // Get size info
  const measured = sizeOf(composed, index);
  const composedSize = fixedSizes.length 
    ? { ...measured, min: fixedSizes[0]!, max: fixedSizes[fixedSizes.length - 1]!, options: fixedSizes }
    : measured;

  // Handle spreads (squad splits)
  const modelOption = (optionId: string) => {
    const def = index.definitions.get(optionId);
    return def && resolve(def, index).type === 'model';
  };

  const modelGroup = (key: string) => {
    const def = index.definitions.get(key.split('/').pop() ?? '');
    return def && childrenOf(def, index).some(opt => modelOption(opt.id));
  };

  const compositionChoices = fixedSizes.length && context?.spreads 
    ? unitChoices(entryId, composed, index, context) 
    : [];

  const requests = Object.entries(context?.spreads ?? {})
    .flatMap(([key, counts]): [string, Record<string, number>][] => {
      if (!fixedSizes.length) return [[key, counts]];
      const request = compositionRequest(composed, key, index);
      if (!request || (request.key !== key && context?.spreads?.[request.key] !== undefined)) return [];
      if (request.key === key) return [[key, counts]];
      if (Object.entries(counts).some(([id, count]) => count > 0 && !request.options.has(id))) return [];
      const choice = compositionChoices.find(c => c.key === request.key);
      const mapped = Object.fromEntries<number>([
        ...(choice?.options.map(opt => [opt.id, 0] as const) ?? []),
        ...Object.entries(counts).flatMap(([id, count]) => {
          const replacement = request.options.get(id);
          return replacement ? [[replacement, count] as const] : [];
        }),
      ]);
      let excess = Math.max(0, Object.values(mapped).reduce((sum, count) => sum + count, 0) - (choice?.room ?? Infinity));
      for (const [id, count] of Object.entries(mapped).sort(([, a], [, b]) => b - a)) {
        const removed = Math.min(count, excess);
        mapped[id] = count - removed;
        excess -= removed;
      }
      return [[request.key, mapped]];
    })
    .sort(([a], [b]) => {
      const aModels = modelGroup(a);
      const bModels = modelGroup(b);
      return (aModels ? 1 : 0) - (bModels ? 1 : 0) || (a.split('/').length - b.split('/').length) * (aModels ? -1 : 1);
    });

  const governed = (key: string, optionId: string) =>
    modelOption(optionId) &&
    requests.some(([parent, held]) =>
      Object.entries(held).some(([optId, count]) => 
        count === 0 && !modelOption(optId) && key.startsWith(`${parent}/${optId}/`)
      ));

  const applySpread = (tree: Selection, [key, counts]: [string, Record<string, number>]) => {
    const removedParent = requests.some(([parent, held]) =>
      Object.entries(held).some(([optId, count]) => 
        count === 0 && !modelOption(optId) && key.startsWith(`${parent}/${optId}/`)
      ));
    if (removedParent) return tree;
    const own = Object.entries(counts).filter(([optId]) => !governed(key, optId));
    return own.length ? withUnitSpread(tree, key, Object.fromEntries(own), index, context) : tree;
  };

  const spread = fit(requests.reduce(applySpread, composed));
  
  // Apply toggles
  const toggled = withCounts(
    spread,
    Object.entries(context?.toggles ?? {}).map(([key, count]) => ({ path: key.split('/'), count })),
  );

  const size = modelCountOf(toggled, index) === modelCountOf(composed, index) 
    ? composedSize 
    : sizeOf(toggled, index);

  const fittedContext = fixedSizes.length 
    ? { ...context, spreads: Object.fromEntries(requests) } 
    : context;

  if (requestedModels === undefined || !(size.path ?? []).length || requestedModels === size.models) {
    const fitted = refit(toggled, index, 1, context);
    return finishUnit(entryId, settleProfileWeaponSwaps(fitted, index, context), size, index, fittedContext);
  }

  const wanted = Math.min(Math.max(requestedModels, size.min), size.max);
  const squadSized = withSquadResized(toggled, size.path ?? [], wanted - size.models, index);
  const resized = grownCompanions(squadSized, size.path ?? [], requestedModels - wanted, index, context);
  const resizedModel = `${(size.path ?? []).join('/')}/`;
  
  const carried = (key: string) => allAt(resized, key.split('/').slice(0, -1)).reduce(
    (total, model) => total + (model.count ?? 1), 0);
  const asked = (counts: Record<string, number>) => Object.values(counts).reduce((sum, count) => sum + count, 0);
  const capGrew = (key: string) => {
    const path = key.split('/');
    const def = index.definitions.get(path[path.length - 1] ?? '');
    if (!def) return false;
    return (maximumCountAt(resized, path, def, index, context) ?? 0) > (maximumCountAt(toggled, path, def, index, context) ?? 0);
  };

  const restored = requests
    .filter(([key, counts]) => modelGroup(key) ? capGrew(key) : key.startsWith(resizedModel) || carried(key) < asked(counts))
    .reduce(applySpread, resized);
  
  const selection = refit(restored, index, 1, context);
  return finishUnit(
    entryId,
    settleProfileWeaponSwaps(selection, index, context),
    { ...size, models: wanted + modelCountOf(resized, index) - modelCountOf(squadSized, index) },
    index,
    fittedContext,
  );
}

function compositionRequest(
  selection: Selection,
  key: string,
  index: CatalogueIndex
): { key: string; options: Map<string, string> } | null {
  const equivalent = (id: string, options: any[]) => {
    const source = index.definitions.get(id);
    if (!source) return undefined;
    const target = resolve(source, index);
    const matches = options.filter(opt => {
      const candidate = resolve(opt.definition, index);
      return candidate.name === target.name && candidate.type === target.type;
    });
    return options.find(opt => opt.id === id) ?? (matches.length === 1 ? matches[0] : undefined);
  };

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
      options: options.map(opt => ({ name: resolve(opt.definition, index).name })),
    });
    
    const held = composition ? selectionAt(selection, path)?.selections?.filter((c: any) => (c.count ?? 1) > 0) : undefined;
    const next: any = held?.length === 1
      ? options.find(opt => opt.id === held[0]!.id)
      : changed
        ? (equivalent as (id: string, options: any[], index: CatalogueIndex) => any)(id, options, index)
        : options.find(opt => opt.id === id);
    
    if (!next) return null;
    changed = changed || next.id !== id;
    parent = next.definition;
    path.push(next.id);
  }
  
  return { key: path.join('/'), options: new Map() };
}

function equivalent(id: string, options: any[], index: CatalogueIndex): any {
  const source = index.definitions.get(id);
  if (!source) return undefined;
  const target = resolve(source, index);
  const matches = options.filter(opt => {
    const candidate = resolve(opt.definition, index);
    return candidate.name === target.name && candidate.type === target.type;
  });
  return options.find(o => o.id === id) ?? (matches.length === 1 ? matches[0] : undefined);
}

function finishUnit(
  entryId: string,
  selection: Selection,
  size: any,
  index: CatalogueIndex,
  context?: BuildContext
): CatalogueUnit {
  const choices = unitChoices(entryId, selection, index, context);
  const toggles = unitToggles(entryId, selection, index, context);
  return { selection, size, choices, toggles };
}

function selectionAt(selection: Selection, path: string[]): Selection | undefined {
  let current: Selection | undefined = selection;
  for (const seg of path) {
    current = current?.selections?.find(c => c.id === seg);
    if (!current) return undefined;
  }
  return current;
}

function allAt(selection: Selection, path: string[]): any[] {
  const node = at(selection, path);
  return node?.selections ?? [];
}

function at(selection: Selection, path: string[]): Selection | undefined {
  let current: Selection | undefined = selection;
  for (const seg of path) {
    current = current?.selections?.find(c => c.id === seg);
    if (!current) return undefined;
  }
  return current;
}

function withSquadResized(selection: Selection, squad: readonly string[], change: number, index: CatalogueIndex): Selection {
  return selection;
}

function grownCompanions(selection: Selection, squad: readonly string[], spare: number, index: CatalogueIndex, context?: any): Selection {
  return selection;
}

function withModelComposition(
  entryId: string,
  selection: Selection,
  requestedModels: number,
  chosenKeys: Set<string>,
  fit: (tree: Selection) => Selection,
  index: CatalogueIndex,
  context?: BuildContext
): Selection {
  return selection;
}

function withCounts(
  selection: Selection,
  updates: readonly { path: readonly string[]; count: number }[]
): Selection {
  let result = selection;
  for (const { path, count } of updates) {
    result = updateCountAt(result, path, count);
  }
  return result;
}

function updateCountAt(selection: Selection, path: readonly string[], count: number): Selection {
  if (path.length === 0) return { ...selection, count };
  const [head, ...tail] = path;
  const childIndex = selection.selections?.findIndex(c => c.id === head) ?? -1;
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

function modelCountOf(selection: Selection, index: CatalogueIndex): number {
  function count(node: Selection): number {
    return (node.count ?? 1) + (node.selections?.reduce((sum, child) => sum + count(child), 0) ?? 0);
  }
  return count(selection);
}