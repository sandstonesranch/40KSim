/**
 * Attached Units
 * 
 * Handles leaders, bodyguards, transports, and embarked units.
 */

import type { RosterPick, Selection } from '../types';

export interface AttachedUnit {
  pick: RosterPick;
  hostIndex: number;
  type: 'leader' | 'bodyguard' | 'transport' | 'embarked';
}

/**
 * Get all units attached to a given unit
 */
export function attachedUnits(picks: readonly RosterPick[], index: number): AttachedUnit[] {
  const attached: AttachedUnit[] = [];
  
  for (let i = 0; i < picks.length; i++) {
    const pick = picks[i];
    if (pick.attachedTo === index) {
      attached.push({
        pick,
        hostIndex: index,
        type: detectAttachmentType(pick, picks),
      });
    }
  }
  
  return attached;
}

/**
 * Get the host unit for an attached unit
 */
export function attachmentHost(picks: readonly RosterPick[], index: number): RosterPick | undefined {
  const pick = picks[index];
  if (pick.attachedTo !== undefined) {
    return picks[pick.attachedTo];
  }
  return undefined;
}

/**
 * Get all units embarked in a transport
 */
export function embarkedUnits(picks: readonly RosterPick[], transportIndex: number): RosterPick[] {
  return picks.filter((pick, i) => pick.embarkedIn === transportIndex && i !== transportIndex);
}

/**
 * Get the transport a unit is embarked in
 */
export function transportOf(picks: readonly RosterPick[], index: number): RosterPick | undefined {
  const pick = picks[index];
  if (pick.embarkedIn !== undefined) {
    return picks[pick.embarkedIn];
  }
  return undefined;
}

/**
 * Detect attachment type from pick data
 */
function detectAttachmentType(pick: RosterPick, allPicks: readonly RosterPick[]): AttachedUnit['type'] {
  // Would check keywords, unit types, etc.
  if (pick.embarkedIn !== undefined) return 'embarked';
  return 'leader'; // Default
}

/**
 * Validate attachment legality
 */
export function validateAttachments(picks: readonly RosterPick[]): { valid: boolean; errors: string[] } {
  const errors: string[] = [];
  
  for (let i = 0; i < picks.length; i++) {
    const pick = picks[i];
    
    // Check attachedTo references valid index
    if (pick.attachedTo !== undefined) {
      if (pick.attachedTo < 0 || pick.attachedTo >= picks.length) {
        errors.push(`Unit ${pick.entryId} attached to invalid index ${pick.attachedTo}`);
      } else if (pick.attachedTo === i) {
        errors.push(`Unit ${pick.entryId} cannot attach to itself`);
      }
    }
    
    // Check embarkedIn references valid index
    if (pick.embarkedIn !== undefined) {
      if (pick.embarkedIn < 0 || pick.embarkedIn >= picks.length) {
        errors.push(`Unit ${pick.entryId} embarked in invalid index ${pick.embarkedIn}`);
      } else if (pick.embarkedIn === i) {
        errors.push(`Unit ${pick.entryId} cannot embark in itself`);
      }
    }
    
    // Can't be both attached and embarked
    if (pick.attachedTo !== undefined && pick.embarkedIn !== undefined) {
      errors.push(`Unit ${pick.entryId} cannot be both attached and embarked`);
    }
  }
  
  return { valid: errors.length === 0, errors };
}

/**
 * Get all attached units for a host (recursive)
 */
export function getAllAttached(picks: readonly RosterPick[], hostIndex: number): RosterPick[] {
  const attached: RosterPick[] = [];
  
  for (let i = 0; i < picks.length; i++) {
    if (picks[i].attachedTo === hostIndex) {
      attached.push(picks[i]);
      // Recursively get units attached to this one
      attached.push(...getAllAttached(picks, i));
    }
  }
  
  return attached;
}

/**
 * Count total models in a unit including attached
 */
export function totalModelsWithAttached(picks: readonly RosterPick[], index: number): number {
  const pick = picks[index];
  let total = pick.models ?? 1;
  
  for (let i = 0; i < picks.length; i++) {
    if (picks[i].attachedTo === index) {
      total += totalModelsWithAttached(picks, i);
    }
  }
  
  return total;
}