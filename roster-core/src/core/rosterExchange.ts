/**
 * Roster Exchange
 * 
 * Import/Export roster codes (PR codes), QR codes, and import links.
 * Compressed, URL-safe base64 encoding.
 */

import { z } from 'zod';
import type { RosterExchange, RosterPick } from '../types';

const ROSTER_EXCHANGE_VERSION = 2;
const ROSTER_EXCHANGE_BUDGET_VERSION = 2;
export const ROSTER_EXCHANGE_MAX_CODE_LENGTH = 12_000;
export const ROSTER_EXCHANGE_QR_MAX_LENGTH = 2_000;
const MAX_PAYLOAD_BYTES = 100_000;
const MAX_LINK_TEXT_BYTES = 200_000;
const MAX_PICKS = 100;
const PREFIX = 'PR';

const ROSTER_NAME_MAX_LENGTH = 100;
const POINTS_BUDGET_MIN = 0;
const POINTS_BUDGET_MAX = 100_000;
const DETACHMENTS_MAX = 10;

const FORMAT_RULE_IDS = ['points-limit', 'max-detachments', 'detachment-points'] as const;
const OPTIONAL_RULE_IDS = ['battle-tactics', 'characters', 'fortifications'] as const;

const idSchema = z.string().min(1).max(200);
const detachmentIdSchema = z.string().min(1).max(200);
const rosterLimitSchema = z.number().int().min(500).max(10_000);

const rosterPickSchema = z.object({
  entryId: idSchema,
  catalogueId: idSchema.optional(),
  models: z.number().int().min(1).max(100).optional(),
  choices: z.record(z.string()).optional(),
  spreads: z.record(z.record(z.number().int().min(0).max(100))).optional(),
  toggles: z.record(z.number().int().min(0).max(1)).optional(),
  attachedTo: z.number().int().min(0).optional(),
  embarkedIn: z.number().int().min(0).optional(),
  nickname: z.string().max(80).optional(),
  note: z.string().max(500).optional(),
  floor: z.literal(true).optional(),
  vs: z.object({
    models: z.record(z.number().int().min(1).max(100)),
    options: z.record(z.record(z.number().int().min(0).max(100))),
    enhancement: idSchema.optional(),
    allegiance: idSchema.optional(),
    warlord: idSchema.optional(),
    carrierGuessed: z.object({ item: idSchema, kind: idSchema }).optional(),
  }).optional(),
  translatedVs: z.object({
    models: z.record(z.number().int().min(1).max(100)),
    options: z.record(z.record(z.number().int().min(0).max(100))),
    enhancement: idSchema.optional(),
    allegiance: idSchema.optional(),
    warlord: idSchema.optional(),
  }).optional(),
  rulesVersion: z.string().optional(),
});

const payloadSchema = z.object({
  name: z.string().max(ROSTER_NAME_MAX_LENGTH),
  catalogueId: idSchema,
  detachmentIds: z.array(detachmentIdSchema).max(DETACHMENTS_MAX),
  disposition: idSchema.nullable(),
  borrowedDetachmentId: detachmentIdSchema.nullable(),
  limit: rosterLimitSchema,
  pointsBudget: z.number().int().min(POINTS_BUDGET_MIN).max(POINTS_BUDGET_MAX).optional(),
  points: z.number().int().min(0).max(100_000).nullable(),
  waivedRules: z.array(z.enum(FORMAT_RULE_IDS)).max(FORMAT_RULE_IDS.length),
  optionalRules: z.array(z.enum(OPTIONAL_RULE_IDS)).max(OPTIONAL_RULE_IDS.length),
  picks: z.array(rosterPickSchema).max(MAX_PICKS),
});

const exchangeSchema = payloadSchema.refine(
  (payload) => !pointsBudgetError(payload.limit, payload.pointsBudget),
  { message: 'Invalid points budget for this limit' }
);

export type { RosterExchange };

export class RosterExchangeError extends Error {
  constructor(
    public readonly problem: 'malformed' | 'oversized' | 'unsupported-version',
    message: string,
  ) {
    super(message);
    this.name = 'RosterExchangeError';
  }
}

export const ROSTER_EXCHANGE_RULES_UNAVAILABLE =
  'This roster uses a rules version that is not available here. Ask the sender to convert it to a current rules version, or to send army text instead.';

function pointsBudgetError(limit: number, pointsBudget?: number | null): boolean {
  if (pointsBudget === undefined || pointsBudget === null) return false;
  if (limit <= 500) return pointsBudget !== limit;
  if (limit <= 1000) return pointsBudget < limit || pointsBudget > limit + 50;
  return pointsBudget < limit - 50 || pointsBudget > limit + 100;
}

function customPointsBudget(limit: number, pointsBudget?: number | null): number | null {
  if (pointsBudget === undefined || pointsBudget === null) return null;
  if (pointsBudget === limit) return null;
  return pointsBudget;
}

function malformed(): RosterExchangeError {
  return new RosterExchangeError(
    'malformed',
    'This exchange code is incomplete or damaged. Copy the whole code again or scan its QR code.'
  );
}

function oversized(): RosterExchangeError {
  return new RosterExchangeError(
    'oversized',
    `This exchange code is longer than ${ROSTER_EXCHANGE_MAX_CODE_LENGTH.toLocaleString('en')} characters, the most a roster code can be.`
  );
}

function toBase64Url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=/g, '');
}

function fromBase64Url(str: string): Uint8Array {
  const padded = str.replace(/-/g, '+').replace(/_/g, '/');
  const binary = atob(padded);
  return new Uint8Array([...binary].map(c => c.charCodeAt(0)));
}

