// Run with: npm test   (Node's built-in test runner; no extra dependencies)
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  ACTIVE_GAME_SESSION_KEY,
  SESSION_EXPIRED_MESSAGE,
  checkSavedSession,
  loadSavedGameSession,
  playerTokenStorageKey,
  saveGameSession,
  type SavedGameSession,
  type SessionStorages,
} from '../src/utils/sessionResume.ts';

const API = 'http://api.test';
const SESSION: SavedGameSession = {
  game_id: 'game-1',
  player_id: 2,
  join_code: 'ABC123',
  started: true,
  token: 'token-abcdefghijklmnopqrstuvwxyz0123456789ABC',
};

class MemoryStorage {
  private items = new Map<string, string>();
  getItem(key: string) { return this.items.get(key) ?? null; }
  setItem(key: string, value: string) { this.items.set(key, value); }
  removeItem(key: string) { this.items.delete(key); }
}

function storedSession(): SessionStorages {
  const storages = { session: new MemoryStorage(), tokens: new MemoryStorage() };
  saveGameSession(storages, SESSION);
  return storages;
}

type Call = { url: string; authorization: string | undefined };

function answer(status: number, body: unknown = {}) {
  const calls: Call[] = [];
  const fetch = async (url: string, init?: RequestInit) => {
    calls.push({ url, authorization: (init?.headers as Record<string, string> | undefined)?.Authorization });
    return { status, ok: status >= 200 && status < 300, json: async () => body };
  };
  return { fetch, calls };
}

const ME = {
  game_id: 'game-1', player_id: 2, display_name: 'Warboss', join_code: 'ABC123',
  player_2_joined: true, game_configured: true,
};

describe('checkSavedSession', () => {
  for (const status of [401, 404]) {
    it(`clears the saved session and reports it expired on ${status}`, async () => {
      const storages = storedSession();
      const { fetch } = answer(status, { detail: 'nope' });

      const result = await checkSavedSession(SESSION, { apiUrl: API, storages, fetch });

      assert.deepEqual(result, { kind: 'expired', message: SESSION_EXPIRED_MESSAGE });
      assert.equal(result.kind === 'expired' && result.message, 'Session expired — join again');
      assert.equal(storages.session.getItem(ACTIVE_GAME_SESSION_KEY), null);
      assert.equal(storages.tokens.getItem(playerTokenStorageKey('game-1', 2)), null);
      assert.equal(loadSavedGameSession(storages), null);
    });
  }

  it('only clears the expired seat, not other saved tokens', async () => {
    const storages = storedSession();
    storages.tokens.setItem(playerTokenStorageKey('other-game', 1), 'keep-me');

    await checkSavedSession(SESSION, { apiUrl: API, storages, fetch: answer(401).fetch });

    assert.equal(storages.tokens.getItem(playerTokenStorageKey('other-game', 1)), 'keep-me');
  });

  it('keeps the session and returns who the token belongs to on 200', async () => {
    const storages = storedSession();
    const { fetch, calls } = answer(200, ME);

    const result = await checkSavedSession(SESSION, { apiUrl: API, storages, fetch });

    assert.equal(result.kind, 'valid');
    assert.equal(result.kind === 'valid' && result.me.player_id, 2);
    assert.deepEqual(loadSavedGameSession(storages), SESSION);
    assert.deepEqual(calls, [{ url: `${API}/api/engine/games/game-1/me`, authorization: `Bearer ${SESSION.token}` }]);
  });

  it('never clears the session when the network fails', async () => {
    const storages = storedSession();
    const fetch = async () => { throw new TypeError('Failed to fetch'); };

    const result = await checkSavedSession(SESSION, { apiUrl: API, storages, fetch });

    assert.equal(result.kind, 'unreachable');
    assert.deepEqual(loadSavedGameSession(storages), SESSION);
  });

  for (const status of [403, 429, 500, 502, 503]) {
    it(`never clears the session on ${status}`, async () => {
      const storages = storedSession();

      const result = await checkSavedSession(SESSION, { apiUrl: API, storages, fetch: answer(status).fetch });

      assert.equal(result.kind, 'unreachable');
      assert.deepEqual(loadSavedGameSession(storages), SESSION);
    });
  }

  it('keeps the session when a 200 has an unreadable body', async () => {
    const storages = storedSession();

    const result = await checkSavedSession(SESSION, { apiUrl: API, storages, fetch: answer(200, '<html>').fetch });

    assert.equal(result.kind, 'unreachable');
    assert.deepEqual(loadSavedGameSession(storages), SESSION);
  });

  it('rethrows an aborted request without touching storage', async () => {
    const storages = storedSession();
    const fetch = async () => { throw Object.assign(new Error('aborted'), { name: 'AbortError' }); };

    await assert.rejects(checkSavedSession(SESSION, { apiUrl: API, storages, fetch }), { name: 'AbortError' });
    assert.deepEqual(loadSavedGameSession(storages), SESSION);
  });
});
