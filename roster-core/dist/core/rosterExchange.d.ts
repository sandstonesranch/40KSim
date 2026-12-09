/**
 * Roster Exchange
 *
 * Import/Export roster codes (PR codes), QR codes, and import links.
 * Compressed, URL-safe base64 encoding.
 */
import type { RosterExchange, RosterPick } from '../types';
export declare const ROSTER_EXCHANGE_MAX_CODE_LENGTH = 12000;
export declare const ROSTER_EXCHANGE_QR_MAX_LENGTH = 2000;
export type { RosterExchange };
export declare class RosterExchangeError extends Error {
    readonly problem: 'malformed' | 'oversized' | 'unsupported-version';
    constructor(problem: 'malformed' | 'oversized' | 'unsupported-version', message: string);
}
export declare const ROSTER_EXCHANGE_RULES_UNAVAILABLE = "This roster uses a rules version that is not available here. Ask the sender to convert it to a current rules version, or to send army text instead.";
/**
 * Encode a roster into a PR exchange code
 */
export declare function encodeRosterExchange(roster: {
    name: string;
    catalogueId: string;
    detachmentIds: readonly string[];
    disposition: string | null;
    borrowedDetachmentId?: string | null;
    limit: number;
    pointsBudget?: number | null;
    points?: number | null;
    waivedRules?: readonly string[];
    optionalRules?: readonly string[];
    picks: readonly RosterPick[];
}): Promise<string>;
/**
 * Generate import link for a roster code
 */
export declare function rosterExchangeLink(origin: string, code: string): string;
export declare function isRosterExchangeCode(text: string): boolean;
/**
 * Decode a roster exchange code
 */
export declare function decodeRosterExchange(text: string): Promise<RosterExchange>;
/**
 * Decode army text from another site's import link
 */
export declare function decodeImportLinkText(encoded: string): Promise<string | null>;
/**
 * Encode army text for another site's import link
 */
export declare function encodeImportLinkText(text: string): Promise<string>;
//# sourceMappingURL=rosterExchange.d.ts.map