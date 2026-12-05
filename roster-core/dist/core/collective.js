/**
 * Collective Utilities
 *
 * Scale factors, model ownership, and collective mechanics for units.
 */
import { resolve } from './definitions';
/**
 * Get the scale factor for a child definition within a parent
 */
export function scaleOf(childDef, parentDef, index, carriers) {
    const modifier = childDef.modifiers?.find((m) => m.field === 'scale');
    if (modifier && typeof modifier.value === 'number') {
        return modifier.value;
    }
    return 1;
}
/**
 * Get the carrier model that owns a given path
 */
export function modelOwnerOf(trail, index) {
    // Walk up the trail to find the owning model
    for (let i = trail.length - 1; i >= 0; i--) {
        const def = index.definitions.get(trail[i]);
        if (def && resolve(def, index).type === 'model') {
            return { id: def.id, name: def.name, profile: def.profiles?.[0]?.name ?? null };
        }
    }
    return null;
}
/**
 * Get the model profile name from a definition
 */
export function modelProfileOf(definition, index) {
    return definition.profiles?.[0]?.name ?? null;
}
/**
 * Check if a definition replaces a squadmate
 */
export function replacesSquadmate(definition, siblings, index) {
    const modifier = definition.modifiers?.find((m) => m.field === 'replaces-squadmate');
    return typeof modifier?.value === 'boolean' && modifier.value === true;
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
/**
 * Check if a choice is a roster toggle (Warlord, etc.)
 */
export function isRosterToggle(name) {
    return name.toLowerCase().includes('warlord');
}
