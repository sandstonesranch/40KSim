// Run with: npm test   (Node's built-in test runner; no extra dependencies)
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  RESYNC_TOAST,
  StaleConflictWithoutState,
  StaleViewError,
  acceptVersion,
  applyServerMessage,
  readStaleConflict,
  readStateVersion,
  resyncFromConflict,
  type VersionedView,
} from '../src/utils/stateVersion.ts';

type State = { phase: string };

const update = (state_version: number, phase = `phase-${state_version}`) =>
  ({ type: 'state_update', state_version, game_state: { phase } });
const snapshot = (state_version: number, phase = `snapshot-${state_version}`) =>
  ({ type: 'snapshot', state_version, game_state: { phase } });

/** Feed messages through in order, as the WebSocket handler does. */
function play(view: VersionedView<State>, messages: unknown[]) {
  const applied: boolean[] = [];
  for (const message of messages) {
    const result = applyServerMessage<State>(view, message);
    applied.push(result.accepted);
    view = result.view;
  }
  return { view, applied };
}

const fresh: VersionedView<State> = { lastSeen: 0, state: null };

describe('applying server messages', () => {
  it('applies messages that arrive in order', () => {
    const { view, applied } = play(fresh, [update(1), update(2), update(3)]);
    assert.deepEqual(applied, [true, true, true]);
    assert.deepEqual(view, { lastSeen: 3, state: { phase: 'phase-3' } });
  });

  it('drops a message that arrives after a newer one', () => {
    const { view, applied } = play(fresh, [update(1), update(3), update(2)]);
    assert.deepEqual(applied, [true, true, false]);
    assert.deepEqual(view, { lastSeen: 3, state: { phase: 'phase-3' } });
  });

  it('drops a duplicate version (an action reply and its own broadcast)', () => {
    const { view, applied } = play(fresh, [update(4, 'from the reply'), update(4, 'from the broadcast')]);
    assert.deepEqual(applied, [true, false]);
    assert.deepEqual(view.state, { phase: 'from the reply' });
  });

  it('drops a lower version and leaves lastSeen and the state alone', () => {
    const shown: VersionedView<State> = { lastSeen: 9, state: { phase: 'current' } };
    const result = applyServerMessage<State>(shown, update(5));
    assert.equal(result.accepted, false);
    assert.equal(result.view, shown);
  });

  it('accepts the first snapshot, then drops a stale snapshot from a reconnect', () => {
    // Fresh load: lastSeen starts at 0 and the snapshot sets it.
    const first = applyServerMessage<State>(fresh, snapshot(0, 'start'));
    assert.equal(first.accepted, true);
    assert.equal(first.view.lastSeen, 0);
    assert.deepEqual(first.view.state, { phase: 'start' });

    // Play moves on, then the socket reconnects and an older snapshot lands late.
    const { view } = play(first.view, [update(1), update(2)]);
    const stale = applyServerMessage<State>(view, snapshot(1, 'old'));
    assert.equal(stale.accepted, false);
    assert.deepEqual(stale.view, { lastSeen: 2, state: { phase: 'phase-2' } });

    // A reconnect snapshot that is current or newer is applied.
    assert.equal(applyServerMessage<State>(view, snapshot(2)).accepted, true);
    assert.deepEqual(applyServerMessage<State>(view, snapshot(5)).view.lastSeen, 5);
  });

  it('applies messages without a version and keeps lastSeen', () => {
    const result = applyServerMessage<State>({ lastSeen: 4, state: null }, { game_state: { phase: 'x' } });
    assert.equal(result.accepted, true);
    assert.deepEqual(result.view, { lastSeen: 4, state: { phase: 'x' } });
  });

  it('a newer message without a game_state moves lastSeen but keeps the state', () => {
    const result = applyServerMessage<State>({ lastSeen: 1, state: { phase: 'kept' } }, { state_version: 2 });
    assert.deepEqual(result.view, { lastSeen: 2, state: { phase: 'kept' } });
  });

  it('acceptVersion reports the decision for messages with no state to apply', () => {
    assert.deepEqual(acceptVersion(3, update(4)), { accepted: true, lastSeen: 4, version: 4 });
    assert.deepEqual(acceptVersion(3, update(3)), { accepted: false, lastSeen: 3, version: 3 });
  });

  it('ignores versions that are not non-negative integers', () => {
    for (const bad of [null, 'x', [], {}, { state_version: '3' }, { state_version: -1 }, { state_version: 1.5 }]) {
      assert.equal(readStateVersion(bad), null, JSON.stringify(bad));
    }
  });
});

describe('a stale-action 409', () => {
  const conflict = {
    detail: {
      detail: 'stale',
      game_state: { phase: 'Charge' },
      state_version: 12,
      client_view_version: 9,
      player_names: { 1: 'Player 1', 2: 'Warboss' },
    },
  };

  it('replaces the state and moves lastSeenVersion to the server version', () => {
    const shown: VersionedView<State> = { lastSeen: 9, state: { phase: 'Shooting' } };
    assert.ok(readStaleConflict(409, conflict));

    const resynced = resyncFromConflict<State>(shown, conflict);

    assert.deepEqual(resynced, { lastSeen: 12, state: { phase: 'Charge' } });
    // The broadcast for that same change, arriving afterwards, is now a duplicate.
    assert.equal(applyServerMessage<State>(resynced, update(12)).accepted, false);
  });

  it('may move lastSeenVersion backwards (the server restarted from an older save)', () => {
    const ahead: VersionedView<State> = { lastSeen: 40, state: { phase: 'Shooting' } };
    assert.equal(resyncFromConflict<State>(ahead, conflict).lastSeen, 12);
  });

  it('without a game_state it raises and does not touch the state', () => {
    const shown: VersionedView<State> = { lastSeen: 9, state: { phase: 'Shooting' } };
    const before = structuredClone(shown);
    const noState = { detail: { detail: 'stale', state_version: 12 } };

    assert.ok(readStaleConflict(409, noState), 'still recognised as stale');
    assert.throws(() => resyncFromConflict<State>(shown, noState), StaleConflictWithoutState);
    assert.throws(() => resyncFromConflict<State>(shown, { detail: { detail: 'stale', game_state: {} } }));
    assert.deepEqual(shown, before);
  });

  it('only matches a 409 whose detail says "stale"', () => {
    assert.equal(readStaleConflict(409, { detail: 'The game is over.' }), null);
    assert.equal(readStaleConflict(409, { detail: { detail: 'other' } }), null);
    assert.equal(readStaleConflict(400, conflict), null);
    assert.equal(readStaleConflict(409, null), null);
  });

  it('the error thrown after a resync carries the toast text', () => {
    const error = new StaleViewError();
    assert.equal(error.message, RESYNC_TOAST);
    assert.equal(RESYNC_TOAST, 'Resynced — please try that again.');
  });
});
