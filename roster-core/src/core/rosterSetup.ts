/**
 * Roster Setup
 * 
 * Faction selection, battle size, detachments, and disposition setup.
 */

import type { CatalogueIndex, Definition } from '../types';

export interface RosterSetup {
  factionId: string;
  subfactionId?: string;
  limit: number;
  detachmentIds: string[];
  dispositionId?: string;
  pointsBudget?: number;
}

export interface FactionInfo {
  id: string;
  name: string;
  subfactions: SubfactionInfo[];
  detachments: DetachmentInfo[];
}

export interface SubfactionInfo {
  id: string;
  name: string;
}

export interface DetachmentInfo {
  id: string;
  name: string;
  points: number;
  detachmentPoints: number;
  rules: string[];
  enhancements: EnhancementInfo[];
}

export interface EnhancementInfo {
  id: string;
  name: string;
  description: string;
  cost: number;
}

/**
 * Get all factions from the catalogue
 */
export function getFactions(index: CatalogueIndex): FactionInfo[] {
  // Would query the catalogue for faction entries
  return [];
}

/**
 * Get subfactions for a faction
 */
export function getSubfactions(index: CatalogueIndex, factionId: string): SubfactionInfo[] {
  return [];
}

/**
 * Get available detachments for a faction/subfaction at a points limit
 */
export function getDetachments(
  index: CatalogueIndex,
  factionId: string,
  subfactionId: string | undefined,
  limit: number
): DetachmentInfo[] {
  return [];
}

/**
 * Get force dispositions for a limit
 */
export function getDispositions(limit: number): DispositionInfo[] {
  return [];
}

export interface DispositionInfo {
  id: string;
  name: string;
  description: string;
  deployment: string;
  objectives: string;
}

/**
 * Validate a roster setup
 */
export function validateSetup(
  setup: RosterSetup,
  index: CatalogueIndex
): { valid: boolean; errors: string[] } {
  const errors: string[] = [];
  
  if (!setup.factionId) errors.push('Faction is required');
  if (setup.limit < 500 || setup.limit > 10000) errors.push('Invalid points limit');
  if (setup.detachmentIds.length === 0) errors.push('At least one detachment required');
  if (setup.detachmentIds.length > 3) errors.push('Maximum 3 detachments');
  
  return { valid: errors.length === 0, errors };
}

/**
 * Get default setup for a faction
 */
export function getDefaultSetup(factionId: string, limit: number = 2000): RosterSetup {
  return {
    factionId,
    limit,
    detachmentIds: [],
    pointsBudget: limit,
  };
}