/**
 * The server numbers every broadcast with a rising state_version. Messages can arrive
 * out of order (an HTTP reply and a WebSocket broadcast race, or a snapshot lands after
 * a newer update), so anything not newer than what is already shown is dropped.
 *
 * Actions send the version they were made against as client_view_version. If the game
 * has moved on, the server refuses with 409 and the current state to resync from.
 *
 * Everything here is pure, so it can be tested with `node --test`.
 */

export const RESYNC_TOAST = 'Resynced — please try that again.';

/** A shown game: the newest state_version applied and the state it came with. */
export type VersionedView<S> = { lastSeen: number; state: S | null };

export type VersionDecision = {
  accepted: boolean;
  /** lastSeen after this message: its version if accepted, otherwise unchanged. */
  lastSeen: number;
  /** The message's own version, or null if it has none. */
  version: number | null;
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

/** The state_version on a server message, or null if it has none. */
export function readStateVersion(message: unknown): number | null {
  if (!isRecord(message)) return null;
  const version = message.state_version;
  return typeof version === 'number' && Number.isInteger(version) && version >= 0 ? version : null;
}

/**
 * Should this message be applied? Only if it is newer than lastSeen.
 *
 * A "snapshot" (sent when a socket connects) is also accepted at the same version: it is
 * the full state the server holds, so it is the starting point after a fresh load
 * (where lastSeen and the snapshot are often both 0). An older snapshot, from a socket
 * that reconnected while newer broadcasts were already applied, is still dropped.
 * Messages without a version are always applied and leave lastSeen as it was.
 */
export function acceptVersion(lastSeen: number, message: unknown): VersionDecision {
  const version = readStateVersion(message);
  if (version === null) return { accepted: true, lastSeen, version };
  const isSnapshot = isRecord(message) && message.type === 'snapshot';
  const accepted = isSnapshot ? version >= lastSeen : version > lastSeen;
  return { accepted, lastSeen: accepted ? version : lastSeen, version };
}

/** Apply a server message to a view if its version allows it. */
export function applyServerMessage<S>(
  view: VersionedView<S>,
  message: unknown,
): { accepted: boolean; view: VersionedView<S> } {
  const decision = acceptVersion(view.lastSeen, message);
  if (!decision.accepted) return { accepted: false, view };
  const state = isRecord(message) && isRecord(message.game_state) ? (message.game_state as S) : view.state;
  return { accepted: true, view: { lastSeen: decision.lastSeen, state } };
}

/** The detail of a stale-action 409 ({ detail: { detail: "stale", ... } }), else null. */
export function readStaleConflict(status: number, body: unknown): Record<string, unknown> | null {
  if (status !== 409 || !isRecord(body) || !isRecord(body.detail)) return null;
  return body.detail.detail === 'stale' ? body.detail : null;
}

export class StaleConflictWithoutState extends Error {
  constructor() {
    super('The game changed before your action arrived, and the server sent no state to resync from. Reload the page.');
    this.name = 'StaleConflictWithoutState';
  }
}

/**
 * Replace the view with the state a stale-action 409 carries. Unlike a message, this
 * may move lastSeen backwards (e.g. the server restarted from an older save), so the
 * client cannot get stuck ignoring the server. Throws, leaving the view alone, if the
 * refusal has no usable state.
 */
export function resyncFromConflict<S>(_view: VersionedView<S>, body: unknown): VersionedView<S> {
  const detail = isRecord(body) && isRecord(body.detail) ? body.detail : null;
  const version = readStateVersion(detail);
  if (!detail || !isRecord(detail.game_state) || version === null) {
    throw new StaleConflictWithoutState();
  }
  return { lastSeen: version, state: detail.game_state as S };
}

/** Thrown by an action refused as stale after the client has resynced and told the player. */
export class StaleViewError extends Error {
  constructor() {
    super(RESYNC_TOAST);
    this.name = 'StaleViewError';
  }
}
