/**
 * Collective Utilities
 * 
 * Scale factors, model ownership, and collective mechanics for units.
 */

import type { CatalogueIndex, Definition } from '../types';
import { childrenOf, resolve } from './definitions';

/**
 * Get the scale factor for a child definition within a parent
 */
export function scaleOf(
  childDef: Definition,
  parentDef: Definition,
  index: CatalogueIndex,
  carriers: number
): number {
  const modifier = childDef.modifiers?.find((m) => m.field === 'scale');
  if (modifier && typeof modifier.value === 'number') {
    return modifier.value;
  }
  return 1;
}

/**
 * Get the carrier model that owns a given path
 */
export function modelOwnerOf(
  trail: readonly string[],
  index: CatalogueIndex
): { id: string; name: string; profile: string | null } | null {
  // Walk up the trail to find the owning model
  for (let i = trail.length - 1; i >= 0; i--) {
    const def = index.definitions.get(trail[i]!);
    if (def && resolve(def, index).type === 'model') {
      return { id: def.id, name: def.name, profile: def.profiles?.[0]?.name ?? null };
    }
  }
  return null;
}

/**
 * Get the model profile name from a definition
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
  const modifier = definition.modifiers?.find((m) => m.field === 'replaces-squadmate');
  return typeof modifier?.value === 'boolean' && modifier.value === true;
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

/**
 * Check if a choice is a roster toggle (Warlord, etc.)
 */
export function isRosterToggle(name: string): boolean {
  return name.toLowerCase().includes('warlord');
}