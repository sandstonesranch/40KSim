import {
  Component,
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
  type ErrorInfo,
  type MouseEvent,
  type ReactNode,
} from 'react';
import '../App.css';
import {
  BOARD_HEIGHT,
  BOARD_PIXELS_PER_INCH,
  BOARD_WIDTH,
  UNIT_CENTER_OFFSET_PIXELS,
} from '../constants/gameBoard';
import { hasLineOfSight } from '../utils/lineOfSight';

const GameBoard3D = lazy(() => import('../components/GameBoard3D'));

type GameBoard3DErrorBoundaryProps = {
  children: ReactNode;
  onExit: () => void;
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
          <div style={{ display: 'grid', justifyItems: 'center', gap: '1rem' }}>
            <span>3D View encountered an error. Click 2D BOARD to continue.</span>
            <button type="button" onClick={this.props.onExit}>2D BOARD</button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

type BoardUnit = {
  instance_id: string;
  name: string;
  team: number;
  x: number;
  y: number;
  current_wounds: number;
  max_wounds: number;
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
  wounds_per_model: number;
  is_in_melee: boolean;
  is_deployed: boolean;
  is_in_reserves: boolean;
  is_embarked: boolean;
  capacity: number;
  embarked_units: string[];
  leadership: number;
  is_attached_leader: boolean;
  is_attached_bodyguard: boolean;
  is_battle_shocked: boolean;
  has_charged: boolean;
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
  type: 'ruin' | 'building' | 'crater' | 'forest' | 'barricade';
  height: number;
  breachable: boolean;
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
  modifiers: string[];
  damage: number;
  log: string;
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
  target: BoardUnit;
  distance: number;
};

type OverwatchReport = {
  shooter_name: string;
  charging_name: string;
  result: CombatResult;
  target: BoardUnit;
  chargingUnitDestroyed: boolean;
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

type GamePhase = 'Deployment' | 'Command' | 'Movement' | 'Shooting' | 'Charge' | 'Fight';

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
  player_1_units: BoardUnit[];
  player_2_units: BoardUnit[];
  player_1_vp: number;
  player_2_vp: number;
  player_1_cp: number;
  player_2_cp: number;
  deployment_map: DeploymentMap;
  primary_mission: string;
  player_1_zone: DeploymentZone;
  player_2_zone: DeploymentZone;
  objectives: Objective[];
  primary_scored: string[];
  terrain: Terrain[];
  player_1_secondaries: string[];
  fight_active_player: number;
  fight_available_unit_ids: string[];
  winner: string | null;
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
  type: 'mission' | 'secondary';
  id: string;
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

function isEngineRosterPayload(value: unknown): value is EngineRosterPayload {
  if (
    !isRecord(value)
    || typeof value.faction_id !== 'string'
    || typeof value.detachment_id !== 'string'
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
  return null;
}

function getUnitTokenType(unit: BoardUnit) {
  const keywords = unit.keywords.map(keyword => keyword.toUpperCase());
  if (keywords.some(keyword => keyword.includes('CHARACTER'))) return 'character';
  if (keywords.some(keyword => keyword.includes('VEHICLE'))) return 'vehicle';
  if (keywords.some(keyword => keyword.includes('MONSTER'))) return 'monster';
  return 'infantry';
}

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

export default function GameBoard() {
  const [gameState, setGameState] = useState<GameState | null>(null);
  const [showSetup, setShowSetup] = useState(true);
  const [missionData, setMissionData] = useState<MissionData | null>(null);
  const [playerRoster, setPlayerRoster] = useState<EngineRosterPayload | null>(null);
  const [factionRules, setFactionRules] = useState<Record<string, FactionRule>>({});
  const [selectedMission, setSelectedMission] = useState('Take and Hold');
  const [selectedDeploymentMap, setSelectedDeploymentMap] = useState<DeploymentMap>('Dawn of War');
  const [selectedSecondaries, setSelectedSecondaries] = useState<string[]>([]);
  const [isStartingDeployment, setIsStartingDeployment] = useState(false);
  const [isFinishingDeployment, setIsFinishingDeployment] = useState(false);
  const [viewedBriefingItem, setViewedBriefingItem] = useState<BriefingItem>({
    type: 'mission',
    id: 'take-and-hold',
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedUnit, setSelectedUnit] = useState<BoardUnit | null>(null);
  const [expandedWeapon, setExpandedWeapon] = useState<string | null>(null);
  const [weaponKeywordDefinitions, setWeaponKeywordDefinitions] = useState<Record<string, string>>({});
  const [selectedWeapon, setSelectedWeapon] = useState<BoardWeapon | null>(null);
  const [targetingWarning, setTargetingWarning] = useState<string | null>(null);
  const [showWeaponModal, setShowWeaponModal] = useState(false);
  const [chargeUnit, setChargeUnit] = useState<BoardUnit | null>(null);
  const [grenadeTargetingUnit, setGrenadeTargetingUnit] = useState<BoardUnit | null>(null);
  const [isResolvingGrenade, setIsResolvingGrenade] = useState(false);
  const [fightUnit, setFightUnit] = useState<BoardUnit | null>(null);
  const [fightMoveUnit, setFightMoveUnit] = useState<BoardUnit | null>(null);
  const [fightMovePhase, setFightMovePhase] = useState<'pile-in' | 'consolidation' | null>(null);
  const [fightPileInUnitIds, setFightPileInUnitIds] = useState<Set<string>>(() => new Set());
  const [chargeResolution, setChargeResolution] = useState<ChargeResolution | null>(null);
  const [isResolvingHeroicIntervention, setIsResolvingHeroicIntervention] = useState(false);
  const [overwatchPrompt, setOverwatchPrompt] = useState<OverwatchPrompt | null>(null);
  const [overwatchReport, setOverwatchReport] = useState<OverwatchReport | null>(null);
  const [isResolvingCharge, setIsResolvingCharge] = useState(false);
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
  }>({
    type: 'normal',
    bonus: 0,
  });
  const [showRollOffModal, setShowRollOffModal] = useState(false);
  const [rollOffState, setRollOffState] = useState<{ p1: number; p2: number; winner: number | null } | null>(null);
  const [showReserveSidebar, setShowReserveSidebar] = useState(false);
  const [disembarkTransportId, setDisembarkTransportId] = useState<string | null>(null);
  const [disembarkQueue, setDisembarkQueue] = useState<string[]>([]);
  const [mousePos, setMousePos] = useState({ x: 0, y: 0 });
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const [is3D, setIs3D] = useState(false);

  useEffect(() => {
    setFightPileInUnitIds(new Set());
  }, [gameState?.turn, gameState?.phase]);
  const [deploymentUnit, setDeploymentUnit] = useState<BoardUnit | null>(null);
  const [handoffMessage, setHandoffMessage] = useState<string | null>(null);
  const [isEndingTurn, setIsEndingTurn] = useState(false);
  const [reanimationLog, setReanimationLog] = useState<ReanimationResult[] | null>(null);
  const [isTriggeringReanimation, setIsTriggeringReanimation] = useState(false);
  const [showStratagemModal, setShowStratagemModal] = useState(false);
  const [showDoctrineModal, setShowDoctrineModal] = useState(false);
  const [showFactionRuleModal, setShowFactionRuleModal] = useState(false);
  const [activeDoctrine, setActiveDoctrine] = useState<string | null>(null);
  const [hasUsedWaagh, setHasUsedWaagh] = useState(false);
  const [isActivatingArmyRule, setIsActivatingArmyRule] = useState(false);
  const [stratagemToast, setStratagemToast] = useState<string | null>(null);
  const [isRerollingDice, setIsRerollingDice] = useState(false);
  const cameraDragRef = useRef<{
    clientX: number;
    clientY: number;
    panX: number;
    panY: number;
    moved: boolean;
  } | null>(null);
  const didPanRef = useRef(false);
  const cameraViewportRef = useRef<HTMLDivElement | null>(null);
  const hasGameState = gameState !== null;
  useEffect(() => {
    function finishCameraDrag() {
      if (!cameraDragRef.current) return;
      if (cameraDragRef.current.moved) didPanRef.current = true;
      cameraDragRef.current = null;
      setIsDragging(false);
    }

    window.addEventListener('mouseup', finishCameraDrag);
    return () => window.removeEventListener('mouseup', finishCameraDrag);
  }, []);

  useEffect(() => {
    const viewport = cameraViewportRef.current;
    if (!viewport || is3D) return;

    function zoomWithWheel(event: globalThis.WheelEvent) {
      event.preventDefault();
      setZoom(currentZoom => Math.max(
        0.5,
        Math.min(2, Math.round((currentZoom + (event.deltaY < 0 ? 0.1 : -0.1)) * 10) / 10),
      ));
    }

    viewport.addEventListener('wheel', zoomWithWheel, { passive: false });
    return () => viewport.removeEventListener('wheel', zoomWithWheel);
  }, [hasGameState, is3D]);

  function handleCameraMouseDown(event: MouseEvent<HTMLDivElement>) {
    if (event.button !== 0 || !(event.target instanceof Element)) return;
    if (!event.target.closest('.battlefield-grid') || event.target.closest('.battlefield-token')) return;

    event.preventDefault();
    didPanRef.current = false;
    cameraDragRef.current = {
      clientX: event.clientX,
      clientY: event.clientY,
      panX: pan.x,
      panY: pan.y,
      moved: false,
    };
  }

  function handleCameraMouseMove(event: MouseEvent<HTMLDivElement>) {
    const drag = cameraDragRef.current;
    if (!drag) return;

    const deltaX = event.clientX - drag.clientX;
    const deltaY = event.clientY - drag.clientY;
    if (!drag.moved && Math.hypot(deltaX, deltaY) < 3) return;

    drag.moved = true;
    setIsDragging(true);
    setPan({
      x: drag.panX + deltaX / zoom,
      y: drag.panY + deltaY / zoom,
    });
  }

  const missions = Object.entries(missionData?.primary ?? {}).map(([id, mission]) => ({
    id,
    ...mission,
  }));
  const secondaries = Object.entries(missionData?.secondary ?? {}).map(([id, mission]) => ({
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
  const fightQueueEmpty = (gameState?.fight_available_unit_ids.length ?? 0) === 0;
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
  const selectedDoctrine = gameState?.active_doctrine ?? activeDoctrine;
  const showFactionRuleButton = activeFactionRuleKey === 'necrons'
    ? isCommandPhase
    : activeFactionRuleKey === 'adeptus-astartes'
      ? isCommandPhase && selectedDoctrine === null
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
        : activeFactionRuleKey === 'adeptus-astartes' && selectedDoctrine
          ? `${selectedDoctrine.toUpperCase()} DOCTRINE ACTIVE`
          : activeFactionRule.name.toUpperCase()
    : '';
  const factionRuleTooltip = activeFactionRule
    ? isFactionRuleUsed
      ? `${activeFactionRule.desc} WAAAGH! has already been used this game.`
      : activeFactionRuleKey === 'adeptus-astartes' && selectedDoctrine
        ? `${activeFactionRule.desc} ${selectedDoctrine} Doctrine is already active.`
      : !showFactionRuleButton
        ? `${activeFactionRule.desc} Available during the Command phase.`
        : activeFactionRule.desc
    : '';
  const chargeRangeInches = 12;
  const meleeRangeInches = 1;
  const viewedMission = viewedBriefingItem.type === 'mission'
    ? missions.find(mission => mission.id === viewedBriefingItem.id)
    : undefined;
  const viewedSecondary = viewedBriefingItem.type === 'secondary'
    ? secondaries.find(secondary => secondary.id === viewedBriefingItem.id)
    : undefined;
  const viewedItem = viewedMission
    ?? viewedSecondary
    ?? missions[0]
    ?? secondaries[0]
    ?? { name: 'Mission details unavailable', desc: '' };

  useEffect(() => {
    const logContainer = combatLogContainerRef.current;
    if (logContainer) logContainer.scrollTop = logContainer.scrollHeight;
  }, [combatLog]);

  useEffect(() => {
    let cancelled = false;
    const keywords = [...new Set(selectedWeaponKeywordKey.split('\u0000').filter(Boolean))];
    if (keywords.length === 0) {
      setWeaponKeywordDefinitions({});
      return () => {
        cancelled = true;
      };
    }

    void Promise.all(keywords.map(async keyword => {
      const response = await fetch(
        `http://127.0.0.1:8000/api/keywords/${encodeURIComponent(keyword)}`,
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

  function appendCombatLog(category: 'Shooting' | 'Charge' | 'Fight' | 'Damage' | 'Movement', message: string) {
    const turn = gameState?.turn ?? 1;
    setCombatLog(entries => [...entries, `[Turn ${turn} - ${category}] ${message}`]);
  }

  async function beginDeployment() {
    if (!playerRoster || selectedSecondaries.length !== 2 || isStartingDeployment) return;

    setIsStartingDeployment(true);
    setError(null);
    try {
      const response = await fetch('http://127.0.0.1:8000/api/engine/start-game', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          roster_1: playerRoster,
          roster_2: PRESET_ORK_ROSTER,
          deployment_map: selectedDeploymentMap,
          primary_mission: selectedMission,
          player_1_secondaries: selectedSecondaries,
        }),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Game setup failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const nextState = await response.json() as GameState;
      setGameState({
        ...nextState,
        attacker_id: nextState.attacker_id ?? 1,
        defender_id: nextState.defender_id ?? 2,
      });
      setShowSetup(false);
      setShowRollOffModal(true);
      setDeploymentUnit(null);
      setActiveDoctrine(null);
      setHasUsedWaagh(false);
    } catch (requestError) {
      console.error('Failed to begin deployment', requestError);
      setError(requestError instanceof Error ? requestError.message : 'Could not begin deployment.');
    } finally {
      setIsStartingDeployment(false);
    }
  }

  function toggleSecondary(secondary: string) {
    setSelectedSecondaries(current => current.includes(secondary)
      ? current.filter(item => item !== secondary)
      : current.length < 2
        ? [...current, secondary]
        : current
    );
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
    const controller = new AbortController();
    let playerRoster: EngineRosterPayload;

    try {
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
      setError(loadError instanceof Error ? loadError.message : 'Could not load the active game roster.');
      setLoading(false);
      return () => controller.abort();
    }

    setPlayerRoster(playerRoster);
    Promise.all([
      fetch('http://127.0.0.1:8000/api/engine/start-game', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ roster_1: playerRoster, roster_2: PRESET_ORK_ROSTER }),
        signal: controller.signal,
      }),
      fetch('http://127.0.0.1:8000/api/engine/mission-data', {
        signal: controller.signal,
      }),
      fetch('http://127.0.0.1:8000/api/engine/faction-rules', {
        signal: controller.signal,
      }),
    ])
      .then(async ([gameResponse, missionResponse, factionRulesResponse]) => {
        if (!gameResponse.ok) {
          const errorBody: unknown = await gameResponse.json().catch(() => null);
          const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
            ? String(errorBody.detail)
            : `Game setup failed with status ${gameResponse.status}.`;
          throw new Error(detail);
        }
        if (!missionResponse.ok) {
          throw new Error(`Mission data failed to load with status ${missionResponse.status}.`);
        }
        if (!factionRulesResponse.ok) {
          throw new Error(`Faction rules failed to load with status ${factionRulesResponse.status}.`);
        }

        const [initialState, loadedMissionData, loadedFactionRules] = await Promise.all([
          gameResponse.json() as Promise<GameState>,
          missionResponse.json() as Promise<MissionData>,
          factionRulesResponse.json() as Promise<Record<string, FactionRule>>,
        ]);
        setGameState(initialState);
        setMissionData(loadedMissionData);
        setFactionRules(loadedFactionRules);
        setSelectedMission(initialState.primary_mission);
        setSelectedDeploymentMap(initialState.deployment_map);
        const selectedMissionId = Object.entries(loadedMissionData.primary)
          .find(([, mission]) => mission.name === initialState.primary_mission)?.[0];
        if (selectedMissionId) {
          setViewedBriefingItem({ type: 'mission', id: selectedMissionId });
        }
      })
      .catch(fetchError => {
        if (fetchError instanceof DOMException && fetchError.name === 'AbortError') return;
        console.error('Failed to initialize game board', fetchError);
        setError(fetchError instanceof Error ? fetchError.message : 'Could not initialize the game board.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, []);

  const units = gameState ? [...gameState.player_1_units, ...gameState.player_2_units] : [];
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
  const targetingRangePixels = targetingRangeInches === null
    ? null
    : targetingRangeInches * BOARD_PIXELS_PER_INCH;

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
    let updatedState: GameState;
    if (nextPhase === 'Fight') {
      try {
        const response = await fetch('http://127.0.0.1:8000/api/engine/start-fight', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...gameState, phase: 'Fight' }),
        });
        if (!response.ok) {
          const errorBody: unknown = await response.json().catch(() => null);
          const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
            ? String(errorBody.detail)
            : `Fight phase setup failed with status ${response.status}.`;
          throw new Error(detail);
        }
        updatedState = await response.json() as GameState;
      } catch (requestError) {
        console.error('Failed to initialize fight activations', requestError);
        setError(requestError instanceof Error ? requestError.message : 'Could not initialize the Fight phase.');
        return;
      }
    } else if (gameState.phase === 'Command' && nextPhase === 'Movement') {
      try {
        const response = await fetch('http://127.0.0.1:8000/api/engine/score-primary', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(gameState),
        });
        if (!response.ok) {
          const errorBody: unknown = await response.json().catch(() => null);
          const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
            ? String(errorBody.detail)
            : `Primary scoring failed with status ${response.status}.`;
          throw new Error(detail);
        }
        updatedState = await response.json() as GameState;
      } catch (requestError) {
        console.error('Failed to score primary objectives', requestError);
        setError(requestError instanceof Error ? requestError.message : 'Could not score primary objectives.');
        return;
      }
    } else {
      updatedState = {
        ...gameState,
        phase: nextPhase,
      };
    }
    setGameState(updatedState);
    setSelectedUnit(null);
    setSelectedWeapon(null);
    setTargetingWarning(null);
    setShowWeaponModal(false);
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
      const response = await fetch('http://127.0.0.1:8000/api/engine/finish-deployment', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(gameState),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Deployment handoff failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const updatedState = await response.json() as GameState;
      setGameState(updatedState);
      setDeploymentUnit(null);
      setTargetingWarning(null);
      setHandoffMessage(updatedState.phase === 'Deployment'
        ? `PLAYER ${updatedState.active_player} DEPLOYMENT`
        : `PLAYER ${updatedState.active_player} COMMAND PHASE`);
    } catch (requestError) {
      console.error('Failed to finish deployment', requestError);
      setError(requestError instanceof Error ? requestError.message : 'Could not finish deployment.');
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
      const response = await fetch('http://127.0.0.1:8000/api/engine/end-turn', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(gameState),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Turn handoff failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const nextState = await response.json() as GameState;
      setGameState(nextState);
      setActiveDoctrine(null);
      setSelectedUnit(null);
      setSelectedWeapon(null);
      setTargetingWarning(null);
      setShowWeaponModal(false);
      setChargeUnit(null);
      setFightUnit(null);
      setChargeResolution(null);
      setMovingUnit(null);
      setAttackingUnit(null);
      setAttackWeapon(null);
      setTargetUnit(null);
      setCombatResult(null);
      setCombatError(null);
      setHandoffMessage(`PLAYER ${nextState.active_player} TURN`);
    } catch (requestError) {
      console.error('Failed to hand off the turn', requestError);
      setError(requestError instanceof Error ? requestError.message : 'Could not hand off the turn.');
    } finally {
      setIsEndingTurn(false);
    }
  }

  async function triggerReanimation() {
    if (!gameState || isTriggeringReanimation) return;

    setIsTriggeringReanimation(true);
    setError(null);
    try {
      const response = await fetch('http://127.0.0.1:8000/api/engine/trigger-reanimation', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(gameState),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Reanimation failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const result = await response.json() as {
        game_state: GameState;
        reanimation_log: ReanimationResult[];
      };
      setGameState(result.game_state);
      setReanimationLog(result.reanimation_log);
    } catch (requestError) {
      console.error('Failed to trigger Reanimation Protocols', requestError);
      setError(requestError instanceof Error ? requestError.message : 'Could not trigger Reanimation Protocols.');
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
    if (activeFactionRuleKey === 'adeptus-astartes') {
      if (!isCommandPhase || selectedDoctrine !== null) return;
      setShowDoctrineModal(true);
      return;
    }
    if (activeFactionRuleKey === 'orks') {
      if (hasUsedWaagh || gameState?.waaagh_active || !gameState || isActivatingArmyRule) return;
      setIsActivatingArmyRule(true);
      setError(null);
      try {
        const response = await fetch('http://127.0.0.1:8000/api/engine/activate-army-rule', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...gameState, army_rule: 'waaagh' }),
        });
        if (!response.ok) {
          const errorBody: unknown = await response.json().catch(() => null);
          const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
            ? String(errorBody.detail)
            : `WAAAGH! activation failed with status ${response.status}.`;
          throw new Error(detail);
        }
        const activatedState = await response.json() as GameState;
        setGameState(activatedState);
        setHasUsedWaagh(true);
        setShowFactionRuleModal(true);
      } catch (requestError) {
        console.error('Failed to activate WAAAGH!', requestError);
        setError(requestError instanceof Error ? requestError.message : 'Could not activate WAAAGH!.');
      } finally {
        setIsActivatingArmyRule(false);
      }
      return;
    }
    setShowFactionRuleModal(true);
  }

  async function selectDoctrine(doctrine: 'Assault' | 'Devastator' | 'Tactical') {
    if (!gameState || isActivatingArmyRule) return;
    setIsActivatingArmyRule(true);
    setError(null);
    try {
      const response = await fetch('http://127.0.0.1:8000/api/engine/activate-army-rule', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...gameState,
          army_rule: 'combat-doctrine',
          doctrine,
        }),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Combat Doctrine activation failed with status ${response.status}.`;
        throw new Error(detail);
      }
      const activatedState = await response.json() as GameState;
      setGameState(activatedState);
      setActiveDoctrine(activatedState.active_doctrine);
      setShowDoctrineModal(false);
    } catch (requestError) {
      console.error('Failed to activate Combat Doctrine', requestError);
      setError(requestError instanceof Error ? requestError.message : 'Could not activate Combat Doctrine.');
    } finally {
      setIsActivatingArmyRule(false);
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
    const movementAllowance = movingUnit.movement + (moveAction.type === 'advance' ? moveAction.bonus : 0);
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

    const enemyUnits = movingUnit.team === 1
      ? gameState.player_2_units
      : gameState.player_1_units;
    const movesThroughEnemyEngagementRange = enemyUnits.some(enemy => {
      if (!enemy.is_deployed || enemy.current_wounds <= 0) return false;
      const startDistance = Math.hypot(movingStartX - enemy.x, movingStartY - enemy.y);
      const destinationDistance = Math.hypot(destinationX - enemy.x, destinationY - enemy.y);
      if (startDistance <= 1) {
        const movingOutward = (
          (movingStartX - enemy.x) * (destinationX - movingStartX)
          + (movingStartY - enemy.y) * (destinationY - movingStartY)
        ) >= 0;
        return destinationDistance <= 1 || !movingOutward;
      }
      return segmentIntersectsCircle(
        movingStartX,
        movingStartY,
        destinationX,
        destinationY,
        enemy.x,
        enemy.y,
        1,
      );
    });
    if (movesThroughEnemyEngagementRange) {
      const message = "Cannot move through an enemy unit's Engagement Range.";
      setTargetingWarning(message);
      window.alert(message);
      return;
    }

    if (moveAction.type === 'fall-back') {
      const isWithinEnemyEngagementRange = enemyUnits.some(enemy =>
        enemy.is_deployed
        && enemy.current_wounds > 0
        && Math.hypot(destinationX - enemy.x, destinationY - enemy.y) <= 1
      );
      if (isWithinEnemyEngagementRange) {
        setTargetingWarning('Fall Back must end more than 1" from every enemy unit.');
        return;
      }
    }

    try {
      const response = await fetch('http://127.0.0.1:8000/api/engine/move-unit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...gameState,
          unit_id: movingUnit.instance_id,
          x: destinationX,
          y: destinationY,
          advance_move: moveAction.type === 'advance',
          fall_back: moveAction.type === 'fall-back',
          movement_bonus: moveAction.bonus,
        }),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Unit movement failed with status ${response.status}.`;
        throw new Error(detail);
      }

      setGameState(await response.json() as GameState);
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

  function embarkPassenger(passengerId: string) {
    if (!gameState || !selectedUnit || selectedUnit.capacity <= 0) return;
    const passenger = units.find(unit => unit.instance_id === passengerId);
    if (!passenger || !nearbyEmbarkCandidates.some(unit => unit.instance_id === passengerId)) return;

    const updatedTransport = {
      ...selectedUnit,
      embarked_units: [...selectedUnit.embarked_units, passenger.instance_id],
    };
    const updatedPassenger = {
      ...passenger,
      is_embarked: true,
      is_deployed: false,
      x: selectedUnit.x,
      y: selectedUnit.y,
    };
    const updateUnits = (teamUnits: BoardUnit[]) => teamUnits.map(unit =>
      unit.instance_id === selectedUnit.instance_id
        ? updatedTransport
        : unit.instance_id === passenger.instance_id
          ? updatedPassenger
          : unit
    );
    setGameState({
      ...gameState,
      player_1_units: updateUnits(gameState.player_1_units),
      player_2_units: updateUnits(gameState.player_2_units),
    });
    setSelectedUnit(updatedTransport);
    setTargetingWarning(null);
    appendCombatLog('Movement', `${passenger.name} embarked aboard ${selectedUnit.name}.`);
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

  function placeDisembarkingPassenger(pointerX: number, pointerY: number) {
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

    const transportMoved = disembarkingTransport.has_moved
      && !disembarkingTransport.remained_stationary;
    const updatedPassenger = {
      ...disembarkingUnit,
      x,
      y,
      is_deployed: true,
      is_embarked: false,
      is_in_reserves: false,
      has_moved: disembarkingUnit.has_moved || transportMoved,
      cannot_charge_this_turn: transportMoved,
    };
    const updatedTransport = {
      ...disembarkingTransport,
      embarked_units: disembarkingTransport.embarked_units.filter(
        passengerId => passengerId !== disembarkingUnit.instance_id,
      ),
    };
    const updateUnits = (teamUnits: BoardUnit[]) => teamUnits.map(unit => {
      if (unit.instance_id === updatedTransport.instance_id) return updatedTransport;
      if (unit.instance_id === updatedPassenger.instance_id) return updatedPassenger;
      return unit;
    });
    setGameState({
      ...gameState,
      player_1_units: updateUnits(gameState.player_1_units),
      player_2_units: updateUnits(gameState.player_2_units),
    });
    if (selectedUnit?.instance_id === updatedTransport.instance_id) {
      setSelectedUnit(updatedTransport);
    }
    setTargetingWarning(null);
    appendCombatLog(
      'Movement',
      `${updatedPassenger.name} disembarked from ${updatedTransport.name}`
        + (transportMoved ? ' and cannot charge this turn.' : '.'),
    );
    const remaining = disembarkQueue.slice(1);
    setDisembarkQueue(remaining);
    if (remaining.length === 0) setDisembarkTransportId(null);
  }

  function getBoardPointerPosition(
    board: HTMLDivElement,
    clientX: number,
    clientY: number,
  ) {
    const bounds = board.getBoundingClientRect();
    const offsetParent = board.offsetParent;
    if (!(offsetParent instanceof HTMLElement)) {
      throw new Error('Battlefield board has no camera viewport offset parent.');
    }

    const parentBounds = offsetParent.getBoundingClientRect();
    const boardLayoutLeft = parentBounds.left
      + offsetParent.clientLeft
      + board.offsetLeft
      - offsetParent.scrollLeft;
    const boardLayoutTop = parentBounds.top
      + offsetParent.clientTop
      + board.offsetTop
      - offsetParent.scrollTop;
    const styles = window.getComputedStyle(board);
    const transform = new DOMMatrixReadOnly(styles.transform);
    const [originX, originY] = styles.transformOrigin
      .split(' ')
      .map(value => Number.parseFloat(value));
    const projectedX = clientX - bounds.left + (bounds.left - boardLayoutLeft) - originX;
    const projectedY = clientY - bounds.top + (bounds.top - boardLayoutTop) - originY;
    const [a, b, c, d, e, f, g, h, i] = [
      transform.m11, transform.m21, transform.m41,
      transform.m12, transform.m22, transform.m42,
      transform.m14, transform.m24, transform.m44,
    ];
    const determinant = a * (e * i - f * h)
      - b * (d * i - f * g)
      + c * (d * h - e * g);
    if (Math.abs(determinant) < Number.EPSILON) {
      throw new Error('Battlefield camera transform is not invertible.');
    }

    const inverse = [
      (e * i - f * h) / determinant,
      (c * h - b * i) / determinant,
      (b * f - c * e) / determinant,
      (f * g - d * i) / determinant,
      (a * i - c * g) / determinant,
      (c * d - a * f) / determinant,
      (d * h - e * g) / determinant,
      (b * g - a * h) / determinant,
      (a * e - b * d) / determinant,
    ];
    const localX = inverse[0] * projectedX + inverse[1] * projectedY + inverse[2];
    const localY = inverse[3] * projectedX + inverse[4] * projectedY + inverse[5];
    const localW = inverse[6] * projectedX + inverse[7] * projectedY + inverse[8];
    const borderLeft = Number.parseFloat(styles.borderLeftWidth);
    const borderTop = Number.parseFloat(styles.borderTopWidth);

    return {
      x: localX / localW + originX - borderLeft,
      y: localY / localW + originY - borderTop,
    };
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
      ...gameState,
      unit_id: unit.instance_id,
      x: left / BOARD_PIXELS_PER_INCH,
      y: top / BOARD_PIXELS_PER_INCH,
    };
    console.log(
      `[Deployment] sending placement | unit=${unit.instance_id} | center=${pointerX},${pointerY} | coordinates=${deploymentPayload.x},${deploymentPayload.y}`,
    );
    try {
      const response = await fetch('http://127.0.0.1:8000/api/engine/deploy-unit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(deploymentPayload),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Unit deployment failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const updatedGameState = await response.json() as GameState;
      const updatedUnits = unit.team === 1
        ? updatedGameState.player_1_units
        : updatedGameState.player_2_units;
      const deployedUnit = updatedUnits.find(
        updatedUnit => updatedUnit.instance_id === unit.instance_id,
      );
      setGameState(updatedGameState);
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
        setError(requestError instanceof Error ? requestError.message : 'Could not deploy the unit.');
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
      placeDisembarkingPassenger(x, y);
      return;
    }
    if (fightMovePhase && fightMoveUnit) {
      void moveFightUnitToPosition(x, y);
      return;
    }
    if (movingUnit) void moveUnitToPosition(x, y);
  }

  async function completeFightActivation(state: GameState, unitId: string) {
    const response = await fetch('http://127.0.0.1:8000/api/engine/fight-activation', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...state, unit_id: unitId }),
    });
    if (!response.ok) {
      const errorBody: unknown = await response.json().catch(() => null);
      const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
        ? String(errorBody.detail)
        : `Fight activation failed with status ${response.status}.`;
      throw new Error(detail);
    }
    const completedState = await response.json() as GameState;
    setGameState(completedState);
    setFightMovePhase(null);
    setFightMoveUnit(null);
    setFightUnit(null);
    setAttackingUnit(null);
    setAttackWeapon(null);
    setFightPileInUnitIds(current => {
      const next = new Set(current);
      next.delete(unitId);
      return next;
    });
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
      const response = await fetch('http://127.0.0.1:8000/api/engine/fight-move', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...gameState,
          unit_id: fightMoveUnit.instance_id,
          x: destinationX,
          y: destinationY,
          move_type: fightMovePhase,
        }),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Fight move failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const movedState = await response.json() as GameState;
      const movedUnit = [...movedState.player_1_units, ...movedState.player_2_units]
        .find(unit => unit.instance_id === fightMoveUnit.instance_id);
      if (!movedUnit) throw new Error('The moved unit was missing from the updated game state.');
      setTargetingWarning(null);
      if (fightMovePhase === 'pile-in') {
        setGameState(movedState);
        setFightUnit(movedUnit);
        setAttackingUnit(movedUnit);
        setFightPileInUnitIds(current => new Set(current).add(movedUnit.instance_id));
        setFightMoveUnit(null);
        setFightMovePhase(null);
        return;
      }

      await completeFightActivation(movedState, movedUnit.instance_id);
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
      setFightUnit(fightMoveUnit);
      setFightPileInUnitIds(current => new Set(current).add(fightMoveUnit.instance_id));
      setFightMoveUnit(null);
      setFightMovePhase(null);
      return;
    }
    try {
      await completeFightActivation(gameState, fightMoveUnit.instance_id);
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
      const isAttachedLeaderProtected = isRangedTargeting
        && unit.is_attached_leader
        && units.some(
          bodyguard => bodyguard.instance_id === unit.attached_to
            && bodyguard.current_wounds > 0,
        );
      if (isAttachedLeaderProtected) {
        setTargetingWarning('Cannot target an attached Character while their Bodyguard unit is alive');
        return;
      }

      const distanceInches = Math.hypot(unit.x - targetingUnit.x, unit.y - targetingUnit.y);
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
          ? gameState.fight_available_unit_ids.includes(unit.instance_id)
            && unit.team === gameState.fight_active_player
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

  function handleDeploymentDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    const transferredUnitId = event.dataTransfer.getData('text/plain');
    const unitId = transferredUnitId || deploymentUnit?.instance_id || '';
    console.log(
      `[Deployment] board drop handler | phase=${gameState?.phase ?? 'unknown'} | transferId=${transferredUnitId || 'empty'} | fallbackId=${deploymentUnit?.instance_id ?? 'none'} | resolvedId=${unitId || 'none'}`,
    );
    if (!gameState) return;
    const activeUnits = gameState.active_player === 1
      ? gameState.player_1_units
      : gameState.player_2_units;
    const unit = activeUnits.find(candidate =>
      candidate.instance_id === unitId && !candidate.is_deployed
    ) ?? activeUnits.find(candidate =>
      candidate.instance_id === deploymentUnit?.instance_id && !candidate.is_deployed
    );
    if (!unit) return;
    selectDeploymentUnit(unit);

    const pointer = getBoardPointerPosition(
      event.currentTarget,
      event.clientX,
      event.clientY,
    );
    void deployUnitAtPosition(unit, pointer.x, pointer.y);
  }

  async function resolveChargeAgainst(
    target: BoardUnit,
    overwatchDecision: 'pending' | 'yes' | 'no' = 'pending',
  ) {
    if (!chargeUnit || !gameState || isResolvingCharge) return;

    const distance = Math.hypot(target.x - chargeUnit.x, target.y - chargeUnit.y);
    setIsResolvingCharge(true);
    setTargetingWarning(null);
    setError(null);
    try {
      const response = await fetch('http://127.0.0.1:8000/api/engine/charge', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...gameState,
          attacker_id: chargeUnit.instance_id,
          attacker_name: chargeUnit.name,
          target_id: target.instance_id,
          target_name: target.name,
          distance,
          overwatch_decision: overwatchDecision,
        }),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Charge resolution failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const result = await response.json() as {
        overwatch_prompt: boolean;
        overwatch_result?: CombatResult | null;
        charge_result?: ChargeResult | null;
        heroic_intervention_candidates?: HeroicInterventionCandidate[];
        game_state?: GameState;
      };
      if (result.overwatch_prompt) {
        setOverwatchPrompt({ target, distance });
        return;
      }

      if (!result.game_state) {
        throw new Error('Charge response did not include the resolved game state.');
      }

      setGameState(result.game_state);
      setOverwatchPrompt(null);
      if (result.overwatch_result && !result.charge_result) {
        showCombatVisuals(result.overwatch_result, target, chargeUnit);
        const damageApplied = Math.min(
          chargeUnit.current_wounds,
          result.overwatch_result.damage,
        );
        if (damageApplied > 0) {
          setDamageEffect({
            id: ++combatVisualIdRef.current,
            x: chargeUnit.x,
            y: chargeUnit.y,
            amount: damageApplied,
            unitName: chargeUnit.name,
            team: chargeUnit.team,
            died: result.game_state.player_1_units
              .concat(result.game_state.player_2_units)
              .every(unit => unit.instance_id !== chargeUnit.instance_id),
          });
        }
        appendCombatLog(
          'Shooting',
          `${target.name} fired Overwatch at ${chargeUnit.name}. `
            + `${result.overwatch_result.hits} Hits, ${result.overwatch_result.wounds} Wounds, `
            + `${result.overwatch_result.failed_saves} Failed Saves. `
            + `${result.overwatch_result.damage} damage dealt.`,
        );
        if (result.overwatch_result.damage > 0) {
          appendCombatLog(
            'Damage',
            `${chargeUnit.name} took ${result.overwatch_result.damage} damage from Overwatch.`,
          );
        }
        setOverwatchReport({
          shooter_name: target.name,
          charging_name: chargeUnit.name,
          result: result.overwatch_result,
          target,
          chargingUnitDestroyed: !result.game_state.player_1_units
            .concat(result.game_state.player_2_units)
            .some(unit => unit.instance_id === chargeUnit.instance_id && unit.current_wounds > 0),
        });
        return;
      }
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
            + `${distance.toFixed(1)}" required).`
          : `${chargeUnit.name} could not complete its charge against ${target.name} after Overwatch destroyed it.`,
      );
      setChargeUnit(null);
    } catch (requestError) {
      console.error('Failed to resolve charge', requestError);
      setError(requestError instanceof Error ? requestError.message : 'Could not resolve the charge.');
    } finally {
      setIsResolvingCharge(false);
    }
  }

  async function resolveHeroicIntervention(character: HeroicInterventionCandidate) {
    if (!chargeResolution || !gameState || isResolvingHeroicIntervention) return;

    setIsResolvingHeroicIntervention(true);
    setError(null);
    try {
      const response = await fetch(
        'http://127.0.0.1:8000/api/engine/heroic-intervention',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            ...gameState,
            charged_unit_id: chargeResolution.target_id,
            charging_unit_id: chargeResolution.attacker_id,
            character_id: character.instance_id,
          }),
        },
      );
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Heroic Intervention failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const updatedState = await response.json() as GameState;
      setGameState(updatedState);
      setChargeResolution(null);
      appendCombatLog(
        'Charge',
        `${character.name} used Heroic Intervention and moved into Engagement Range of ${chargeResolution.attacker_name}.`,
      );
    } catch (requestError) {
      console.error('Failed to resolve Heroic Intervention', requestError);
      setError(
        requestError instanceof Error
          ? requestError.message
          : 'Could not resolve Heroic Intervention.',
      );
    } finally {
      setIsResolvingHeroicIntervention(false);
    }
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
    if (fightPileInUnitIds.has(unit.instance_id)) {
      setFightUnit(unit);
      setFightMoveUnit(null);
      setFightMovePhase(null);
    } else {
      setFightUnit(null);
      setFightMoveUnit(unit);
      setFightMovePhase('pile-in');
    }
    setSelectedUnit(null);
  }

  async function rollDice() {
    if (!gameState || !attackingUnit || !targetUnit || !attackWeapon) return;

    const attachedLeader = [...gameState.player_1_units, ...gameState.player_2_units].find(
      unit => unit.is_attached_leader
        && unit.attached_to === attackingUnit.instance_id
        && unit.current_wounds > 0,
    );
    setCombatError(null);
    setIsRolling(true);
    try {
      const response = await fetch('http://127.0.0.1:8000/api/engine/shoot', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          attacker_id: attackingUnit.instance_id,
          attacker_name: attackingUnit.name,
          attacker_model_count: attackingUnit.model_count,
          attacker_leader_name: attachedLeader?.name ?? null,
          attacker_leader_keywords: attachedLeader?.keywords ?? [],
          attacker_has_attached_character: Boolean(
            attachedLeader?.keywords.some(keyword => keyword.toUpperCase() === 'CHARACTER'),
          ),
          attacker_detachment_id: attackingUnit.team === 1
            ? gameState.player_1_detachment_id
            : gameState.player_2_detachment_id,
          attacker_keywords: attackingUnit.keywords,
          attacker_enhancement: attackingUnit.enhancement,
          attacker_attacks_bonus: attackingUnit.attacks_bonus,
          attacker_has_advanced: attackingUnit.has_advanced,
          waaagh_active: gameState.waaagh_active,
          active_doctrine: gameState.active_doctrine,
          target_id: targetUnit.instance_id,
          target_name: targetUnit.name,
          target_is_attached_leader: targetUnit.is_attached_leader,
          target_bodyguard_alive: (
            targetUnit.is_attached_leader
            && gameState.player_1_units.concat(gameState.player_2_units).some(
              unit => unit.instance_id === targetUnit.attached_to && unit.current_wounds > 0,
            )
          ) || gameState.player_1_units.concat(gameState.player_2_units).some(unit =>
            unit.team === targetUnit.team
            && unit.instance_id !== targetUnit.instance_id
            && unit.current_wounds > 0
            && unit.is_deployed
            && !unit.keywords.some(keyword => keyword.toUpperCase() === 'CHARACTER')
            && Math.hypot(
              (unit.x - targetUnit.x) * BOARD_PIXELS_PER_INCH,
              (unit.y - targetUnit.y) * BOARD_PIXELS_PER_INCH,
            ) <= 30
          ),
          target_toughness: targetUnit.toughness,
          target_save: targetUnit.save,
          target_current_wounds: targetUnit.current_wounds,
          target_max_wounds: targetUnit.max_wounds,
          target_model_count: targetUnit.model_count,
          target_wounds_per_model: targetUnit.wounds_per_model,
          target_invulnerable_save: targetUnit.invulnerable_save,
          target_feel_no_pain: targetUnit.feel_no_pain,
          target_keywords: targetUnit.keywords,
          target_enhancement: targetUnit.enhancement,
          attacker_x: attackingUnit.x,
          attacker_y: attackingUnit.y,
          target_x: targetUnit.x,
          target_y: targetUnit.y,
          target_has_character_keyword: targetUnit.keywords.some(
            keyword => keyword.toUpperCase() === 'CHARACTER',
          ),
          terrain: gameState.terrain,
          weapon: attackWeapon,
        }),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Shooting resolution failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const result = await response.json() as CombatResult;
      showCombatVisuals(result, attackingUnit, targetUnit);
      const isMelee = String(attackWeapon.range).toLowerCase() === 'melee';
      appendCombatLog(
        isMelee ? 'Fight' : 'Shooting',
        result.mortal_wounds > 0
          ? `${attackingUnit.name} inflicted ${result.mortal_wounds} Mortal Wounds on ${targetUnit.name}; `
            + `${result.damage} damage remained after Feel No Pain.`
          : `${attackingUnit.name} ${isMelee ? 'fought' : 'shot'} ${targetUnit.name}. `
            + `${result.hits} Hits, ${result.wounds} Wounds, ${result.failed_saves} Failed Saves. `
            + `${result.damage} damage dealt.`,
      );
      setCombatResult(result);
      setCombatStep(
        result.hit_rolls.length === 0 && result.mortal_wounds > 0 ? 'mortal' : 'hit',
      );
      setCombatRerollsUsed({ hit: false, wound: false, save: false });
    } catch (requestError) {
      console.error('Failed to resolve shooting attack', requestError);
      setCombatError(requestError instanceof Error ? requestError.message : 'Could not resolve the shooting attack.');
    } finally {
      setIsRolling(false);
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
    if (!results.some(result => !result)) return;

    setCombatError(null);
    setIsRerollingDice(true);
    try {
      const response = await fetch('http://127.0.0.1:8000/api/engine/combat-reroll', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          stage: step,
          rerolling_player: rerollingPlayer,
          player_1_cp: gameState.player_1_cp,
          player_2_cp: gameState.player_2_cp,
          attack_rolls: combatResult.attack_rolls,
          hit_rolls: combatResult.hit_rolls,
          hit_results: combatResult.hit_results,
          hit_target: combatResult.hit_target,
          wound_rolls: combatResult.wound_rolls,
          wound_results: combatResult.wound_results,
          wound_target: combatResult.wound_target,
          save_rolls: combatResult.save_rolls,
          save_results: combatResult.save_results,
          save_target: combatResult.save_target,
          damage_per_wound: combatResult.damage_per_wound,
          damage_characteristic: combatResult.damage_characteristic,
          damage_rolls: combatResult.damage_rolls,
          damage_values: combatResult.damage_values,
          target_current_wounds: targetUnit.current_wounds,
          target_model_count: targetUnit.model_count,
          target_wounds_per_model: targetUnit.wounds_per_model,
          target_feel_no_pain: targetUnit.feel_no_pain,
          lethal_wounds: combatResult.lethal_wounds,
          mortal_wounds: combatResult.mortal_wounds,
          mortal_damage: combatResult.mortal_damage,
          mortal_wound_dice: combatResult.mortal_wound_dice,
          fnp_rolls: combatResult.fnp_rolls,
          fnp_results: combatResult.fnp_results,
          weapon_keywords: attackWeapon?.keywords ?? [],
          modifiers: combatResult.modifiers,
          attacker_name: attackingUnit.name,
          target_name: targetUnit.name,
        }),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Combat re-roll failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const rerolledResult = await response.json() as CombatResult & {
        player_1_cp: number;
        player_2_cp: number;
      };
      showCombatVisuals(rerolledResult, attackingUnit, targetUnit);
      setCombatResult(rerolledResult);
      setCombatRerollsUsed(current => ({ ...current, [step]: true }));
      setGameState(current => current
        ? {
          ...current,
          player_1_cp: rerolledResult.player_1_cp,
          player_2_cp: rerolledResult.player_2_cp,
        }
        : current);
      setStratagemToast('Command Re-roll used!');
    } catch (requestError) {
      console.error(`Failed to re-roll ${step} dice`, requestError);
      setCombatError(requestError instanceof Error ? requestError.message : 'Could not re-roll the combat dice.');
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
      const response = await fetch('http://127.0.0.1:8000/api/engine/grenade', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...gameState,
          attacker_id: attacker.instance_id,
          target_id: target.instance_id,
        }),
      });
      if (!response.ok) {
        const errorBody: unknown = await response.json().catch(() => null);
        const detail = typeof errorBody === 'object' && errorBody !== null && 'detail' in errorBody
          ? String(errorBody.detail)
          : `Grenade resolution failed with status ${response.status}.`;
        throw new Error(detail);
      }

      const result = await response.json() as {
        game_state: GameState;
        grenade_result: GrenadeResult;
      };
      setGameState(result.game_state);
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
          + `${result.grenade_result.rolls.length} rolls (${result.grenade_result.rolls.join(', ') || 'none'}), `
          + `${result.grenade_result.mortal_wounds} Mortal Wounds, `
          + `${result.grenade_result.damage} damage after Feel No Pain.`,
      );
      setStratagemToast(
        `Grenades inflicted ${result.grenade_result.mortal_wounds} Mortal Wounds `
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

  async function applyDamage() {
    if (!combatResult || !targetUnit || !gameState || combatStep === 'resolve') return;

    setCombatStep('resolve');
    const damageApplied = Math.min(targetUnit.current_wounds, combatResult.damage);
    const remainingWounds = Math.max(0, targetUnit.current_wounds - damageApplied);
    if (damageApplied > 0) {
      setDamageEffect({
        id: ++combatVisualIdRef.current,
        x: targetUnit.x,
        y: targetUnit.y,
        amount: damageApplied,
        unitName: targetUnit.name,
        team: targetUnit.team,
        died: remainingWounds === 0,
      });
    }
    if (damageApplied > 0) {
      appendCombatLog(
        'Damage',
        `${targetUnit.name} took ${damageApplied} damage from ${attackingUnit?.name ?? 'an attack'}`
          + (remainingWounds === 0
            ? ' and was destroyed.'
            : `; ${remainingWounds} wound(s) remain.`),
      );
    }
    const updateUnits = (units: BoardUnit[]) => units
      .map(unit => {
        if (unit.instance_id !== targetUnit.instance_id) return unit;
        if (remainingWounds <= 0) return null;
        return {
          ...unit,
          current_wounds: remainingWounds,
          model_count: Math.ceil(remainingWounds / Math.max(1, unit.wounds_per_model)),
        };
      })
      .filter((unit): unit is BoardUnit => unit !== null);
    const updatedState: GameState = {
      ...gameState,
      player_1_units: updateUnits(gameState.player_1_units),
      player_2_units: updateUnits(gameState.player_2_units),
    };

    if (String(attackWeapon?.range).toLowerCase() === 'melee' && attackingUnit) {
      const updatedAttacker = [...updatedState.player_1_units, ...updatedState.player_2_units]
        .find(unit => unit.instance_id === attackingUnit.instance_id);
      if (updatedAttacker) {
        setFightMoveUnit(updatedAttacker);
        setFightMovePhase('consolidation');
      }
      setFightUnit(null);
      setGameState(updatedState);
    } else {
      setGameState(updatedState);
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
    <main className="game-board-screen">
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
          <span aria-hidden="true">▦</span> BATTLEFIELD GRID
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
        {loading && <p>INITIALIZING BATTLEFIELD DATA...</p>}
        {error && <p role="alert">COGITATOR ERROR: {error}</p>}
      </div>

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
              Confirm the mission, deployment map, and two secondary objectives before deployment.
            </p>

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
                  <h3 id="game-missions-heading">MISSION FILES</h3>
                  {missions.map(mission => (
                    <button
                      type="button"
                      key={mission.id}
                      className={`game-briefing-file${selectedMission === mission.name ? ' selected' : ''}${viewedBriefingItem.type === 'mission' && viewedBriefingItem.id === mission.id ? ' viewing' : ''}`}
                      aria-pressed={selectedMission === mission.name}
                      onClick={() => {
                        setSelectedMission(mission.name);
                        setViewedBriefingItem({ type: 'mission', id: mission.id });
                      }}
                    >
                      <span className="game-briefing-file-icon" aria-hidden="true">▤</span>
                      <span>{mission.name}</span>
                      {selectedMission === mission.name && <span className="game-briefing-file-check" aria-label="Selected">✓</span>}
                    </button>
                  ))}
                </section>

                <section className="game-briefing-file-section" aria-labelledby="game-secondaries-heading">
                  <h3 id="game-secondaries-heading">SECONDARY FILES <span>SELECT 2</span></h3>
                  {secondaries.map(secondary => {
                    const isSelected = selectedSecondaries.includes(secondary.name);
                    const isAtSelectionLimit = !isSelected && selectedSecondaries.length >= 2;
                    return (
                      <button
                        type="button"
                        key={secondary.id}
                        className={`game-briefing-file${isSelected ? ' selected' : ''}${viewedBriefingItem.type === 'secondary' && viewedBriefingItem.id === secondary.id ? ' viewing' : ''}`}
                        aria-pressed={isSelected}
                        disabled={isAtSelectionLimit}
                        onClick={() => {
                          toggleSecondary(secondary.name);
                          setViewedBriefingItem({ type: 'secondary', id: secondary.id });
                        }}
                      >
                        <span className="game-briefing-file-icon" aria-hidden="true">
                          {isSelected ? '☑' : '□'}
                        </span>
                        <span>{secondary.name}</span>
                        {isSelected && <span className="game-briefing-file-check" aria-label="Selected">✓</span>}
                      </button>
                    );
                  })}
                </section>
              </div>

              <aside className="game-briefing-details" aria-live="polite" aria-label="Mission and objective details">
                <span className="game-inspector-kicker">
                  {viewedMission ? 'MISSION DOSSIER' : 'SECONDARY DOSSIER'}
                </span>
                <h3>{viewedItem.name}</h3>
                <p>{viewedItem.desc}</p>
                {viewedMission && selectedMission === viewedMission.name && (
                  <span className="game-briefing-selected-note">MISSION SELECTED</span>
                )}
                {viewedSecondary && selectedSecondaries.includes(viewedSecondary.name) && (
                  <span className="game-briefing-selected-note">OBJECTIVE SELECTED</span>
                )}
              </aside>
            </div>

            <button
              type="button"
              className="game-begin-deployment"
              disabled={selectedSecondaries.length !== 2 || !missionData || isStartingDeployment}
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
                <p>Each player rolls a D6. The higher roll decides who takes the first deployment and who attacks second.</p>
                <button type="button" className="game-begin-deployment" onClick={() => setRollOffState({ p1: Math.floor(Math.random() * 6) + 1, p2: Math.floor(Math.random() * 6) + 1, winner: null })}>ROLL D6</button>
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
                <p>{rollOffState.p1 === rollOffState.p2 ? 'Tie! Re-roll the dice.' : `Player ${rollOffState.p1 > rollOffState.p2 ? 1 : 2} wins the roll-off.`}</p>
                {rollOffState.p1 !== rollOffState.p2 && (
                  <div className="game-turn-controls">
                    <button type="button" className="game-begin-deployment" onClick={() => {
                      const winner = rollOffState.p1 > rollOffState.p2 ? 1 : 2;
                      const loser = 3 - winner;
                      const attackerId = winner;
                      const defenderId = loser;
                      const nextState = {
                        ...gameState,
                        attacker_id: attackerId,
                        defender_id: defenderId,
                        active_player: attackerId === 2 ? 2 : 1,
                      };
                      setGameState(nextState);
                      setShowRollOffModal(false);
                      setRollOffState(null);
                    }}>Player {rollOffState.p1 > rollOffState.p2 ? 1 : 2} chooses ATTACKER</button>
                    <button type="button" className="game-next-phase" onClick={() => {
                      const winner = rollOffState.p1 > rollOffState.p2 ? 1 : 2;
                      const loser = 3 - winner;
                      const attackerId = loser;
                      const defenderId = winner;
                      const nextState = {
                        ...gameState,
                        attacker_id: attackerId,
                        defender_id: defenderId,
                        active_player: attackerId === 2 ? 2 : 1,
                      };
                      setGameState(nextState);
                      setShowRollOffModal(false);
                      setRollOffState(null);
                    }}>Player {rollOffState.p1 > rollOffState.p2 ? 1 : 2} chooses DEFENDER</button>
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
                      STRATAGEMS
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
            </div>
            <div className={`game-active-player ${actionPlayer === 1 ? 'player-one-active' : 'player-two-active'}`}>
              {gameState.phase === 'Fight'
                ? fightQueueEmpty
                  ? 'NO FIGHT ACTIVATIONS REMAIN'
                  : `PLAYER ${actionPlayer}: SELECT A UNIT TO FIGHT`
                : `PLAYER ${actionPlayer}: ${getFactionDisplayName(
                  actionPlayer === 1
                    ? playerRoster?.faction_id ?? demoRoster1.faction_id
                    : PRESET_ORK_ROSTER.faction_id
                )} ACTIVE`}
            </div>
            <div className="game-active-cp" aria-label={`${getActivePlayerCP(gameState)} command points`}>
              CP: {getActivePlayerCP(gameState)}
            </div>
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
                      || selectedUnit?.instance_id === unit.instance_id;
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
                          if (canDeploy) {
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
                        <strong>{unit.name}</strong>
                        <span className={`game-roster-unit-status ${unit.team === 2 ? 'enemy' : ''}`}>
                          {status} · {unit.model_count} MODELS
                        </span>
                        <span>{unit.current_wounds} / {unit.max_wounds} WOUNDS</span>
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
            ref={cameraViewportRef}
            className={`battlefield-scroll battlefield-camera-viewport${isDragging ? ' is-camera-dragging' : ''}${is3D ? ' is-3d-preview' : ''}`}
            aria-label="Battlefield camera. Drag to pan, use the mouse wheel to zoom."
            onMouseDown={is3D ? undefined : handleCameraMouseDown}
            onMouseMove={is3D ? undefined : handleCameraMouseMove}
          >
            <div className="battlefield-camera-controls" aria-label="Battlefield zoom controls">
              {is3D ? (
                <span className="battlefield-3d-status">3D ORBIT VIEW</span>
              ) : (
                <>
                  <button
                    type="button"
                    aria-label="Zoom out"
                    title="Zoom out"
                    disabled={zoom <= 0.5}
                    onClick={() => setZoom(currentZoom => Math.max(0.5, Math.round((currentZoom - 0.1) * 10) / 10))}
                  >
                    −
                  </button>
                  <output aria-live="polite">{Math.round(zoom * 100)}%</output>
                  <button
                    type="button"
                    aria-label="Zoom in"
                    title="Zoom in"
                    disabled={zoom >= 2}
                    onClick={() => setZoom(currentZoom => Math.min(2, Math.round((currentZoom + 0.1) * 10) / 10))}
                  >
                    +
                  </button>
                  <button
                    type="button"
                    aria-label="Reset battlefield camera"
                    title="Reset camera"
                    onClick={() => {
                      setZoom(1);
                      setPan({ x: 0, y: 0 });
                    }}
                  >
                    RESET
                  </button>
                </>
              )}
              <button
                type="button"
                aria-label={is3D ? 'Return to 2D battlefield' : 'Show 3D battlefield'}
                aria-pressed={is3D}
                title={is3D ? 'Return to 2D battlefield' : 'Show 3D battlefield'}
                onClick={() => setIs3D(current => !current)}
              >
                {is3D ? '2D BOARD' : '3D PREVIEW'}
              </button>
              {fightMovePhase && fightMoveUnit && (
                <button type="button" onClick={() => void skipFightMove()}>
                  SKIP {fightMovePhase === 'pile-in' ? 'PILE-IN' : 'CONSOLIDATION'}
                </button>
              )}
            </div>
            {is3D ? (
              <GameBoard3DErrorBoundary onExit={() => setIs3D(false)}>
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
                      ? movingUnit.movement + (moveAction.type === 'advance' ? moveAction.bonus : 0)
                      : gameState.phase === 'Movement' && selectedUnit
                        ? selectedUnit.movement + (moveAction.type === 'advance' ? moveAction.bonus : 0)
                        : null}
                    selectedWeapon={selectedWeapon}
                    targetingUnit={targetingUnit}
                    activePlayer={gameState.active_player}
                    fightActivePlayer={gameState.fight_active_player}
                    isCharging={isChargeTargeting}
                    chargingUnit={chargeUnit}
                    targetingTeam={targetingUnit?.team ?? null}
                    isTargeting={isTargeting}
                    onUnitClick={handleUnitClick}
                    onTargetSelect={handleUnitClick}
                    onChargeTarget={handleChargeTarget}
                    onBoardClick={handleBoardClick}
                  />
                </Suspense>
              </GameBoard3DErrorBoundary>
            ) : <div
              id="sim-battlefield"
              className={`battlefield-grid${movingUnit ? ' movement-mode' : ''}${deploymentUnit ? ` deployment-mode player-${deploymentUnit.team}-deploying` : ''}`}
              style={{
                position: 'relative',
                width: `${BOARD_WIDTH}px`,
                height: `${BOARD_HEIGHT}px`,
                transformOrigin: 'center center',
                transform: `scale(${zoom}) translate(${pan.x}px, ${pan.y}px) perspective(1200px) rotateX(20deg)`,
              }}
              aria-label="Battlefield board"
              onMouseMove={event => {
                const board = event.currentTarget;
                setMousePos(getBoardPointerPosition(board, event.clientX, event.clientY));
              }}
              onDragOver={event => event.preventDefault()}
              onDrop={handleDeploymentDrop}
              onClick={event => {
                if (didPanRef.current) {
                  didPanRef.current = false;
                  return;
                }
                if (movingUnit) {
                  console.log(
                    `[Movement] board onClick fired | unit=${movingUnit.instance_id} | target=${event.target instanceof Element ? event.target.className : 'board'} | client=${event.clientX},${event.clientY}`,
                  );
                }
                if (gameState.phase === 'Deployment') {
                  console.log(
                    `[Deployment] board onClick fired | selected=${deploymentUnit?.instance_id ?? 'none'} | client=${event.clientX},${event.clientY}`,
                  );
                }
                if (
                  deploymentUnit
                  && !isReservePlacement
                  && event.target instanceof Element
                  && event.target.closest('.battlefield-token')
                ) return;
                if (
                  movingUnit
                  && event.target instanceof Element
                  && event.target.closest('.battlefield-token')?.getAttribute('data-unit-id') === movingUnit.instance_id
                ) return;
                const pointer = getBoardPointerPosition(
                  event.currentTarget,
                  event.clientX,
                  event.clientY,
                );
                handleBoardClick(pointer.x, pointer.y);
              }}
            >
            {isSelectedInfiltrator && deploymentUnit && !isReservePlacement ? (
              <>
                <div className="infiltrator-deployment-area" aria-hidden="true" />
                <div
                  className="infiltrator-exclusion-zone"
                  style={{
                    left: (deploymentUnit.team === 1
                      ? gameState.player_2_zone
                      : gameState.player_1_zone
                    ).x - 90,
                    top: (deploymentUnit.team === 1
                      ? gameState.player_2_zone
                      : gameState.player_1_zone
                    ).y - 90,
                    width: (deploymentUnit.team === 1
                      ? gameState.player_2_zone
                      : gameState.player_1_zone
                    ).width + 180,
                    height: (deploymentUnit.team === 1
                      ? gameState.player_2_zone
                      : gameState.player_1_zone
                    ).height + 180,
                  }}
                  aria-label="Infiltrators cannot deploy within 9 inches of the enemy deployment zone"
                />
              </>
            ) : !isReservePlacement ? (
              <>
                <div
                  className={`battlefield-deployment-zone player-one-deployment-zone${deploymentUnit?.team === 1 ? ' active' : ''}`}
                  style={{
                    left: gameState.player_1_zone.x,
                    top: gameState.player_1_zone.y,
                    width: gameState.player_1_zone.width,
                    height: gameState.player_1_zone.height,
                  }}
                  aria-hidden="true"
                />
                <div
                  className={`battlefield-deployment-zone player-two-deployment-zone${deploymentUnit?.team === 2 ? ' active' : ''}`}
                  style={{
                    left: gameState.player_2_zone.x,
                    top: gameState.player_2_zone.y,
                    width: gameState.player_2_zone.width,
                    height: gameState.player_2_zone.height,
                  }}
                  aria-hidden="true"
                />
              </>
            ) : null}
            {!isReservePlacement && (
              <>
                <span
                  className="battlefield-zone-label player-one-zone"
                  style={{
                    left: gameState.player_1_zone.x + gameState.player_1_zone.width / 2,
                    top: gameState.player_1_zone.y + 8,
                    bottom: 'auto',
                  }}
                >
                  PLAYER 1 DEPLOYMENT ZONE
                </span>
                <span
                  className="battlefield-zone-label player-two-zone"
                  style={{
                    left: gameState.player_2_zone.x + gameState.player_2_zone.width / 2,
                    top: gameState.player_2_zone.y + 8,
                    bottom: 'auto',
                  }}
                >
                  PLAYER 2 DEPLOYMENT ZONE
                </span>
              </>
            )}
            <span className="battlefield-no-mans-land-label">NO MAN'S LAND</span>
            <div className={`battlefield-centerline${gameState.deployment_map === 'Hammer and Anvil' ? ' vertical' : ''}${gameState.deployment_map === 'Search and Destroy' ? ' diagonal' : ''}`} />
              {isTargeting && targetingUnit && targetingRangePixels !== null && (
                <div
                  className="battlefield-range-circle"
                  style={{
                    left: targetingUnit.x * BOARD_PIXELS_PER_INCH
                      + UNIT_CENTER_OFFSET_PIXELS - targetingRangePixels,
                    top: targetingUnit.y * BOARD_PIXELS_PER_INCH
                      + UNIT_CENTER_OFFSET_PIXELS - targetingRangePixels,
                    width: targetingRangePixels * 2,
                    height: targetingRangePixels * 2,
                  }}
                  aria-hidden="true"
                />
              )}
              {movingUnit && (() => {
                const unitX = movingUnit.x * BOARD_PIXELS_PER_INCH
                  + UNIT_CENTER_OFFSET_PIXELS;
                const unitY = movingUnit.y * BOARD_PIXELS_PER_INCH
                  + UNIT_CENTER_OFFSET_PIXELS;
                const distance = Math.hypot(mousePos.x - unitX, mousePos.y - unitY)
                  / BOARD_PIXELS_PER_INCH;
                const movementAllowance = movingUnit.movement
                  + (moveAction.type === 'advance' ? moveAction.bonus : 0);
                const lineColor = distance > movementAllowance ? '#ff4d4d' : '#00ffcc';
                const label = `${distance.toFixed(1)}"`;
                const labelX = (unitX + mousePos.x) / 2;
                const labelY = (unitY + mousePos.y) / 2;
                const labelWidth = label.length * 9 + 12;

                return (
                  <svg
                    aria-hidden="true"
                    viewBox={`0 0 ${BOARD_WIDTH} ${BOARD_HEIGHT}`}
                    style={{
                      position: 'absolute',
                      top: 0,
                      left: 0,
                      width: '100%',
                      height: '100%',
                      pointerEvents: 'none',
                      zIndex: 4,
                    }}
                  >
                    <line
                      x1={unitX}
                      y1={unitY}
                      x2={mousePos.x}
                      y2={mousePos.y}
                      stroke={lineColor}
                      strokeWidth="2"
                      strokeDasharray="5,5"
                    />
                    <rect
                      x={labelX - labelWidth / 2}
                      y={labelY - 12}
                      width={labelWidth}
                      height="24"
                      rx="4"
                      fill="#101214"
                      stroke={lineColor}
                      strokeWidth="1"
                    />
                    <text
                      x={labelX}
                      y={labelY + 5}
                      fill={lineColor}
                      fontFamily="monospace"
                      fontSize="14"
                      fontWeight="bold"
                      textAnchor="middle"
                    >
                      {label}
                    </text>
                  </svg>
                );
              })()}
              {movingUnit && (
                <div
                  className="battlefield-movement-circle"
                  style={{
                    left: movingUnit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS
                      - (movingUnit.movement + (moveAction.type === 'advance' ? moveAction.bonus : 0))
                        * BOARD_PIXELS_PER_INCH,
                    top: movingUnit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS
                      - (movingUnit.movement + (moveAction.type === 'advance' ? moveAction.bonus : 0))
                        * BOARD_PIXELS_PER_INCH,
                    width: (movingUnit.movement + (moveAction.type === 'advance' ? moveAction.bonus : 0))
                      * BOARD_PIXELS_PER_INCH * 2,
                    height: (movingUnit.movement + (moveAction.type === 'advance' ? moveAction.bonus : 0))
                      * BOARD_PIXELS_PER_INCH * 2,
                  }}
                  aria-hidden="true"
                />
              )}
              {units.filter(unit =>
                unit.is_deployed && !unit.is_embarked && unit.current_wounds > 0
              ).map(unit => (
                <div
                  key={`coherency-${unit.instance_id}`}
                  className="battlefield-coherency-bubble"
                  style={{
                    left: unit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS,
                    top: unit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS,
                  }}
                  aria-hidden="true"
                />
              ))}
              {units
                .filter(unit =>
                  unit.is_deployed
                  && !unit.is_embarked
                  && unit.current_wounds > 0
                  && unit.team !== gameState.active_player
                )
                .map(unit => (
                  <div
                    key={`engagement-${unit.instance_id}`}
                    className="battlefield-engagement-range"
                    style={{
                      left: unit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS,
                      top: unit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS,
                    }}
                    aria-hidden="true"
                  />
                ))}
              {gameState.objectives.map(objective => (
                <div
                  key={objective.id}
                  className={`battlefield-objective${objective.controlled_by === 1 ? ' player-one-controlled' : ''}${objective.controlled_by === 2 ? ' player-two-controlled' : ''}`}
                  style={{
                    left: objective.x * BOARD_PIXELS_PER_INCH,
                    top: objective.y * BOARD_PIXELS_PER_INCH,
                  }}
                  aria-label={`Objective ${objective.id}, ${objective.controlled_by ? `controlled by player ${objective.controlled_by}` : 'neutral'}`}
                  title={`OBJECTIVE ${objective.id}`}
                >
                  <span>{objective.id}</span>
                  <span className="objective-control-label">
                    {objective.controlled_by ? `P${objective.controlled_by}` : 'NEUTRAL'}
                  </span>
                </div>
              ))}
              {gameState.terrain.map(piece => (
                <div
                  key={piece.id}
                  className={`terrain-block terrain-height-${piece.height}`}
                  style={{
                    left: piece.x * BOARD_PIXELS_PER_INCH,
                    top: piece.y * BOARD_PIXELS_PER_INCH,
                    width: piece.width * BOARD_PIXELS_PER_INCH,
                    height: piece.depth * BOARD_PIXELS_PER_INCH,
                    '--terrain-depth': `${Math.max(0, piece.height) * 12}px`,
                  } as CSSProperties & { '--terrain-depth': string }}
                  aria-label={`${piece.id.replaceAll('-', ' ')} (${piece.type})${piece.blocks_los ? ', blocks line of sight' : ', provides cover'}`}
                  title={`${piece.id.replaceAll('-', ' ')} · ${piece.type}${piece.blocks_los ? ' · Blocks LoS' : ' · Cover'}`}
                >
                  <div
                    className={`terrain-piece ${piece.type}${piece.breachable ? ' breachable' : ' impassable'}${piece.blocks_los ? ' blocks-los' : ''}`}
                    aria-hidden="true"
                  />
                </div>
              ))}
              {units.filter(unit => unit.is_deployed && !unit.is_embarked).map(unit => {
                const healthPercent = unit.max_wounds > 0
                  ? Math.max(0, Math.min(100, (unit.current_wounds / unit.max_wounds) * 100))
                  : 0;
                const tokenType = getUnitTokenType(unit);
                const modelCount = Math.max(0, Math.floor(unit.model_count));
                const isSelected = selectedUnit?.instance_id === unit.instance_id;
                const isEnemyTarget = targetingUnit !== null && unit.team !== targetingUnit.team;
                const distanceInches = targetingUnit
                  ? Math.hypot(unit.x - targetingUnit.x, unit.y - targetingUnit.y)
                  : Number.POSITIVE_INFINITY;
                const isInWeaponRange = targetingRangeInches !== null
                  && distanceInches <= targetingRangeInches;
                const isTargetable = isTargeting && isEnemyTarget && isInWeaponRange;
                const isOutOfRange = isTargeting && isEnemyTarget && !isInWeaponRange;
                const isRangedTargeting = selectedWeapon !== null
                  && String(selectedWeapon.range).toLowerCase() !== 'melee';
                const isLosBlocked = isRangedTargeting
                  && targetingUnit !== null
                  && isEnemyTarget
                  && !hasLineOfSight(targetingUnit, unit, gameState.terrain);
                const isAttachedLeaderProtected = isRangedTargeting
                  && unit.is_attached_leader
                  && units.some(
                    bodyguard => bodyguard.instance_id === unit.attached_to
                      && bodyguard.current_wounds > 0,
                  );
                const isDestroyed = unit.current_wounds <= 0;
                const isUnavailable = isDestroyed || gameState.phase === 'Deployment' || (
                  isTargeting
                    ? !isEnemyTarget
                    : gameState.phase === 'Fight'
                      ? !gameState.fight_available_unit_ids.includes(unit.instance_id)
                        || unit.team !== gameState.fight_active_player
                      : unit.team !== gameState.active_player
                );

                return (
                  <button
                    type="button"
                    key={unit.instance_id}
                    data-unit-id={unit.instance_id}
                    className={`battlefield-token unit-${tokenType}-token ${unit.team === 1 ? 'team-one-token' : 'team-two-token'}${isSelected ? ' selected' : ''}${isTargetable && !isLosBlocked && !isAttachedLeaderProtected ? ' targetable' : ''}${isOutOfRange ? ' out-of-range' : ''}${isLosBlocked ? ' los-blocked' : ''}${unit.is_battle_shocked ? ' battle-shocked' : ''}${unit.has_moved ? ' has-moved' : ''}`}
                    style={{
                      left: unit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS,
                      top: unit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS,
                      width: UNIT_CENTER_OFFSET_PIXELS * 1.5,
                      height: UNIT_CENTER_OFFSET_PIXELS * 1.5,
                    }}
                    title={unit.name}
                    aria-label={`${unit.name}, player ${unit.team}, ${isDestroyed ? 'destroyed' : `${unit.current_wounds} of ${unit.max_wounds} wounds`}`}
                    aria-pressed={isSelected}
                    disabled={isUnavailable}
                    onClick={() => handleUnitClick(unit)}
                  >
                    <span className="battlefield-token-name" aria-hidden="true">
                      {unit.name}
                    </span>
                    <div className="battlefield-token-health" aria-hidden="true">
                      <span>{unit.current_wounds}/{unit.max_wounds} W</span>
                      <div className="battlefield-health-track">
                        <div className="battlefield-health-fill" style={{ width: `${healthPercent}%` }} />
                      </div>
                    </div>
                    <div className="battlefield-unit-models" aria-hidden="true">
                      {Array.from({ length: modelCount }, (_, modelIndex) => (
                        <span
                          key={`${unit.instance_id}-model-${modelIndex}`}
                          className={`battlefield-model ${tokenType === 'character' ? 'character-model' : ''}`}
                        />
                      ))}
                    </div>
                    {unit.is_battle_shocked && (
                      <span className="battlefield-battle-shock-icon" aria-label="Battle-shocked">!</span>
                    )}
                    {unit.has_moved && (
                      <span className="battlefield-moved-icon" aria-label="Moved this turn">✓</span>
                    )}
                    {isDestroyed && <span className="battlefield-token-destroyed">DESTROYED</span>}
                  </button>
                );
              })}
            </div>
            }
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
                  ['M', `${selectedUnit.stats.M ?? selectedUnit.movement}"`],
                  ['T', selectedUnit.stats.T ?? selectedUnit.toughness],
                  ['SV', `${selectedUnit.stats.SV ?? selectedUnit.save}+`],
                  ['W', selectedUnit.stats.W ?? selectedUnit.wounds_per_model],
                  ['LD', `${selectedUnit.stats.LD ?? selectedUnit.leadership}+`],
                  ['OC', selectedUnit.stats.OC ?? 0],
                ] as const).map(([label, value]) => (
                  <div className="dc-stat-box" key={label}>
                    <span>{label}</span>
                    <strong>{value}</strong>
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
                    onClick={() => setShowWeaponModal(true)}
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
                        if (selectedUnit.has_advanced) {
                          setTargetingWarning('This unit has already Advanced this turn.');
                          return;
                        }
                        const bonus = Math.floor(Math.random() * 6) + 1;
                        setMoveAction({ type: 'advance', bonus });
                        setDeploymentUnit(null);
                        setMovingUnit(selectedUnit);
                        setSelectedUnit(null);
                        setTargetingWarning(
                          `ADVANCE: D6 rolled ${bonus}; movement ${selectedUnit.movement}" + ${bonus}" = ${selectedUnit.movement + bonus}".`,
                        );
                      }}
                    >
                      Advance
                    </button>
                    <button
                      type="button"
                      className="game-move-unit"
                      onClick={() => {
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
                        const updatedUnit = { ...selectedUnit, has_moved: true, remained_stationary: true };
                        setGameState({
                          ...gameState,
                          player_1_units: gameState.player_1_units.map(unit =>
                            unit.instance_id === selectedUnit.instance_id ? updatedUnit : unit
                          ),
                          player_2_units: gameState.player_2_units.map(unit =>
                            unit.instance_id === selectedUnit.instance_id ? updatedUnit : unit
                          ),
                        });
                        appendCombatLog(
                          'Movement',
                          `${selectedUnit.name} remained stationary (remained_stationary=true).`,
                        );
                        setSelectedUnit(null);
                        setTargetingWarning(null);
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
                    setChargeUnit(selectedUnit);
                    setTargetingWarning(null);
                    setSelectedUnit(null);
                  }}
                >
                  DECLARE CHARGE
                </button>
              )}
              {gameState.phase === 'Fight'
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

          {showWeaponModal && selectedUnit && (
            <div
              className="game-weapon-modal-overlay"
              onClick={() => setShowWeaponModal(false)}
            >
              <section
                className="game-weapon-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="game-weapon-modal-title"
                onClick={event => event.stopPropagation()}
              >
                <button
                  type="button"
                  className="game-inspector-close"
                  onClick={() => setShowWeaponModal(false)}
                  aria-label="Close weapon selection"
                >
                  X
                </button>
                <span className="game-inspector-kicker">FIRE CONTROL // {selectedUnit.name}</span>
                <h2 id="game-weapon-modal-title">Select Weapon Profile</h2>
                <div className="game-weapon-options">
                  {selectedUnit.weapons.map((weapon, index) => {
                    const isMeleeWeapon = String(weapon.range).toLowerCase() === 'melee';
                    return (
                      <button
                        type="button"
                        key={`${weapon.name}-${index}`}
                        className={`game-weapon-option${isMeleeWeapon ? ' melee' : ''}`}
                        onClick={() => {
                          setSelectedWeapon(weapon);
                          setTargetingWarning(null);
                          setAttackingUnit(selectedUnit);
                          setAttackWeapon(weapon);
                          setShowWeaponModal(false);
                          setSelectedUnit(null);
                        }}
                      >
                        <strong>{weapon.name}</strong>
                        <span className="game-weapon-option-stats">
                          <span>{isMeleeWeapon ? 'CLOSE COMBAT' : `RANGE ${weapon.range ?? '—'}`}</span>
                          <span>ATTACKS {weapon.attacks ?? '—'}</span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </section>
            </div>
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

      {targetUnit && attackingUnit && attackWeapon && !combatResult && (
        <div className="game-attack-result-overlay">
          <section
            className="game-attack-result-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="game-attack-result-title"
          >
            <span className="game-inspector-kicker">
              COMBAT LOG // {String(attackWeapon.range).toLowerCase() === 'melee' ? 'FIGHT PHASE' : 'SHOOTING PHASE'}
            </span>
            <h2 id="game-attack-result-title">ATTACK RESOLVED</h2>
            <p>
              {attackingUnit.name} {String(attackWeapon.range).toLowerCase() === 'melee' ? 'fighting' : 'shooting at'} {targetUnit.name} with {attackWeapon.name}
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
                <div className="game-dice-row">
                  {combatResult.hit_rolls.map((roll, index) => (
                    <span
                      key={`hit-${index}`}
                      className={`game-die ${combatResult.hit_results[index] ? 'success' : 'failure'}`}
                      aria-label={`Hit roll ${roll}: ${combatResult.hit_results[index] ? 'hit' : 'miss'}`}
                    >
                      {roll}
                    </span>
                  ))}
                  {combatResult.hit_rolls.length === 0 && <span className="game-dice-empty">NO ATTACKS TO ROLL</span>}
                </div>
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
                  {isRerollingDice ? 'RE-ROLLING...' : 'COMMAND RE-ROLL (1 CP)'}
                </button>
                <button
                  type="button"
                  className="game-apply-damage"
                  disabled={isRerollingDice}
                  onClick={() => setCombatStep('wound')}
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
                    {combatResult.devastating_wounds} Critical Wound(s) trigger Devastating Wounds.
                  </p>
                )}
                <div className="game-dice-row">
                  {combatResult.wound_rolls.map((roll, index) => (
                    <span
                      key={`wound-${index}`}
                      className={`game-die ${combatResult.wound_results[index] ? 'success' : 'failure'}`}
                      aria-label={`Wound roll ${roll}: ${combatResult.wound_results[index] ? 'wound' : 'failed'}`}
                    >
                      {roll}
                    </span>
                  ))}
                  {combatResult.wound_rolls.length === 0 && <span className="game-dice-empty">NO HITS TO WOUND</span>}
                </div>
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
                  {isRerollingDice ? 'RE-ROLLING...' : 'COMMAND RE-ROLL (1 CP)'}
                </button>
                <button
                  type="button"
                  className="game-apply-damage"
                  disabled={isRerollingDice}
                  onClick={() => setCombatStep('save')}
                >
                  NEXT: PLAYER {targetUnit?.team ?? 2} ROLL SAVES
                </button>
              </div>
            )}
            {combatStep === 'save' && (
              <div className="game-dice-section">
                <h3>SAVE ROLLS <span>{combatResult.failed_saves} FAILED</span></h3>
                <p className="game-save-needed">Save Roll (Need {combatResult.save_target}+)</p>
                {combatResult.mortal_wounds > 0 && (
                  <p className="game-combat-keyword-note">
                    {combatResult.mortal_wounds} Devastating Mortal Wounds bypass saves
                    {combatResult.fnp_target === null
                      ? '.'
                      : `; ${combatResult.fnp_results.filter(Boolean).length} prevented by Feel No Pain.`}
                  </p>
                )}
                <div className="game-dice-row">
                  {combatResult.save_rolls.map((roll, index) => (
                    <span
                      key={`save-${index}`}
                      className={`game-die ${combatResult.save_results[index] ? 'save-success' : 'failure'}`}
                      aria-label={`Save roll ${roll}: ${combatResult.save_results[index] ? 'saved' : 'failed'}`}
                    >
                      {roll}
                    </span>
                  ))}
                  {combatResult.save_rolls.length === 0 && <span className="game-dice-empty">NO WOUNDS TO SAVE</span>}
                </div>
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
                  {isRerollingDice ? 'RE-ROLLING...' : 'COMMAND RE-ROLL (1 CP)'}
                </button>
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
            TARGETING MODE: {selectedWeapon.name} (Range: {selectedWeapon.range ?? '—'})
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
              Player {overwatchPrompt.target.team}: {overwatchPrompt.target.name} can fire at the charging {chargeUnit?.name}.
              Overwatch hits only on unmodified 6s. The charge roll will happen after the attack resolves.
            </p>
            <div className="game-overwatch-actions">
              <button
                type="button"
                disabled={isResolvingCharge}
                onClick={() => void resolveChargeAgainst(overwatchPrompt.target, 'yes')}
              >
                {isResolvingCharge ? 'RESOLVING...' : 'YES · SPEND 1 CP'}
              </button>
              <button
                type="button"
                disabled={isResolvingCharge}
                onClick={() => void resolveChargeAgainst(overwatchPrompt.target, 'no')}
              >
                NO · ROLL CHARGE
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
            <p>{overwatchReport.shooter_name} fired at the charging {overwatchReport.charging_name}.</p>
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
              onClick={() => {
                setOverwatchReport(null);
                void resolveChargeAgainst(overwatchReport.target, 'no');
              }}
            >
              {overwatchReport.chargingUnitDestroyed
                ? 'CONTINUE'
                : 'CONTINUE TO CHARGE ROLL'}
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
          <button type="button" onClick={() => setMovingUnit(null)}>CANCEL</button>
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
            {chargeResolution.heroic_intervention_candidates.length > 0 ? (
              <>
                {chargeResolution.heroic_intervention_candidates.map(character => (
                  <div className="game-turn-controls" key={character.instance_id}>
                    <p>
                      Heroic Intervention? (1 CP): move {character.name} into Engagement Range?
                    </p>
                    <button
                      type="button"
                      className="game-apply-damage"
                      disabled={isResolvingHeroicIntervention}
                      onClick={() => void resolveHeroicIntervention(character)}
                    >
                      {isResolvingHeroicIntervention ? 'RESOLVING...' : 'YES · SPEND 1 CP'}
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  className="game-apply-damage"
                  disabled={isResolvingHeroicIntervention}
                  onClick={() => setChargeResolution(null)}
                >
                  NO · CONTINUE
                </button>
              </>
            ) : (
              <button type="button" className="game-apply-damage" onClick={() => setChargeResolution(null)}>
                CONTINUE
              </button>
            )}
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
              PLAYER {gameState.active_player} CP: {getActivePlayerCP(gameState)}
            </p>
            <article className="game-stratagem-card">
              <div>
                <h3>COMMAND RE-ROLL</h3>
                <p>Use this to re-roll a single dice.</p>
              </div>
              <button
                type="button"
                disabled
                title="Use the Command Re-roll control in the active Hit, Wound, or Save step."
              >
                AVAILABLE IN DICE TRAY
              </button>
            </article>
            <article className="game-stratagem-card unavailable">
              <div>
                <h3>FIRE OVERWATCH</h3>
                <p>Offered automatically when an eligible enemy charge is declared.</p>
              </div>
              <button type="button" disabled>
                AUTO-PROMPT · 1 CP
              </button>
            </article>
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
      {showDoctrineModal && activeFactionRule && (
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
            <span className="game-inspector-kicker">ADEPTUS ASTARTES // COMMAND PHASE</span>
            <h2 id="game-doctrine-title">SELECT A COMBAT DOCTRINE</h2>
            <p>{activeFactionRule.desc}</p>
            <div className="game-doctrine-options">
              <button type="button" disabled={isActivatingArmyRule} onClick={() => void selectDoctrine('Assault')}>
                <strong>ASSAULT DOCTRINE</strong>
                <span>Advance + Charge</span>
              </button>
              <button type="button" disabled={isActivatingArmyRule} onClick={() => void selectDoctrine('Devastator')}>
                <strong>DEVASTATOR DOCTRINE</strong>
                <span>Advance + Shoot</span>
              </button>
              <button type="button" disabled={isActivatingArmyRule} onClick={() => void selectDoctrine('Tactical')}>
                <strong>TACTICAL DOCTRINE</strong>
                <span>Fall Back + Shoot + Charge</span>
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
