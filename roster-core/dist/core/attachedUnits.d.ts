/**
 * Attached Units
 *
 * Handles leaders, bodyguards, transports, and embarked units.
 */
import type { RosterPick } from '../types';
export interface AttachedUnit {
    pick: RosterPick;
    hostIndex: number;
    type: 'leader' | 'bodyguard' | 'transport' | 'embarked';
}
/**
 * Get all units attached to a given unit
 */
export declare function attachedUnits(picks: readonly RosterPick[], index: number): AttachedUnit[];
/**
 * Get the host unit for an attached unit
 */
export declare function attachmentHost(picks: readonly RosterPick[], index: number): RosterPick | undefined;
/**
 * Get all units embarked in a transport
 */
export declare function embarkedUnits(picks: readonly RosterPick[], transportIndex: number): RosterPick[];
/**
 * Get the transport a unit is embarked in
 */
export declare function transportOf(picks: readonly RosterPick[], index: number): RosterPick | undefined;
/**
 * Validate attachment legality
 */
export declare function validateAttachments(picks: readonly RosterPick[]): {
    valid: boolean;
    errors: string[];
};
/**
 * Get all attached units for a host (recursive)
 */
export declare function getAllAttached(picks: readonly RosterPick[], hostIndex: number): RosterPick[];
/**
 * Count total models in a unit including attached
 */
export declare function totalModelsWithAttached(picks: readonly RosterPick[], index: number): number;
//# sourceMappingURL=attachedUnits.d.ts.map