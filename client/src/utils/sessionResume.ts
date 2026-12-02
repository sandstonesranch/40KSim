/**
 * Saving a player's game session in the browser, and checking it again on load.
 *
 * The session pointer (game_id, player_id, join code) is kept in sessionStorage, so a
 * refresh or a sleeping laptop resumes the game but a brand-new tab starts its own.
 * The player token is kept in localStorage under a key for that game and seat.
 *
 * This module has no imports and takes storage and fetch as arguments, so Node's
 * test runner can exercise it directly (see client/tests).
 */

export type SavedGameSession = {
  game_id: string;
  player_id: 1 | 2;
  join_code: string;
  started: boolean;
  token: string;
};

export type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

export type SessionStorages = {
  /** Holds the session pointer (sessionStorage in the browser). */
  session: StorageLike;
  /** Holds player tokens (localStorage in the browser). */
  tokens: StorageLike;
};

export const ACTIVE_GAME_SESSION_KEY = '40ksim_active_game_session';
export const SESSION_EXPIRED_MESSAGE = 'Session expired — join again';

export function playerTokenStorageKey(gameId: string, playerId: number) {
  return `40ksim_player_token:${gameId}:${playerId}`;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

/** The saved session, or null if there is none. Throws if what is saved is unreadable. */
export function loadSavedGameSession(storages: SessionStorages): SavedGameSession | null {
  const saved = storages.session.getItem(ACTIVE_GAME_SESSION_KEY);
  if (saved === null) return null;

  const parsed: unknown = JSON.parse(saved);
  if (
    !isRecord(parsed)
    || typeof parsed.game_id !== 'string'
    || (parsed.player_id !== 1 && parsed.player_id !== 2)
    || typeof parsed.join_code !== 'string'
    || typeof parsed.started !== 'boolean'
  ) {
    throw new Error('The saved game session is invalid. Join the game again with its room code.');
  }
  const token = storages.tokens.getItem(playerTokenStorageKey(parsed.game_id, parsed.player_id));
  if (!token) {
    throw new Error('The saved game session has no player token. Join the game again with its room code.');
  }
  return {
    game_id: parsed.game_id,
    player_id: parsed.player_id,
    join_code: parsed.join_code,
    started: parsed.started,
    token,
  };
}

export function saveGameSession(storages: SessionStorages, session: SavedGameSession) {
  storages.tokens.setItem(playerTokenStorageKey(session.game_id, session.player_id), session.token);
  storages.session.setItem(ACTIVE_GAME_SESSION_KEY, JSON.stringify({
    game_id: session.game_id,
    player_id: session.player_id,
    join_code: session.join_code,
    started: session.started,
  }));
}

/** Forget the saved session: its pointer and its token. */
export function clearSavedGameSession(storages: SessionStorages, session: Pick<SavedGameSession, 'game_id' | 'player_id'>) {
  storages.session.removeItem(ACTIVE_GAME_SESSION_KEY);
  storages.tokens.removeItem(playerTokenStorageKey(session.game_id, session.player_id));
}

export type WhoAmI = {
  game_id: string;
  player_id: 1 | 2;
  display_name: string | null;
  join_code: string;
  player_2_joined: boolean;
  game_configured: boolean;
};

export type ResumeCheck =
  /** The token is good. */
  | { kind: 'valid'; me: WhoAmI }
  /** The server said 401 or 404. The saved session has been cleared. */
  | { kind: 'expired'; message: string }
  /** The server could not be reached or answered with something else. Nothing was cleared. */
  | { kind: 'unreachable'; error: unknown };

type FetchLike = (input: string, init?: RequestInit) => Promise<Pick<Response, 'status' | 'ok' | 'json'>>;

/**
 * Ask the server whether the saved session still works (GET /api/engine/games/{id}/me).
 *
 * Only an explicit 401 (token not valid) or 404 (game gone) clears the saved session.
 * A network failure, a 5xx or any other answer leaves it alone, so a flaky connection
 * never logs the player out. An aborted request is rethrown.
 */
export async function checkSavedSession(
  session: SavedGameSession,
  options: { apiUrl: string; storages: SessionStorages; fetch: FetchLike; signal?: AbortSignal },
): Promise<ResumeCheck> {
  let response: Awaited<ReturnType<FetchLike>>;
  try {
    response = await options.fetch(
      `${options.apiUrl}/api/engine/games/${encodeURIComponent(session.game_id)}/me`,
      { headers: { Authorization: `Bearer ${session.token}` }, signal: options.signal },
    );
  } catch (error) {
    if (isAbortError(error)) throw error;
    return { kind: 'unreachable', error };
  }

  if (response.status === 401 || response.status === 404) {
    clearSavedGameSession(options.storages, session);
    return { kind: 'expired', message: SESSION_EXPIRED_MESSAGE };
  }
  if (!response.ok) {
    return { kind: 'unreachable', error: new Error(`The server answered ${response.status}.`) };
  }
  const body: unknown = await response.json().catch(() => null);
  if (!isRecord(body) || (body.player_id !== 1 && body.player_id !== 2) || typeof body.game_id !== 'string') {
    return { kind: 'unreachable', error: new Error('The server sent an unreadable session check.') };
  }
  return {
    kind: 'valid',
    me: {
      game_id: body.game_id,
      player_id: body.player_id,
      display_name: typeof body.display_name === 'string' ? body.display_name : null,
      join_code: typeof body.join_code === 'string' ? body.join_code : session.join_code,
      player_2_joined: body.player_2_joined === true,
      game_configured: body.game_configured === true,
    },
  };
}

export function isAbortError(error: unknown) {
  return typeof error === 'object' && error !== null && (error as { name?: unknown }).name === 'AbortError';
}