async function compress(bytes: Uint8Array): Promise<Uint8Array> {
  const stream = new CompressionStream('deflate-raw');
  const writer = stream.writable.getWriter();
  await writer.write(bytes);
  await writer.close();
  const reader = stream.readable.getReader();
  const chunks: Uint8Array[] = [];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
  }
  const total = chunks.reduce((sum, c) => sum + c.byteLength, 0);
  const result = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return result;
}

async function decompress(bytes: Uint8Array): Promise<Uint8Array> {
  const stream = new DecompressionStream('deflate-raw');
  const writer = stream.writable.getWriter();
  await writer.write(bytes);
  await writer.close();
  const reader = stream.readable.getReader();
  const chunks: Uint8Array[] = [];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
  }
  const total = chunks.reduce((sum, c) => sum + c.byteLength, 0);
  const result = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return result;
}

/**
 * Encode a roster into a PR exchange code
 */
export async function encodeRosterExchange(roster: {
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
}): Promise<string> {
  const pointsBudget = customPointsBudget(roster.limit, roster.pointsBudget);
  
  const payload = exchangeSchema.parse({
    name: roster.name,
    catalogueId: roster.catalogueId,
    detachmentIds: roster.detachmentIds,
    disposition: roster.disposition,
    borrowedDetachmentId: roster.borrowedDetachmentId ?? null,
    limit: roster.limit,
    ...(pointsBudget === null ? {} : { pointsBudget }),
    points: roster.points ?? null,
    waivedRules: roster.waivedRules ?? [],
    optionalRules: roster.optionalRules ?? [],
    picks: withoutUnitNotes(roster.picks),
  });
  
  const json = JSON.stringify(payload);
  const compressed = await compress(new TextEncoder().encode(json));
  const encoded = toBase64Url(compressed);
  
  return `${PREFIX}${pointsBudget === null ? 1 : ROSTER_EXCHANGE_BUDGET_VERSION}.${encoded}`;
}

/**
 * Generate import link for a roster code
 */
export function rosterExchangeLink(origin: string, code: string): string {
  return `${origin}/rosters#code=${code}`;
}

/**
 * Check if text is a roster exchange code
 */
const CODE_REGEX = /^(?:https?:\/\/[^\s#]+#code=)?PR(\d{1,4})\.(\S*)$/;
export function isRosterExchangeCode(text: string): boolean {
  return CODE_REGEX.test(text.trim());
}

/**
 * Decode a roster exchange code
 */
export async function decodeRosterExchange(text: string): Promise<RosterExchange> {
  const trimmed = text.trim();
  if (trimmed.length > ROSTER_EXCHANGE_MAX_CODE_LENGTH + 200) throw oversized();
  
  const match = CODE_REGEX.exec(trimmed);
  if (!match) throw malformed();
  
  const version = Number(match[1]);
  if (version < 1 || version > ROSTER_EXCHANGE_VERSION) {
    throw new RosterExchangeError(
      'unsupported-version',
      version > ROSTER_EXCHANGE_VERSION
        ? `This exchange code uses format ${version}, which this version cannot read. Update the app and try again.`
        : `This exchange code uses format ${version}, which is no longer supported. Ask for a new code.`,
    );
  }
  
  const body = match[2]!;
  if (body.length > ROSTER_EXCHANGE_MAX_CODE_LENGTH) throw oversized();
  if (!/^[A-Za-z0-9_-]+$/.test(body)) throw malformed();
  
  let raw: unknown;
  try {
    const bytes = fromBase64Url(body);
    if (bytes.length > MAX_PAYLOAD_BYTES) throw oversized();
    const decompressed = await decompress(bytes);
    const json = new TextDecoder('utf-8', { fatal: true }).decode(decompressed);
    raw = JSON.parse(json);
  } catch (error) {
    if (error instanceof RosterExchangeError) throw error;
    throw malformed();
  }
  
  if (raw && typeof raw === 'object' && 'picks' in raw && Array.isArray((raw as any).picks) && (raw as any).picks.length > MAX_PICKS) {
    throw new RosterExchangeError(
      'oversized',
      `This exchange code holds ${(raw as any).picks.length} entries; a roster can contain at most ${MAX_PICKS}.`
    );
  }
  
  const parsed = exchangeSchema.safeParse(raw);
  if (!parsed.success) throw malformed();
  
  return sentRosterIds(parsed.data);
}

function withoutUnitNotes(picks: readonly RosterPick[]): RosterPick[] {
  return picks.map(({ note, ...pick }) => pick);
}

function sentRosterIds<T extends RosterExchange>(roster: T): T {
  // In a real implementation, this would remap IDs to current catalogue versions
  return roster;
}

/**
 * Decode army text from another site's import link
 */
export async function decodeImportLinkText(encoded: string): Promise<string | null> {
  try {
    const bytes = fromBase64Url(encoded);
    const stream = new DecompressionStream('deflate');
    const writer = stream.writable.getWriter();
    await writer.write(bytes);
    await writer.close();
    const reader = stream.readable.getReader();
    const chunks: Uint8Array[] = [];
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
    }
    const total = chunks.reduce((sum, c) => sum + c.byteLength, 0);
    const result = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      result.set(chunk, offset);
      offset += chunk.byteLength;
    }
    return new TextDecoder('utf-8', { fatal: true }).decode(result);
  } catch {
    return null;
  }
}

/**
 * Encode army text for another site's import link
 */
export async function encodeImportLinkText(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  const stream = new CompressionStream('deflate');
  const writer = stream.writable.getWriter();
  await writer.write(bytes);
  await writer.close();
  const reader = stream.readable.getReader();
  const chunks: Uint8Array[] = [];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
  }
  const total = chunks.reduce((sum, c) => sum + c.byteLength, 0);
  const result = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return toBase64Url(result);
}