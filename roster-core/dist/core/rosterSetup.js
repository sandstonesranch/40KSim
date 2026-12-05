/**
 * Roster Setup
 *
 * Faction selection, battle size, detachments, and disposition setup.
 */
/**
 * Get all factions from the catalogue
 */
export function getFactions(index) {
    // Would query the catalogue for faction entries
    return [];
}
/**
 * Get subfactions for a faction
 */
export function getSubfactions(index, factionId) {
    return [];
}
/**
 * Get available detachments for a faction/subfaction at a points limit
 */
export function getDetachments(index, factionId, subfactionId, limit) {
    return [];
}
/**
 * Get force dispositions for a limit
 */
export function getDispositions(limit) {
    return [];
}
/**
 * Validate a roster setup
 */
export function validateSetup(setup, index) {
    const errors = [];
    if (!setup.factionId)
        errors.push('Faction is required');
    if (setup.limit < 500 || setup.limit > 10000)
        errors.push('Invalid points limit');
    if (setup.detachmentIds.length === 0)
        errors.push('At least one detachment required');
    if (setup.detachmentIds.length > 3)
        errors.push('Maximum 3 detachments');
    return { valid: errors.length === 0, errors };
}
/**
 * Get default setup for a faction
 */
export function getDefaultSetup(factionId, limit = 2000) {
    return {
        factionId,
        limit,
        detachmentIds: [],
        pointsBudget: limit,
    };
}
