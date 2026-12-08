import {
  Component,
  lazy,
  Suspense,
  startTransition,
  useEffect,
  useRef,
  useState,
  type ErrorInfo,
  type FormEvent,
  type ReactNode,
} from 'react';
import '../App.css';
import {
  AURA_RANGE_INCHES,
  BOARD_HEIGHT,
  BOARD_PIXELS_PER_INCH,
  BOARD_WIDTH,
  UNIT_CENTER_OFFSET_PIXELS,
} from '../constants/gameBoard';
import { getClosestModelDistance, hasLineOfSight, isWithinEngagementRange } from '../utils/lineOfSight';
import CopyJoinCodeButton from '../components/CopyJoinCodeButton';
import { CoreStratagems } from '../components/CoreStratagems';
import {
  ACTIVE_GAME_SESSION_KEY,
  checkSavedSession,
  isAbortError,
  loadSavedGameSession,
  saveGameSession,
  type SavedGameSession,
  type SessionStorages,
} from '../utils/sessionResume';
import {
  RESYNC_TOAST,
  StaleViewError,
  acceptVersion,
  applyServerMessage,
  readStaleConflict,
  readStateVersion,
  resyncFromConflict,
} from '../utils/stateVersion';

const API_URL = import.meta.env.VITE_API_URL;
const GameBoard3D = lazy(() => import('../components/GameBoard3D'));

type GameBoard3DErrorBoundaryProps = {
  children: ReactNode;
};

class GameBoard3DErrorBoundary extends Component<
  GameBoard3DErrorBoundaryProps,
  { hasError: boolean }
> {
  state = { hasError: false };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('The 3D battlefield failed to render.', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="game-board-3d-loading" role="alert">
          <span>3D battlefield failed to render. Reload the page to try again.</span>
        </div>
      );
    }
    return this.props.children;
  }
}

type BoardModel = {
  model_id: string;
  x: number;
  y: number;
  z?: number;
  wounds: number;
  base_size: number;
  wargear?: string[];
};

type BoardUnit = {
  instance_id: string;
  name: string;
  team: number;
  faction_id: string;
  x: number;
  y: number;
  z?: number;
  current_wounds: number;
  max_wounds: number;
  objective_control: number;
  movement: number;
  toughness: number;
  save: number;
  stats: Record<string, string | number>;
  invulnerable_save: number | null;
  feel_no_pain: number | null;
  weapons: BoardWeapon[];
  attached_to: string | null;
  keywords: string[];
  model_count: number;
  base_size?: number;
  models?: BoardModel[];
  max_models: number;
  wounds_per_model: number;
  leadership: number;
  is_in_melee: boolean;
  is_deployed: boolean;
  is_in_reserves: boolean;
  is_embarked: boolean;
  capacity: number;
  embarked_units: string[];
  advance_movement?: number;
  is_attached_leader: boolean;
  // 05.04: models the owning player removes first.
  casualty_order?: string[];
  is_attached_bodyguard: boolean;
  is_battle_shocked: boolean;
  has_charged: boolean;
  has_shot: boolean;
  has_fought: boolean;
  has_moved: boolean;
  has_advanced: boolean;
  has_fallen_back: boolean;
  cannot_charge_this_turn: boolean;
  remained_stationary: boolean;
  points: number;
  enhancement: string | null;
  enhancement_id: string | null;
  attacks_bonus: number;
  enhancement_modifiers: string[];
  judgement_tokens: number;
  active_auras: string[];
  has_ambushed: boolean;
  has_orders_ability: boolean;
  turn_buffs: string[];
};

type Objective = {
  id: number;
  x: number;
  y: number;
  controlled_by: number;
};

type Terrain = {
  id: string;
  x: number;
  y: number;
  width: number;
  depth: number;
  blocks_los: boolean;
  type: 'ruin' | 'building' | 'crater' | 'forest' | 'barricade' | 'dense';
  height: number;
  breachable: boolean;
  floors?: TerrainFloor[];
};

// One level of a terrain piece. z_height is in inches above the battlefield, and the
// footprint is offset from the terrain's top-left corner.
export type TerrainFloor = {
  z_height: number;
  footprint: { x: number; y: number; width: number; depth: number };
  blocks_los: boolean;
};

type BoardWeapon = {
  name: string;
  range?: number | string;
  attacks?: number | string;
  BS?: number | string;
  WS?: number | string;
  S?: number | string;
  AP?: number | string;
  D?: number | string;
  keywords?: string[];
  stats?: Record<string, string | number>;
  mortal_wounds?: string | number | boolean;
};

type CombatResult = {
  attack_rolls: number[];
  hit_rolls: number[];
  hit_results: boolean[];
  hits: number;
  additional_hits: number;
  hit_target: number;
  wound_rolls: number[];
  wound_results: boolean[];
  wounds: number;
  lethal_wounds: number;
  devastating_wounds: number;
  wound_target: number;
  save_rolls: number[];
  save_results: boolean[];
  save_target: number;
  failed_saves: number;
  damage_per_wound: number;
  damage_characteristic: string;
  damage_rolls: (number | null)[];
  damage_values: number[];
  applied_damage_values: number[];
  mortal_wounds: number;
  mortal_damage: number;
  mortal_wound_dice: number[];
  fnp_rolls: number[];
  fnp_results: boolean[];
  fnp_target: number | null;
  weapon_keywords?: string[];
  modifiers: string[];
  damage: number;
  log: string;
  // The server hides dice from stages the player has not reached yet.
  revealed_stage?: 'hit' | 'wound' | 'save';
  // A ranged attack fires every ranged weapon. The dice lists above hold every
  // weapon's dice in order; weapon_results splits them back out by weapon.
  weapon_names?: string[];
  weapon_results?: WeaponCombatResult[];
};

type WeaponCombatResult = Omit<CombatResult, 'weapon_names' | 'weapon_results' | 'revealed_stage'> & {
  weapon_name: string;
  models_firing?: number;
};

type CombatStep = 'hit' | 'wound' | 'save' | 'mortal' | 'resolve';
type CombatRollStep = 'hit' | 'wound' | 'save';

type ReanimationResult = {
  unit_id: string;
  unit_name: string;
  healed: number;
  new_wounds: number;
};

type ChargeResult = {
  success: boolean;
  rolls: [number, number];
  total: number;
};

type ChargeResolution = ChargeResult & {
  attacker_name: string;
  attacker_id: string;
  target_name: string;
  target_id: string;
  distance: number;
  heroic_intervention_candidates: HeroicInterventionCandidate[];
};

type HeroicInterventionCandidate = {
  instance_id: string;
  name: string;
};

type OverwatchPrompt = {
  options: MovementOverwatchOption[];
};

type MovementOverwatchOption = {
  shooter_id: string;
  shooter_name: string;
  target_id: string;
  target_name: string;
};

type OverwatchReport = {
  shooter_name: string;
  target_name: string;
  result: CombatResult;
};

type GrenadeResult = {
  rolls: number[];
  mortal_wounds: number;
  fnp_rolls: number[];
  fnp_results: boolean[];
  fnp_target: number | null;
  damage: number;
  target_current_wounds: number;
};

type GamePhase = 'Deployment' | 'Command' | 'Movement' | 'Overwatch' | 'Shooting' | 'Charge' | 'Fight';
type MissionMode = 'Matched Play' | 'Open Play';

type SecondaryMissionCard = {
  id: string;
  name: string;
  description: string;
  vp_value: number;
  condition_type: string;
};

type SecondaryObjectiveCompletion = {
  name: string;
  vp_awarded: number;
  message: string;
};

export type GameState = {
  turn: number;
  phase: GamePhase;
  active_player: number;
  attacker_id: number | null;
  defender_id: number | null;
  player_1_detachment_id: string;
  player_2_detachment_id: string;
  waaagh_active: boolean;
  active_doctrine: 'Assault' | 'Devastator' | 'Tactical' | null;
  kata_stance: 'Rendax' | 'Dacatarai' | null;
  doctrina_imperative: 'Protector' | 'Conqueror' | null;
  synaptic_imperative: string | null;
  aura_log?: Array<{ aura: string; unit_id: string; unit_name: string; healed: number; new_wounds: number }>;
  coherency_log?: string[];
  // Both players' names, keyed "1" and "2". Added by the server to every state it sends.
  display_names?: Record<string, string>;
  cult_ambush_log?: Array<{ unit_id: string; unit_name: string; roll: number }>;
  teleport_assault_available: boolean;
  miracle_dice_pool: number[];
  miracle_dice_player: number | null;
  miracle_die_unit_id: string | null;
  acts_of_faith_used: string[];
  pain_tokens: number;
  pain_player: number | null;
  orders_issued: string[];
  active_army_rules: Array<{ faction_id: string; name: string; description: string; owner_player_id: number; choice_key?: string; choices?: string[] }>;
  pending_army_rule_choices: Array<{ faction_id: string; rule_name: string; choice_key: string; choices: string[]; player_id: number }>;
  fate_dice_pool: number[];
  fate_dice_player: number | null;
  fate_die_value: number | null;
  fate_die_roll_type: string | null;
  blood_tithe_points: number;
  blood_tithe_player: number | null;
  blood_tithe_charge_bonus: number;
  blood_tithe_registered_destructions: string[];
  reanimation_used: boolean;
  player_1_units: BoardUnit[];
  player_2_units: BoardUnit[];
  player_1_vp: number;
  player_2_vp: number;
  player_1_primary_vp: number;
  player_2_primary_vp: number;
  player_1_cp: number;
  player_2_cp: number;
  deployment_map: DeploymentMap;
  primary_mission: string;
  player_2_primary_mission: string;
  mission_mode: MissionMode;
  player_1_force_disposition: string;
  player_2_force_disposition: string;
  player_1_zone: DeploymentZone;
  player_2_zone: DeploymentZone;
  objectives: Objective[];
  primary_scored: string[];
  terrain: Terrain[];
  player_1_secondaries: string[];
  secondary_deck: SecondaryMissionCard[];
  secondary_hand: SecondaryMissionCard[];
  player_1_secondary_hand: SecondaryMissionCard[];
  player_2_secondary_hand: SecondaryMissionCard[];
  player_1_secondary_drawn_turn: number;
  player_2_secondary_drawn_turn: number;
  secondary_discard_pile: string[];
  fight_active_player: number;
  fight_available_unit_ids: string[];
  fight_pile_in_player: number | null;
  fight_pile_in_unit_ids: string[];
  winner: string | null;
  // Core rules 15.01 bookkeeping and the Command phase Battle-shock step (15.04).
  stratagems_used?: Array<{ player: number; stratagem_id: string; name: string; unit_id: string | null; turn: number; phase: string }>;
  battle_shock_pending_unit_ids?: string[];
};

type DeploymentMap = 'Dawn of War' | 'Hammer and Anvil' | 'Search and Destroy';

type DeploymentZone = {
  x: number;
  y: number;
  width: number;
  height: number;
};

type MissionOption = {
  name: string;
  desc: string;
};

type MissionData = {
  primary: Record<string, MissionOption>;
  secondary: Record<string, MissionOption>;
};

type FactionRule = {
  name: string;
  desc: string;
};

const DEPLOYMENT_MAP_OPTIONS: DeploymentMap[] = [
  'Dawn of War',
  'Hammer and Anvil',
  'Search and Destroy',
];

type EngineRosterPayload = {
  faction_id: string;
  detachment_id: string;
  force_disposition?: string;
  points_limit: number;
  points_adjustment?: number;
  entries: {
    instance_id: string;
    datasheet_id: string;
    size: number;
    points?: number;
    is_warlord: boolean;
    wargear: { name: string; replaced: string[]; quantity: number }[];
    enhancement: string | null;
    enhancement_id?: string | null;
    attached_to: string | null;
  }[];
};

type BriefingItem = {
  type: 'mission';
  id: string;
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

// The server owns the game. Every engine response carries its authoritative state.
type EngineResponse = {
  game_id: string;
  game_state: GameState;
  join_code?: string;
  player_id?: number;
  player_token?: string;
  player_2_joined?: boolean;
  game_configured?: boolean;
  player_names?: Record<string, string>;
  roll_off?: { p1: number; p2: number; winner: number | null } | null;
  deployment_order_chosen?: boolean;
};

// The saved session lives in sessionStorage (pointer) and localStorage (token).
const browserStorages = (): SessionStorages => ({
  session: window.sessionStorage,
  tokens: window.localStorage,
});

/**
 * Swap this player's token for a fresh one. The server stops accepting the old token
 * at once, so the caller must store the returned one (startSession does).
 */
async function requestTokenRotation(gameId: string, token: string, signal?: AbortSignal): Promise<string> {
  const response = await fetch(
    `${API_URL}/api/engine/games/${encodeURIComponent(gameId)}/rotate-token`,
    { method: 'POST', headers: { Authorization: `Bearer ${token}` }, signal },
  );
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok || !isRecord(body) || typeof body.player_token !== 'string' || !body.player_token) {
    throw new Error(getErrorDetail(body, `Token rotation failed with status ${response.status}.`));
  }
  return body.player_token;
}

// WebSocket close codes sent by the server.
const WS_CLOSE_AUTH_FAILED = 4001;
const WS_CLOSE_TOKEN_ROTATED = 4002;
const WS_CLOSE_REPLACED = 4003;

function isEngineResponse(value: unknown): value is EngineResponse {
  return typeof value === 'object'
    && value !== null
    && 'game_id' in value
    && 'game_state' in value
    && typeof (value as { game_state: unknown }).game_state === 'object'
    && (value as { game_state: unknown }).game_state !== null;
}

function getErrorDetail(body: unknown, fallback: string) {
  if (typeof body !== 'object' || body === null || !('detail' in body)) return fallback;
  const { detail } = body as { detail: unknown };
  if (isRecord(detail)) return typeof detail.message === 'string' ? detail.message : fallback;
  if (Array.isArray(detail)) {
    return detail
      .map(item => (typeof item === 'object' && item !== null && 'msg' in item ? String(item.msg) : String(item)))
      .join(' ');
  }
  return String(detail);
}

function isEngineRosterPayload(value: unknown): value is EngineRosterPayload {
  if (
    !isRecord(value)
    || typeof value.faction_id !== 'string'
    || typeof value.detachment_id !== 'string'
    || (typeof value.force_disposition !== 'undefined'
      && typeof value.force_disposition !== 'string')
    || typeof value.points_limit !== 'number'
    || (typeof value.points_adjustment !== 'undefined'
      && (typeof value.points_adjustment !== 'number'
        || !Number.isInteger(value.points_adjustment)
        || value.points_adjustment < 0))
    || !Array.isArray(value.entries)
  ) {
    return false;
  }

  return value.entries.every(entry => {
    if (
      !isRecord(entry)
      || typeof entry.instance_id !== 'string'
      || typeof entry.datasheet_id !== 'string'
      || typeof entry.size !== 'number'
      || (typeof entry.points !== 'undefined'
        && (typeof entry.points !== 'number' || !Number.isFinite(entry.points)))
      || typeof entry.is_warlord !== 'boolean'
      || !Array.isArray(entry.wargear)
      || !entry.wargear.every(item =>
        isRecord(item)
        && typeof item.name === 'string'
        && Array.isArray(item.replaced)
        && item.replaced.every(name => typeof name === 'string')
        && typeof item.quantity === 'number'
      )
    ) {
      return false;
    }

    return (typeof entry.enhancement === 'string' || entry.enhancement === null)
      && (typeof entry.enhancement_id === 'undefined'
        || typeof entry.enhancement_id === 'string'
        || entry.enhancement_id === null)
      && (typeof entry.attached_to === 'string' || entry.attached_to === null);
  });
}

const demoRoster1: EngineRosterPayload = {
  faction_id: 'necrons',
  detachment_id: 'none',
  points_limit: 2000,
  entries: [
    { instance_id: 'necron-warriors-1', datasheet_id: 'necron-warriors', size: 10, is_warlord: false, wargear: [], enhancement: null, attached_to: null },
    { instance_id: 'overlord-1', datasheet_id: 'overlord', size: 1, is_warlord: false, wargear: [], enhancement: null, attached_to: null },
  ],
};

const PRESET_ORK_ROSTER: EngineRosterPayload = {
  faction_id: 'orks',
  detachment_id: 'none',
  points_limit: 500,
  points_adjustment: 30,
  entries: [
    { instance_id: 'ork-1', datasheet_id: 'warboss', size: 1, points: 115, is_warlord: true, wargear: [], enhancement: "Headwoppa's Killchoppa", enhancement_id: 'headwoppas-killchoppa-war-horde', attached_to: null },
    { instance_id: 'ork-2', datasheet_id: 'boyz', size: 10, points: 75, is_warlord: false, wargear: [], enhancement: null, attached_to: null },
    { instance_id: 'ork-3', datasheet_id: 'beast-snagga-boyz', size: 10, points: 90, is_warlord: false, wargear: [], enhancement: null, attached_to: null },
    { instance_id: 'ork-4', datasheet_id: 'deff-dread', size: 1, points: 130, is_warlord: false, wargear: [], enhancement: null, attached_to: null },
    { instance_id: 'ork-5', datasheet_id: 'trukk', size: 1, points: 60, is_warlord: false, wargear: [], enhancement: null, attached_to: null },
  ],
};

const PRESET_ORK_DATASET_POINTS = PRESET_ORK_ROSTER.entries.reduce(
  (total, entry) => total + (entry.points ?? 0),
  0,
);
const PRESET_ORK_TOTAL_POINTS =
  PRESET_ORK_DATASET_POINTS + (PRESET_ORK_ROSTER.points_adjustment ?? 0);

function getFactionDisplayName(factionId: string): string {
  const factionName = factionId.split('|', 1)[0].trim().toLowerCase();
  if (factionName === 'orks' || factionName === 'ork') return 'Orks';
  if (factionName === 'necrons') return 'Necrons';
  if (factionName === 'adeptus-astartes' || factionName === 'space-marines') {
    return 'Space Marines';
  }
  return factionName
    .split(/[\s-]+/)
    .filter(Boolean)
    .map(word => word[0].toUpperCase() + word.slice(1))
    .join(' ');
}

function getFactionRuleKey(factionId: string): string | null {
  const normalizedId = factionId
    .split('|', 1)[0]
    .trim()
    .toLowerCase()
    .replaceAll(' ', '-');
  if (
    normalizedId === 'adeptus-astartes'
    || normalizedId === 'space-marines'
    || normalizedId.endsWith('-angels')
    || ['black-templars', 'blood-angels', 'crimson-fists', 'dark-angels', 'deathwatch', 'imperial-fists', 'iron-hands', 'raven-guard', 'salamanders', 'space-wolves', 'ultramarines', 'white-scars'].includes(normalizedId)
  ) {
    return 'adeptus-astartes';
  }
  if (normalizedId === 'ork' || normalizedId === 'orks') return 'orks';
  if (normalizedId.includes('necron')) return 'necrons';
  if (normalizedId === 'adeptus-custodes') return 'adeptus-custodes';
  if (normalizedId === 'chaos-space-marines') return 'chaos-space-marines';
  if (normalizedId === 'adeptus-mechanicus') return 'adeptus-mechanicus';
  if (normalizedId === 'aeldari') return 'aeldari';
  if (normalizedId === 'world-eaters') return 'world-eaters';
  if (normalizedId === 'tyranids') return 'tyranids';
  if (normalizedId === 'chaos-daemons') return 'chaos-daemons';
  if (normalizedId === 'leagues-of-votann') return 'leagues-of-votann';
  if (normalizedId === 'grey-knights') return 'grey-knights';
  if (normalizedId === 'genestealer-cults') return 'genestealer-cults';
  if (normalizedId === 'astra-militarum') return 'astra-militarum';
  if (normalizedId === 'adepta-sororitas') return 'adepta-sororitas';
  if (normalizedId === 'drukhari') return 'drukhari';
  return null;
}

const TURN_BUFF_LABELS: Record<string, string> = {
  'take-aim': 'TAKE AIM!',
  'move-move-move': 'MOVE! MOVE! MOVE!',
  'empower-advance-charge': 'EMPOWERED: +1 ADV/CHARGE',
  'empower-melee-hit': 'EMPOWERED: +1 MELEE HIT',
};

function isInfiltratorUnit(unit: BoardUnit | null | undefined) {
  return unit?.keywords?.some(keyword =>
    keyword.toLowerCase().includes('infiltrator')
  ) ?? false;
}

function isOrkUnit(unit: BoardUnit | null | undefined) {
  if (!unit) return false;
  return /\borks?\b/i.test(unit.name)
    || unit.keywords.some(keyword => /\borks?\b/i.test(keyword));
}

function getWeaponKeywordTooltip(
  keyword: string,
  definitions: Record<string, string>,
) {
  const sustainedHits = keyword.match(/^Sustained Hits?\s*(\d+)$/i);
  if (sustainedHits) {
    const hitCount = Number(sustainedHits[1]);
    return `${keyword}: Unmodified hit rolls of 6 score ${hitCount} additional ${hitCount === 1 ? 'hit' : 'hits'}.`;
  }
  return `${keyword}: ${definitions[keyword.toLocaleLowerCase()] ?? 'Loading keyword description...'}`;
}

function segmentIntersectsCircle(
  startX: number,
  startY: number,
  endX: number,
  endY: number,
  centerX: number,
  centerY: number,
  radius: number,
) {
  const segmentX = endX - startX;
  const segmentY = endY - startY;
  const segmentLengthSquared = segmentX ** 2 + segmentY ** 2;
  const projection = segmentLengthSquared === 0
    ? 0
    : Math.max(0, Math.min(1, (
      (centerX - startX) * segmentX + (centerY - startY) * segmentY
    ) / segmentLengthSquared));
  const closestX = startX + projection * segmentX;
  const closestY = startY + projection * segmentY;
  return Math.hypot(closestX - centerX, closestY - centerY) <= radius;
}

function segmentIntersectsTerrain(
  startX: number,
  startY: number,
  endX: number,
  endY: number,
  terrain: Terrain,
) {
  let lower = 0;
  let upper = 1;
  for (const [start, delta, minimum, maximum] of [
    [startX, endX - startX, terrain.x, terrain.x + terrain.width],
    [startY, endY - startY, terrain.y, terrain.y + terrain.depth],
  ]) {
    if (delta === 0) {
      if (start < minimum || start > maximum) return false;
      continue;
    }
    let entry = (minimum - start) / delta;
    let exit = (maximum - start) / delta;
    if (entry > exit) [entry, exit] = [exit, entry];
    lower = Math.max(lower, entry);
    upper = Math.min(upper, exit);
    if (lower > upper) return false;
  }
  return true;
}

function getWeaponRangeInches(weapon: BoardWeapon | null) {
  if (!weapon || typeof weapon.range === 'undefined') return null;
  const range = Number.parseFloat(String(weapon.range));
  return Number.isFinite(range) && range > 0 ? range : null;
}

/**
 * A unit shoots with all of its ranged weapons at once, so targeting uses the reach of
 * its longest-ranged gun. The server decides which weapons fire and skips any that are
 * out of range of the chosen target.
 */
function getVolleyTargetingProfile(
  unit: { weapons: BoardWeapon[]; keywords: string[] },
  inEngagementRange = false,
): BoardWeapon | null {
  const pistolsOnly = inEngagementRange && !isBigShooter(unit);
  const longestRange = Math.max(
    0,
    ...unit.weapons
      .filter(weapon => String(weapon.range).toLowerCase() !== 'melee')
      .filter(weapon => !pistolsOnly || isPistol(weapon))
      .map(weapon => getWeaponRangeInches(weapon) ?? 0),
  );
  return longestRange > 0
    ? { name: pistolsOnly ? 'Pistols' : 'All ranged weapons', range: longestRange }
    : null;
}

function isPistol(weapon: BoardWeapon) {
  return (weapon.keywords ?? []).some(keyword => /^pistol\b/i.test(String(keyword).trim()));
}

/** MONSTERS and VEHICLES fire every weapon even while in Engagement Range. */
function isBigShooter(unit: { keywords: string[] }) {
  return unit.keywords.some(keyword => ['monster', 'vehicle'].includes(keyword.toLowerCase()));
}

type EngagementUnit = {
  instance_id: string;
  team: number;
  x: number;
  y: number;
  current_wounds: number;
  is_deployed: boolean;
  is_embarked: boolean;
  is_in_reserves: boolean;
  base_size?: number;
  models?: { x: number; y: number; wounds: number; base_size: number }[];
};

/** The enemy units within Engagement Range of this unit. Matches engaged_enemy_ids on the server. */
function getEngagedEnemyIds(unit: EngagementUnit, allUnits: EngagementUnit[]) {
  return allUnits
    .filter(other =>
      other.team !== unit.team
      && other.is_deployed
      && !other.is_embarked
      && !other.is_in_reserves
      && other.current_wounds > 0
      && isWithinEngagementRange(unit, other))
    .map(other => other.instance_id);
}

/** "BLAYDE (PLAYER 1)", or just "PLAYER 1" before names have arrived. */
function playerLabel(state: { display_names?: Record<string, string> } | null, playerId: number | undefined) {
  if (playerId === undefined) return 'PLAYER';
  const name = state?.display_names?.[String(playerId)];
  return name ? `${name.toUpperCase()} (PLAYER ${playerId})` : `PLAYER ${playerId}`;
}

