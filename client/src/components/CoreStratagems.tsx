import { useState, type ReactNode } from 'react';

/**
 * Core Stratagems (Warhammer 40,000 11th edition core rules, section 15).
 * The server checks every rule; this panel only offers sensible choices.
 */

type StratagemUnit = {
  instance_id: string;
  name: string;
  team: number;
  keywords: string[];
  current_wounds: number;
  is_deployed: boolean;
  is_in_reserves: boolean;
  is_embarked: boolean;
  is_battle_shocked: boolean;
  is_in_melee: boolean;
  has_charged: boolean;
  has_shot: boolean;
  has_fought: boolean;
  has_advanced: boolean;
};

type StratagemGameState = {
  turn: number;
  phase: string;
  active_player: number;
  player_1_cp: number;
  player_2_cp: number;
  player_1_units: StratagemUnit[];
  player_2_units: StratagemUnit[];
  fight_available_unit_ids: string[];
  fight_active_player: number;
  battle_shock_pending_unit_ids?: string[];
};

type Props = {
  gameState: StratagemGameState;
  playerId: 1 | 2;
  busy: boolean;
  runStratagem: (action: string, data: Record<string, unknown>, label: string) => Promise<void>;
};

const hasKeyword = (unit: StratagemUnit, ...wanted: string[]) =>
  unit.keywords.some(keyword => wanted.some(word => keyword.trim().toLowerCase() === word.toLowerCase()));

const onBattlefield = (unit: StratagemUnit) =>
  unit.current_wounds > 0 && unit.is_deployed && !unit.is_in_reserves && !unit.is_embarked;

function UnitSelect({ units, value, onChange, label }: {
  units: StratagemUnit[];
  value: string;
  onChange: (value: string) => void;
  label: string;
}) {
  return (
    <select aria-label={label} value={value} onChange={event => onChange(event.target.value)}>
      <option value="">{units.length ? `— ${label} —` : 'NO ELIGIBLE UNITS'}</option>
      {units.map(unit => (
        <option key={unit.instance_id} value={unit.instance_id}>{unit.name}</option>
      ))}
    </select>
  );
}

export function CoreStratagems({ gameState, playerId, busy, runStratagem }: Props) {
  const [choice, setChoice] = useState<Record<string, string>>({});
  const pick = (key: string) => choice[key] ?? '';
  const setPick = (key: string) => (value: string) => setChoice(current => ({ ...current, [key]: value }));

  const mine = playerId === 1 ? gameState.player_1_units : gameState.player_2_units;
  const enemies = (playerId === 1 ? gameState.player_2_units : gameState.player_1_units).filter(onBattlefield);
  const myTurn = gameState.active_player === playerId;
  const phase = gameState.phase;
  const cp = playerId === 1 ? gameState.player_1_cp : gameState.player_2_cp;
  const pending = new Set(gameState.battle_shock_pending_unit_ids ?? []);

  const bravery = mine.filter(unit => pending.has(unit.instance_id));
  const throwers = mine.filter(unit => onBattlefield(unit) && hasKeyword(unit, 'Grenades', 'Explosives')
    && !unit.has_shot && !unit.has_advanced && !unit.is_in_melee);
  const smokers = mine.filter(unit => onBattlefield(unit) && hasKeyword(unit, 'Smoke'));
  const challengers = mine.filter(unit => hasKeyword(unit, 'Character')
    && gameState.fight_available_unit_ids.includes(unit.instance_id));
  const counterattackers = mine.filter(unit => onBattlefield(unit) && !unit.has_fought && (unit.is_in_melee || unit.has_charged));
  const rammers = mine.filter(unit => onBattlefield(unit) && unit.has_charged && hasKeyword(unit, 'Monster', 'Vehicle'));
  const reserves = mine.filter(unit => unit.is_in_reserves && unit.current_wounds > 0 && !hasKeyword(unit, 'Aircraft'));
  const interveners = mine.filter(unit => onBattlefield(unit) && !unit.is_in_melee && !unit.is_battle_shocked
    && (!hasKeyword(unit, 'Vehicle') || hasKeyword(unit, 'Character', 'Walker')));

  const cards: Array<{
    id: string;
    name: string;
    cost: string;
    when: string;
    open: boolean;
    body?: ReactNode;
  }> = [
    {
      id: 'command-re-roll', name: 'COMMAND RE-ROLL', cost: '1CP', open: false,
      when: 'Select one Hit, Wound or Save die in the dice tray, then press Command Re-roll.',
    },
    {
      id: 'fire-overwatch', name: 'FIRE OVERWATCH', cost: '1CP', open: false,
      when: 'Offered automatically at the end of your opponent\'s Movement phase (snap shooting).',
    },
    {
      id: 'insane-bravery', name: 'INSANE BRAVERY', cost: '1CP · ONCE PER BATTLE',
      when: 'Your Command phase, before a Battle-shock test: that test is automatically passed.',
      open: myTurn && phase === 'Command' && pending.size > 0,
      body: (
        <>
          <UnitSelect units={bravery} value={pick('bravery')} onChange={setPick('bravery')} label="UNIT TO TEST" />
          <button type="button" disabled={busy || !pick('bravery') || cp < 1}
            onClick={() => void runStratagem('battle-shock-tests', { insane_bravery_unit_id: pick('bravery') }, 'Insane Bravery')}>
            USE · 1 CP, THEN TEST
          </button>
          <button type="button" disabled={busy}
            onClick={() => void runStratagem('battle-shock-tests', {}, 'Battle-shock tests')}>
            TAKE TESTS WITHOUT IT
          </button>
        </>
      ),
    },
    {
      id: 'explosives', name: 'EXPLOSIVES', cost: '1CP',
      when: 'Your Shooting phase: an unengaged GRENADES/EXPLOSIVES unit rolls six D6 at an enemy within 8".',
      open: myTurn && phase === 'Shooting',
      body: (
        <>
          <UnitSelect units={throwers} value={pick('thrower')} onChange={setPick('thrower')} label="THROWING UNIT" />
          <UnitSelect units={enemies} value={pick('explosives-target')} onChange={setPick('explosives-target')} label="ENEMY TARGET" />
          <button type="button" disabled={busy || !pick('thrower') || !pick('explosives-target') || cp < 1}
            onClick={() => void runStratagem('explosives', { attacker_id: pick('thrower'), target_id: pick('explosives-target') }, 'Explosives')}>
            THROW · 1 CP
          </button>
        </>
      ),
    },
    {
      id: 'smokescreen', name: 'SMOKESCREEN', cost: '1CP',
      when: 'Start of your opponent\'s Shooting phase: attacks against your SMOKE unit get Benefit of Cover.',
      open: !myTurn && phase === 'Shooting',
      body: (
        <>
          <UnitSelect units={smokers} value={pick('smoke')} onChange={setPick('smoke')} label="SMOKE UNIT" />
          <button type="button" disabled={busy || !pick('smoke') || cp < 1}
            onClick={() => void runStratagem('smokescreen', { unit_id: pick('smoke') }, 'Smokescreen')}>
            USE · 1 CP
          </button>
        </>
      ),
    },
    {
      id: 'crushing-impact', name: 'CRUSHING IMPACT', cost: '1CP',
      when: 'Your Charge phase, after a MONSTER/VEHICLE charges: roll D6 equal to its T (1s hurt you, 5+ hurt them).',
      open: myTurn && phase === 'Charge',
      body: (
        <>
          <UnitSelect units={rammers} value={pick('rammer')} onChange={setPick('rammer')} label="MONSTER / VEHICLE" />
          <UnitSelect units={enemies} value={pick('rammed')} onChange={setPick('rammed')} label="ENGAGED ENEMY" />
          <button type="button" disabled={busy || !pick('rammer') || !pick('rammed') || cp < 1}
            onClick={() => void runStratagem('crushing-impact', { unit_id: pick('rammer'), target_id: pick('rammed') }, 'Crushing Impact')}>
            USE · 1 CP
          </button>
        </>
      ),
    },
    {
      id: 'heroic-intervention', name: 'HEROIC INTERVENTION', cost: '1CP (+1CP INTO THE FRAY)',
      when: 'End of your opponent\'s Charge phase: an unengaged unit within 12" of the enemy makes a charge.',
      open: !myTurn && phase === 'Charge',
      body: (
        <>
          <UnitSelect units={interveners} value={pick('intervener')} onChange={setPick('intervener')} label="YOUR UNIT" />
          <UnitSelect units={enemies} value={pick('intervene-target')} onChange={setPick('intervene-target')} label="CHARGE TARGET" />
          <button type="button" disabled={busy || !pick('intervener') || !pick('intervene-target') || cp < 1}
            onClick={() => void runStratagem('heroic-intervention', { unit_id: pick('intervener'), target_id: pick('intervene-target'), mode: 'leap-to-defend' }, 'Heroic Intervention (Leap to Defend)')}>
            LEAP TO DEFEND · 1 CP
          </button>
          <button type="button" disabled={busy || !pick('intervener') || !pick('intervene-target') || cp < 2}
            onClick={() => void runStratagem('heroic-intervention', { unit_id: pick('intervener'), target_id: pick('intervene-target'), mode: 'into-the-fray' }, 'Heroic Intervention (Into the Fray)')}>
            INTO THE FRAY · 2 CP
          </button>
        </>
      ),
    },
    {
      id: 'rapid-ingress', name: 'RAPID INGRESS', cost: '1CP',
      when: 'End of your opponent\'s Movement phase (not battle round 1): set up a reserve unit within 6" of an edge, more than 8" from enemies.',
      open: !myTurn && (phase === 'Movement' || phase === 'Overwatch') && gameState.turn >= 2,
      body: (
        <>
          <UnitSelect units={reserves} value={pick('ingress')} onChange={setPick('ingress')} label="RESERVE UNIT" />
          <input aria-label="X position (inches)" type="number" min={0} max={82} step={0.5}
            value={pick('ingress-x')} placeholder="X″" onChange={event => setPick('ingress-x')(event.target.value)} />
          <input aria-label="Y position (inches)" type="number" min={0} max={58} step={0.5}
            value={pick('ingress-y')} placeholder="Y″" onChange={event => setPick('ingress-y')(event.target.value)} />
          <button type="button" disabled={busy || !pick('ingress') || pick('ingress-x') === '' || pick('ingress-y') === '' || cp < 1}
            onClick={() => void runStratagem('rapid-ingress', { unit_id: pick('ingress'), x: Number(pick('ingress-x')), y: Number(pick('ingress-y')) }, 'Rapid Ingress')}>
            ARRIVE · 1 CP
          </button>
        </>
      ),
    },
    {
      id: 'epic-challenge', name: 'EPIC CHALLENGE', cost: '1CP',
      when: 'Fight phase, when your CHARACTER unit is selected to fight: its melee weapons gain [PRECISION].',
      open: phase === 'Fight' && gameState.fight_active_player === playerId,
      body: (
        <>
          <UnitSelect units={challengers} value={pick('challenger')} onChange={setPick('challenger')} label="CHARACTER UNIT" />
          <button type="button" disabled={busy || !pick('challenger') || cp < 1}
            onClick={() => void runStratagem('epic-challenge', { unit_id: pick('challenger') }, 'Epic Challenge')}>
            USE · 1 CP
          </button>
        </>
      ),
    },
    {
      id: 'counteroffensive', name: 'COUNTEROFFENSIVE', cost: '2CP',
      when: 'Your opponent\'s Fight phase, just after an enemy unit fought: your unit fights next.',
      open: !myTurn && phase === 'Fight',
      body: (
        <>
          <UnitSelect units={counterattackers} value={pick('counter')} onChange={setPick('counter')} label="YOUR UNIT" />
          <button type="button" disabled={busy || !pick('counter') || cp < 2}
            onClick={() => void runStratagem('counteroffensive', { unit_id: pick('counter') }, 'Counteroffensive')}>
            USE · 2 CP
          </button>
        </>
      ),
    },
  ];

  return (
    <>
      {cards.map(card => (
        <article key={card.id} className={`game-stratagem-card${card.open ? '' : ' unavailable'}`}>
          <div>
            <h3>{card.name} · {card.cost}</h3>
            <p>{card.when}</p>
          </div>
          {card.open && card.body
            ? <div className="game-turn-controls">{card.body}</div>
            : (
              <button type="button" disabled>
                {card.body ? 'NOT AVAILABLE NOW' : 'AUTOMATIC'}
              </button>
            )}
        </article>
      ))}
    </>
  );
}