function pluralize(count: number, singular: string) {
  const suffix = singular === singular.toUpperCase() ? 'S' : 's';
  return `${count} ${count === 1 ? singular : `${singular}${suffix}`}`;
}

/** "Bolt rifle: 4 hits, Plasma gun: 1 hit" for the combat log. */
function describeWeaponBreakdown(result: CombatResult) {
  const weapons = result.weapon_results ?? [];
  if (weapons.length < 2) return '';
  return weapons
    .map(weapon => `${weapon.weapon_name}: ${pluralize(weapon.hits, 'hit')}, ${weapon.damage} damage`)
    .join('; ');
}

export default function GameBoard() {
  const [gameState, setGameState] = useState<GameState | null>(null);
  const [gameId, setGameId] = useState<string | null>(null);
  const [playerId, setPlayerId] = useState<1 | 2>(1);
  const [playerToken, setPlayerToken] = useState<string | null>(null);
  const [displayName, setDisplayName] = useState(
    () => localStorage.getItem('40ksim_display_name') ?? '',
  );
  const [playerNames, setPlayerNames] = useState<Record<1 | 2, string>>({
    1: 'Player 1',
    2: 'Player 2',
  });
  const [joinCode, setJoinCode] = useState('');
  const [joinCodeInput, setJoinCodeInput] = useState('');
  // Blank on purpose: someone joining in the host's browser should not reuse the host's name.
  const [joinDisplayName, setJoinDisplayName] = useState('');
  const [player2Joined, setPlayer2Joined] = useState(false);
  const [isJoiningGame, setIsJoiningGame] = useState(false);
  const [joinError, setJoinError] = useState<string | null>(null);
  const [lobbyToast, setLobbyToast] = useState<string | null>(null);
  const [webSocketStatus, setWebSocketStatus] = useState<'disconnected' | 'connecting' | 'connected' | 'reconnecting' | 'closed'>('disconnected');
  // True from load until a saved session's WebSocket is open again.
  const [isResuming, setIsResuming] = useState(() => {
    try {
      return window.sessionStorage.getItem(ACTIVE_GAME_SESSION_KEY) !== null;
    } catch {
      return false;
    }
  });
  // Shown when a saved session turned out to be expired (401/404) and was cleared.
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  // Async handlers read the id from here so they never send an outdated one.
  const gameIdRef = useRef<string | null>(null);
  const playerIdRef = useRef<1 | 2>(1);
  const playerTokenRef = useRef<string | null>(null);
  const player2JoinedRef = useRef(false);
  const gameSocketRef = useRef<WebSocket | null>(null);
  // lastSeenVersion: the newest state_version applied. Server messages that are not
  // newer are dropped, and every action is sent with it as client_view_version.
  const lastSeenVersionRef = useRef(0);

  /**
   * Apply a server message's game_state if its state_version is newer than what is
   * shown (see utils/stateVersion). Returns false, and logs, if it was dropped.
   */
  function applyVersionedState(message: unknown, source: string): boolean {
    const previous = lastSeenVersionRef.current;
    const { accepted, view } = applyServerMessage<GameState>({ lastSeen: previous, state: null }, message);
    if (!accepted) {
      console.debug(`Dropped ${source} at state_version ${readStateVersion(message)}; already showing ${previous}.`);
      return false;
    }
    lastSeenVersionRef.current = view.lastSeen;
    if (view.state) setGameState(view.state);
    return true;
  }

  /** Apply the player names and Player 2 status carried by a server message. */
  function applyRoomInfo(body: { player_names?: unknown; player_2_joined?: unknown }) {
    if (isRecord(body.player_names)) {
      const names = body.player_names;
      setPlayerNames({
        1: typeof names['1'] === 'string' ? names['1'] : 'Player 1',
        2: typeof names['2'] === 'string' ? names['2'] : 'Player 2',
      });
    }
    if (typeof body.player_2_joined === 'boolean') {
      player2JoinedRef.current = body.player_2_joined;
      setPlayer2Joined(body.player_2_joined);
    }
  }

  function startSession(
    body: unknown,
    fallback: string,
    options: { token?: string; joinCode?: string; started?: boolean } = {},
  ) {
    if (!isEngineResponse(body)) throw new Error(getErrorDetail(body, fallback));
    if (body.player_id !== 1 && body.player_id !== 2) {
      throw new Error('The server response did not identify this player. Reload the backend and try again.');
    }
    const resolvedPlayerId = body.player_id;
    const responseToken = typeof body.player_token === 'string' && body.player_token.trim()
      ? body.player_token
      : undefined;
    const token = responseToken ?? options.token;
    if (!token) {
      throw new Error('The server did not provide a player token. Reload the backend and try again.');
    }
    gameIdRef.current = body.game_id;
    playerIdRef.current = resolvedPlayerId;
    playerTokenRef.current = token;
    // A new or resumed session starts counting from the server's current version.
    lastSeenVersionRef.current = readStateVersion(body) ?? 0;
    setGameId(body.game_id);
    setGameState(body.game_state);
    setPlayerToken(token);
    setPlayerId(resolvedPlayerId);
    const resolvedNames: Record<1 | 2, string> = {
      1: body.player_names?.['1'] ?? 'Player 1',
      2: body.player_names?.['2'] ?? 'Player 2',
    };
    setPlayerNames(resolvedNames);
    setDisplayName(resolvedNames[resolvedPlayerId]);
    const resolvedJoinCode = body.join_code ?? options.joinCode ?? '';
    setJoinCode(resolvedJoinCode);
    if (typeof body.player_2_joined === 'boolean') {
      player2JoinedRef.current = body.player_2_joined;
      setPlayer2Joined(body.player_2_joined);
    }
    saveGameSession(browserStorages(), {
      game_id: body.game_id,
      player_id: resolvedPlayerId,
      join_code: resolvedJoinCode,
      token,
      started: options.started ?? true,
    });
    return body.game_state;
  }

  async function saveDisplayName() {
    // Blank means "no name": the server then uses "Player 1" / "Player 2".
    const typedName = displayName.trim();
    const currentName = playerNames[playerIdRef.current];
    const currentGameId = gameIdRef.current;
    const token = playerTokenRef.current;
    if (!currentGameId || !token || (typedName || null) === currentName) {
      setDisplayName(typedName || currentName);
      return;
    }

    try {
      const response = await fetch(
        `${API_URL}/api/engine/player-name/${encodeURIComponent(currentGameId)}`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            player_id: playerIdRef.current,
            display_name: typedName || null,
          }),
        },
      );
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok || !isEngineResponse(body)) {
        throw new Error(getErrorDetail(body, `Name update failed with status ${response.status}.`));
      }
      const savedName = body.player_names?.[String(playerIdRef.current)] ?? typedName;
      // Shown already if a newer broadcast got here first.
      const decision = acceptVersion(lastSeenVersionRef.current, body);
      lastSeenVersionRef.current = decision.lastSeen;
      if (body.player_names && decision.accepted) {
        setPlayerNames({
          1: body.player_names['1'] ?? 'Player 1',
          2: body.player_names['2'] ?? 'Player 2',
        });
      }
      setDisplayName(savedName);
      if (typedName) localStorage.setItem('40ksim_display_name', typedName);
    } catch (requestError) {
      console.error('Failed to update player display name', requestError);
      // A refused name (for example, the other player's) leaves the old one in place.
      setDisplayName(currentName);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not update display name.');
    }
  }


  /** Ask the server to perform an action. The client never sends game state. */
  async function engineAction<Extra extends object = object>(
    action: string,
    actionData: Record<string, unknown> = {},
  ): Promise<EngineResponse & Extra> {
    const currentGameId = gameIdRef.current;
    if (!currentGameId) throw new Error('No game is running. Reload the page to start a new game.');
    const token = playerTokenRef.current;
    if (!token) throw new Error('This game session has no player token. Rejoin the game to continue.');
    const response = await fetch(`${API_URL}/api/engine/${action}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        game_id: currentGameId,
        player_id: playerIdRef.current,
        action_data: actionData,
        // The version this action was decided against; the server refuses it if stale.
        client_view_version: lastSeenVersionRef.current,
      }),
    });
    const body: unknown = await response.json().catch(() => null);
    const stale = readStaleConflict(response.status, body);
    if (stale) {
      // Someone else changed the game first. Show the current state and let the player
      // decide again rather than replaying an action chosen against the old board.
      // (Throws, leaving everything as it was, if the 409 carries no state.)
      const resynced = resyncFromConflict<GameState>({ lastSeen: lastSeenVersionRef.current, state: null }, body);
      lastSeenVersionRef.current = resynced.lastSeen;
      if (resynced.state) setGameState(resynced.state);
      applyRoomInfo(stale);
      setLobbyToast(RESYNC_TOAST);
      // Callers stop here; they leave this error out of their error messages.
      throw new StaleViewError();
    }
    if (!response.ok || !isEngineResponse(body)) {
      throw new Error(getErrorDetail(body, `The ${action} action failed with status ${response.status}.`));
    }
    // The same update may already have arrived over the WebSocket, or a newer one.
    applyVersionedState(body, `${action} reply`);
    return body as EngineResponse & Extra;
  }
  const [showSetup, setShowSetup] = useState(true);
  const [missionData, setMissionData] = useState<MissionData | null>(null);
  const [playerRoster, setPlayerRoster] = useState<EngineRosterPayload | null>(null);
  const [factionRules, setFactionRules] = useState<Record<string, FactionRule>>({});
  const [selectedMission, setSelectedMission] = useState('');
  const [selectedPlayer2Mission, setSelectedPlayer2Mission] = useState('');
  const [missionMode, setMissionMode] = useState<MissionMode>('Matched Play');
  const [isDrawingPrimaryMission, setIsDrawingPrimaryMission] = useState(false);
  const [selectedDeploymentMap, setSelectedDeploymentMap] = useState<DeploymentMap>('Dawn of War');
  const [isStartingDeployment, setIsStartingDeployment] = useState(false);
  const [isFinishingDeployment, setIsFinishingDeployment] = useState(false);
  const [viewedBriefingItem, setViewedBriefingItem] = useState<BriefingItem>({
    type: 'mission',
    id: '',
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedUnit, setSelectedUnit] = useState<BoardUnit | null>(null);
  const [expandedWeapon, setExpandedWeapon] = useState<string | null>(null);
  const [weaponKeywordDefinitions, setWeaponKeywordDefinitions] = useState<Record<string, string>>({});
  const [selectedWeapon, setSelectedWeapon] = useState<BoardWeapon | null>(null);
  const [targetingWarning, setTargetingWarning] = useState<string | null>(null);
  const [chargeUnit, setChargeUnit] = useState<BoardUnit | null>(null);
  const [grenadeTargetingUnit, setGrenadeTargetingUnit] = useState<BoardUnit | null>(null);
  const [isResolvingGrenade, setIsResolvingGrenade] = useState(false);
  const [fightUnit, setFightUnit] = useState<BoardUnit | null>(null);
  const [fightMoveUnit, setFightMoveUnit] = useState<BoardUnit | null>(null);
  const [fightMovePhase, setFightMovePhase] = useState<'pile-in' | 'consolidation' | null>(null);
  const [chargeResolution, setChargeResolution] = useState<ChargeResolution | null>(null);
  const [isUsingStratagem, setIsUsingStratagem] = useState(false);
  const [pickedModel, setPickedModel] = useState<{ unitId: string; modelId: string } | null>(null);
  const [overwatchPrompt, setOverwatchPrompt] = useState<OverwatchPrompt | null>(null);
  const [overwatchReport, setOverwatchReport] = useState<OverwatchReport | null>(null);
  const [selectedOverwatchOption, setSelectedOverwatchOption] = useState('');
  const [isResolvingOverwatch, setIsResolvingOverwatch] = useState(false);
  const [isResolvingCharge, setIsResolvingCharge] = useState(false);
  const [fateDieForCharge, setFateDieForCharge] = useState<number | null>(null);
  const [isSpendingResource, setIsSpendingResource] = useState(false);
  const [targetUnit, setTargetUnit] = useState<BoardUnit | null>(null);
  const [attackingUnit, setAttackingUnit] = useState<BoardUnit | null>(null);
  const [attackWeapon, setAttackWeapon] = useState<BoardWeapon | null>(null);
  const [combatResult, setCombatResult] = useState<CombatResult | null>(null);
  const [combatDice, setCombatDice] = useState<{ id: number; values: number[] } | null>(null);
  const [combatLaser, setCombatLaser] = useState<{
    id: number;
    attacker: [number, number];
    target: [number, number];
    color: string;
  } | null>(null);
  const [damageEffect, setDamageEffect] = useState<{
    id: number;
    x: number;
    y: number;
    amount: number;
    unitName: string;
    team: number;
    died: boolean;
  } | null>(null);
  const combatVisualIdRef = useRef(0);
  const [combatStep, setCombatStep] = useState<CombatStep>('hit');
  const [combatRerollsUsed, setCombatRerollsUsed] = useState({
    hit: false,
    wound: false,
    save: false,
  });
  const [combatError, setCombatError] = useState<string | null>(null);
  const [combatLog, setCombatLog] = useState<string[]>([]);
  const combatLogContainerRef = useRef<HTMLDivElement>(null);
  const [isRolling, setIsRolling] = useState(false);
  const [movingUnit, setMovingUnit] = useState<BoardUnit | null>(null);
  const [moveAction, setMoveAction] = useState<{
    type: 'normal' | 'advance' | 'fall-back';
    bonus: number;
    roll?: number | null;
    totalMovement?: number;
  }>({
    type: 'normal',
    bonus: 0,
  });
  const [showRollOffModal, setShowRollOffModal] = useState(false);
  const [rollOffState, setRollOffState] = useState<{ p1: number; p2: number; winner: number | null } | null>(null);
  const [showReserveSidebar, setShowReserveSidebar] = useState(false);
  const [disembarkTransportId, setDisembarkTransportId] = useState<string | null>(null);
  const [disembarkQueue, setDisembarkQueue] = useState<string[]>([]);
  const [deploymentUnit, setDeploymentUnit] = useState<BoardUnit | null>(null);
  const [handoffMessage, setHandoffMessage] = useState<string | null>(null);
  const [isEndingTurn, setIsEndingTurn] = useState(false);
  const [reanimationLog, setReanimationLog] = useState<ReanimationResult[] | null>(null);
  const [isTriggeringReanimation, setIsTriggeringReanimation] = useState(false);
  const [showStratagemModal, setShowStratagemModal] = useState(false);
  const [showDoctrineModal, setShowDoctrineModal] = useState(false);
  const [showDarkPactModal, setShowDarkPactModal] = useState(false);
  const [showFactionRuleModal, setShowFactionRuleModal] = useState(false);
  const [activeDoctrine, setActiveDoctrine] = useState<string | null>(null);
  const [hasUsedWaagh, setHasUsedWaagh] = useState(false);
  const [isActivatingArmyRule, setIsActivatingArmyRule] = useState(false);
  const [teleportSelection, setTeleportSelection] = useState<string[]>([]);
  const [isUsingTeleportAssault, setIsUsingTeleportAssault] = useState(false);
  const [orderOfficerId, setOrderOfficerId] = useState<string | null>(null);
  const [orderTargetId, setOrderTargetId] = useState<string | null>(null);
  const [miracleRoll, setMiracleRoll] = useState<{ step: CombatRollStep; index: number } | null>(null);
  const [stratagemToast, setStratagemToast] = useState<string | null>(null);
  const [secondaryToast, setSecondaryToast] = useState<string | null>(null);
  const [selectedSecondary, setSelectedSecondary] = useState<SecondaryMissionCard | null>(null);
  const [isRerollingDice, setIsRerollingDice] = useState(false);
  const missions = Object.entries(missionData?.primary ?? {}).map(([id, mission]) => ({
    id,
    ...mission,
  }));
  const isSelectedInfiltrator = isInfiltratorUnit(deploymentUnit);
  const selectedWeaponKeywordKey = selectedUnit?.weapons
    .flatMap(weapon => weapon.keywords ?? [])
    .filter(keyword => typeof keyword === 'string' && keyword.trim().length > 0)
    .join('\u0000') ?? '';
  const weaponRangeInches = getWeaponRangeInches(selectedWeapon);
  const actionPlayer = gameState?.phase === 'Fight'
    ? gameState.fight_active_player
    : gameState?.active_player;
  const fightQueueEmpty = gameState !== null
    && gameState.fight_pile_in_player === null
    && gameState.fight_available_unit_ids.length === 0;
  const activeUnits = gameState
    ? gameState.active_player === 1 ? gameState.player_1_units : gameState.player_2_units
    : [];
  const activeReserveUnits = activeUnits.filter(unit => unit.is_in_reserves && !unit.is_deployed);
  const isReservePlacement = Boolean(
    gameState?.phase === 'Movement' && deploymentUnit?.is_in_reserves,
  );
  const activeRoster = gameState?.active_player === 2 ? PRESET_ORK_ROSTER : playerRoster;
  const activeFactionRuleKey = activeRoster
    ? getFactionRuleKey(activeRoster.faction_id)
    : null;
  const activeFactionRule = activeFactionRuleKey
    ? factionRules[activeFactionRuleKey] ?? null
    : null;
  const isCommandPhase = gameState?.phase === 'Command';
  const isTeleportAssaultPrompt = isCommandPhase
    && gameState?.teleport_assault_available === true
    && !gameState.winner;
  const isOnBoard = (unit: BoardUnit) => unit.is_deployed
    && !unit.is_embarked
    && !unit.is_in_reserves
    && unit.current_wounds > 0;
  const availableOfficers = isCommandPhase && activeFactionRuleKey === 'astra-militarum'
    ? activeUnits.filter(unit => isOnBoard(unit)
      && (unit.has_orders_ability || unit.keywords.some(keyword => keyword.toLowerCase() === 'officer'))
      && !gameState?.orders_issued.includes(unit.instance_id))
    : [];
  const orderOfficer = availableOfficers.find(unit => unit.instance_id === orderOfficerId)
    ?? availableOfficers[0]
    ?? null;
  const orderTargets = orderOfficer
    ? activeUnits.filter(unit => isOnBoard(unit)
      && unit.instance_id !== orderOfficer.instance_id
      && Math.hypot(unit.x - orderOfficer.x, unit.y - orderOfficer.y) <= AURA_RANGE_INCHES)
    : [];
  const orderTarget = orderTargets.find(unit => unit.instance_id === orderTargetId)
    ?? orderTargets[0]
    ?? null;
  const selectedDoctrine = gameState?.active_doctrine ?? activeDoctrine;
  const activeArmyRuleChoice = activeFactionRuleKey === 'adeptus-custodes'
    ? gameState?.kata_stance
    : activeFactionRuleKey === 'adeptus-mechanicus'
      ? gameState?.doctrina_imperative
      : activeFactionRuleKey === 'tyranids'
        ? gameState?.synaptic_imperative
        : selectedDoctrine;
  const hasPendingArmyRuleChoice = Boolean(gameState?.pending_army_rule_choices.some(
    choice => choice.player_id === gameState.active_player,
  ));
  const requiresCommandChoice = [
    'adeptus-astartes',
    'adeptus-custodes',
    'adeptus-mechanicus',
    'tyranids',
  ].includes(activeFactionRuleKey ?? '');
  const commandRuleChoices: Array<{ value: string; label: string; description: string }> =
    activeFactionRuleKey === 'tyranids'
      ? [
        { value: 'Invulnerable Save', label: 'INVULNERABLE SAVE', description: '5+ invulnerable save within 6" of a Synapse unit.' },
        { value: 'Sustained Hits', label: 'SUSTAINED HITS', description: 'Sustained Hits 1 within 6" of a Synapse unit.' },
        { value: 'Lethal Hits', label: 'LETHAL HITS', description: 'Lethal Hits within 6" of a Synapse unit.' },
      ]
      : activeFactionRuleKey === 'adeptus-custodes'
      ? [
        { value: 'Rendax', label: "RENDAX STANCE", description: 'Improve melee AP.' },
        { value: 'Dacatarai', label: "DACATARAI STANCE", description: 'Add an attack to each weapon profile.' },
      ]
      : activeFactionRuleKey === 'adeptus-mechanicus'
        ? [
          { value: 'Protector', label: 'PROTECTOR IMPERATIVE', description: '+1 to ranged Hit rolls.' },
          { value: 'Conqueror', label: 'CONQUEROR IMPERATIVE', description: '+1 to melee Hit rolls.' },
        ]
        : [
          { value: 'Assault', label: 'ASSAULT DOCTRINE', description: 'Advance + Charge.' },
          { value: 'Devastator', label: 'DEVASTATOR DOCTRINE', description: 'Advance + Shoot.' },
          { value: 'Tactical', label: 'TACTICAL DOCTRINE', description: 'Fall Back + Shoot + Charge.' },
        ];
  const showFactionRuleButton = activeFactionRuleKey === 'necrons'
    ? isCommandPhase
    : requiresCommandChoice
      ? isCommandPhase && activeArmyRuleChoice === null
      : activeFactionRuleKey === 'orks'
        ? isCommandPhase
        : activeFactionRule !== null;
  const isFactionRuleUsed = activeFactionRuleKey === 'orks'
    && (gameState?.waaagh_active === true || hasUsedWaagh);
  const isFactionRuleAvailable = Boolean(
    gameState
    && activeFactionRule
    && showFactionRuleButton
    && !isFactionRuleUsed
    && !(activeFactionRuleKey === 'necrons' && isTriggeringReanimation),
  );
  const factionRuleButtonLabel = activeFactionRule
    ? activeFactionRuleKey === 'necrons' && isTriggeringReanimation
      ? 'REANIMATING...'
      : isFactionRuleUsed
        ? `${activeFactionRule.name.toUpperCase()} · USED`
        : requiresCommandChoice && activeArmyRuleChoice
          ? `${activeArmyRuleChoice.toUpperCase()} ACTIVE`
          : activeFactionRule.name.toUpperCase()
    : '';
  const factionRuleTooltip = activeFactionRule
    ? isFactionRuleUsed
      ? `${activeFactionRule.desc} WAAAGH! has already been used this game.`
      : requiresCommandChoice && activeArmyRuleChoice
        ? `${activeFactionRule.desc} ${activeArmyRuleChoice} is already active.`
      : !showFactionRuleButton
        ? `${activeFactionRule.desc} Available during the Command phase.`
        : activeFactionRule.desc
    : '';
  const chargeRangeInches = 12;
  const meleeRangeInches = 2;
  const viewedMission = viewedBriefingItem.type === 'mission'
    ? missions.find(mission => mission.id === viewedBriefingItem.id)
    : undefined;
  const viewedItem = viewedMission
    ?? missions[0]
    ?? { name: 'Mission details unavailable', desc: '' };
  const player2Mission = missions.find(mission => mission.name === selectedPlayer2Mission);

  useEffect(() => {
    const logContainer = combatLogContainerRef.current;
    if (logContainer) logContainer.scrollTop = logContainer.scrollHeight;
  }, [combatLog]);

  useEffect(() => {
    let cancelled = false;
    const keywords = [...new Set(selectedWeaponKeywordKey.split('\u0000').filter(Boolean))];
    if (keywords.length === 0) {
      startTransition(() => setWeaponKeywordDefinitions({}));
      return () => {
        cancelled = true;
      };
    }

    void Promise.all(keywords.map(async keyword => {
      const response = await fetch(
        `${API_URL}/api/keywords/${encodeURIComponent(keyword)}`,
      );
      if (!response.ok) {
        throw new Error(`Could not load the ${keyword} weapon keyword definition.`);
      }
      const definition = await response.json() as { definition: string };
      return [keyword.toLocaleLowerCase(), definition.definition] as const;
    }))
      .then(entries => {
        if (!cancelled) {
          setWeaponKeywordDefinitions(Object.fromEntries(entries));
        }
      })
      .catch(requestError => {
        if (cancelled) return;
        console.error('Failed to load weapon keyword definitions', requestError);
        setError(
          requestError instanceof Error
            ? requestError.message
            : 'Could not load weapon keyword definitions.',
        );
      });

    return () => {
      cancelled = true;
    };
  }, [selectedWeaponKeywordKey]);

  function appendCombatLog(category: 'Shooting' | 'Charge' | 'Fight' | 'Damage' | 'Movement' | 'Aura' | 'Reserves' | 'Army Rule' | 'Secondary' | 'Stratagem', message: string) {
    const turn = gameState?.turn ?? 1;
    setCombatLog(entries => [...entries, `[Turn ${turn} - ${category}] ${message}`]);
  }

  function reportSecondaryObjectiveCompletions(completions: SecondaryObjectiveCompletion[] = []) {
    if (completions.length === 0) return;
    completions.forEach(objective => appendCombatLog('Secondary', objective.message));
    setSecondaryToast(
      `Objective Complete: ${completions
        .map(objective => `${objective.name} +${objective.vp_awarded} VP`)
        .join(' · ')}`,
    );
  }

  const activeSecondaryDrawnTurn = gameState
    ? gameState.active_player === 1
      ? gameState.player_1_secondary_drawn_turn
      : gameState.player_2_secondary_drawn_turn
    : 0;
  const shouldDrawSecondaries = gameState?.phase === 'Command'
    && gameState.secondary_hand.length < 2
    && activeSecondaryDrawnTurn !== gameState.turn;
  const [isDrawingSecondaries, setIsDrawingSecondaries] = useState(false);
  const [secondaryActionError, setSecondaryActionError] = useState<string | null>(null);

  async function drawSecondaryMissions() {
    setIsDrawingSecondaries(true);
    setSecondaryActionError(null);
    try {
      const body = await engineAction<{ drawn_secondaries: SecondaryMissionCard[] }>('draw-secondary-missions');
      if (body.drawn_secondaries.length > 0) {
        appendCombatLog(
          'Secondary',
          `Player ${gameState?.active_player} drew ${body.drawn_secondaries.map(card => card.name).join(', ')}.`,
        );
      }
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setSecondaryActionError(requestError instanceof Error ? requestError.message : 'Could not draw secondary missions.');
    } finally {
      setIsDrawingSecondaries(false);
    }
  }

  async function setCasualtyOrder(unitId: string, modelIds: string[]) {
    try {
      await engineAction('set-casualty-order', { unit_id: unitId, model_ids: modelIds });
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) {
        setError(requestError instanceof Error ? requestError.message : 'Could not set casualties.');
      }
    }
  }

  async function moveModel(unitId: string, modelId: string, x: number, y: number, z: number) {
    await engineAction('move-model', {
      unit_id: unitId,
      model_id: modelId,
      x,
      y,
      z,
    });
  }

  function logCultAmbushes(state: GameState) {
    state.cult_ambush_log?.forEach(event => {
      appendCombatLog(
        'Reserves',
        `Cult Ambush: ${event.unit_name} has vanished into the shadows and is now in Reserves.`,
      );
    });
  }

  async function generatePrimaryMission(mode: MissionMode) {
    if (!playerRoster) return;
    setIsDrawingPrimaryMission(true);
    setError(null);
    try {
      const player1Disposition = playerRoster.force_disposition
        ?? gameState?.player_1_force_disposition;
      const player2Disposition = gameState?.player_2_force_disposition;
      if (!player1Disposition || !player2Disposition) {
        throw new Error('Force disposition data is unavailable.');
      }
      const response = await fetch(`${API_URL}/api/engine/primary-mission`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mission_mode: mode,
          player_1_force_disposition: player1Disposition,
          player_2_force_disposition: player2Disposition,
        }),
      });
      const body: unknown = await response.json().catch(() => null);
      if (
        !response.ok
        || !isRecord(body)
        || typeof body.primary_mission !== 'string'
        || typeof body.player_2_primary_mission !== 'string'
      ) {
        throw new Error(getErrorDetail(body, `Mission generation failed with status ${response.status}.`));
      }
      setSelectedMission(body.primary_mission);
      setSelectedPlayer2Mission(body.player_2_primary_mission);
      const missionId = Object.entries(missionData?.primary ?? {})
        .find(([, mission]) => mission.name === body.primary_mission)?.[0];
      if (missionId) setViewedBriefingItem({ type: 'mission', id: missionId });
    } catch (requestError) {
      console.error('Failed to generate primary mission', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not generate primary mission.');
    } finally {
      setIsDrawingPrimaryMission(false);
    }
  }

  function changeMissionMode(mode: MissionMode) {
    setMissionMode(mode);
    void generatePrimaryMission(mode);
  }

  async function beginDeployment() {
    if (!playerRoster || !gameIdRef.current || isStartingDeployment) return;

    setIsStartingDeployment(true);
    setError(null);
    try {
      const currentGameId = gameIdRef.current;
      const currentToken = playerTokenRef.current;
      if (!currentToken) throw new Error('This game session has no player token. Rejoin the game to continue.');
      const response = await fetch(
        `${API_URL}/api/engine/configure-game/${encodeURIComponent(currentGameId)}`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${currentToken}`,
          },
          body: JSON.stringify({
            player_id: playerIdRef.current,
            display_name: displayName.trim() || null,
            deployment_map: selectedDeploymentMap,
            mission_mode: missionMode,
            primary_mission: missionMode === 'Open Play' ? selectedMission : null,
          }),
        },
      );
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok || !isEngineResponse(body)) {
        throw new Error(getErrorDetail(body, `Game setup failed with status ${response.status}.`));
      }

      applyVersionedState(body, 'configure-game reply');
      if (body.player_names) {
        setPlayerNames({
          1: body.player_names['1'] ?? 'Player 1',
          2: body.player_names['2'] ?? 'Player 2',
        });
      }
      setRollOffState(null);
      setShowSetup(false);
      setShowRollOffModal(true);
      saveGameSession(browserStorages(), {
        game_id: currentGameId,
        player_id: playerIdRef.current,
        join_code: joinCode,
        token: currentToken,
        started: true,
      });
      setDeploymentUnit(null);
      setActiveDoctrine(null);
      setHasUsedWaagh(false);
    } catch (requestError) {
      console.error('Failed to begin deployment', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not begin deployment.');
    } finally {
      setIsStartingDeployment(false);
    }
  }

  async function joinExistingGame(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isJoiningGame) return;
    const code = joinCodeInput.trim().toUpperCase();
    setJoinError(null);
    setIsJoiningGame(true);
    try {
      const response = await fetch(
        `${API_URL}/api/engine/join-game/${encodeURIComponent(code)}`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            display_name: joinDisplayName.trim() || null,
          }),
        },
      );
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok || !isEngineResponse(body) || body.player_id !== 2) {
        throw new Error(getErrorDetail(body, `Could not join the game (status ${response.status}).`));
      }

      const joinedState = startSession(body, 'Join game returned no game.', {
        joinCode: code,
        started: true,
      });
      setPlayer2Joined(true);
      setSelectedMission(joinedState.primary_mission);
      setSelectedPlayer2Mission(joinedState.player_2_primary_mission);
      setMissionMode(joinedState.mission_mode);
      setSelectedDeploymentMap(joinedState.deployment_map);
      const missionId = Object.entries(missionData?.primary ?? {})
        .find(([, mission]) => mission.name === joinedState.primary_mission)?.[0];
      if (missionId) setViewedBriefingItem({ type: 'mission', id: missionId });
      setRollOffState(null);
      setShowRollOffModal(false);
      setShowSetup(false);
    } catch (requestError) {
      console.error('Failed to join game', requestError);
      setJoinError(requestError instanceof Error ? requestError.message : 'Could not join the game.');
    } finally {
      setIsJoiningGame(false);
    }
  }

  useEffect(() => {
    if (!targetingWarning) return;
    const timerId = window.setTimeout(() => setTargetingWarning(null), 2200);
    return () => window.clearTimeout(timerId);
  }, [targetingWarning]);

  useEffect(() => {
    if (!handoffMessage) return;
    const timerId = window.setTimeout(() => setHandoffMessage(null), 2200);
    return () => window.clearTimeout(timerId);
  }, [handoffMessage]);

  useEffect(() => {
    if (!stratagemToast) return;
    const timerId = window.setTimeout(() => setStratagemToast(null), 2400);
    return () => window.clearTimeout(timerId);
  }, [stratagemToast]);

  useEffect(() => {
    if (!lobbyToast) return;
    const timerId = window.setTimeout(() => setLobbyToast(null), 4200);
    return () => window.clearTimeout(timerId);
  }, [lobbyToast]);


  useEffect(() => {
    if (!secondaryToast) return;
    const timerId = window.setTimeout(() => setSecondaryToast(null), 3200);
    return () => window.clearTimeout(timerId);
  }, [secondaryToast]);

  useEffect(() => {
    const controller = new AbortController();
    let playerRoster: EngineRosterPayload;
    let savedSession: SavedGameSession | null;
    let retryTimer: number | undefined;
    let retryAttempt = 0;

    try {
      savedSession = loadSavedGameSession(browserStorages());
      const savedRoster = localStorage.getItem('active_game_roster');
      if (savedRoster === null) {
        playerRoster = demoRoster1;
      } else {
        const parsedRoster: unknown = JSON.parse(savedRoster);
        if (!isEngineRosterPayload(parsedRoster)) {
          throw new Error('The saved simulator roster is invalid. Return to the Roster Builder and start again.');
        }
        playerRoster = parsedRoster;
      }
    } catch (loadError) {
      console.error('Failed to load the active game roster', loadError);
      startTransition(() => {
        setError(loadError instanceof Error ? loadError.message : 'Could not load the active game roster.');
        setLoading(false);
        setIsResuming(false);
      });
      return () => controller.abort();
    }

    startTransition(() => setPlayerRoster(playerRoster));

    /** The server could not be reached; try again later without forgetting anything. */
    class TransientLoadError extends Error {}

    const fetchGame = async (): Promise<Response> => {
      if (savedSession) {
        // 1. Is the saved session still good? Only a 401 or 404 clears it.
        const check = await checkSavedSession(savedSession, {
          apiUrl: API_URL,
          storages: browserStorages(),
          fetch: (input, init) => fetch(input, init),
          signal: controller.signal,
        });
        if (check.kind === 'unreachable') {
          throw new TransientLoadError('Could not reach the game server.', { cause: check.error });
        }
        if (check.kind === 'expired') {
          // The saved session is gone: start a fresh game so the join form is right here.
          setSessionNotice(check.message);
          setIsResuming(false);
          savedSession = null;
        } else {
          savedSession = { ...savedSession, player_id: check.me.player_id, join_code: check.me.join_code };
        }
      }
      if (savedSession) {
        // 2. Load the game the session belongs to.
        return fetch(
          `${API_URL}/api/engine/games/${encodeURIComponent(savedSession.game_id)}`
            + `?player_id=${savedSession.player_id}`,
          { headers: { Authorization: `Bearer ${savedSession.token}` }, signal: controller.signal },
        );
      }
      return fetch(`${API_URL}/api/engine/start-game`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          roster_1: playerRoster,
          roster_2: PRESET_ORK_ROSTER,
          display_name: displayName.trim() || null,
          mission_mode: 'Matched Play',
        }),
        signal: controller.signal,
      });
    };

    const load = async () => {
      const resuming = savedSession !== null;
      let responses: [Response, Response, Response];
      try {
        responses = await Promise.all([
          fetchGame(),
          fetch(`${API_URL}/api/engine/mission-data`, { signal: controller.signal }),
          fetch(`${API_URL}/api/engine/faction-rules`, { signal: controller.signal }),
        ]);
      } catch (error) {
        // fetch rejects (TypeError) only when the request never got an answer.
        if (resuming && error instanceof TypeError) {
          throw new TransientLoadError('Could not reach the game server.', { cause: error });
        }
        throw error;
      }
      const [gameResponse, missionResponse, factionRulesResponse] = responses;
      const gameBody: unknown = await gameResponse.json().catch(() => null);
      if (!gameResponse.ok) {
        if (savedSession && gameResponse.status >= 500) {
          throw new TransientLoadError(`The game server answered ${gameResponse.status}.`);
        }
        throw new Error(getErrorDetail(gameBody, `Game setup failed with status ${gameResponse.status}.`));
      }
      if (!missionResponse.ok) {
        throw new Error(`Mission data failed to load with status ${missionResponse.status}.`);
      }
      if (!factionRulesResponse.ok) {
        throw new Error(`Faction rules failed to load with status ${factionRulesResponse.status}.`);
      }

      const [loadedMissionData, loadedFactionRules] = await Promise.all([
        missionResponse.json() as Promise<MissionData>,
        factionRulesResponse.json() as Promise<Record<string, FactionRule>>,
      ]);
      if (!isEngineResponse(gameBody)) throw new Error('Game setup returned no game.');
      const initialState = gameBody.game_state;
      // A resumed game swaps the stored token for a fresh one, so a token copied out
      // of localStorage stops working once the page is reloaded.
      let resumedToken = savedSession?.token;
      if (savedSession) {
        try {
          resumedToken = await requestTokenRotation(savedSession.game_id, savedSession.token, controller.signal);
        } catch (rotationError) {
          if (isAbortError(rotationError)) throw rotationError;
          // The old token is still valid if rotation failed, so carry on with it.
          console.warn('Could not rotate the player token; keeping the current one.', rotationError);
        }
      }
      startSession(gameBody, 'Game setup returned no game.', {
        token: resumedToken,
        joinCode: savedSession?.join_code,
        started: savedSession?.started ?? false,
      });
      // A resumed player goes straight to the board, unless the host had not finished setup.
      setShowSetup(savedSession ? savedSession.player_id === 1 && !savedSession.started : true);
      setRollOffState(gameBody.roll_off ?? null);
      setShowRollOffModal(
        savedSession !== null
        && gameBody.game_configured === true
        && gameBody.deployment_order_chosen !== true,
      );
      setPlayer2Joined(gameBody.player_2_joined === true);
      setMissionData(loadedMissionData);
      setFactionRules(loadedFactionRules);
      setSelectedMission(initialState.primary_mission);
      setSelectedPlayer2Mission(initialState.player_2_primary_mission);
      setMissionMode(initialState.mission_mode);
      setSelectedDeploymentMap(initialState.deployment_map);
      const selectedMissionId = Object.entries(loadedMissionData.primary)
        .find(([, mission]) => mission.name === initialState.primary_mission)?.[0];
      if (selectedMissionId) {
        setViewedBriefingItem({ type: 'mission', id: selectedMissionId });
      }
      // The "Reconnecting…" banner stays up until the WebSocket opens.
    };

    const attempt = () => {
      load()
        .then(() => {
          if (!controller.signal.aborted) setLoading(false);
        })
        .catch(loadError => {
          if (isAbortError(loadError) || controller.signal.aborted) return;
          if (loadError instanceof TransientLoadError) {
            // Keep the saved session and the banner; try again with a growing delay.
            console.warn('Resuming the saved game failed; retrying.', loadError);
            retryAttempt += 1;
            retryTimer = window.setTimeout(attempt, Math.min(1000 * (2 ** retryAttempt), 15000));
            return;
          }
          console.error('Failed to initialize game board', loadError);
          setError(loadError instanceof Error ? loadError.message : 'Could not initialize the game board.');
          setIsResuming(false);
          setLoading(false);
        });
    };
    attempt();

    return () => {
      controller.abort();
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
    };
  }, []);

  useEffect(() => {
    if (!gameId || !playerToken) return;

    let socket: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let reconnectAttempt = 0;
    let disposed = false;
    const connect = () => {
      if (disposed) return;
      setWebSocketStatus(reconnectAttempt === 0 ? 'connecting' : 'reconnecting');
      try {
        const base = new URL(API_URL || 'http://localhost:8000', window.location.href);
        base.protocol = base.protocol === 'https:' ? 'wss:' : 'ws:';
        const socketUrl = new URL(
          `/ws/game/${encodeURIComponent(gameId)}/${playerId}`,
          base,
        );
        // Read the latest token: it may have been rotated since this effect ran.
        socketUrl.searchParams.set('token', playerTokenRef.current ?? playerToken);
        socket = new WebSocket(socketUrl);
      } catch (socketError) {
        console.error('Could not create the game WebSocket connection.', socketError);
        setWebSocketStatus('reconnecting');
        reconnectAttempt += 1;
        reconnectTimer = window.setTimeout(connect, Math.min(1000 * (2 ** reconnectAttempt), 10000));
        return;
      }

      const currentSocket = socket;
      gameSocketRef.current = currentSocket;
      currentSocket.onopen = () => {
        if (gameSocketRef.current === currentSocket) {
          reconnectAttempt = 0;
          setWebSocketStatus('connected');
          setIsResuming(false);
        }
      };
      currentSocket.onmessage = event => {
        let message: unknown;
        try {
          message = JSON.parse(String(event.data));
        } catch (parseError) {
          console.error('Received an invalid WebSocket game update.', parseError);
          return;
        }
        if (!isRecord(message)) return;
        // Out of order or already applied (e.g. our own action's HTTP reply won the
        // race). A snapshot on connect sets lastSeenVersion unless it is older.
        if (!applyVersionedState(message, `${String(message.type)} message`)) return;
        if (message.player_2_joined === true && !player2JoinedRef.current) {
          const names = isRecord(message.player_names) ? message.player_names : {};
          const player2Name = typeof names['2'] === 'string' ? names['2'] : 'Player 2';
          setLobbyToast(`Player 2 (${player2Name}) has joined the battle!`);
        }
        applyRoomInfo(message);
      };
      currentSocket.onerror = event => {
        console.error('The game WebSocket connection failed.', event);
      };
      currentSocket.onclose = event => {
        if (disposed) return;
        if (gameSocketRef.current === currentSocket) gameSocketRef.current = null;
        if (event.code === WS_CLOSE_AUTH_FAILED) {
          // Retrying with the same token would fail the same way.
          setWebSocketStatus('closed');
          setIsResuming(false);
          setError('This player token is no longer valid. Rejoin the game with its room code.');
          return;
        }
        if (event.code === WS_CLOSE_REPLACED) {
          // Reconnecting would knock the other window off in turn.
          setWebSocketStatus('closed');
          setIsResuming(false);
          setError('This seat was opened in another window. Continue the game there.');
          return;
        }
        if (event.code === WS_CLOSE_TOKEN_ROTATED) {
          // The new token is stored as soon as the rotation response arrives; reconnect
          // promptly with whatever token is current then.
          reconnectTimer = window.setTimeout(connect, 250);
          return;
        }
        reconnectAttempt += 1;
        setWebSocketStatus('reconnecting');
        reconnectTimer = window.setTimeout(
          connect,
          Math.min(1000 * (2 ** (reconnectAttempt - 1)), 10000),
        );
      };
    };

    connect();
    return () => {
      disposed = true;
      if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer);
      if (gameSocketRef.current === socket) gameSocketRef.current = null;
      socket?.close();
    };
  }, [gameId, playerId, playerToken]);

  const units = gameState ? [...gameState.player_1_units, ...gameState.player_2_units] : [];
  // The server puts both names in every game_state it sends; fall back to the last
  // names it reported in a response.
  const shownNames: Record<1 | 2, string> = {
    1: gameState?.display_names?.['1'] ?? playerNames[1],
    2: gameState?.display_names?.['2'] ?? playerNames[2],
  };
  const selectedTransportPassengers = selectedUnit
    ? units.filter(unit =>
      selectedUnit.embarked_units.includes(unit.instance_id)
      && unit.is_embarked
    )
    : [];
  const selectedTransportPassengerCount = selectedTransportPassengers.reduce(
    (total, passenger) => total + passenger.model_count,
    0,
  );
  const disembarkingTransport = units.find(unit =>
    unit.instance_id === disembarkTransportId
  ) ?? null;
  const disembarkingUnit = disembarkQueue.length > 0
    ? units.find(unit => unit.instance_id === disembarkQueue[0] && unit.is_embarked) ?? null
    : null;
  const nearbyEmbarkCandidates = selectedUnit && gameState?.phase === 'Movement'
    ? units.filter(unit =>
      selectedUnit.capacity > 0
      && unit.instance_id !== selectedUnit.instance_id
      && unit.team === selectedUnit.team
      && unit.is_deployed
      && !unit.is_embarked
      && unit.current_wounds > 0
      && unit.keywords.some(keyword => keyword.toUpperCase() === 'INFANTRY')
      && Math.hypot(unit.x - selectedUnit.x, unit.y - selectedUnit.y) <= 3
      && selectedTransportPassengerCount + unit.model_count <= selectedUnit.capacity
    )
    : [];
  const isChargeTargeting = chargeUnit !== null;
  const isGrenadeTargeting = grenadeTargetingUnit !== null;
  const isFightTargeting = fightUnit !== null;
  const isTargeting = selectedWeapon !== null
    || isChargeTargeting
    || isGrenadeTargeting
    || isFightTargeting;
  const targetingUnit = chargeUnit ?? grenadeTargetingUnit ?? fightUnit ?? attackingUnit;
  // A shooting unit in Engagement Range may only target the enemies it is engaged with.
  const engagedShootingTargetIds = selectedWeapon !== null && attackingUnit !== null
    ? getEngagedEnemyIds(attackingUnit, units)
    : [];
  const targetingRangeInches = isChargeTargeting
    ? chargeRangeInches
    : isGrenadeTargeting
      ? 8
      : isFightTargeting
        ? meleeRangeInches
        : selectedWeapon
          ? String(selectedWeapon.range).toLowerCase() === 'melee'
            ? meleeRangeInches
            : weaponRangeInches
          : null;

  async function advancePhase() {
    if (!gameState) return;
    if (gameState.phase === 'Fight') {
      void endTurn();
      return;
    }

    const phases: GamePhase[] = ['Command', 'Movement', 'Shooting', 'Charge', 'Fight'];
    const currentIndex = phases.indexOf(gameState.phase);
    const nextPhase = phases[currentIndex + 1];
    if (!nextPhase) return;
    // Every phase change happens on the server.
    const phaseActions: Partial<Record<GamePhase, string>> = {
      Movement: 'score-primary',
      Shooting: 'start-shooting',
      Charge: 'start-charge',
      Fight: 'start-fight',
    };
    const action = phaseActions[nextPhase];
    if (!action) return;
    try {
      const result = await engineAction<{
        overwatch_prompt?: boolean;
        overwatch_options?: MovementOverwatchOption[];
      }>(action);
      if (action === 'start-shooting' && result.overwatch_prompt) {
        const options = result.overwatch_options ?? [];
        setOverwatchPrompt({ options });
        setSelectedOverwatchOption(
          options[0] ? `${options[0].shooter_id}:${options[0].target_id}` : '',
        );
        return;
      }
    } catch (requestError) {
      console.error(`Failed to start the ${nextPhase} phase`, requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : `Could not start the ${nextPhase} phase.`);
      return;
    }
    setSelectedUnit(null);
    setSelectedWeapon(null);
    setTargetingWarning(null);
    setChargeUnit(null);
    setFightUnit(null);
    setChargeResolution(null);
    setMovingUnit(null);
    setDeploymentUnit(null);
    setAttackingUnit(null);
    setAttackWeapon(null);
    setTargetUnit(null);
    setCombatResult(null);
    setCombatError(null);
  }

  async function finishDeployment() {
    if (!gameState || gameState.phase !== 'Deployment' || isFinishingDeployment) return;

    setIsFinishingDeployment(true);
    setError(null);
    try {
      const { game_state: updatedState } = await engineAction('finish-deployment');
      setDeploymentUnit(null);
      setTargetingWarning(null);
      setHandoffMessage(updatedState.phase === 'Deployment'
        ? `${playerLabel(updatedState, updatedState.active_player)} DEPLOYMENT`
        : `${playerLabel(updatedState, updatedState.active_player)} COMMAND PHASE`);
    } catch (requestError) {
      console.error('Failed to finish deployment', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not finish deployment.');
    } finally {
      setIsFinishingDeployment(false);
    }
  }

  async function endTurn() {
    if (!gameState || isEndingTurn) return;
    if (gameState.phase === 'Fight' && gameState.fight_available_unit_ids.length > 0) {
      setTargetingWarning('Complete all eligible Fight activations before ending the turn.');
      return;
    }

    setIsEndingTurn(true);
    setError(null);
    try {
      const { game_state: nextState, coherency_log: coherencyLog = [] } =
        await engineAction<{ coherency_log?: string[] }>('end-turn');
      setFateDieForCharge(null);
      coherencyLog.forEach(message => appendCombatLog('Movement', message));
      nextState.aura_log?.forEach(event => {
        appendCombatLog(
          'Aura',
          `${event.aura}: ${event.unit_name} healed ${event.healed} wound(s), now on ${event.new_wounds}.`,
        );
      });
      setActiveDoctrine(null);
      setSelectedUnit(null);
      setSelectedWeapon(null);
      setTargetingWarning(null);
      setChargeUnit(null);
      setFightUnit(null);
      setChargeResolution(null);
      setMovingUnit(null);
      setAttackingUnit(null);
      setAttackWeapon(null);
      setTargetUnit(null);
      setCombatResult(null);
      setCombatError(null);
      setHandoffMessage(`${playerLabel(nextState, nextState.active_player)} TURN`);
    } catch (requestError) {
      console.error('Failed to hand off the turn', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not hand off the turn.');
    } finally {
      setIsEndingTurn(false);
    }
  }

  async function triggerReanimation() {
    if (!gameState || isTriggeringReanimation) return;

    setIsTriggeringReanimation(true);
    setError(null);
    try {
      const result = await engineAction<{ reanimation_log: ReanimationResult[] }>('trigger-reanimation');
      setReanimationLog(result.reanimation_log);
    } catch (requestError) {
      console.error('Failed to trigger Reanimation Protocols', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not trigger Reanimation Protocols.');
    } finally {
      setIsTriggeringReanimation(false);
    }
  }

  async function activateFactionRule() {
    if (!activeFactionRuleKey || !activeFactionRule) return;
    if (activeFactionRuleKey === 'necrons') {
      if (!isCommandPhase || isTriggeringReanimation) return;
      void triggerReanimation();
      return;
    }
    if (requiresCommandChoice) {
      if (!isCommandPhase || activeArmyRuleChoice !== null) return;
      setShowDoctrineModal(true);
      return;
    }
    if (activeFactionRuleKey === 'orks') {
      if (hasUsedWaagh || gameState?.waaagh_active || !gameState || isActivatingArmyRule) return;
      setIsActivatingArmyRule(true);
      setError(null);
      try {
        await engineAction('activate-army-rule', { army_rule: 'waaagh' });
        setHasUsedWaagh(true);
        setShowFactionRuleModal(true);
      } catch (requestError) {
        console.error('Failed to activate WAAAGH!', requestError);
        if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not activate WAAAGH!.');
      } finally {
        setIsActivatingArmyRule(false);
      }
      return;
    }
    setShowFactionRuleModal(true);
  }

  async function selectArmyRuleChoice(choice: string) {
    if (!gameState || isActivatingArmyRule) return;
    setIsActivatingArmyRule(true);
    setError(null);
    const armyRule = activeFactionRuleKey === 'adeptus-custodes'
      ? 'martial-katah'
      : activeFactionRuleKey === 'adeptus-mechanicus'
        ? 'doctrina-imperatives'
        : activeFactionRuleKey === 'tyranids'
          ? 'synaptic-imperatives'
          : 'combat-doctrine';
    try {
      const { game_state: activatedState } = await engineAction('activate-army-rule', {
        army_rule: armyRule,
        ...(armyRule === 'combat-doctrine' ? { doctrine: choice } : { choice }),
      });
      setActiveDoctrine(activatedState.active_doctrine);
      setShowDoctrineModal(false);
    } catch (requestError) {
      console.error('Failed to select Army Rule', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not select the Army Rule.');
    } finally {
      setIsActivatingArmyRule(false);
    }
  }

  async function rollOff() {
    try {
      const result = await engineAction<{ roll_off: { p1: number; p2: number; winner: number | null } }>('roll-off');
      setRollOffState(result.roll_off);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not roll off.');
    }
  }

  async function chooseDeploymentOrder(winnerRole: 'attacker' | 'defender') {
    try {
      await engineAction('choose-deployment-order', { winner_role: winnerRole });
      setShowRollOffModal(false);
      setRollOffState(null);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not set the deployment order.');
    }
  }

  async function remainStationary(unit: BoardUnit) {
    try {
      await engineAction('remain-stationary', { unit_id: unit.instance_id });
      appendCombatLog('Movement', `${unit.name} remained stationary.`);
      setSelectedUnit(null);
      setTargetingWarning(null);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setTargetingWarning(requestError instanceof Error ? requestError.message : 'Could not hold that unit in place.');
    }
  }

  // The server rolls the Advance once; asking again returns the same roll.
  async function declareAdvance(unit: BoardUnit) {
    try {
      const result = await engineAction<{
        advance_roll: number | null;
        d6_result: number | null;
        advance_bonus: number;
        movement_allowance: number;
      }>(
        'declare-advance',
        { unit_id: unit.instance_id },
      );
      const bonus = result.advance_bonus;
      setMoveAction({
        type: 'advance',
        bonus,
        roll: result.d6_result,
        totalMovement: result.movement_allowance,
      });
      setDeploymentUnit(null);
      setMovingUnit(unit);
      setSelectedUnit(null);
      setTargetingWarning(
        `${result.d6_result === null ? 'Move! Move! Move!' : `Advance Roll: ${result.d6_result}`}. `
          + `Movement: ${result.movement_allowance}".`,
      );
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setTargetingWarning(requestError instanceof Error ? requestError.message : 'Could not Advance.');
    }
  }

  function getMovementAllowance(unit: BoardUnit) {
    if (moveAction.type !== 'advance') return unit.movement;
    const empowerBonus = unit.turn_buffs.includes('empower-advance-charge') ? 1 : 0;
    return unit.movement + moveAction.bonus + empowerBonus;
  }

  function canTeleportUnit(unit: BoardUnit) {
    return unit.is_deployed
      && !unit.is_in_reserves
      && !unit.is_embarked
      && unit.current_wounds > 0
      && unit.embarked_units.length === 0;
  }

  function toggleTeleportUnit(unit: BoardUnit) {
    if (!canTeleportUnit(unit)) return;
    setTeleportSelection(current => {
      if (current.includes(unit.instance_id)) {
        return current.filter(id => id !== unit.instance_id);
      }
      return current.length < 3 ? [...current, unit.instance_id] : current;
    });
  }

  async function submitTeleportAssault(instanceIds: string[]) {
    if (!gameState || isUsingTeleportAssault) return;
    setIsUsingTeleportAssault(true);
    setError(null);
    try {
      const { game_state: updatedState } = await engineAction('teleport-assault', { instance_ids: instanceIds });
      setTeleportSelection([]);
      setSelectedUnit(null);
      [...updatedState.player_1_units, ...updatedState.player_2_units]
        .filter(unit => instanceIds.includes(unit.instance_id))
        .forEach(unit => {
          appendCombatLog('Reserves', `Teleport Assault: ${unit.name} teleported into Reserves.`);
        });
    } catch (requestError) {
      console.error('Failed to use Teleport Assault', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not use Teleport Assault.');
    } finally {
      setIsUsingTeleportAssault(false);
    }
  }

  async function moveUnitToPosition(pointerX: number, pointerY: number) {
    if (!movingUnit || !gameState) return;
    if (gameState.phase !== 'Movement') return;
    console.log(
      `[Movement] board click | unit=${movingUnit.instance_id} | position=${pointerX},${pointerY}`,
    );
    if (movingUnit.has_moved) {
      setTargetingWarning('This unit has already moved this turn.');
      setMovingUnit(null);
      return;
    }
    const destinationCenterX = Math.min(
      BOARD_WIDTH - UNIT_CENTER_OFFSET_PIXELS,
      Math.max(UNIT_CENTER_OFFSET_PIXELS, pointerX),
    );
    const destinationCenterY = Math.min(
      BOARD_HEIGHT - UNIT_CENTER_OFFSET_PIXELS,
      Math.max(UNIT_CENTER_OFFSET_PIXELS, pointerY),
    );
    const destinationX = (destinationCenterX - UNIT_CENTER_OFFSET_PIXELS) / BOARD_PIXELS_PER_INCH;
    const destinationY = (destinationCenterY - UNIT_CENTER_OFFSET_PIXELS) / BOARD_PIXELS_PER_INCH;
    const movementAllowance = getMovementAllowance(movingUnit);
    const distancePixels = Math.hypot(
      destinationCenterX - (
        movingUnit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS
      ),
      destinationCenterY - (
        movingUnit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS
      ),
    );
    console.log(
      `[Movement] destination | unit=${movingUnit.instance_id} | from=${movingUnit.x},${movingUnit.y} | to=${destinationX},${destinationY} | distance=${(distancePixels / BOARD_PIXELS_PER_INCH).toFixed(2)}" | movement=${movingUnit.movement}" | advance=${moveAction.type === 'advance'} | bonus=${moveAction.bonus}`,
    );
    if (distancePixels > movementAllowance * BOARD_PIXELS_PER_INCH) {
      setTargetingWarning('Cannot move there. Out of movement range!');
      setMoveAction({ type: 'normal', bonus: 0 });
      return;
    }
    const friendlyUnits = movingUnit.team === 1
      ? gameState.player_1_units
      : gameState.player_2_units;
    const movingStartX = movingUnit.x;
    const movingStartY = movingUnit.y;
    const unitKeywords = new Set(movingUnit.keywords.map(keyword => keyword.toUpperCase()));
    const canMoveThroughBreachableTerrain = (
      (unitKeywords.has('INFANTRY') || unitKeywords.has('BEASTS'))
      && !unitKeywords.has('VEHICLE')
      && !unitKeywords.has('MONSTER')
    );
    const blockingTerrain = gameState.terrain.find(piece => {
      const startX = movingStartX + 4;
      const startY = movingStartY + 4;
      const endX = destinationX + 4;
      const endY = destinationY + 4;
      const isInside = (x: number, y: number) =>
        x >= piece.x
        && x <= piece.x + piece.width
        && y >= piece.y
        && y <= piece.y + piece.depth;
      if (!segmentIntersectsTerrain(startX, startY, endX, endY, piece)) return false;
      if (isInside(startX, startY) && !isInside(endX, endY)) return false;
      return !piece.breachable || !canMoveThroughBreachableTerrain;
    });
    if (blockingTerrain) {
      const message = blockingTerrain.breachable
        ? 'This unit cannot move through breachable terrain.'
        : blockingTerrain.type === 'building'
          ? 'Cannot move through a solid building.'
          : 'Cannot move through solid terrain.';
      setTargetingWarning(message);
      window.alert(message);
      return;
    }

    const movesThroughFriendlyBubble = friendlyUnits.some(unit => {
      if (
        unit.instance_id === movingUnit.instance_id
        || !unit.is_deployed
        || unit.current_wounds <= 0
      ) return false;
      const startDistance = Math.hypot(movingStartX - unit.x, movingStartY - unit.y);
      const destinationDistance = Math.hypot(destinationX - unit.x, destinationY - unit.y);
      if (startDistance <= 1.5) {
        const movingOutward = (
          (movingStartX - unit.x) * (destinationX - movingStartX)
          + (movingStartY - unit.y) * (destinationY - movingStartY)
        ) >= 0;
        return destinationDistance <= 1.5 || !movingOutward;
      }
      return segmentIntersectsCircle(
        movingStartX,
        movingStartY,
        destinationX,
        destinationY,
        unit.x,
        unit.y,
        1.5,
      );
    });
    if (movesThroughFriendlyBubble) {
      const message = 'Cannot move through another friendly unit.';
      setTargetingWarning(message);
      window.alert(message);
      return;
    }

    // A move may pass through enemy Engagement Range. Only where every model ends up
    // matters, and the server checks that model by model; a rejected move stays put
    // and its reason is shown below.
    try {
      // The Advance roll is held by the server, so only the destination is sent.
      await engineAction('move-unit', {
        unit_id: movingUnit.instance_id,
        x: destinationX,
        y: destinationY,
        advance_move: moveAction.type === 'advance',
        fall_back: moveAction.type === 'fall-back',
      });
      if (moveAction.type === 'advance') {
        appendCombatLog(
          'Movement',
          `${movingUnit.name} Advanced ${moveAction.roll ?? moveAction.bonus}" `
            + `(Total Move: ${moveAction.totalMovement ?? movementAllowance}").`,
        );
      }
      setTargetingWarning(null);
      setMovingUnit(null);
      setMoveAction({ type: 'normal', bonus: 0 });
    } catch (requestError) {
      console.error('Failed to move unit', requestError);
      setTargetingWarning(
        requestError instanceof Error ? requestError.message : 'Could not move the unit.',
      );
      setMoveAction({ type: 'normal', bonus: 0 });
    }
  }

  async function embarkPassenger(passengerId: string) {
    if (!gameState || !selectedUnit || selectedUnit.capacity <= 0) return;
    const passenger = units.find(unit => unit.instance_id === passengerId);
    if (!passenger || !nearbyEmbarkCandidates.some(unit => unit.instance_id === passengerId)) return;
    const transport = selectedUnit;

    try {
      const { game_state: updatedState } = await engineAction('embark', {
        transport_id: transport.instance_id,
        passenger_id: passenger.instance_id,
      });
      setSelectedUnit(
        [...updatedState.player_1_units, ...updatedState.player_2_units]
          .find(unit => unit.instance_id === transport.instance_id) ?? null,
      );
      setTargetingWarning(null);
      appendCombatLog('Movement', `${passenger.name} embarked aboard ${transport.name}.`);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setTargetingWarning(requestError instanceof Error ? requestError.message : 'Could not embark that unit.');
    }
  }

  function disembarkPassengers() {
    if (!gameState || !selectedUnit || selectedUnit.embarked_units.length === 0) return;
    const passengers = selectedUnit.embarked_units
      .map(passengerId => units.find(unit =>
        unit.instance_id === passengerId && unit.is_embarked
      ))
      .filter((passenger): passenger is BoardUnit => passenger !== undefined);
    if (passengers.length === 0) {
      setTargetingWarning('No embarked passengers are available to disembark.');
      return;
    }
    setDisembarkTransportId(selectedUnit.instance_id);
    setDisembarkQueue(passengers.map(passenger => passenger.instance_id));
    setTargetingWarning(null);
  }

  async function placeDisembarkingPassenger(pointerX: number, pointerY: number) {
    if (!gameState || !disembarkingUnit || !disembarkingTransport) return;
    const centerX = Math.min(
      BOARD_WIDTH - UNIT_CENTER_OFFSET_PIXELS,
      Math.max(UNIT_CENTER_OFFSET_PIXELS, pointerX),
    );
    const centerY = Math.min(
      BOARD_HEIGHT - UNIT_CENTER_OFFSET_PIXELS,
      Math.max(UNIT_CENTER_OFFSET_PIXELS, pointerY),
    );
    const x = (centerX - UNIT_CENTER_OFFSET_PIXELS) / BOARD_PIXELS_PER_INCH;
    const y = (centerY - UNIT_CENTER_OFFSET_PIXELS) / BOARD_PIXELS_PER_INCH;
    const distanceToTransport = Math.hypot(
      x - disembarkingTransport.x,
      y - disembarkingTransport.y,
    );
    if (distanceToTransport > 3) {
      setTargetingWarning('Disembark within 3" of the transport.');
      return;
    }
    if (x < 0 || x > 82 || y < 0 || y > 58) {
      setTargetingWarning('The disembarking unit must remain fully on the battlefield.');
      return;
    }
    const blockingUnit = units.find(other => {
      if (
        other.instance_id === disembarkingTransport.instance_id
        || other.instance_id === disembarkingUnit.instance_id
        || !other.is_deployed
        || other.is_embarked
        || other.current_wounds <= 0
      ) return false;
      const minimumSeparation = other.team === disembarkingUnit.team ? 1.5 : 1;
      return Math.hypot(x - other.x, y - other.y) < minimumSeparation;
    });
    if (blockingUnit) {
      setTargetingWarning(`There is not enough room to disembark near ${blockingUnit.name}.`);
      return;
    }

    const transport = disembarkingTransport;
    const passenger = disembarkingUnit;
    let transportMoved: boolean;
    try {
      const result = await engineAction<{ transport_moved: boolean }>('disembark', {
        transport_id: transport.instance_id,
        passenger_id: passenger.instance_id,
        x,
        y,
      });
      transportMoved = result.transport_moved;
      if (selectedUnit?.instance_id === transport.instance_id) {
        setSelectedUnit(
          [...result.game_state.player_1_units, ...result.game_state.player_2_units]
            .find(unit => unit.instance_id === transport.instance_id) ?? null,
        );
      }
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setTargetingWarning(requestError instanceof Error ? requestError.message : 'Could not disembark that unit.');
      return;
    }
    setTargetingWarning(null);
    appendCombatLog(
      'Movement',
      `${passenger.name} disembarked from ${transport.name}`
        + (transportMoved ? ' and cannot charge this turn.' : '.'),
    );
    const remaining = disembarkQueue.slice(1);
    setDisembarkQueue(remaining);
    if (remaining.length === 0) setDisembarkTransportId(null);
  }

  async function deployUnitAtPosition(
    unit: BoardUnit,
    pointerX: number,
    pointerY: number,
  ) {
    if (!gameState) return;

    const left = pointerX - UNIT_CENTER_OFFSET_PIXELS;
    const top = pointerY - UNIT_CENTER_OFFSET_PIXELS;
    if (pointerX < 0 || pointerX > BOARD_WIDTH || pointerY < 0 || pointerY > BOARD_HEIGHT) {
      console.warn('[Deployment] validation failed: click is outside the battlefield.', {
        pointerX,
        pointerY,
      });
      setTargetingWarning('Place the unit center on the battlefield.');
      return;
    }

    const isInfiltrator = isInfiltratorUnit(unit);
    const isReserveArrival = gameState.phase === 'Movement' && unit.is_in_reserves;
    if (isReserveArrival && gameState.turn < 2) {
      console.warn('[Deployment] validation failed: reserves cannot arrive before turn 2.');
      setTargetingWarning('Reserves can only arrive from turn 2 onward.');
      return;
    }
    const zone = unit.team === 1
      ? gameState.player_1_zone
      : gameState.player_2_zone;
    const enemyZone = unit.team === 1
      ? gameState.player_2_zone
      : gameState.player_1_zone;
    console.log('[Deployment] validating placement:', {
      unit: unit.instance_id,
      team: unit.team,
      phase: gameState.phase,
      center: [pointerX, pointerY],
      zone,
      isReserveArrival,
      isInfiltrator,
    });
    if (isReserveArrival) {
      const nearestEnemyDistance = Math.min(
        ...units
          .filter(enemy =>
            enemy.team !== unit.team
            && enemy.is_deployed
            && !enemy.is_in_reserves
            && enemy.current_wounds > 0
          )
          .map(enemy => Math.hypot(
            pointerX - (
              enemy.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS
            ),
            pointerY - (
              enemy.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS
            ),
          )),
        Number.POSITIVE_INFINITY,
      );
      if (nearestEnemyDistance < 90) {
        console.warn('[Deployment] validation failed: reserve arrival is within 9 inches of an enemy.', {
          nearestEnemyDistance,
        });
        setTargetingWarning('Cannot deploy within 9 inches of an enemy model.');
        return;
      }
    } else if (isInfiltrator) {
      const distanceX = Math.max(enemyZone.x - pointerX, 0, pointerX - enemyZone.x - enemyZone.width);
      const distanceY = Math.max(enemyZone.y - pointerY, 0, pointerY - enemyZone.y - enemyZone.height);
      if (Math.hypot(distanceX, distanceY) <= 90) {
        const message = 'Infiltrators must be placed more than 9 inches from the enemy deployment zone.';
        console.warn('[Deployment] validation failed: infiltrator is too close to the enemy zone.', {
          distance: Math.hypot(distanceX, distanceY),
          enemyZone,
        });
        setTargetingWarning(message);
        window.alert(message);
        return;
      }
    } else if (
      pointerX < zone.x
      || pointerX > zone.x + zone.width
      || pointerY < zone.y
      || pointerY > zone.y + zone.height
    ) {
      console.warn('[Deployment] validation failed: click is outside the selected unit deployment zone.', {
        center: [pointerX, pointerY],
        zone,
      });
      setTargetingWarning(`Deploy ${unit.name} in Player ${unit.team}'s zone.`);
      return;
    }

    const deploymentPayload = {
      unit_id: unit.instance_id,
      x: left / BOARD_PIXELS_PER_INCH,
      y: top / BOARD_PIXELS_PER_INCH,
    };
    console.log(
      `[Deployment] sending placement | unit=${unit.instance_id} | center=${pointerX},${pointerY} | coordinates=${deploymentPayload.x},${deploymentPayload.y}`,
    );
    try {
      const { game_state: updatedGameState } = await engineAction('deploy-unit', deploymentPayload);
      const updatedUnits = unit.team === 1
        ? updatedGameState.player_1_units
        : updatedGameState.player_2_units;
      const deployedUnit = updatedUnits.find(
        updatedUnit => updatedUnit.instance_id === unit.instance_id,
      );
      console.log(
        `[Deployment] placement accepted | unit=${unit.instance_id} | center=${pointerX},${pointerY} | stored=${deployedUnit ? `${deployedUnit.x},${deployedUnit.y}` : 'missing'}`,
      );
      setDeploymentUnit(null);
      setTargetingWarning(null);
    } catch (requestError) {
      console.error('Failed to deploy unit', requestError);
      if (isReserveArrival) {
        setTargetingWarning(
          requestError instanceof Error ? requestError.message : 'Could not deploy the reserve unit.',
        );
      } else if (
        isInfiltrator
        && requestError instanceof Error
        && requestError.message.includes('Infiltrators must be placed')
      ) {
        setTargetingWarning(requestError.message);
        window.alert(requestError.message);
      } else {
        if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not deploy the unit.');
      }
    }
  }

  function handleBoardClick(x: number, y: number) {
    console.log('handleBoardClick triggered with:', x, y, 'selectedUnit:', selectedUnit);
    if (!gameState) return;
    const canDeploy = Boolean(
      deploymentUnit
      && deploymentUnit.team === gameState.active_player
      && (
        gameState.phase === 'Deployment'
        || (gameState.phase === 'Movement' && deploymentUnit.is_in_reserves)
      )
    );
    console.log('[Board] click action validation:', {
      phase: gameState.phase,
      activePlayer: gameState.active_player,
      deploymentUnit: deploymentUnit?.instance_id ?? null,
      deploymentTeam: deploymentUnit?.team ?? null,
      isReserve: deploymentUnit?.is_in_reserves ?? false,
      canDeploy,
      movingUnit: movingUnit?.instance_id ?? null,
    });
    if (
      deploymentUnit
      && deploymentUnit.team === gameState.active_player
      && (
        gameState.phase === 'Deployment'
        || (gameState.phase === 'Movement' && deploymentUnit.is_in_reserves)
      )
    ) {
      void deployUnitAtPosition(deploymentUnit, x, y);
      return;
    }
    if (disembarkingUnit) {
      void placeDisembarkingPassenger(x, y);
      return;
    }
    if (fightMovePhase && fightMoveUnit) {
      void moveFightUnitToPosition(x, y);
      return;
    }
    if (movingUnit) void moveUnitToPosition(x, y);
  }

  async function completeFightActivation(unitId: string) {
    const { game_state: completedState } = await engineAction('fight-activation', { unit_id: unitId });
    setFightMovePhase(null);
    setFightMoveUnit(null);
    setFightUnit(null);
    setAttackingUnit(null);
    setAttackWeapon(null);
    return completedState;
  }

  async function moveFightUnitToPosition(pointerX: number, pointerY: number) {
    if (!fightMoveUnit || !fightMovePhase || !gameState || gameState.phase !== 'Fight') return;

    const destinationCenterX = Math.min(
      BOARD_WIDTH - UNIT_CENTER_OFFSET_PIXELS,
      Math.max(UNIT_CENTER_OFFSET_PIXELS, pointerX),
    );
    const destinationCenterY = Math.min(
      BOARD_HEIGHT - UNIT_CENTER_OFFSET_PIXELS,
      Math.max(UNIT_CENTER_OFFSET_PIXELS, pointerY),
    );
    const destinationX = (destinationCenterX - UNIT_CENTER_OFFSET_PIXELS) / BOARD_PIXELS_PER_INCH;
    const destinationY = (destinationCenterY - UNIT_CENTER_OFFSET_PIXELS) / BOARD_PIXELS_PER_INCH;

    try {
      const { game_state: movedState } = await engineAction('fight-move', {
        unit_id: fightMoveUnit.instance_id,
        x: destinationX,
        y: destinationY,
        move_type: fightMovePhase,
      });
      const movedUnit = [...movedState.player_1_units, ...movedState.player_2_units]
        .find(unit => unit.instance_id === fightMoveUnit.instance_id);
      if (!movedUnit) throw new Error('The moved unit was missing from the updated game state.');
      setTargetingWarning(null);
      if (fightMovePhase === 'pile-in') {
        setFightMoveUnit(null);
        setFightMovePhase(null);
        return;
      }

      await completeFightActivation(movedUnit.instance_id);
    } catch (requestError) {
      console.error('Failed to complete Fight move', requestError);
      setTargetingWarning(
        requestError instanceof Error ? requestError.message : 'Could not complete the Fight move.',
      );
    }
  }

  async function skipFightMove() {
    if (!fightMoveUnit || !fightMovePhase || !gameState) return;
    if (fightMovePhase === 'pile-in') {
      try {
        await engineAction('fight-pile-in', { finish_player: true });
        setFightMoveUnit(null);
        setFightMovePhase(null);
      } catch (requestError) {
        if (!(requestError instanceof StaleViewError)) setTargetingWarning(requestError instanceof Error ? requestError.message : 'Could not skip Pile-In moves.');
      }
      return;
    }
    try {
      await completeFightActivation(fightMoveUnit.instance_id);
      setTargetingWarning(null);
    } catch (requestError) {
      console.error('Failed to complete Fight activation', requestError);
      setTargetingWarning(
        requestError instanceof Error ? requestError.message : 'Could not complete the Fight activation.',
      );
    }
  }

  function handleUnitClick(unit: BoardUnit) {
    if (!gameState || unit.current_wounds <= 0) return;
    const isEnemyTarget = targetingUnit !== null && unit.team !== targetingUnit.team;

    if (isTargeting) {
      if (!targetingUnit || !isEnemyTarget) return;
      const isRangedTargeting = selectedWeapon !== null
        && String(selectedWeapon.range).toLowerCase() !== 'melee';
      if (
        isRangedTargeting
        && engagedShootingTargetIds.length > 0
        && !engagedShootingTargetIds.includes(unit.instance_id)
      ) {
        setTargetingWarning('A unit in Engagement Range can only shoot at the enemy units it is engaged with.');
        return;
      }

      // Every range here (shooting, charges, Grenades and melee) is measured between the
      // closest models' bases, as the server does.
      const distanceInches = getClosestModelDistance(targetingUnit, unit);
      const isInRange = targetingRangeInches !== null
        && distanceInches <= targetingRangeInches;
      if (!isInRange) {
        setTargetingWarning(
          isChargeTargeting
            ? 'Target out of charge range.'
            : isGrenadeTargeting
              ? 'Grenade target out of 8-inch range.'
              : 'Target out of range',
        );
        return;
      }
      if (
        isRangedTargeting
        && !hasLineOfSight(targetingUnit, unit, gameState.terrain)
      ) {
        setTargetingWarning('Line of Sight blocked!');
        return;
      }

      setTargetingWarning(null);
      if (isChargeTargeting) {
        void resolveChargeAgainst(unit);
      } else if (isGrenadeTargeting) {
        void resolveGrenadeAgainst(unit);
      } else {
        setTargetUnit(unit);
        setSelectedWeapon(null);
        setFightUnit(null);
      }
      return;
    }

    const isSelectable = gameState.phase !== 'Deployment'
      && (
        gameState.phase === 'Fight'
          ? (
            gameState.fight_pile_in_player !== null
              ? gameState.fight_pile_in_unit_ids.includes(unit.instance_id)
                && unit.team === gameState.fight_pile_in_player
              : gameState.fight_available_unit_ids.includes(unit.instance_id)
                && unit.team === gameState.fight_active_player
          )
          : unit.team === gameState.active_player
      );
    if (!isSelectable) return;
    setExpandedWeapon(null);
    setSelectedUnit(unit);
  }

  function handleChargeTarget(unit: BoardUnit) {
    if (!chargeUnit || unit.team === chargeUnit.team) return;
    handleUnitClick(unit);
  }

  function selectDeploymentUnit(unit: BoardUnit) {
    console.log('Unit being deployed:', unit.name, 'Keywords:', unit.keywords);
    setDeploymentUnit(unit);
    setTargetingWarning(null);
  }

  async function resolveChargeAgainst(target: BoardUnit) {
    if (!chargeUnit || !gameState || isResolvingCharge) return;

    // Shown in the charge log; the server measures the same closest-model gap.
    const distance = getClosestModelDistance(chargeUnit, target);
    setIsResolvingCharge(true);
    setTargetingWarning(null);
    setError(null);
    try {
      const result = await engineAction<{
        charge_result?: ChargeResult | null;
        heroic_intervention_candidates?: HeroicInterventionCandidate[];
        secondary_objectives_completed?: SecondaryObjectiveCompletion[];
      }>('charge', {
        attacker_id: chargeUnit.instance_id,
        target_id: target.instance_id,
        use_reserved_die: fateDieForCharge !== null,
      });
      if (result.charge_result) setFateDieForCharge(null);

      logCultAmbushes(result.game_state);
      reportSecondaryObjectiveCompletions(result.secondary_objectives_completed);
      if (!result.charge_result) {
        throw new Error('Charge response did not include a charge result.');
      }

      const resolvedCharge = {
        ...result.charge_result,
        attacker_name: chargeUnit.name,
        attacker_id: chargeUnit.instance_id,
        target_name: target.name,
        target_id: target.instance_id,
        distance,
        heroic_intervention_candidates: result.heroic_intervention_candidates ?? [],
      };
      setChargeResolution(resolvedCharge);
      appendCombatLog(
        'Charge',
        resolvedCharge.rolls.length === 2
          ? `${chargeUnit.name} charged ${target.name}: ${resolvedCharge.success ? 'successful' : 'failed'} `
            + `(${resolvedCharge.rolls[0]} + ${resolvedCharge.rolls[1]} = ${resolvedCharge.total}; `
            + `${Math.max(0, distance - 2).toFixed(1)}" to reach Engagement Range).`
          : `${chargeUnit.name} could not complete its charge against ${target.name}.`,
      );
      setChargeUnit(null);
    } catch (requestError) {
      console.error('Failed to resolve charge', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not resolve the charge.');
    } finally {
      setIsResolvingCharge(false);
    }
  }

  async function resolveMovementOverwatch(decision: 'yes' | 'no') {
    if (!overwatchPrompt || !gameState || isResolvingOverwatch) return;
    const option = overwatchPrompt.options.find(
      candidate => `${candidate.shooter_id}:${candidate.target_id}` === selectedOverwatchOption,
    );
    if (decision === 'yes' && !option) return;

    setIsResolvingOverwatch(true);
    setError(null);
    try {
      const result = await engineAction<{
        overwatch_result?: CombatResult | null;
        secondary_objectives_completed?: SecondaryObjectiveCompletion[];
      }>('resolve-overwatch', {
        decision,
        ...(decision === 'yes' && option
          ? { shooter_id: option.shooter_id, target_id: option.target_id }
          : {}),
      });
      setOverwatchPrompt(null);
      setSelectedOverwatchOption('');
      setSelectedUnit(null);
      setSelectedWeapon(null);
      setTargetingWarning(null);
      setChargeUnit(null);
      setFightUnit(null);
      setChargeResolution(null);
      setMovingUnit(null);
      setDeploymentUnit(null);
      setAttackingUnit(null);
      setAttackWeapon(null);
      setTargetUnit(null);
      setCombatResult(null);
      setCombatError(null);
      reportSecondaryObjectiveCompletions(result.secondary_objectives_completed);
      if (!option || !result.overwatch_result) return;

      const shooter = gameState.player_1_units
        .concat(gameState.player_2_units)
        .find(unit => unit.instance_id === option.shooter_id);
      const target = gameState.player_1_units
        .concat(gameState.player_2_units)
        .find(unit => unit.instance_id === option.target_id);
      if (!shooter || !target) return;
      showCombatVisuals(result.overwatch_result, shooter, target);
      appendCombatLog(
        'Shooting',
        `${shooter.name} fired Overwatch at ${target.name}. `
          + `${result.overwatch_result.hits} Hits, ${result.overwatch_result.wounds} Wounds, `
          + `${result.overwatch_result.failed_saves} Failed Saves. `
          + `${result.overwatch_result.damage} damage dealt.`,
      );
      if (result.overwatch_result.damage > 0) {
        appendCombatLog(
          'Damage',
          `${target.name} took ${result.overwatch_result.damage} damage from Overwatch.`,
        );
      }
      setOverwatchReport({
        shooter_name: shooter.name,
        target_name: target.name,
        result: result.overwatch_result,
      });
    } catch (requestError) {
      console.error('Failed to resolve Movement-phase Overwatch', requestError);
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not resolve Overwatch.');
    } finally {
      setIsResolvingOverwatch(false);
    }
  }

  // Core Stratagems (11e core rules 15): the server checks every restriction.
  async function runStratagem(action: string, data: Record<string, unknown>, label: string) {
    if (!gameState || isUsingStratagem) return;
    setIsUsingStratagem(true);
    setError(null);
    try {
      const result = await engineAction<{
        battle_shock_results?: Array<{ name: string; battle_shocked: boolean; insane_bravery: boolean }>;
        grenade_result?: { mortal_wounds: number; damage: number };
        crushing_impact_result?: { enemy_damage: number; self_damage: number };
        heroic_intervention_result?: { rolls: number[]; total: number; success: boolean };
      }>(action, data);
      const details: string[] = [];
      for (const test of result.battle_shock_results ?? []) {
        details.push(`${test.name} ${test.insane_bravery ? 'passed (Insane Bravery)' : test.battle_shocked ? 'is Battle-shocked' : 'passed'}`);
      }
      if (result.grenade_result) details.push(`${result.grenade_result.mortal_wounds} mortal wound(s), ${result.grenade_result.damage} damage`);
      if (result.crushing_impact_result) details.push(`${result.crushing_impact_result.enemy_damage} damage dealt, ${result.crushing_impact_result.self_damage} taken`);
      if (result.heroic_intervention_result) {
        const charge = result.heroic_intervention_result;
        details.push(`charge roll ${charge.rolls.join('+')} = ${charge.total}: ${charge.success ? 'success' : 'failed'}`);
      }
      appendCombatLog('Stratagem', `${label}${details.length ? `: ${details.join('; ')}` : ' used.'}`);
      setStratagemToast(`${label} used!`);
    } catch (requestError) {
      console.error(`Failed to use ${label}`, requestError);
      if (!(requestError instanceof StaleViewError)) {
        setError(requestError instanceof Error ? requestError.message : `Could not use ${label}.`);
      }
    } finally {
      setIsUsingStratagem(false);
    }
  }

  // The unit fires every ranged weapon, so the player only picks a target.
  function beginShooting(unit: BoardUnit) {
    const isEngaged = getEngagedEnemyIds(unit, units).length > 0;
    const targetingProfile = getVolleyTargetingProfile(unit, isEngaged);
    if (!targetingProfile) {
      setTargetingWarning(isEngaged
        ? `${unit.name} is in Engagement Range and has no Pistols to fire.`
        : `${unit.name} has no ranged weapons.`);
      return;
    }
    setSelectedWeapon(targetingProfile);
    setTargetingWarning(null);
    setAttackingUnit(unit);
    setAttackWeapon(null);
    setSelectedUnit(null);
  }

  function beginFight(unit: BoardUnit) {
    if (!gameState?.fight_available_unit_ids.includes(unit.instance_id)) {
      setTargetingWarning('That unit cannot activate yet. Resolve eligible Fights First units and alternate activations.');
      return;
    }
    const meleeWeapon = unit.weapons.find(
      weapon => String(weapon.range).toLowerCase() === 'melee'
    );
    if (!meleeWeapon) {
      setTargetingWarning(`${unit.name} has no Melee weapon profile.`);
      return;
    }
    setTargetingWarning(null);
    setAttackingUnit(unit);
    setAttackWeapon(meleeWeapon);
    setFightUnit(unit);
    setFightMoveUnit(null);
    setFightMovePhase(null);
    setSelectedUnit(null);
  }

  function beginPileIn(unit: BoardUnit) {
    if (
      gameState?.fight_pile_in_player !== unit.team
      || !gameState.fight_pile_in_unit_ids.includes(unit.instance_id)
    ) return;
    setFightMoveUnit(unit);
    setFightMovePhase('pile-in');
    setSelectedUnit(null);
  }

  async function declareCharge(unit: BoardUnit) {
    try {
      const { charge_rolls: rolls } = await engineAction<{ charge_rolls: number[] }>(
        'declare-charge',
        { attacker_id: unit.instance_id },
      );
      setChargeUnit(unit);
      setTargetingWarning(null);
      appendCombatLog(
        'Charge',
        `${unit.name} rolled ${rolls[0]} + ${rolls[1]} = ${rolls[0] + rolls[1]} for its charge.`,
      );
      window.alert(`Charge Roll: ${rolls[0]} + ${rolls[1]} = ${rolls[0] + rolls[1]}`);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not roll the charge.');
    }
  }

  async function rollDice(darkPactChoice: 'Lethal Hits' | 'Sustained Hits' | null = null) {
    if (!gameState || !attackingUnit || !targetUnit) return;
    const attackerRoster = attackingUnit.team === 2
      ? PRESET_ORK_ROSTER
      : playerRoster ?? demoRoster1;
    const attackerFactionId = attackerRoster.faction_id;
    if (getFactionRuleKey(attackerFactionId) === 'chaos-space-marines' && darkPactChoice === null) {
      setShowDarkPactModal(true);
      return;
    }

    // Only a melee attack names its weapon. A ranged attack sends no weapon, and the
    // server fires every ranged weapon the unit carries.
    let weaponIndex: number | null = null;
    if (attackWeapon) {
      weaponIndex = attackingUnit.weapons.findIndex(weapon =>
        weapon === attackWeapon || JSON.stringify(weapon) === JSON.stringify(attackWeapon),
      );
      if (weaponIndex < 0) {
        setCombatError(`${attackingUnit.name} does not carry ${attackWeapon.name}.`);
        return;
      }
    }
    setCombatError(null);
    setIsRolling(true);
    try {
      // The server reads every stat, position and modifier from its own state.
      const result = await engineAction<{
        combat_result: CombatResult & {
          dark_pact?: {
            choice: string;
            rolls: number[];
            passed: boolean;
            mortal_damage: number;
          } | null;
        };
      }>('shoot', {
        attacker_id: attackingUnit.instance_id,
        target_id: targetUnit.instance_id,
        ...(weaponIndex === null ? {} : { weapon_index: weaponIndex }),
        dark_pact_choice: darkPactChoice,
      });
      const combat = result.combat_result;
      showCombatVisuals(combat, attackingUnit, targetUnit);
      setShowDarkPactModal(false);
      setAttackingUnit(
        [...result.game_state.player_1_units, ...result.game_state.player_2_units]
          .find(unit => unit.instance_id === attackingUnit.instance_id) ?? attackingUnit,
      );
      if (combat.dark_pact) {
        appendCombatLog(
          'Army Rule',
          `Dark Pact (${combat.dark_pact.choice}): rolled ${combat.dark_pact.rolls.join(' + ')}, `
            + (combat.dark_pact.passed
              ? 'passed.'
              : `failed and suffered ${combat.dark_pact.mortal_damage} mortal wound(s).`),
        );
      }
      setCombatResult(combat);
      setMiracleRoll(null);
      setCombatStep(combat.revealed_stage === 'save' ? 'mortal' : 'hit');
      setCombatRerollsUsed({ hit: false, wound: false, save: false });
    } catch (requestError) {
      console.error('Failed to resolve the attack', requestError);
      if (!(requestError instanceof StaleViewError)) setCombatError(requestError instanceof Error ? requestError.message : 'Could not resolve the attack.');
    } finally {
      setIsRolling(false);
    }
  }

  // Ask the server to show the next stage of dice; it keeps later dice hidden until then.
  async function revealCombatStep(nextStep: 'wound' | 'save') {
    if (!combatResult || isRerollingDice) return;
    setCombatError(null);
    setIsRerollingDice(true);
    try {
      const result = await engineAction<{ combat_result: CombatResult }>('combat-step');
      setCombatResult({ ...result.combat_result, weapon_keywords: combatResult.weapon_keywords });
      setMiracleRoll(null);
      setCombatStep(nextStep);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setCombatError(requestError instanceof Error ? requestError.message : 'Could not reveal the next rolls.');
    } finally {
      setIsRerollingDice(false);
    }
  }

  function getCombatRerollPlayer(step: CombatRollStep) {
    return step === 'save' ? targetUnit?.team : attackingUnit?.team;
  }

  function showCombatVisuals(
    result: CombatResult,
    attacker: BoardUnit,
    target: BoardUnit,
  ) {
    const id = ++combatVisualIdRef.current;
    const values = [
      ...result.attack_rolls,
      ...result.hit_rolls,
      ...result.wound_rolls,
      ...result.save_rolls,
      ...result.mortal_wound_dice,
      ...result.fnp_rolls,
    ].filter(value => value >= 1 && value <= 6);
    setCombatDice({ id, values });
    if (String(attackWeapon?.range).toLowerCase() !== 'melee') {
      setCombatLaser({
        id,
        attacker: [attacker.x, attacker.y],
        target: [target.x, target.y],
        color: result.hits > 0 ? '#ffd43b' : '#ff3535',
      });
    }
  }

  function getActivePlayerCP(state: GameState) {
    return state.active_player === 1 ? state.player_1_cp : state.player_2_cp;
  }

  function canUseActOfFaith(unit: BoardUnit | null) {
    if (!gameState || !unit || gameState.miracle_dice_player !== unit.team) return false;
    return gameState.miracle_dice_pool.length > 0
      && !gameState.acts_of_faith_used.includes(
        `${gameState.turn}:${gameState.active_player}:${gameState.phase}:${unit.instance_id}`,
      );
  }

  async function spendMiracleDieOnCombat(step: CombatRollStep, dieIndex: number) {
    const rerollingPlayer = getCombatRerollPlayer(step);
    const actingUnit = step === 'save' ? targetUnit : attackingUnit;
    if (
      !gameState
      || !combatResult
      || !attackingUnit
      || !targetUnit
      || !actingUnit
      || rerollingPlayer === undefined
      || isRerollingDice
    ) return;
    const results = step === 'hit'
      ? combatResult.hit_results
      : step === 'wound'
        ? combatResult.wound_results
        : combatResult.save_results;
    if (miracleRoll?.step !== step || miracleRoll.index >= results.length) return;

    setCombatError(null);
    setIsRerollingDice(true);
    try {
      const body = await engineAction<{ combat_result: CombatResult; value: number }>('miracle-combat-roll', {
        stage: step,
        die_index: dieIndex,
        roll_index: miracleRoll.index,
      });
      showCombatVisuals(body.combat_result, attackingUnit, targetUnit);
      setCombatResult({ ...body.combat_result, weapon_keywords: combatResult.weapon_keywords });
      setMiracleRoll(null);
      appendCombatLog('Army Rule', `Act of Faith: ${actingUnit.name} replaced a ${step} roll with a ${body.value}.`);
    } catch (requestError) {
      console.error('Failed to spend a Miracle Die', requestError);
      if (!(requestError instanceof StaleViewError)) setCombatError(requestError instanceof Error ? requestError.message : 'Could not spend that Miracle Die.');
    } finally {
      setIsRerollingDice(false);
    }
  }

  function canCommandRerollStep(step: CombatRollStep) {
    const rerollingPlayer = getCombatRerollPlayer(step);
    return Boolean(
      gameState
      && rerollingPlayer !== undefined
      && getPlayerCP(gameState, rerollingPlayer) >= 1
      && !combatRerollsUsed[step],
    );
  }

  // A rolled die can be selected for an Act of Faith or for Command Re-roll,
  // which re-rolls one chosen die (core rules 15.02).
  function canSelectCombatDie(step: CombatRollStep) {
    const actingUnit = step === 'save' ? targetUnit : attackingUnit;
    return canUseActOfFaith(actingUnit) || canCommandRerollStep(step);
  }

  function miracleDieClass(step: CombatRollStep, index: number) {
    if (!canSelectCombatDie(step)) return '';
    return miracleRoll?.step === step && miracleRoll.index === index
      ? ' miracle-selectable miracle-selected'
      : ' miracle-selectable';
  }

  function miracleDieProps(step: CombatRollStep, index: number) {
    if (!canSelectCombatDie(step)) return {};
    const select = () => setMiracleRoll({ step, index });
    return {
      role: 'button',
      tabIndex: 0,
      'aria-pressed': miracleRoll?.step === step && miracleRoll.index === index,
      onClick: select,
      onKeyDown: (event: { key: string; preventDefault: () => void }) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          select();
        }
      },
    };
  }

  /**
   * One stage's dice. A volley shows one labelled row per weapon, with that weapon's
   * own target and total. Dice keep their index in the combined list, which is the
   * index the server expects for Miracle Dice.
   */
  function renderCombatDice(step: CombatRollStep) {
    if (!combatResult) return null;
    const rollsOf = (result: CombatResult | WeaponCombatResult) => (
      step === 'hit' ? result.hit_rolls : step === 'wound' ? result.wound_rolls : result.save_rolls
    );
    const resultsOf = (result: CombatResult | WeaponCombatResult) => (
      step === 'hit' ? result.hit_results : step === 'wound' ? result.wound_results : result.save_results
    );
    const summaryOf = (weapon: WeaponCombatResult) => (
      step === 'hit'
        ? `${pluralize(weapon.hits, 'HIT')} · NEED ${weapon.hit_target}+`
        : step === 'wound'
          ? `${pluralize(weapon.wounds, 'WOUND')} · NEED ${weapon.wound_target}+`
          : `${weapon.failed_saves} FAILED · SAVE ${weapon.save_target}+ · ${weapon.damage} DMG`
    );
    const weapons = (combatResult.weapon_results?.length ?? 0) > 1 ? combatResult.weapon_results ?? [] : [];
    const groups = weapons.length > 0
      ? weapons.map(weapon => ({
          key: weapon.weapon_name,
          label: `${weapon.weapon_name.toUpperCase()}${weapon.models_firing ? ` ×${weapon.models_firing}` : ''}`,
          summary: summaryOf(weapon),
          rolls: rollsOf(weapon),
          results: resultsOf(weapon),
        }))
      : [{ key: 'all', label: null, summary: null, rolls: rollsOf(combatResult), results: resultsOf(combatResult) }];
    const successLabel = step === 'hit' ? 'hit' : step === 'wound' ? 'wound' : 'saved';
    const failureLabel = step === 'hit' ? 'miss' : step === 'wound' ? 'failed' : 'failed';
    const emptyLabel = step === 'hit' ? 'NO ATTACKS TO ROLL' : step === 'wound' ? 'NO HITS TO WOUND' : 'NO WOUNDS TO SAVE';
    let offset = 0;
    return groups.map((group, groupIndex) => {
      const start = offset;
      offset += group.rolls.length;
      return (
        <div key={`${step}-${group.key}-${groupIndex}`} className="game-dice-weapon-group">
          {group.label && (
            <p className="game-dice-weapon-label">
              <strong>{group.label}</strong>
              <span>{group.summary}</span>
            </p>
          )}
          <div className="game-dice-row">
            {group.rolls.map((roll, localIndex) => {
              const index = start + localIndex;
              const succeeded = group.results[localIndex];
              return (
                <span
                  key={`${step}-${index}`}
                  className={`game-die ${succeeded ? (step === 'save' ? 'save-success' : 'success') : 'failure'}${miracleDieClass(step, index)}`}
                  {...miracleDieProps(step, index)}
                  aria-label={`${group.label ? `${group.key} ` : ''}${step} roll ${roll}: ${succeeded ? successLabel : failureLabel}`}
                >
                  {roll}
                </span>
              );
            })}
            {group.rolls.length === 0 && (
              <span className="game-dice-empty">{group.label ? 'NO DICE' : emptyLabel}</span>
            )}
          </div>
        </div>
      );
    });
  }

  function renderMiracleDice(step: CombatRollStep) {
    if (!gameState || !combatResult) return null;
    const actingUnit = step === 'save' ? targetUnit : attackingUnit;
    if (!canUseActOfFaith(actingUnit)) return null;
    return (
      <div className="game-miracle-dice" aria-label="Miracle Dice">
        <span>
          ACT OF FAITH: {miracleRoll?.step === step
            ? 'NOW CHOOSE A MIRACLE DIE TO REPLACE THE SELECTED ROLL'
            : 'CLICK A ROLL ABOVE TO REPLACE IT'}
        </span>
        <div className="game-turn-controls">
          {gameState.miracle_dice_pool.map((value, index) => (
            <button
              key={`miracle-${index}-${value}`}
              type="button"
              disabled={isRerollingDice || miracleRoll?.step !== step}
              onClick={() => void spendMiracleDieOnCombat(step, index)}
            >
              {value}
            </button>
          ))}
        </div>
      </div>
    );
  }

  async function rerollCombatDice(step: CombatRollStep) {
    const rerollingPlayer = getCombatRerollPlayer(step);
    if (
      !gameState
      || !combatResult
      || !attackingUnit
      || !targetUnit
      || rerollingPlayer === undefined
      || getPlayerCP(gameState, rerollingPlayer) < 1
      || combatRerollsUsed[step]
      || isRerollingDice
    ) return;

    const results = step === 'hit'
      ? combatResult.hit_results
      : step === 'wound'
        ? combatResult.wound_results
        : combatResult.save_results;
    const selectedIndex = miracleRoll?.step === step ? miracleRoll.index : undefined;
    if (selectedIndex === undefined && !results.some(result => !result)) return;

    setCombatError(null);
    setIsRerollingDice(true);
    try {
      // Command Re-roll re-rolls ONE die: the selected one, or the first failed die.
      const rerolled = await engineAction<{ combat_result: CombatResult }>('combat-reroll', {
        stage: step,
        ...(selectedIndex !== undefined ? { roll_index: selectedIndex } : {}),
      });
      showCombatVisuals(rerolled.combat_result, attackingUnit, targetUnit);
      setCombatResult({ ...rerolled.combat_result, weapon_keywords: combatResult.weapon_keywords });
      setMiracleRoll(null);
      setCombatRerollsUsed(current => ({ ...current, [step]: true }));
      setStratagemToast('Command Re-roll used!');
    } catch (requestError) {
      console.error(`Failed to re-roll ${step} dice`, requestError);
      if (!(requestError instanceof StaleViewError)) setCombatError(requestError instanceof Error ? requestError.message : 'Could not re-roll the combat dice.');
    } finally {
      setIsRerollingDice(false);
    }
  }

  async function resolveGrenadeAgainst(target: BoardUnit) {
    if (!grenadeTargetingUnit || !gameState || isResolvingGrenade) return;
    const attacker = grenadeTargetingUnit;
    setIsResolvingGrenade(true);
    setError(null);
    try {
      const result = await engineAction<{ grenade_result: GrenadeResult }>('grenade', {
        attacker_id: attacker.instance_id,
        target_id: target.instance_id,
      });
      logCultAmbushes(result.game_state);
      if (result.grenade_result.damage > 0) {
        setDamageEffect({
          id: ++combatVisualIdRef.current,
          x: target.x,
          y: target.y,
          amount: Math.min(target.current_wounds, result.grenade_result.damage),
          unitName: target.name,
          team: target.team,
          died: result.game_state.player_1_units
            .concat(result.game_state.player_2_units)
            .every(unit => unit.instance_id !== target.instance_id),
        });
      }
      setGrenadeTargetingUnit(null);
      setSelectedUnit(null);
      appendCombatLog(
        'Shooting',
        `${attacker.name} used Grenades on ${target.name}: `
          + `${result.grenade_result.rolls.length} dice rolled (${result.grenade_result.rolls.join(', ')}), `
          + `${result.grenade_result.mortal_wounds} Mortal Wounds, `
          + `${result.grenade_result.damage} damage after Feel No Pain.`,
      );
      setStratagemToast(
        `Grenades: ${result.grenade_result.rolls.length} dice (${result.grenade_result.rolls.join(', ')}); `
          + `${result.grenade_result.mortal_wounds} Mortal Wounds `
          + `(${result.grenade_result.damage} damage after Feel No Pain).`,
      );
    } catch (requestError) {
      console.error('Failed to resolve Grenades', requestError);
      setTargetingWarning(
        requestError instanceof Error ? requestError.message : 'Could not resolve Grenades.',
      );
    } finally {
      setIsResolvingGrenade(false);
    }
  }

  function getPlayerCP(state: GameState, player: number) {
    return player === 1 ? state.player_1_cp : state.player_2_cp;
  }

  async function spendMiracleDieOnCharge(dieIndex: number) {
    if (!gameState || !chargeUnit || isSpendingResource) return;
    setIsSpendingResource(true);
    try {
      const body = await engineAction<{ value: number }>('spend-miracle-die', {
        die_index: dieIndex,
        unit_id: chargeUnit.instance_id,
      });
      setFateDieForCharge(body.value);
      appendCombatLog('Army Rule', `Act of Faith: ${chargeUnit.name} will use a ${body.value} on its charge roll.`);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not spend a Miracle Die.');
    } finally {
      setIsSpendingResource(false);
    }
  }

  async function spendPainTokens(buff: 'advance-charge' | 'melee-hit') {
    if (!gameState || !selectedUnit || isSpendingResource) return;
    const unitId = selectedUnit.instance_id;
    setIsSpendingResource(true);
    try {
      const { game_state: updatedState } = await engineAction('spend-pain-tokens', { unit_id: unitId, buff });
      setSelectedUnit(
        [...updatedState.player_1_units, ...updatedState.player_2_units]
          .find(unit => unit.instance_id === unitId) ?? null,
      );
      appendCombatLog('Army Rule', `Power from Pain: ${selectedUnit.name} was Empowered.`);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not spend Pain Tokens.');
    } finally {
      setIsSpendingResource(false);
    }
  }

  async function issueOrder(order: 'Take Aim!' | 'Move! Move! Move!') {
    if (!gameState || !orderOfficer || !orderTarget || isSpendingResource) return;
    setIsSpendingResource(true);
    setError(null);
    try {
      await engineAction('issue-order', {
        officer_id: orderOfficer.instance_id,
        target_id: orderTarget.instance_id,
        order,
      });
      setSelectedUnit(null);
      setOrderOfficerId(null);
      setOrderTargetId(null);
      appendCombatLog('Army Rule', `${orderOfficer.name} ordered ${orderTarget.name}: ${order}`);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not issue that Order.');
    } finally {
      setIsSpendingResource(false);
    }
  }

  async function spendFateDie(dieIndex: number) {
    if (!gameState || isSpendingResource || gameState.fate_dice_player !== gameState.active_player) return;
    setIsSpendingResource(true);
    try {
      const body = await engineAction<{ value: number }>('spend-fate-die', { die_index: dieIndex, roll_type: 'charge' });
      setFateDieForCharge(body.value);
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not spend a Fate Die.');
    } finally {
      setIsSpendingResource(false);
    }
  }

  async function spendBloodTithe(buff: 'feel-no-pain' | 'charge') {
    if (!gameState || isSpendingResource || gameState.blood_tithe_player !== gameState.active_player) return;
    setIsSpendingResource(true);
    try {
      await engineAction('spend-blood-tithe', { buff });
    } catch (requestError) {
      if (!(requestError instanceof StaleViewError)) setError(requestError instanceof Error ? requestError.message : 'Could not spend Blood Tithe points.');
    } finally {
      setIsSpendingResource(false);
    }
  }

  async function applyDamage() {
    if (!combatResult || !targetUnit || !gameState || combatStep === 'resolve') return;
    const target = targetUnit;
    const attacker = attackingUnit;
    const result = combatResult;
    const previousStep = combatStep;
    const isMelee = String(attackWeapon?.range).toLowerCase() === 'melee';

    setCombatStep('resolve');
    let outcome: EngineResponse & {
      damage_applied: number;
      target_destroyed: boolean;
      secondary_objectives_completed: SecondaryObjectiveCompletion[];
    };
    try {
      outcome = await engineAction<{
        damage_applied: number;
        target_destroyed: boolean;
        secondary_objectives_completed: SecondaryObjectiveCompletion[];
      }>('apply-damage');
    } catch (requestError) {
      console.error('Failed to apply damage', requestError);
      setCombatStep(previousStep);
      if (!(requestError instanceof StaleViewError)) setCombatError(requestError instanceof Error ? requestError.message : 'Could not apply damage.');
      return;
    }
    const updatedState = outcome.game_state;
    const damageApplied = outcome.damage_applied;
    // Report what the server says is left rather than working it out here.
    const remainingWounds = [...updatedState.player_1_units, ...updatedState.player_2_units]
      .find((unit) => unit.instance_id === target.instance_id)?.current_wounds ?? 0;
    reportSecondaryObjectiveCompletions(outcome.secondary_objectives_completed);

    appendCombatLog(
      isMelee ? 'Fight' : 'Shooting',
      result.mortal_wounds > 0
        ? `${attacker?.name ?? 'An attack'} inflicted ${result.mortal_wounds} Mortal Wounds on ${target.name}; `
          + `${result.damage} damage remained after Feel No Pain.`
        : `${attacker?.name ?? 'An attack'} ${isMelee ? 'fought' : 'shot'} ${target.name}. `
          + `${result.hits} Hits, ${result.wounds} Wounds, ${result.failed_saves} Failed Saves. `
          + `${result.damage} damage dealt.`
          + (describeWeaponBreakdown(result) ? ` (${describeWeaponBreakdown(result)})` : ''),
    );
    if (damageApplied > 0) {
      setDamageEffect({
        id: ++combatVisualIdRef.current,
        x: target.x,
        y: target.y,
        amount: damageApplied,
        unitName: target.name,
        team: target.team,
        died: outcome.target_destroyed,
      });
      appendCombatLog(
        'Damage',
        `${target.name} took ${damageApplied} damage from ${attacker?.name ?? 'an attack'}`
          + (outcome.target_destroyed
            ? ' and was destroyed.'
            : `; ${remainingWounds} wound(s) remain.`),
      );
    }
    logCultAmbushes(updatedState);

    if (isMelee && attacker) {
      const updatedAttacker = [...updatedState.player_1_units, ...updatedState.player_2_units]
        .find(unit => unit.instance_id === attacker.instance_id);
      if (updatedAttacker) {
        setFightMoveUnit(updatedAttacker);
        setFightMovePhase('consolidation');
      }
      setFightUnit(null);
    }

    setTargetUnit(null);
    setAttackingUnit(null);
    setAttackWeapon(null);
    setCombatResult(null);
    setCombatStep('hit');
    setCombatRerollsUsed({ hit: false, wound: false, save: false });
    setCombatError(null);
  }

  return (
    <main className="game-board-screen" data-game-id={gameId ?? undefined}>
      <nav className="game-command-rail" aria-label="Battlefield stations">
        <a className="game-rail-brand" href="/game" aria-label="Warscribe 40K Battlefield Cogitator">
          <span className="game-rail-brand-mark" aria-hidden="true">⌘</span>
          <span>
            <strong>WARSCRIBE 40K</strong>
            <small>COGITATOR // ONLINE</small>
          </span>
        </a>
        <span className="game-rail-status">TELEMETRY FEED <b>●</b></span>
        <a className="game-rail-link active" href="#sim-battlefield">
          <span aria-hidden="true">▦</span> 3D BATTLEFIELD
        </a>
        <a className="game-rail-link" href="#sim-unit-inspector">
          <span aria-hidden="true">▤</span> DATACARD SLATE
        </a>
        <a className="game-rail-link" href="#sim-dice-tray">
          <span aria-hidden="true">⚄</span> DICE TELEMETRY
        </a>
        <a className="game-rail-link" href="#sim-combat-log">
          <span aria-hidden="true">▧</span> COMBAT LOG
        </a>
        <a className="game-rail-link" href="/roster">
          <span aria-hidden="true">♙</span> ROSTER FORGE
        </a>
        <div className="game-rail-footer">
          <span>MACHINE SPIRIT</span>
          <strong>ACTIVE</strong>
          <i><span /></i>
        </div>
      </nav>
      <header className="game-board-header">
        <div>
          <span className="game-board-kicker">ADEPTUS MECHANICUS // TACTICAL SIMULATION</span>
          <h1>Battlefield Cogitator</h1>
        </div>
        <div className="game-header-telemetry" aria-label="Battlefield telemetry">
          <span>SECTOR IX // TACTICAL COGITATION</span>
          <strong>{gameState?.deployment_map ?? selectedDeploymentMap}</strong>
          <span>{gameState?.primary_mission ?? selectedMission}</span>
        </div>
      </header>

      <div className="game-board-status" aria-live="polite">
        {loading && !isResuming && <p>INITIALIZING BATTLEFIELD DATA...</p>}
        {error && <p role="alert">COGITATOR ERROR: {error}</p>}
        {sessionNotice && <p className="game-session-notice" role="alert">{sessionNotice}</p>}
        {gameId && !showSetup && joinCode && (
          <p className="game-room-status">
            <span>ROOM <strong>{joinCode}</strong></span>
            <span>PLAYER 1: {shownNames[1]}</span>
            <span>PLAYER 2: {shownNames[2]}</span>
            <span>{webSocketStatus.toUpperCase()}</span>
          </p>
        )}
      </div>

      {/* Non-blocking: fixed in a corner and ignores the pointer, so play can continue. */}
      <div className="game-reconnect-banner-region" role="status" aria-live="polite">
        {(isResuming || (gameId && webSocketStatus === 'reconnecting')) && (
          <p className="game-reconnect-banner">Reconnecting…</p>
        )}
      </div>

      {gameState && playerId === 1 && !player2Joined && !showSetup && !showRollOffModal && (
        <div className="game-room-wait-overlay" role="status" aria-live="polite">
          <section className="game-room-wait-card">
            <h2>Waiting for Player 2 to join...</h2>
            <p>{shownNames[1]}, share this game code with your opponent:</p>
            <strong>{joinCode}</strong>
            <CopyJoinCodeButton joinCode={joinCode} />
          </section>
        </div>
      )}

      {showSetup && gameState && (
        <div className="game-setup-overlay">
          <section
            className="game-setup-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-setup-title"
          >
            <span className="game-inspector-kicker">MISSION CONTROL // PRE-BATTLE TRANSMISSION</span>
            <h2 id="game-setup-title">PRE-GAME BRIEFING</h2>
            <p className="game-setup-intro">
              Confirm the primary missions and deployment map. Matched Play missions are resolved from both players'
              Force Dispositions in the mission dataset. Open Play draws from the primary mission cards.
              Secondary missions are drawn during each Command phase.
            </p>

            <label className="game-deployment-map-select">
              <span>YOUR DISPLAY NAME</span>
              <input
                autoComplete="nickname"
                maxLength={32}
                placeholder={playerId === 1 ? 'Player 1' : 'Player 2'}
                value={displayName}
                onChange={event => setDisplayName(event.currentTarget.value)}
                onBlur={() => void saveDisplayName()}
              />
            </label>

            <label className="game-deployment-map-select">
              <span>DEPLOYMENT MAP</span>
              <select
                value={selectedDeploymentMap}
                onChange={event => {
                  const selectedMap = DEPLOYMENT_MAP_OPTIONS.find(
                    map => map === event.currentTarget.value,
                  );
                  if (selectedMap) setSelectedDeploymentMap(selectedMap);
                }}
              >
                {DEPLOYMENT_MAP_OPTIONS.map(map => (
                  <option key={map} value={map}>{map}</option>
                ))}
              </select>
            </label>

            <div className="game-briefing-columns">
              <div className="game-briefing-file-list">
                <section className="game-briefing-file-section" aria-labelledby="game-missions-heading">
                  <h3 id="game-missions-heading">MISSION GENERATION</h3>
                  <label className="game-deployment-map-select">
                    <span>MISSION MODE</span>
                    <select
                      value={missionMode}
                      disabled={isDrawingPrimaryMission}
                      onChange={event => changeMissionMode(event.currentTarget.value as MissionMode)}
                    >
                      <option value="Matched Play">Matched Play</option>
                      <option value="Open Play">Open Play</option>
                    </select>
                  </label>
                  <p className="game-briefing-selected-note">
                    Player 1: {playerRoster?.force_disposition ?? gameState?.player_1_force_disposition}
                    {' · '}Player 2: {gameState?.player_2_force_disposition}
                  </p>
                  {joinCode && (
                    <div className="game-room-share-row">
                      <p className="game-room-share-code">
                        {player2Joined
                          ? `Player 2 (${shownNames[2]}) has joined.`
                          : 'Share room code with Player 2:'}
                        {' '}<strong>{joinCode}</strong>
                      </p>
                      {playerId === 1 && <CopyJoinCodeButton joinCode={joinCode} />}
                    </div>
                  )}
                  {missionMode === 'Open Play' && (
                    <button
                      type="button"
                      className="game-draw-mission"
                      disabled={isDrawingPrimaryMission || !missionData}
                      onClick={() => void generatePrimaryMission('Open Play')}
                    >
                      {isDrawingPrimaryMission ? 'ROLLING MISSION TABLE...' : 'DRAW MISSION'}
                    </button>
                  )}
                </section>

                <section className="game-briefing-file-section">
                  <h3>SECONDARY MISSION DECK</h3>
                  <p className="game-briefing-selected-note">
                    You will be prompted to draw two cards at the start of your Command phase.
                  </p>
                </section>

                <section className="game-briefing-file-section" aria-labelledby="join-game-heading">
                  <h3 id="join-game-heading">JOIN AN EXISTING GAME</h3>
                  {sessionNotice && <p className="game-session-notice">{sessionNotice}</p>}
                  <form className="game-room-join-form" onSubmit={event => void joinExistingGame(event)}>
                    <label className="game-deployment-map-select">
                      <span>6-CHARACTER JOIN CODE</span>
                      <input
                        autoComplete="off"
                        maxLength={6}
                        pattern="[A-Za-z0-9]{6}"
                        required
                        value={joinCodeInput}
                        onChange={event => setJoinCodeInput(event.currentTarget.value)}
                      />
                    </label>
                    <label className="game-deployment-map-select">
                      <span>YOUR DISPLAY NAME</span>
                      <input
                        autoComplete="nickname"
                        maxLength={32}
                        placeholder="Player 2"
                        value={joinDisplayName}
                        onChange={event => setJoinDisplayName(event.currentTarget.value)}
                      />
                    </label>
                    <button className="game-draw-mission" type="submit" disabled={isJoiningGame}>
                      {isJoiningGame ? 'JOINING GAME...' : 'JOIN GAME'}
                    </button>
                  </form>
                  {joinError && <p role="alert">{joinError}</p>}
                </section>
              </div>

              <aside className="game-briefing-details" aria-live="polite" aria-label="Mission and objective details">
                <span className="game-inspector-kicker">
                  {missionMode === 'Matched Play' ? 'MATCHED PLAY MISSION' : 'OPEN PLAY MISSION'}
                </span>
                <h3>PLAYER 1: {viewedItem.name}</h3>
                {missionMode === 'Matched Play' && (
                  <p className="game-briefing-disposition-note">
                    Matched Play missions are determined by the combination of both players' Force Dispositions.
                  </p>
                )}
                <p>{viewedItem.desc}</p>
                {selectedPlayer2Mission && selectedPlayer2Mission !== viewedItem.name && (
                  <>
                    <h3>PLAYER 2: {player2Mission?.name ?? selectedPlayer2Mission}</h3>
                    <p>{player2Mission?.desc ?? 'Mission description unavailable.'}</p>
                  </>
                )}
                <span className="game-briefing-selected-note">
                  {missionMode === 'Matched Play'
                    ? 'LOADED FROM THE WH40KDC MISSION MATCHUPS'
                    : 'DRAWN FROM THE WH40KDC PRIMARY MISSION CARDS'}
                </span>
              </aside>
            </div>

            <button
              type="button"
              className="game-begin-deployment"
              disabled={!missionData || isStartingDeployment}
              onClick={beginDeployment}
            >
              {isStartingDeployment ? 'INITIALIZING DEPLOYMENT...' : 'BEGIN DEPLOYMENT'}
            </button>
          </section>
        </div>
      )}

      {showRollOffModal && gameState && (
        <div className="game-weapon-modal-overlay" onClick={() => setShowRollOffModal(false)}>
          <section className="game-weapon-modal" role="dialog" aria-modal="true" aria-labelledby="roll-off-title" onClick={event => event.stopPropagation()}>
            <button type="button" className="game-inspector-close" onClick={() => setShowRollOffModal(false)} aria-label="Close roll-off dialog">X</button>
            <span className="game-inspector-kicker">PRE-GAME // ATTACKER / DEFENDER</span>
            <h2 id="roll-off-title">Roll-Off for Attacker / Defender</h2>
            {!rollOffState ? (
              <>
                <p>Each player rolls a D6. The winner chooses who deploys first. Player 1 always takes the first turn.</p>
                <button type="button" className="game-begin-deployment" onClick={() => void rollOff()}>ROLL D6</button>
              </>
            ) : (
              <>
                <div className="game-weapon-options">
                  <div className="game-weapon-option">
                    <strong>Player 1</strong>
                    <span className="game-weapon-option-stats"><span>Rolled {rollOffState.p1}</span></span>
                  </div>
                  <div className="game-weapon-option">
                    <strong>Player 2</strong>
                    <span className="game-weapon-option-stats"><span>Rolled {rollOffState.p2}</span></span>
                  </div>
                </div>
                <p>{rollOffState.winner === null ? 'Tie! Re-roll the dice.' : `Player ${rollOffState.winner} wins the roll-off.`}</p>
                {rollOffState.winner === null ? (
                  <button type="button" className="game-begin-deployment" onClick={() => void rollOff()}>RE-ROLL</button>
                ) : (
                  <div className="game-turn-controls">
                    <button type="button" className="game-begin-deployment" onClick={() => void chooseDeploymentOrder('attacker')}>
                      Player {rollOffState.winner} chooses ATTACKER
                    </button>
                    <button type="button" className="game-next-phase" onClick={() => void chooseDeploymentOrder('defender')}>
                      Player {rollOffState.winner} chooses DEFENDER
                    </button>
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      )}

      {gameState && (
        <section className={`game-board-content${selectedUnit ? ' has-inspector' : ''}`} aria-label="Game board">
          <div
            className="game-metrics-bar"
            id="sim-hud"
            aria-label={`Player ${gameState.active_player} active, ${gameState.phase} phase`}
          >
            <div className="game-metric">
              <span>TURN</span>
              <strong>{gameState.turn}</strong>
            </div>
            <div className="game-metric game-phase-metric">
              <span>PHASE</span>
              <strong>{gameState.phase.toUpperCase()}</strong>
              <div className="game-turn-controls">
                {gameState.phase === 'Deployment' ? (
                  <button
                    type="button"
                    className="game-finish-deployment"
                    disabled={isFinishingDeployment}
                    onClick={finishDeployment}
                  >
                    {isFinishingDeployment ? 'SAVING DEPLOYMENT...' : 'FINISH DEPLOYMENT'}
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      className="game-next-phase"
                      disabled={isEndingTurn || (gameState.phase === 'Fight' && !fightQueueEmpty)}
                      onClick={advancePhase}
                    >
                      {gameState.phase === 'Fight'
                        ? (isEndingTurn
                          ? 'SWITCHING PLAYER...'
                          : fightQueueEmpty ? 'END TURN / SWITCH PLAYER' : 'FIGHT ACTIVATIONS REMAIN')
                        : 'NEXT PHASE'}
                    </button>
                    <button
                      type="button"
                      className="game-stratagems"
                      onClick={() => setShowStratagemModal(true)}
                    >
                      {gameState.phase === 'Command'
                        && gameState.active_player === playerId
                        && (gameState.battle_shock_pending_unit_ids?.length ?? 0) > 0
                        ? `BATTLE-SHOCK TESTS (${gameState.battle_shock_pending_unit_ids?.length})`
                        : 'STRATAGEMS'}
                    </button>
                    {gameState.phase !== 'Fight' && (
                      <button
                        type="button"
                        className="game-end-turn"
                        disabled={isEndingTurn}
                        onClick={() => void endTurn()}
                      >
                        {isEndingTurn ? 'ENDING...' : 'END TURN'}
                      </button>
                    )}
                  </>
                )}
                {gameState.phase === 'Movement'
                  && gameState.turn >= 2
                  && activeReserveUnits.length > 0 && (
                        <button
                          type="button"
                          className="game-next-phase"
                          aria-expanded={showReserveSidebar}
                          onClick={() => {
                            setShowReserveSidebar(open => !open);
                            setDeploymentUnit(null);
                            setTargetingWarning(null);
                          }}
                        >
                          {showReserveSidebar ? 'CLOSE RESERVES' : 'BRING IN RESERVES'}
                        </button>
                  )}
              </div>
            </div>
            <div className={`game-metric game-metric-player-one${gameState.active_player === 1 ? ' active' : ''}`}>
              <span>PLAYER 1: {getFactionDisplayName(playerRoster?.faction_id ?? demoRoster1.faction_id)} · VP</span>
              <strong>{gameState.player_1_vp}</strong>
              <span className="game-metric-adjustment">
                PRIMARY {gameState.player_1_primary_vp}/45 · {gameState.player_1_cp} CP
              </span>
            </div>
            <div className={`game-metric game-metric-player-two${gameState.active_player === 2 ? ' active' : ''}`}>
              <span>
                PLAYER 2: {getFactionDisplayName(PRESET_ORK_ROSTER.faction_id)}
                {' · '}{PRESET_ORK_TOTAL_POINTS} PTS · VP
              </span>
              <span className="game-metric-adjustment">
                {PRESET_ORK_DATASET_POINTS} DATA + {PRESET_ORK_ROSTER.points_adjustment} CUSTOM HOUSE RULE
              </span>
              <strong>{gameState.player_2_vp}</strong>
              <span className="game-metric-adjustment">
                PRIMARY {gameState.player_2_primary_vp}/45 · {gameState.player_2_cp} CP
              </span>
            </div>
            <div className={`game-active-player ${actionPlayer === 1 ? 'player-one-active' : 'player-two-active'}`}>
              {gameState.phase === 'Fight'
                ? fightQueueEmpty
                  ? 'NO FIGHT ACTIVATIONS REMAIN'
                  : `${playerLabel(gameState, actionPlayer)}: SELECT A UNIT TO FIGHT`
                : `${playerLabel(gameState, actionPlayer)}: ${getFactionDisplayName(
                  actionPlayer === 1
                    ? playerRoster?.faction_id ?? demoRoster1.faction_id
                    : PRESET_ORK_ROSTER.faction_id
                )} ACTIVE`}
            </div>
            <div className="game-active-cp" aria-label={`${getActivePlayerCP(gameState)} command points`}>
              CP: {getActivePlayerCP(gameState)}
            </div>
            {activeFactionRuleKey === 'aeldari'
              && gameState.fate_dice_player === gameState.active_player && (
              <div className="game-active-resource" aria-label="Fate Dice">
                <span>FATE DICE</span>
                <div className="game-turn-controls">
                  {gameState.fate_dice_pool.map((value, index) => (
                    <button
                      key={`fate-${index}-${value}`}
                      type="button"
                      className="game-next-phase"
                      disabled={isSpendingResource || gameState.phase !== 'Charge' || fateDieForCharge !== null}
                      title="Use this Fate Die for the next charge roll"
                      onClick={() => void spendFateDie(index)}
                    >
                      {value}
                    </button>
                  ))}
                </div>
                {fateDieForCharge !== null && <strong>CHARGE DIE: {fateDieForCharge}</strong>}
              </div>
            )}
            {activeFactionRuleKey === 'world-eaters'
              && gameState.blood_tithe_player === gameState.active_player && (
              <div className="game-active-resource" aria-label="Blood Tithe resources">
                <strong>BLOOD TITHE: {gameState.blood_tithe_points}</strong>
                <div className="game-turn-controls">
                  <button
                    type="button"
                    className="game-next-phase"
                    disabled={isSpendingResource || gameState.blood_tithe_points < 1}
                    onClick={() => void spendBloodTithe('feel-no-pain')}
                  >
                    SPEND 1 · 6+ FNP
                  </button>
                  <button
                    type="button"
                    className="game-next-phase"
                    disabled={isSpendingResource || gameState.blood_tithe_points < 2}
                    onClick={() => void spendBloodTithe('charge')}
                  >
                    SPEND 2 · +1 CHARGE
                  </button>
                </div>
              </div>
            )}
            {activeFactionRuleKey === 'adepta-sororitas'
              && gameState.miracle_dice_player === gameState.active_player && (
              <div className="game-active-resource" aria-label="Miracle Dice">
                <span>MIRACLE DICE</span>
                <div className="game-turn-controls">
                  {gameState.miracle_dice_pool.map((value, index) => (
                    <button
                      key={`miracle-hud-${index}-${value}`}
                      type="button"
                      className="game-next-phase"
                      disabled={
                        isSpendingResource
                        || gameState.phase !== 'Charge'
                        || fateDieForCharge !== null
                        || !canUseActOfFaith(chargeUnit)
                      }
                      title="Declare a charge, then use this Miracle Die for the charge roll"
                      onClick={() => void spendMiracleDieOnCharge(index)}
                    >
                      {value}
                    </button>
                  ))}
                </div>
                {fateDieForCharge !== null && <strong>CHARGE DIE: {fateDieForCharge}</strong>}
              </div>
            )}
            {activeFactionRuleKey === 'drukhari'
              && gameState.pain_player === gameState.active_player && (
              <div className="game-active-resource" aria-label="Pain Tokens">
                <strong>PAIN TOKENS: {gameState.pain_tokens}</strong>
                <div className="game-turn-controls">
                  <button
                    type="button"
                    className="game-next-phase"
                    disabled={
                      isSpendingResource
                      || gameState.pain_tokens < 1
                      || !selectedUnit
                      || selectedUnit.team !== gameState.active_player
                    }
                    title="Select one of your units, then Empower it"
                    onClick={() => void spendPainTokens('advance-charge')}
                  >
                    EMPOWER 1 · +1 ADV/CHARGE
                  </button>
                  <button
                    type="button"
                    className="game-next-phase"
                    disabled={
                      isSpendingResource
                      || gameState.pain_tokens < 2
                      || !selectedUnit
                      || selectedUnit.team !== gameState.active_player
                    }
                    title="Select one of your units, then Empower it"
                    onClick={() => void spendPainTokens('melee-hit')}
                  >
                    EMPOWER 2 · +1 MELEE HIT
                  </button>
                </div>
              </div>
            )}
            {selectedDoctrine && (
              <div className="game-active-doctrine" role="status">
                DOCTRINE: {selectedDoctrine.toUpperCase()}
              </div>
            )}
          </div>

          <div className={`game-play-area${gameState.phase === 'Deployment' ? ' deploying' : ''}`}>
              <aside
                className={`game-deployment-sidebar${gameState.phase !== 'Deployment' ? ' game-force-roster' : ''}`}
                aria-label={`Player ${gameState.active_player} unit roster`}
              >
                <span className="game-inspector-kicker">
                  {gameState.phase === 'Deployment'
                    ? `DEPLOYMENT // PLAYER ${gameState.active_player}`
                    : `ROSTER INTEGRITY // PLAYER ${gameState.active_player}`}
                </span>
                <h2>
                  {gameState.phase === 'Deployment'
                    ? 'FORCE ROSTER'
                    : gameState.phase === 'Movement' && showReserveSidebar
                      ? 'STRATEGIC RESERVES'
                      : 'ACTIVE UNITS'}
                </h2>
                <div className="game-roster-integrity" aria-label="Roster availability">
                  <span>{activeUnits.length} UNITS TRACKED</span>
                  <strong>
                    {activeUnits.filter(unit => unit.is_deployed && unit.current_wounds > 0).length}
                    {' / '}{activeUnits.length} ACTIVE
                  </strong>
                </div>
                <section className="game-secondary-hand" aria-label={`Player ${gameState.active_player} secondary missions`}>
                  <div className="game-secondary-heading">
                    <strong>SECONDARY MISSIONS</strong>
                    <span>{gameState.secondary_hand.length} / 2</span>
                  </div>
                  {gameState.secondary_hand.length > 0 ? (
                    <ul>
                      {gameState.secondary_hand.map(card => (
                        <li key={card.id}>
                          <button
                            type="button"
                            className="game-secondary-card"
                            onClick={() => setSelectedSecondary(card)}
                          >
                            <span>{card.name}</span>
                            <span>{card.vp_value} VP</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p>No cards in hand.</p>
                  )}
                  {secondaryActionError && <p className="game-secondary-error" role="alert">{secondaryActionError}</p>}
                </section>
                {orderOfficer && (
                  <section className="game-teleport-prompt game-order-prompt" aria-label="Voice of Command">
                    <strong>VOICE OF COMMAND</strong>
                    <label>
                      ISSUED BY
                      <select
                        value={orderOfficer.instance_id}
                        onChange={event => {
                          setOrderOfficerId(event.target.value);
                          setOrderTargetId(null);
                        }}
                      >
                        {availableOfficers.map(unit => (
                          <option key={unit.instance_id} value={unit.instance_id}>{unit.name}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      UNIT WITHIN 6"
                      <select
                        value={orderTarget?.instance_id ?? ''}
                        onChange={event => setOrderTargetId(event.target.value)}
                      >
                        {orderTargets.map(unit => (
                          <option key={unit.instance_id} value={unit.instance_id}>{unit.name}</option>
                        ))}
                      </select>
                    </label>
                    <div className="game-teleport-actions">
                      <button
                        type="button"
                        disabled={isSpendingResource || !orderTarget || orderTarget.turn_buffs.includes('take-aim')}
                        title="+1 to ranged Hit rolls this turn"
                        onClick={() => void issueOrder('Take Aim!')}
                      >
                        TAKE AIM!
                      </button>
                      <button
                        type="button"
                        disabled={isSpendingResource || !orderTarget || orderTarget.turn_buffs.includes('move-move-move')}
                        title='If this unit Advances, add 6" to its Move instead of rolling'
                        onClick={() => void issueOrder('Move! Move! Move!')}
                      >
                        MOVE! MOVE! MOVE!
                      </button>
                    </div>
                  </section>
                )}
                {isTeleportAssaultPrompt && (
                  <section className="game-teleport-prompt" aria-label="Teleport Assault">
                    <strong>TELEPORT ASSAULT</strong>
                    <p>Use Teleport Assault? Select up to 3 units below to place into Reserves.</p>
                    <div className="game-teleport-actions">
                      <button
                        type="button"
                        disabled={teleportSelection.length === 0 || isUsingTeleportAssault}
                        onClick={() => void submitTeleportAssault(teleportSelection)}
                      >
                        TELEPORT {teleportSelection.length} / 3
                      </button>
                      <button
                        type="button"
                        disabled={isUsingTeleportAssault}
                        onClick={() => void submitTeleportAssault([])}
                      >
                        DECLINE
                      </button>
                    </div>
                  </section>
                )}
                <div className="game-roster-unit-list">
                  {(gameState.phase === 'Movement' && showReserveSidebar
                    ? activeReserveUnits
                    : activeUnits.filter(unit => !unit.is_embarked)
                  ).map(unit => {
                    const canDeploy = gameState.phase === 'Deployment'
                      ? !unit.is_deployed
                      : gameState.phase === 'Movement'
                        && gameState.turn >= 2
                        && unit.is_in_reserves;
                    const isFocused = deploymentUnit?.instance_id === unit.instance_id
                      || selectedUnit?.instance_id === unit.instance_id
                      || teleportSelection.includes(unit.instance_id);
                    const status = unit.current_wounds <= 0
                      ? 'DESTROYED'
                      : unit.is_in_reserves
                        ? 'RESERVES'
                        : unit.is_deployed
                          ? 'DEPLOYED'
                          : 'UNDEPLOYED';
                    return (
                      <button
                        type="button"
                        key={unit.instance_id}
                        className={`game-deployment-unit${isFocused ? ' selected' : ''}${unit.current_wounds <= 0 ? ' destroyed' : ''}`}
                        draggable={canDeploy}
                        aria-pressed={isFocused}
                        onClick={() => {
                          if (isTeleportAssaultPrompt) {
                            toggleTeleportUnit(unit);
                          } else if (canDeploy) {
                            selectDeploymentUnit(unit);
                          } else {
                            setSelectedUnit(unit);
                            setExpandedWeapon(null);
                            setTargetingWarning(null);
                          }
                        }}
                        onDragStart={event => {
                          if (!canDeploy) {
                            event.preventDefault();
                            return;
                          }
                          event.dataTransfer.setData('text/plain', unit.instance_id);
                          selectDeploymentUnit(unit);
                        }}
                      >
                        <strong>
                          {unit.is_in_reserves && (
                            <span className="game-reserve-portal" role="img" aria-label="In Reserves" title="In Reserves" />
                          )}
                          {unit.name}
                        </strong>
                        <span className={`game-roster-unit-status ${unit.team === 2 ? 'enemy' : ''}`}>
                          {status} · {unit.model_count} MODELS
                        </span>
                        <span>{unit.current_wounds} / {unit.max_wounds} WOUNDS</span>
                        {unit.turn_buffs.map(buff => (
                          <span key={buff} className="game-unit-turn-buff">{TURN_BUFF_LABELS[buff] ?? buff}</span>
                        ))}
                        <i className="game-roster-health-track">
                          <i style={{
                            width: `${unit.max_wounds > 0
                              ? Math.max(0, Math.min(100, unit.current_wounds / unit.max_wounds * 100))
                              : 0}%`,
                          }} />
                        </i>
                      </button>
                    );
                  })}
                </div>
                {gameState.phase === 'Deployment'
                  && activeUnits.every(unit => unit.is_deployed) && (
                    <p className="game-deployment-complete">ALL UNITS DEPLOYED</p>
                  )}
              </aside>
          <div
            id="sim-battlefield"
            className="battlefield-scroll battlefield-camera-viewport is-3d-preview"
            aria-label="3D battlefield. Use the mouse to orbit, pan, and zoom."
          >
            <div className="battlefield-camera-controls" aria-label="Battlefield camera controls">
              <span className="battlefield-3d-status">3D ORBIT VIEW</span>
              {fightMovePhase && fightMoveUnit && (
                <button type="button" onClick={() => void skipFightMove()}>
                  SKIP {fightMovePhase === 'pile-in' ? 'PILE-IN' : 'CONSOLIDATION'}
                </button>
              )}
            </div>
            <GameBoard3DErrorBoundary>
              <Suspense fallback={<div className="game-board-3d-loading">INITIALIZING 3D TABLE...</div>}>
                <GameBoard3D
                    gameState={gameState}
                    combatDice={combatDice}
                    combatLaser={combatLaser}
                    damageEffect={damageEffect}
                    selectedUnit={selectedUnit}
                    deploymentUnit={deploymentUnit}
                    disembarkingUnit={disembarkingUnit}
                    disembarkingTransport={disembarkingTransport}
                    fightMoveUnit={fightMoveUnit}
                    fightMovePhase={fightMovePhase}
                    phase={gameState.phase}
                    movingUnit={movingUnit}
                    movementAllowance={movingUnit
                      ? getMovementAllowance(movingUnit)
                      : gameState.phase === 'Movement' && selectedUnit
                        ? getMovementAllowance(selectedUnit)
                        : null}
                    selectedWeapon={selectedWeapon}
                    allowedTargetIds={engagedShootingTargetIds.length > 0 ? engagedShootingTargetIds : null}
                    targetingUnit={targetingUnit}
                    activePlayer={gameState.active_player}
                    fightActivePlayer={gameState.fight_active_player}
                    isCharging={isChargeTargeting}
                    chargingUnit={chargeUnit}
                    targetingTeam={targetingUnit?.team ?? null}
                    isTargeting={isTargeting}
                    onUnitClick={handleUnitClick}
                    onModelSelect={(unitId, modelId) => setPickedModel({ unitId, modelId })}
                    onTargetSelect={handleUnitClick}
                    onChargeTarget={handleChargeTarget}
                    onBoardClick={handleBoardClick}
                    onModelMove={moveModel}
                />
              </Suspense>
            </GameBoard3DErrorBoundary>
          </div>
          </div>

          {selectedUnit && (
            <aside id="sim-unit-inspector" className="game-unit-inspector" aria-label={`${selectedUnit.name} unit inspector`}>
              <button
                type="button"
                className="game-inspector-close"
                onClick={() => {
                  setSelectedUnit(null);
                  setTargetingWarning(null);
                }}
                aria-label="Close unit inspector"
              >
                X
              </button>
              <span className="game-inspector-kicker">PLAYER {selectedUnit.team} // UNIT DATA</span>
              <h2>{selectedUnit.name}</h2>
              <div className="dc-stats-row game-inspector-stats-row" aria-label="Core unit stats">
                {([
                  ['M', selectedUnit.has_advanced
                    ? `${selectedUnit.advance_movement ?? selectedUnit.movement}" (Advanced)`
                    : `${selectedUnit.stats.M ?? selectedUnit.movement}"`, null],
                  ['T', selectedUnit.stats.T ?? selectedUnit.toughness, null],
                  ['SV', `${selectedUnit.stats.SV ?? selectedUnit.save}+`,
                    selectedUnit.invulnerable_save == null ? null : `INV ${selectedUnit.invulnerable_save}+`],
                  ['W', selectedUnit.stats.W ?? selectedUnit.wounds_per_model, null],
                  ['LD', `${selectedUnit.stats.LD ?? selectedUnit.leadership}+`, null],
                  ['OC', selectedUnit.stats.OC ?? 0, null],
                ] as const).map(([label, value, secondary]) => (
                  <div className="dc-stat-box" key={label}>
                    <span>{label}</span>
                    <strong>{value}</strong>
                    {secondary && <small className="dc-stat-secondary">{secondary}</small>}
                  </div>
                ))}
              </div>
              <div className="game-inspector-health">
                <span>WOUNDS</span>
                <strong>{selectedUnit.current_wounds} / {selectedUnit.max_wounds}</strong>
                <div className="game-inspector-health-track">
                  <div
                    className={`game-inspector-health-fill${selectedUnit.team === 2 ? ' team-two' : ''}`}
                    style={{
                      width: `${selectedUnit.max_wounds > 0
                        ? Math.max(0, Math.min(100, (selectedUnit.current_wounds / selectedUnit.max_wounds) * 100))
                        : 0}%`,
                    }}
                  />
                </div>
              </div>
              {selectedUnit.is_battle_shocked && (
                <p className="game-inspector-battle-shock" role="status">
                  BATTLE-SHOCKED: OC is 0, cannot use Stratagems
                </p>
              )}
              {selectedUnit.enhancement && (
                <p className="game-inspector-enhancement" role="status">
                  ENHANCEMENT: {selectedUnit.enhancement}
                </p>
              )}
              {selectedUnit.team === playerId
                && (selectedUnit.models ?? []).filter(model => model.wounds > 0).length > 1 && (() => {
                const order = selectedUnit.casualty_order ?? [];
                const label = (modelId: string) => {
                  const base = `Model ${modelId.split('model-').pop() ?? modelId}`;
                  const wargear = (selectedUnit.models ?? []).find(model => model.model_id === modelId)?.wargear ?? [];
                  return wargear.length > 0 ? `${base} (${wargear.join(', ')})` : base;
                };
                const picked = pickedModel?.unitId === selectedUnit.instance_id ? pickedModel.modelId : null;
                const canMark = picked !== null && !order.includes(picked)
                  && (selectedUnit.models ?? []).some(model => model.model_id === picked && model.wounds > 0);
                return (
                  <section className="game-inspector-transport" aria-label="Casualty order">
                    <h3>CASUALTIES · REMOVE FIRST</h3>
                    <p>
                      {order.length > 0
                        ? order.map(label).join(', ')
                        : 'Click a model on the board, then mark it to be removed first.'}
                    </p>
                    <button
                      type="button"
                      className="game-move-unit"
                      disabled={!canMark}
                      onClick={() => picked && setCasualtyOrder(selectedUnit.instance_id, [...order, picked])}
                    >
                      {picked ? `REMOVE ${label(picked).toUpperCase()} FIRST` : 'MARK SELECTED MODEL'}
                    </button>
                    {order.length > 0 && (
                      <button
                        type="button"
                        className="game-move-unit"
                        onClick={() => setCasualtyOrder(selectedUnit.instance_id, [])}
                      >
                        CLEAR
                      </button>
                    )}
                  </section>
                );
              })()}
              {selectedUnit.capacity > 0 && (
                <section className="game-inspector-transport" aria-label="Transport passengers">
                  <h3>
                    TRANSPORT · {selectedTransportPassengerCount}/{selectedUnit.capacity} MODELS
                  </h3>
                  {selectedTransportPassengers.length > 0 ? (
                    <ul>
                      {selectedTransportPassengers.map(passenger => (
                        <li key={passenger.instance_id}>
                          {passenger.name} - {passenger.model_count} models
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p>No passengers embarked.</p>
                  )}
                  {gameState.phase === 'Movement'
                    && selectedUnit.team === gameState.active_player
                    && nearbyEmbarkCandidates.map(passenger => (
                      <button
                        type="button"
                        key={passenger.instance_id}
                        className="game-move-unit"
                        onClick={() => embarkPassenger(passenger.instance_id)}
                      >
                        EMBARK {passenger.name}
                      </button>
                    ))}
                  {gameState.phase === 'Movement'
                    && selectedUnit.team === gameState.active_player
                    && selectedTransportPassengers.length > 0 && (
                      <button
                        type="button"
                        className="game-move-unit"
                        onClick={() => {
                          if (disembarkTransportId === selectedUnit.instance_id) {
                            setDisembarkQueue([]);
                            setDisembarkTransportId(null);
                          } else {
                            disembarkPassengers();
                          }
                        }}
                      >
                        {disembarkTransportId === selectedUnit.instance_id
                          ? 'CANCEL DISEMBARK'
                          : 'DISEMBARK'}
                      </button>
                    )}
                </section>
              )}
              <section className="game-inspector-weapons">
                <h3>WEAPONS</h3>
                {selectedUnit.weapons.length > 0 ? (
                  <ul>
                    {selectedUnit.weapons.map((weapon, index) => (
                      <li key={`${weapon.name}-${index}`}>
                        <button
                          type="button"
                          className="game-inspector-weapon-toggle"
                          aria-expanded={expandedWeapon === weapon.name}
                          onClick={() => setExpandedWeapon(current =>
                            current === weapon.name ? null : weapon.name
                          )}
                        >
                          <strong>{weapon.name}</strong>
                          <span>RANGE {weapon.stats?.Range ?? weapon.range ?? '—'}</span>
                        </button>
                        {expandedWeapon === weapon.name && (
                          <table className="dc-weapon-table game-inspector-weapon-table">
                            <thead>
                              <tr>
                                <th>RANGE</th>
                                <th>A</th>
                                <th>{String(weapon.range).toLowerCase() === 'melee' ? 'WS' : 'BS'}</th>
                                <th>S</th>
                                <th>AP</th>
                                <th>D</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td>{weapon.stats?.Range ?? weapon.range ?? '—'}</td>
                                <td>{weapon.stats?.A ?? weapon.attacks ?? '—'}</td>
                                <td>{String(weapon.range).toLowerCase() === 'melee'
                                  ? weapon.stats?.WS ?? weapon.WS ?? '—'
                                  : weapon.stats?.BS ?? weapon.BS ?? '—'}</td>
                                <td>{weapon.stats?.S ?? weapon.S ?? '—'}</td>
                                <td>{weapon.stats?.AP ?? weapon.AP ?? '—'}</td>
                                <td>{weapon.stats?.D ?? weapon.D ?? '—'}</td>
                              </tr>
                            </tbody>
                            <tfoot>
                              <tr>
                                <td colSpan={6}>
                                  KEYWORDS:{' '}
                                  {weapon.keywords?.length
                                    ? weapon.keywords.map((keyword, keywordIndex) => (
                                      <span key={`${keyword}-${keywordIndex}`}>
                                        {keywordIndex > 0 ? ', ' : ''}
                                        <span
                                          title={getWeaponKeywordTooltip(
                                            keyword,
                                            weaponKeywordDefinitions,
                                          )}
                                        >
                                          {keyword}
                                        </span>
                                      </span>
                                    ))
                                    : 'None'}
                                </td>
                              </tr>
                            </tfoot>
                          </table>
                        )}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>No weapon data available.</p>
                )}
              </section>
              {gameState.phase === 'Shooting' && selectedUnit.team === gameState.active_player && (
                <>
                  <button
                    type="button"
                    className="game-declare-attack"
                    disabled={
                      (selectedUnit.has_advanced && gameState.active_doctrine !== 'Devastator')
                      || selectedUnit.has_fallen_back
                    }
                    title={selectedUnit.has_advanced && gameState.active_doctrine !== 'Devastator'
                      ? 'Cannot shoot after Advancing without Devastator Doctrine'
                      : selectedUnit.has_fallen_back
                        ? 'Cannot shoot after Falling Back'
                        : undefined}
                    onClick={() => beginShooting(selectedUnit)}
                  >
                    DECLARE ATTACK
                  </button>
                  <button
                    type="button"
                    className="game-declare-attack"
                    disabled={getPlayerCP(gameState, selectedUnit.team) < 1}
                    title="Use Grenades to inflict mortal wounds on an enemy unit within 8 inches."
                    onClick={() => {
                      setGrenadeTargetingUnit(selectedUnit);
                      setSelectedUnit(null);
                      setTargetingWarning(null);
                    }}
                  >
                    GRENADE · 1 CP
                  </button>
                </>
              )}
              {gameState.phase === 'Movement' && selectedUnit.team === gameState.active_player && (
                selectedUnit.has_moved ? (
                  <p className="game-unit-moved-warning" role="status">
                    {selectedUnit.remained_stationary
                      ? 'This unit remained stationary this turn.'
                      : 'This unit has already moved this turn.'}
                  </p>
                ) : (
                  <div className="game-turn-controls">
                    <button
                      type="button"
                      className="game-move-unit"
                      onClick={() => {
                        if (selectedUnit.has_moved) {
                          setTargetingWarning('This unit has already moved this turn.');
                          return;
                        }
                        if (selectedUnit.has_advanced) {
                          setTargetingWarning('This unit has already chosen to Advance this turn.');
                          return;
                        }
                        setMoveAction({ type: 'normal', bonus: 0 });
                        setDeploymentUnit(null);
                        setMovingUnit(selectedUnit);
                        setSelectedUnit(null);
                      }}
                    >
                      Normal Move
                    </button>
                    <button
                      type="button"
                      className="game-move-unit"
                      onClick={() => {
                        if (selectedUnit.has_advanced && selectedUnit.has_moved) {
                          setTargetingWarning('This unit has already Advanced this turn.');
                          return;
                        }
                        void declareAdvance(selectedUnit);
                      }}
                    >
                      Advance
                    </button>
                    <button
                      type="button"
                      className="game-move-unit"
                      onClick={() => {
                        if (selectedUnit.has_advanced) {
                          setTargetingWarning('This unit has already chosen to Advance this turn.');
                          return;
                        }
                        setMoveAction({ type: 'fall-back', bonus: 0 });
                        setDeploymentUnit(null);
                        setMovingUnit(selectedUnit);
                        setSelectedUnit(null);
                      }}
                    >
                      Fall Back
                    </button>
                    <button
                      type="button"
                      className="game-move-unit"
                      onClick={() => {
                        if (selectedUnit.has_advanced) {
                          setTargetingWarning('This unit has already chosen to Advance this turn.');
                          return;
                        }
                        void remainStationary(selectedUnit);
                      }}
                    >
                      Remain Stationary
                    </button>
                  </div>
                )
              )}
              {gameState.phase === 'Charge' && selectedUnit.team === gameState.active_player && (
                <button
                  type="button"
                  className="game-charge-unit"
                  disabled={
                    (selectedUnit.has_advanced
                      && gameState.active_doctrine !== 'Assault'
                      && !(gameState.waaagh_active && isOrkUnit(selectedUnit)))
                    || selectedUnit.has_fallen_back
                    || selectedUnit.cannot_charge_this_turn
                  }
                  title={selectedUnit.has_advanced
                    && gameState.active_doctrine !== 'Assault'
                    && !(gameState.waaagh_active && isOrkUnit(selectedUnit))
                    ? 'Cannot charge after Advancing without Assault Doctrine or WAAAGH!'
                    : selectedUnit.has_fallen_back
                      ? 'Cannot charge after Falling Back'
                      : selectedUnit.cannot_charge_this_turn
                        ? 'Cannot charge after disembarking from a transport that moved'
                      : undefined}
                  onClick={() => {
                    void declareCharge(selectedUnit);
                  }}
                >
                  DECLARE CHARGE
                </button>
              )}
              {gameState.phase === 'Fight'
                && gameState.fight_pile_in_player === selectedUnit.team
                && gameState.fight_pile_in_unit_ids.includes(selectedUnit.instance_id)
                && (
                  <button
                    type="button"
                    className="game-fight-unit"
                    onClick={() => beginPileIn(selectedUnit)}
                  >
                    PILE IN
                  </button>
                )}
              {gameState.phase === 'Fight'
                && gameState.fight_pile_in_player === null
                && selectedUnit.team === gameState.fight_active_player
                && gameState.fight_available_unit_ids.includes(selectedUnit.instance_id)
                && selectedUnit.is_in_melee
                && selectedUnit.weapons.some(weapon => String(weapon.range).toLowerCase() === 'melee')
                && (
                  <button
                    type="button"
                    className="game-fight-unit"
                    onClick={() => beginFight(selectedUnit)}
                  >
                    FIGHT
                  </button>
                )}
            </aside>
          )}

          <aside id="sim-combat-log" className="game-combat-log-panel" aria-label="Combat log">
            <h2>COMBAT LOG</h2>
            <div
              className="game-combat-log-entries"
              role="log"
              aria-live="polite"
              aria-relevant="additions"
              ref={combatLogContainerRef}
            >
              {combatLog.length > 0
                ? combatLog.map((entry, index) => <p key={`${index}-${entry}`}>{entry}</p>)
                : <p className="game-combat-log-empty">No combat events recorded.</p>}
            </div>
          </aside>
          {shouldDrawSecondaries && (
            <div className="game-secondary-modal-overlay">
              <section className="game-secondary-modal" role="dialog" aria-modal="true" aria-labelledby="game-secondary-title">
                <span>COMMAND PHASE // PLAYER {gameState.active_player}</span>
                <h2 id="game-secondary-title">DRAW SECONDARY MISSIONS</h2>
                <p>Draw up to two cards from the Secondary Mission deck.</p>
                {secondaryActionError && <p className="game-secondary-error" role="alert">{secondaryActionError}</p>}
                <button
                  type="button"
                  disabled={isDrawingSecondaries}
                  onClick={() => void drawSecondaryMissions()}
                >
                  {isDrawingSecondaries ? 'DRAWING...' : 'DRAW SECONDARY MISSIONS'}
                </button>
              </section>
            </div>
          )}
          {selectedSecondary && (
            <div className="game-secondary-modal-overlay" onClick={() => setSelectedSecondary(null)}>
              <section
                className="game-secondary-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="game-secondary-details-title"
                onClick={event => event.stopPropagation()}
              >
                <button
                  type="button"
                  className="game-secondary-close"
                  aria-label="Close mission details"
                  onClick={() => setSelectedSecondary(null)}
                >
                  ×
                </button>
                <span>SECONDARY OBJECTIVE // {selectedSecondary.vp_value} VP</span>
                <h2 id="game-secondary-details-title">{selectedSecondary.name}</h2>
                <p>{selectedSecondary.description}</p>
              </section>
            </div>
          )}
        </section>
      )}

      {gameState && activeFactionRule && (
        <button
          type="button"
          disabled={isActivatingArmyRule}
          className={`game-army-rule-fab${isFactionRuleAvailable ? ' available' : ' inactive'}`}
          data-faction={activeFactionRuleKey ?? 'other'}
          data-state={isFactionRuleUsed ? 'used' : isFactionRuleAvailable ? 'available' : 'inactive'}
          aria-disabled={!isFactionRuleAvailable}
          title={factionRuleTooltip}
          aria-label={`${activeFactionRule.name}. ${factionRuleTooltip}`}
          onClick={() => {
            if (isFactionRuleAvailable) activateFactionRule();
          }}
        >
          <span className="game-army-rule-fab-label">ARMY RULE</span>
          <strong>{factionRuleButtonLabel}</strong>
        </button>
      )}

      {targetUnit && attackingUnit && !combatResult && (
        <div className="game-attack-result-overlay">
          <section
            className="game-attack-result-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-attack-result-title"
          >
            <span className="game-inspector-kicker">
              COMBAT LOG // {attackWeapon ? 'FIGHT PHASE' : 'SHOOTING PHASE'}
            </span>
            <h2 id="game-attack-result-title">ATTACK RESOLVED</h2>
            <p>
              {attackWeapon
                ? `${attackingUnit.name} fighting ${targetUnit.name} with ${attackWeapon.name}`
                : `${attackingUnit.name} shooting at ${targetUnit.name} with every ranged weapon in range`}
            </p>
            <button
              type="button"
              disabled={isRolling}
              onClick={() => {
                void rollDice();
              }}
            >
              {isRolling ? 'ROLLING...' : 'ROLL DICE'}
            </button>
            {combatError && <p className="game-combat-error" role="alert">{combatError}</p>}
          </section>
        </div>
      )}

      {combatResult && (
        <div id="sim-dice-tray" className="game-combat-tray-overlay">
          <section
            className="game-combat-tray"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-combat-tray-title"
          >
            <span className="game-inspector-kicker">COGITATOR // DICE TRAY</span>
            <h2 id="game-combat-tray-title">
              {combatStep === 'mortal'
                ? 'MORTAL WOUNDS DEALT'
                : combatStep === 'save'
                ? `PLAYER ${targetUnit?.team ?? 2}: ROLL SAVES`
                : combatStep === 'wound'
                  ? 'STEP 2: ROLL TO WOUND'
                  : combatStep === 'resolve'
                    ? 'APPLYING DAMAGE'
                    : String(attackWeapon?.range).toLowerCase() === 'melee'
                      ? 'STEP 1: ROLL TO HIT · MELEE'
                      : 'STEP 1: ROLL TO HIT'}
            </h2>
            {combatResult.modifiers.length > 0 && (
              <p className="game-combat-modifiers">
                Modifiers applied: {combatResult.modifiers.join(', ')}
              </p>
            )}
            {combatStep === 'hit' && (
              <div className="game-dice-section">
                <h3>
                  HIT ROLLS
                  <span>
                    {combatResult.hits} {combatResult.hits === 1 ? 'HIT' : 'HITS'}
                    {combatResult.additional_hits > 0 && ` · ${combatResult.additional_hits} SUSTAINED`}
                  </span>
                </h3>
                {renderCombatDice('hit')}
                <button
                  type="button"
                  className="game-reroll-misses"
                  disabled={
                    !gameState
                    || getPlayerCP(gameState, getCombatRerollPlayer('hit') ?? gameState.active_player) < 1
                    || combatRerollsUsed.hit
                    || !combatResult.hit_results.some(result => !result)
                    || isRerollingDice
                  }
                  onClick={() => void rerollCombatDice('hit')}
                >
                  {isRerollingDice ? 'RE-ROLLING...' : miracleRoll?.step === 'hit' ? 'RE-ROLL SELECTED DIE (1 CP)' : 'COMMAND RE-ROLL (1 CP)'}
                </button>
                {renderMiracleDice('hit')}
                <button
                  type="button"
                  className="game-apply-damage"
                  disabled={isRerollingDice}
                  onClick={() => void revealCombatStep('wound')}
                >
                  NEXT: ROLL TO WOUND
                </button>
              </div>
            )}
            {combatStep === 'wound' && (
              <div className="game-dice-section">
                <h3>
                  WOUND ROLLS
                  <span>{combatResult.wounds} {combatResult.wounds === 1 ? 'WOUND' : 'WOUNDS'}</span>
                </h3>
                {combatResult.lethal_wounds > 0 && (
                  <p className="game-combat-keyword-note">
                    {combatResult.lethal_wounds} automatic wound(s) from Lethal Hits.
                  </p>
                )}
                {combatResult.devastating_wounds > 0 && (
                  <p className="game-combat-keyword-note">
                    Devastating Wounds: Mortal Wounds inflicted, skipping saves.
                  </p>
                )}
                {renderCombatDice('wound')}
                <button
                  type="button"
                  className="game-reroll-misses"
                  disabled={
                    !gameState
                    || getPlayerCP(gameState, getCombatRerollPlayer('wound') ?? gameState.active_player) < 1
                    || combatRerollsUsed.wound
                    || !combatResult.wound_results.some(result => !result)
                    || isRerollingDice
                  }
                  onClick={() => void rerollCombatDice('wound')}
                >
                  {isRerollingDice ? 'RE-ROLLING...' : miracleRoll?.step === 'wound' ? 'RE-ROLL SELECTED DIE (1 CP)' : 'COMMAND RE-ROLL (1 CP)'}
                </button>
                {renderMiracleDice('wound')}
                <button
                  type="button"
                  className="game-apply-damage"
                  disabled={isRerollingDice}
                  onClick={() => void revealCombatStep('save')}
                >
                  NEXT: PLAYER {targetUnit?.team ?? 2} ROLL SAVES
                </button>
              </div>
            )}
            {combatStep === 'save' && (
              <div className="game-dice-section">
                <h3>SAVE ROLLS <span>{combatResult.failed_saves} FAILED</span></h3>
                {(combatResult.weapon_results?.length ?? 0) < 2 && (
                  <p className="game-save-needed">Save Roll (Need {combatResult.save_target}+)</p>
                )}
                {combatResult.mortal_wounds > 0 && (
                  <p className="game-combat-keyword-note">
                    {combatResult.mortal_wounds} Devastating Mortal Wounds bypass saves
                    {combatResult.fnp_target === null
                      ? '.'
                      : `; ${combatResult.fnp_results.filter(Boolean).length} prevented by Feel No Pain.`}
                  </p>
                )}
                {renderCombatDice('save')}
                {combatResult.fnp_target !== null && combatResult.fnp_rolls.length > 0 && (
                  <>
                    <p className="game-save-needed">
                      FEEL NO PAIN {combatResult.fnp_target}+ ROLLS
                    </p>
                    <div className="game-dice-row">
                      {combatResult.fnp_rolls.map((roll, index) => (
                        <span
                          key={`fnp-${index}`}
                          className={`game-die ${combatResult.fnp_results[index] ? 'save-success' : 'failure'}`}
                          aria-label={`Feel No Pain roll ${roll}: ${combatResult.fnp_results[index] ? 'damage prevented' : 'damage applied'}`}
                        >
                          {roll}
                        </span>
                      ))}
                    </div>
                    <p className="game-combat-keyword-note">
                      {combatResult.fnp_results.filter(Boolean).length} damage point(s) prevented by Feel No Pain.
                    </p>
                  </>
                )}
                <button
                  type="button"
                  className="game-reroll-misses"
                  disabled={
                    !gameState
                    || getPlayerCP(gameState, getCombatRerollPlayer('save') ?? gameState.active_player) < 1
                    || combatRerollsUsed.save
                    || !combatResult.save_results.some(result => !result)
                    || isRerollingDice
                  }
                  onClick={() => void rerollCombatDice('save')}
                >
                  {isRerollingDice ? 'RE-ROLLING...' : miracleRoll?.step === 'save' ? 'RE-ROLL SELECTED DIE (1 CP)' : 'COMMAND RE-ROLL (1 CP)'}
                </button>
                {renderMiracleDice('save')}
                <p className="game-combat-log">{combatResult.log} DAMAGE: {combatResult.damage}</p>
                {/[dD]/.test(combatResult.damage_characteristic) ? (
                  <p className="game-combat-keyword-note">
                    Damage Rolls ({combatResult.damage_characteristic}): [
                    {combatResult.damage_rolls
                      .filter((roll, index) => !combatResult.save_results[index] && roll !== null)
                      .join(', ')}
                    ] -&gt; {combatResult.applied_damage_values
                      .filter((_, index) => !combatResult.save_results[index])
                      .map(value => `${value} dmg`)
                      .join(', ')}
                  </p>
                ) : (
                  <p className="game-combat-keyword-note">Flat Damage: {combatResult.damage}</p>
                )}
                <button type="button" className="game-apply-damage" onClick={() => void applyDamage()}>
                  APPLY DAMAGE
                </button>
              </div>
            )}
            {combatStep === 'mortal' && (
              <div className="game-dice-section game-mortal-wounds-section">
                <h3>MORTAL WOUNDS DEALT</h3>
                <p className="game-mortal-wounds-callout">
                  {combatResult.mortal_wounds} inflicted; {combatResult.damage} get through after Feel No Pain.
                </p>
                {combatResult.fnp_target !== null && (
                  <>
                    <p className="game-save-needed">
                      FEEL NO PAIN {combatResult.fnp_target}+ ROLLS
                    </p>
                    <div className="game-dice-row">
                      {combatResult.fnp_rolls.map((roll, index) => (
                        <span
                          key={`fnp-${index}`}
                          className={`game-die ${combatResult.fnp_results[index] ? 'save-success' : 'failure'}`}
                          aria-label={`Feel No Pain roll ${roll}: ${combatResult.fnp_results[index] ? 'saved' : 'failed'}`}
                        >
                          {roll}
                        </span>
                      ))}
                    </div>
                  </>
                )}
                <p className="game-combat-log">
                  {combatResult.damage} mortal wound(s) applied after Feel No Pain.
                </p>
                <button type="button" className="game-apply-damage" onClick={() => void applyDamage()}>
                  APPLY MORTAL WOUNDS
                </button>
              </div>
            )}
            {combatStep === 'resolve' && (
              <p className="game-combat-log">
                {combatResult.log} DAMAGE: {combatResult.damage}
              </p>
            )}
            {combatError && <p className="game-combat-error" role="alert">{combatError}</p>}
          </section>
        </div>
      )}

      {selectedWeapon && (
        <div className="game-targeting-banner" role="status">
          <strong>
            SHOOTING: {attackingUnit?.name ?? 'Unit'}
            {engagedShootingTargetIds.length > 0
              ? ` · IN ENGAGEMENT RANGE · ${selectedWeapon.name === 'Pistols' ? 'PISTOLS ONLY' : 'ALL WEAPONS'} · ENGAGED TARGETS ONLY`
              : ` · ALL RANGED WEAPONS · UP TO ${selectedWeapon.range ?? '—'}"`}
          </strong>
          <button
            type="button"
            onClick={() => {
              setSelectedWeapon(null);
              setTargetingWarning(null);
              setAttackingUnit(null);
              setAttackWeapon(null);
            }}
          >
            CANCEL
          </button>
        </div>
      )}
      {chargeUnit && (
        <div className="game-charge-banner" role="status">
          <strong>CHARGE TARGETING: {chargeUnit.name} · MAX 12"</strong>
          <button type="button" onClick={() => {
            setChargeUnit(null);
            setTargetingWarning(null);
          }}>
            CANCEL
          </button>
        </div>
      )}
      {grenadeTargetingUnit && (
        <div className="game-targeting-banner" role="status">
          <strong>GRENADE TARGETING: {grenadeTargetingUnit.name} · 8"</strong>
          <button type="button" onClick={() => {
            setGrenadeTargetingUnit(null);
            setTargetingWarning(null);
          }}>
            CANCEL
          </button>
        </div>
      )}
      {overwatchPrompt && (
        <div className="game-combat-tray-overlay">
          <section
            className="game-charge-result"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-overwatch-title"
          >
            <span className="game-inspector-kicker">COGITATOR // REACTION FIRE</span>
            <h2 id="game-overwatch-title">
              Use Fire Overwatch? (1 CP)
            </h2>
            <p>
              Player {gameState ? 3 - gameState.active_player : ''} may fire at a unit that just moved.
              Overwatch hits only on unmodified 6s.
            </p>
            <label>
              Firing unit and target
              <select
                value={selectedOverwatchOption}
                onChange={event => setSelectedOverwatchOption(event.target.value)}
                disabled={isResolvingOverwatch}
              >
                {overwatchPrompt.options.map(option => (
                  <option
                    key={`${option.shooter_id}:${option.target_id}`}
                    value={`${option.shooter_id}:${option.target_id}`}
                  >
                    {option.shooter_name} → {option.target_name}
                  </option>
                ))}
              </select>
            </label>
            <div className="game-overwatch-actions">
              <button
                type="button"
                disabled={isResolvingOverwatch}
                onClick={() => void resolveMovementOverwatch('yes')}
              >
                {isResolvingOverwatch ? 'RESOLVING...' : 'YES · SPEND 1 CP'}
              </button>
              <button
                type="button"
                disabled={isResolvingOverwatch}
                onClick={() => void resolveMovementOverwatch('no')}
              >
                NO · BEGIN SHOOTING
              </button>
            </div>
          </section>
        </div>
      )}
      {overwatchReport && (
        <div className="game-combat-tray-overlay">
          <section
            className="game-charge-result"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-overwatch-result-title"
          >
            <span className="game-inspector-kicker">COGITATOR // OVERWATCH RESOLUTION</span>
            <h2 id="game-overwatch-result-title">FIRE OVERWATCH</h2>
            <p>{overwatchReport.shooter_name} fired at {overwatchReport.target_name}.</p>
            <h3>HIT ROLLS · {overwatchReport.result.hits} HITS</h3>
            <div className="game-dice-row game-charge-dice">
              {overwatchReport.result.hit_rolls.map((roll, index) => (
                <span
                  key={`overwatch-${index}`}
                  className={`game-die ${overwatchReport.result.hit_results[index] ? 'success' : 'failure'}`}
                >
                  {roll}
                </span>
              ))}
            </div>
            <p>{overwatchReport.result.log} DAMAGE: {overwatchReport.result.damage}</p>
            <button
              type="button"
              onClick={() => setOverwatchReport(null)}
            >
              CONTINUE TO SHOOTING
            </button>
          </section>
        </div>
      )}
      {fightUnit && (
        <div className="game-charge-banner" role="status">
          <strong>FIGHT TARGETING: {fightUnit.name} · ENGAGEMENT RANGE</strong>
          <button type="button" onClick={() => {
            setFightUnit(null);
            setAttackingUnit(null);
            setAttackWeapon(null);
            setTargetingWarning(null);
          }}>
            CANCEL
          </button>
        </div>
      )}
      {targetingWarning && (
        <div className="game-range-warning" role="alert">
          {targetingWarning}
        </div>
      )}

      {movingUnit && (
        <div className="game-movement-banner" role="status">
          <strong> MOVEMENT MODE: SELECT DESTINATION FOR {movingUnit.name}</strong>
          <button
            type="button"
            onClick={() => {
              setMovingUnit(null);
              const latestUnit = gameState
                ? [...gameState.player_1_units, ...gameState.player_2_units]
                  .find(unit => unit.instance_id === movingUnit.instance_id)
                : undefined;
              setSelectedUnit(latestUnit ?? movingUnit);
            }}
          >
            CANCEL
          </button>
        </div>
      )}
      {deploymentUnit && (
        <div className="game-deployment-banner" role="status">
          <strong>
            {isReservePlacement
              ? `RESERVE ARRIVAL: PLACE ${deploymentUnit.name} MORE THAN 9" FROM EVERY ENEMY`
              : isSelectedInfiltrator
                ? 'DEPLOYMENT MODE: PLACE INFILTRATOR ANYWHERE (>9" FROM ENEMY)'
                : `DEPLOYMENT MODE: PLACE UNIT IN PLAYER ${deploymentUnit.team}'S ZONE`}
          </strong>
          <button type="button" onClick={() => setDeploymentUnit(null)}>CANCEL</button>
        </div>
      )}
      {disembarkingUnit && disembarkingTransport && (
        <div className="game-deployment-banner" role="status">
          <strong>
            DISEMBARK: PLACE {disembarkingUnit.name} WITHIN 3" OF {disembarkingTransport.name}
            {' '}· {disembarkQueue.length} UNIT{disembarkQueue.length === 1 ? '' : 'S'} LEFT
          </strong>
          <button
            type="button"
            onClick={() => {
              setDisembarkQueue([]);
              setDisembarkTransportId(null);
              setTargetingWarning(null);
            }}
          >
            CANCEL
          </button>
        </div>
      )}
      {chargeResolution && (
        <div className="game-combat-tray-overlay">
          <section
            className="game-charge-result"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-charge-result-title"
          >
            <span className="game-inspector-kicker">COGITATOR // CHARGE ROLL</span>
            <h2 id="game-charge-result-title">
              {chargeResolution.success ? 'CHARGE SUCCESSFUL' : 'CHARGE FAILED'}
            </h2>
            <p>{chargeResolution.attacker_name} charging {chargeResolution.target_name}</p>
            <div className="game-dice-row game-charge-dice">
              {chargeResolution.rolls.map((roll, index) => (
                <span key={`charge-${index}`} className={`game-die ${chargeResolution.success ? 'success' : 'failure'}`}>
                  {roll}
                </span>
              ))}
            </div>
            <p className="game-charge-total">
              TOTAL {chargeResolution.total} · DISTANCE {chargeResolution.distance.toFixed(1)}"
            </p>
            {chargeResolution.heroic_intervention_candidates.length > 0 && (
              <p>
                Your opponent may use Heroic Intervention from STRATAGEMS before the Charge phase ends.
              </p>
            )}
            <button type="button" className="game-apply-damage" onClick={() => setChargeResolution(null)}>
              CONTINUE
            </button>
          </section>
        </div>
      )}
      {showStratagemModal && gameState && (
        <div className="game-stratagem-overlay" onClick={() => setShowStratagemModal(false)}>
          <section
            className="game-stratagem-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-stratagem-title"
            onClick={event => event.stopPropagation()}
          >
            <button
              type="button"
              className="game-inspector-close"
              onClick={() => setShowStratagemModal(false)}
              aria-label="Close Stratagems"
            >
              X
            </button>
            <span className="game-inspector-kicker">COMMAND // STRATAGEM PROTOCOLS</span>
            <h2 id="game-stratagem-title">STRATAGEMS</h2>
            <p className="game-stratagem-cp">
              PLAYER {playerId} CP: {playerId === 1 ? gameState.player_1_cp : gameState.player_2_cp}
            </p>
            <CoreStratagems
              gameState={gameState}
              playerId={playerId}
              busy={isUsingStratagem}
              runStratagem={runStratagem}
            />
          </section>
        </div>
      )}
      {handoffMessage && (
        <div
          className={`game-handoff-banner ${gameState?.active_player === 1 ? 'player-one-handoff' : 'player-two-handoff'}`}
          role="status"
        >
          {handoffMessage}
        </div>
      )}
      {reanimationLog && (
        <div className="game-reanimation-overlay">
          <section
            className="game-reanimation-panel"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-reanimation-title"
          >
            <button
              type="button"
              className="game-inspector-close"
              onClick={() => setReanimationLog(null)}
              aria-label="Close Reanimation Protocols results"
            >
              X
            </button>
            <span className="game-inspector-kicker">NECRON FACTION RULE // REPAIR CYCLE</span>
            <h2 id="game-reanimation-title">REANIMATION PROTOCOLS ACTIVATED</h2>
            {reanimationLog.length > 0 ? (
              <ul>
                {reanimationLog.map(result => (
                  <li key={result.unit_id}>
                    <strong>{result.unit_name}</strong>
                    <span>+{result.healed} WOUNDS · {result.new_wounds} TOTAL</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p>No damaged Necron units recovered wounds.</p>
            )}
          </section>
        </div>
      )}
      {(showDoctrineModal || hasPendingArmyRuleChoice) && activeFactionRule && (
        <div className="game-faction-rule-overlay">
          <section
            className="game-faction-rule-panel"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-doctrine-title"
          >
            <button
              type="button"
              className="game-inspector-close"
              onClick={() => setShowDoctrineModal(false)}
              aria-label="Close Combat Doctrines"
            >
              X
            </button>
            <span className="game-inspector-kicker">ARMY RULE // COMMAND PHASE</span>
            <h2 id="game-doctrine-title">SELECT {activeFactionRule.name.toUpperCase()}</h2>
            <p>{activeFactionRule.desc}</p>
            <div className="game-doctrine-options">
              {commandRuleChoices.map(option => (
                <button
                  key={option.value}
                  type="button"
                  disabled={isActivatingArmyRule}
                  onClick={() => void selectArmyRuleChoice(option.value)}
                >
                  <strong>{option.label}</strong>
                  <span>{option.description}</span>
                </button>
              ))}
            </div>
          </section>
        </div>
      )}
      {showDarkPactModal && attackingUnit && (
        <div className="game-faction-rule-overlay">
          <section
            className="game-faction-rule-panel"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-dark-pact-title"
          >
            <button
              type="button"
              className="game-inspector-close"
              onClick={() => setShowDarkPactModal(false)}
              aria-label="Cancel Dark Pact"
            >
              X
            </button>
            <span className="game-inspector-kicker">CHAOS SPACE MARINES // ATTACK</span>
            <h2 id="game-dark-pact-title">CHOOSE A DARK PACT</h2>
            <p>{attackingUnit.name} will take a Leadership test. Failure inflicts D3 mortal wounds.</p>
            <div className="game-doctrine-options">
              <button type="button" disabled={isRolling} onClick={() => void rollDice('Lethal Hits')}>
                <strong>LETHAL HITS</strong>
                <span>Critical hits automatically wound.</span>
              </button>
              <button type="button" disabled={isRolling} onClick={() => void rollDice('Sustained Hits')}>
                <strong>SUSTAINED HITS 1</strong>
                <span>Critical hits score one additional hit.</span>
              </button>
            </div>
          </section>
        </div>
      )}
      {showFactionRuleModal && activeFactionRule && (
        <div className="game-faction-rule-overlay">
          <section
            className="game-faction-rule-panel"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-faction-rule-title"
          >
            <button
              type="button"
              className="game-inspector-close"
              onClick={() => setShowFactionRuleModal(false)}
              aria-label={`Close ${activeFactionRule.name}`}
            >
              X
            </button>
            <span className="game-inspector-kicker">FACTION RULE</span>
            <h2 id="game-faction-rule-title">{activeFactionRule.name}</h2>
            <p>{activeFactionRule.desc}</p>
          </section>
        </div>
      )}
      {stratagemToast && (
        <div className="game-stratagem-toast" role="status">
          {stratagemToast}
        </div>
      )}
      {lobbyToast && (
        <div className="game-lobby-toast" role="status" aria-live="polite">
          {lobbyToast}
        </div>
      )}
      {secondaryToast && (
        <div className="game-secondary-toast" role="status">
          {secondaryToast}
        </div>
      )}
      {gameState && gameState.turn > 5 && (
        <div className="game-over-overlay">
          <section className="game-over-panel" role="dialog" aria-modal="true" aria-labelledby="game-over-title">
            <span className="game-inspector-kicker">BATTLE CONCLUDED // FINAL VICTORY POINTS</span>
            <h2 id="game-over-title">
              GAME OVER - {gameState.winner === 'Draw' ? 'DRAW' : `${gameState.winner ?? 'NO'} WINS`}
            </h2>
            <p>PLAYER 1: {gameState.player_1_vp} VP · PLAYER 2: {gameState.player_2_vp} VP</p>
          </section>
        </div>
      )}
    </main>
  );
}
