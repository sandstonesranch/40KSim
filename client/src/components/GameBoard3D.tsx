import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Billboard, ContactShadows, DragControls, Edges, Grid, Html, Line, OrbitControls, Text } from '@react-three/drei';
import { MathUtils, Matrix4, type MeshBasicMaterial, Raycaster, Vector2, Vector3, type Group, type Mesh, type Object3D } from 'three';
import {
  AURA_RANGE_INCHES,
  BOARD_HEIGHT,
  BOARD_PIXELS_PER_INCH,
  BOARD_WIDTH,
  UNIT_CENTER_OFFSET_INCHES,
  UNIT_CENTER_OFFSET_PIXELS,
  getProjectedAuraColor,
} from '../constants/gameBoard';
import { hasLineOfSight, isWithinEngagementRange } from '../utils/lineOfSight';
import type { GameState } from '../pages/GameBoard';

type GameBoard3DProps = {
  gameState: GameState;
  combatDice: {
    id: number;
    values: number[];
  } | null;
  combatLaser: {
    id: number;
    attacker: [number, number];
    target: [number, number];
    color: string;
  } | null;
  damageEffect: {
    id: number;
    x: number;
    y: number;
    amount: number;
    unitName: string;
    team: number;
    died: boolean;
  } | null;
  selectedUnit: GameState['player_1_units'][number] | null;
  deploymentUnit: GameState['player_1_units'][number] | null;
  disembarkingUnit: GameState['player_1_units'][number] | null;
  disembarkingTransport: GameState['player_1_units'][number] | null;
  movingUnit: GameState['player_1_units'][number] | null;
  fightMoveUnit: GameState['player_1_units'][number] | null;
  fightMovePhase: 'pile-in' | 'consolidation' | null;
  movementAllowance: number | null;
  selectedWeapon: GameState['player_1_units'][number]['weapons'][number] | null;
  // When set, only these units can be shot (a unit in Engagement Range).
  allowedTargetIds?: string[] | null;
  targetingUnit: GameState['player_1_units'][number] | null;
  activePlayer: number;
  fightActivePlayer: number;
  isCharging: boolean;
  chargingUnit: GameState['player_1_units'][number] | null;
  phase: GameState['phase'];
  targetingTeam: number | null;
  isTargeting: boolean;
  onUnitClick: (unit: GameState['player_1_units'][number]) => void;
  onTargetSelect: (unit: GameState['player_1_units'][number]) => void;
  onChargeTarget: (unit: GameState['player_1_units'][number]) => void;
  onBoardClick: (x: number, y: number) => void;
  onModelMove: (unitId: string, modelId: string, x: number, y: number, z: number) => Promise<void>;
  onModelSelect?: (unitId: string, modelId: string) => void;
};

const BOARD_WIDTH_3D = BOARD_WIDTH / BOARD_PIXELS_PER_INCH;
const BOARD_DEPTH_3D = BOARD_HEIGHT / BOARD_PIXELS_PER_INCH;

// Matches check_unit_coherency on the server: within 2" across and 5" up or down.
const COHERENCY_RANGE_INCHES = 2;
const COHERENCY_VERTICAL_INCHES = 5;
const COHERENT_RING_COLOR = '#52dcff';
const INCOHERENT_RING_COLOR = '#ff4d4d';

function ModelDragControls({
  position,
  backendOrigin,
  draggable,
  showRing,
  surfaceHeightAt,
  squadmates,
  onMove,
  onError,
  onDragStart,
  onDragEnd,
  children,
}: {
  position: [number, number, number];
  backendOrigin: [number, number, number];
  draggable: boolean;
  showRing: boolean;
  /** Height of the highest surface at a battlefield (x, y), in the server's coordinates. */
  surfaceHeightAt: (x: number, y: number) => number;
  /** Other living models in the unit as battlefield [x, y, z], for the coherency ring. */
  squadmates: [number, number, number][];
  onMove: (x: number, y: number, z: number) => Promise<void>;
  onError: (error: Error) => void;
  onDragStart: () => void;
  onDragEnd: () => void;
  children: ReactNode;
}) {
  const [positionX, positionY, positionZ] = position;
  const originPosition = useMemo(
    () => new Vector3(positionX, positionY, positionZ),
    [positionX, positionY, positionZ],
  );
  const matrix = useMemo(
    () => new Matrix4().makeTranslation(positionX, positionY, positionZ),
    [positionX, positionY, positionZ],
  );
  const groupRef = useRef<Group>(null);
  const dragPosition = useMemo(() => new Vector3(), []);
  const pendingMove = useRef(false);
  const snapBack = useRef<{ from: Vector3; elapsed: number } | null>(null);
  const snapPosition = useRef(new Vector3());
  const ringMaterialRef = useRef<MeshBasicMaterial>(null);

  useFrame((_, delta) => {
    const animation = snapBack.current;
    const group = groupRef.current;
    if (!animation || !group) return;

    animation.elapsed += delta;
    const progress = Math.min(animation.elapsed / 0.32, 1);
    const easedProgress = 1 - (1 - progress) ** 3;
    snapPosition.current.lerpVectors(animation.from, originPosition, easedProgress);
    group.matrix.setPosition(snapPosition.current);
    group.matrixWorldNeedsUpdate = true;
    if (progress === 1) snapBack.current = null;
  });
  const content = (
    <>
      {children}
      {showRing && (
        <mesh position={[0, 0.15, 0]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => null}>
          <ringGeometry args={[1.94, 2.04, 48]} />
          <meshBasicMaterial
            ref={ringMaterialRef}
            color={COHERENT_RING_COLOR}
            transparent
            opacity={0.75}
            depthWrite={false}
            side={2}
          />
        </mesh>
      )}
    </>
  );

  if (!draggable) return <group position={originPosition}>{content}</group>;

  return (
    <DragControls
      ref={groupRef}
      matrix={matrix}
      axisLock="y"
      onDragStart={() => {
        dragPosition.copy(originPosition);
        snapBack.current = null;
        onDragStart();
      }}
      onDrag={localMatrix => {
        // DragControls keeps the model on a flat plane; lift or drop it onto whatever
        // surface is under it. localMatrix is the group's own matrix, so this sticks.
        dragPosition.setFromMatrixPosition(localMatrix);
        const boardX = backendOrigin[0] + dragPosition.x;
        const boardY = backendOrigin[1] + dragPosition.z;
        const boardZ = surfaceHeightAt(boardX, boardY);
        dragPosition.y = boardZ - backendOrigin[2];
        localMatrix.setPosition(dragPosition);
        if (groupRef.current) groupRef.current.matrixWorldNeedsUpdate = true;
        ringMaterialRef.current?.color.set(
          squadmates.length === 0 || squadmates.some(([x, y, z]) =>
            Math.hypot(x - boardX, y - boardY) <= COHERENCY_RANGE_INCHES
            && Math.abs(z - boardZ) <= COHERENCY_VERTICAL_INCHES
          )
            ? COHERENT_RING_COLOR
            : INCOHERENT_RING_COLOR,
        );
      }}
      onDragEnd={() => {
        onDragEnd();
        if (pendingMove.current || originPosition.distanceToSquared(dragPosition) <= 0.0004) return;

        const droppedPosition = dragPosition.clone();
        pendingMove.current = true;
        void onMove(
          backendOrigin[0] + droppedPosition.x,
          backendOrigin[1] + droppedPosition.z,
          backendOrigin[2] + droppedPosition.y,
        ).catch(error => {
          snapBack.current = { from: droppedPosition, elapsed: 0 };
          onError(error instanceof Error ? error : new Error('Model movement was rejected.'));
        }).finally(() => {
          pendingMove.current = false;
        });
      }}
    >
      {content}
    </DragControls>
  );
}

function DamagePopup({
  x,
  y,
  amount,
  unitName,
}: {
  x: number;
  y: number;
  amount: number;
  unitName: string;
}) {
  const groupRef = useRef<Group>(null);
  const textRef = useRef<Mesh>(null);
  const elapsedRef = useRef(0);

  useFrame((_, delta) => {
    elapsedRef.current += delta;
    const progress = Math.min(1, elapsedRef.current / 1.4);
    if (groupRef.current) groupRef.current.position.y = 1.2 + progress * 4;
    const material = textRef.current?.material;
    if (material && 'opacity' in material) {
      material.transparent = true;
      material.opacity = 1 - progress;
    }
  });

  return (
    <group
      ref={groupRef}
      position={[
        x + UNIT_CENTER_OFFSET_INCHES - BOARD_WIDTH_3D / 2,
        1.2,
        y + UNIT_CENTER_OFFSET_INCHES - BOARD_DEPTH_3D / 2,
      ]}
    >
      <Text
        ref={textRef}
        fontSize={1.6}
        color="#ff3030"
        anchorX="center"
        anchorY="middle"
        outlineWidth={0.07}
        outlineColor="#1c0909"
      >
        -{amount} Wounds
      </Text>
      <Html center position={[0, 1.2, 0]} distanceFactor={18}>
        <span className="game-3d-damage-label">{unitName}</span>
      </Html>
    </group>
  );
}

function DeathAnimation({
  x,
  y,
  team,
}: {
  x: number;
  y: number;
  team: number;
}) {
  const groupRef = useRef<Group>(null);
  const elapsedRef = useRef(0);

  useFrame((_, delta) => {
    elapsedRef.current += delta;
    const progress = Math.min(1, elapsedRef.current / 1.15);
    if (groupRef.current) {
      groupRef.current.rotation.z = MathUtils.lerp(0, Math.PI / 2, progress);
      groupRef.current.scale.setScalar(1 - progress);
      groupRef.current.position.y = 0.2 - progress * 0.15;
    }
  });

  return (
    <group
      ref={groupRef}
      position={[
        x + UNIT_CENTER_OFFSET_INCHES - BOARD_WIDTH_3D / 2,
        0.2,
        y + UNIT_CENTER_OFFSET_INCHES - BOARD_DEPTH_3D / 2,
      ]}
    >
      <mesh position={[0, 0.08, 0]}>
        <cylinderGeometry args={[1.1, 1.1, 0.16, 24]} />
        <meshStandardMaterial color="#171717" />
      </mesh>
      <mesh position={[0, 0.9, 0]}>
        <coneGeometry args={[0.55, 1.5, 10]} />
        <meshStandardMaterial color={team === 1 ? '#779657' : '#9d4c43'} />
      </mesh>
    </group>
  );
}

function CombatLaser({
  event,
}: {
  event: NonNullable<GameBoard3DProps['combatLaser']>;
}) {
  const [visible, setVisible] = useState(true);
  const start = to3D(
    event.attacker[0] + UNIT_CENTER_OFFSET_INCHES,
    event.attacker[1] + UNIT_CENTER_OFFSET_INCHES,
  );
  const end = to3D(
    event.target[0] + UNIT_CENTER_OFFSET_INCHES,
    event.target[1] + UNIT_CENTER_OFFSET_INCHES,
  );

  useEffect(() => {
    const timer = window.setTimeout(() => setVisible(false), 700);
    return () => window.clearTimeout(timer);
  }, []);

  if (!visible) return null;
  return (
    <Line
      points={[[start[0], 1, start[2]], [end[0], 1, end[2]]]}
      color={event.color}
      lineWidth={4}
      transparent
      opacity={0.95}
      depthWrite={false}
    />
  );
}

function TransientCombatEffect({
  effect,
}: {
  effect: NonNullable<GameBoard3DProps['damageEffect']>;
}) {
  const [visible, setVisible] = useState(true);

  useEffect(() => {
    const timer = window.setTimeout(() => setVisible(false), 1450);
    return () => window.clearTimeout(timer);
  }, []);

  if (!visible) return null;
  return (
    <>
      {effect.amount > 0 && (
        <DamagePopup
          x={effect.x}
          y={effect.y}
          amount={effect.amount}
          unitName={effect.unitName}
        />
      )}
      {effect.died && (
        <DeathAnimation x={effect.x} y={effect.y} team={effect.team} />
      )}
    </>
  );
}

type BoardPointerHandlersProps = {
  groundRef: RefObject<Mesh | null>;
  onHover: (position: [number, number] | null) => void;
  onBoardClick: (x: number, y: number) => void;
  phase: GameState['phase'];
  fightMovePhase: 'pile-in' | 'consolidation' | null;
  isDisembarking: boolean;
};

function BoardPointerHandlers({
  groundRef,
  onHover,
  onBoardClick,
  phase,
  fightMovePhase,
  isDisembarking,
}: BoardPointerHandlersProps) {
  const { camera, gl, scene } = useThree();
  const raycasterRef = useRef(new Raycaster());
  const pointerVectorRef = useRef(new Vector2());
  const pointerDownRef = useRef<{ x: number; y: number } | null>(null);
  const hoverPositionRef = useRef<[number, number] | null>(null);
  const handlersRef = useRef({ onHover, onBoardClick, phase, fightMovePhase, isDisembarking });

  useEffect(() => {
    handlersRef.current = { onHover, onBoardClick, phase, fightMovePhase, isDisembarking };
  }, [onHover, onBoardClick, phase, fightMovePhase, isDisembarking]);

  useEffect(() => {
    const canvas = gl.domElement;
    const getGroundPoint = (event: PointerEvent) => {
      const ground = groundRef.current;
      if (!ground) return null;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return null;
      pointerVectorRef.current.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      pointerVectorRef.current.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
      raycasterRef.current.setFromCamera(pointerVectorRef.current, camera);
      return raycasterRef.current.intersectObject(ground, false)[0]?.point ?? null;
    };
    const handlePointerMove = (event: PointerEvent) => {
      const point = getGroundPoint(event);
      const next = point ? [point.x, point.z] as [number, number] : null;
      const previous = hoverPositionRef.current;
      if (
        next === null
          ? previous === null
          : previous !== null && Math.hypot(next[0] - previous[0], next[1] - previous[1]) < 0.5
      ) return;
      hoverPositionRef.current = next;
      handlersRef.current.onHover(next);
    };
    const isUnitHit = () => {
      const nearestHit = raycasterRef.current.intersectObjects(scene.children, true)[0]?.object;
      let current: Object3D | null = nearestHit ?? null;
      while (current) {
        if (current.userData.boardUnit || current.userData.ignoreBoardClick) return true;
        current = current.parent;
      }
      return false;
    };
    const handlePointerDown = (event: PointerEvent) => {
      pointerDownRef.current = { x: event.clientX, y: event.clientY };
    };
    const handlePointerUp = (event: PointerEvent) => {
      const pointerDown = pointerDownRef.current;
      pointerDownRef.current = null;
      const pointerDistance = pointerDown
        ? Math.hypot(event.clientX - pointerDown.x, event.clientY - pointerDown.y)
        : null;
      console.log('[3D] Canvas pointer up:', {
        phase: handlersRef.current.phase,
        pointerDistance,
        hasPointerDown: pointerDown !== null,
      });
      if (
        !pointerDown
        || (pointerDistance !== null && pointerDistance > 5)
        || (
          handlersRef.current.phase !== 'Deployment'
          && handlersRef.current.phase !== 'Movement'
          && !(handlersRef.current.phase === 'Fight' && handlersRef.current.fightMovePhase)
        )
      ) {
        console.log('[3D] Ignoring pointer up: not a board click, drag, or inactive board phase.');
        return;
      }
      const point = getGroundPoint(event);
      if (!point) {
        console.warn('3D board click did not intersect the ground plane.');
        return;
      }
      if (isUnitHit() && !handlersRef.current.isDisembarking) return;
      console.log('3D Clicked - Raw Point:', point.x, point.z);
      const x2d = (point.x + BOARD_WIDTH_3D / 2) * BOARD_PIXELS_PER_INCH;
      const y2d = (point.z + BOARD_DEPTH_3D / 2) * BOARD_PIXELS_PER_INCH;
      console.log('Converted to 2D:', x2d, y2d);
      handlersRef.current.onBoardClick(x2d, y2d);
    };
    const handlePointerLeave = () => {
      pointerDownRef.current = null;
      hoverPositionRef.current = null;
      handlersRef.current.onHover(null);
    };

    canvas.addEventListener('pointermove', handlePointerMove);
    canvas.addEventListener('pointerdown', handlePointerDown);
    canvas.addEventListener('pointerup', handlePointerUp);
    canvas.addEventListener('pointerleave', handlePointerLeave);
    return () => {
      canvas.removeEventListener('pointermove', handlePointerMove);
      canvas.removeEventListener('pointerdown', handlePointerDown);
      canvas.removeEventListener('pointerup', handlePointerUp);
      canvas.removeEventListener('pointerleave', handlePointerLeave);
    };
  }, [camera, gl, groundRef, scene]);

  return null;
}

function to3D(x: number, y: number): [number, number, number] {
  return [x - BOARD_WIDTH_3D / 2, 0, y - BOARD_DEPTH_3D / 2];
}

type BoardTerrain = GameState['terrain'][number];

/**
 * The highest surface a model at battlefield (x, y) can stand on: the ground or a floor
 * above that point. This reads the floor data directly rather than raycasting the meshes,
 * so it agrees exactly with the server's standing_heights check.
 */
function surfaceHeightAt(terrain: BoardTerrain[], x: number, y: number): number {
  let height = 0;
  for (const piece of terrain) {
    for (const floor of piece.floors ?? []) {
      const left = piece.x + (floor.footprint.x ?? 0);
      const top = piece.y + (floor.footprint.y ?? 0);
      if (
        x >= left && x <= left + floor.footprint.width
        && y >= top && y <= top + floor.footprint.depth
      ) {
        height = Math.max(height, floor.z_height);
      }
    }
  }
  return height;
}

const FLOOR_THICKNESS = 0.2;
const PILLAR_SIZE = 0.45;
// Each corner pillar stops at a different height above its floor so the ruin looks broken.
const PILLAR_STUBS = [1.1, 0.35, 0.75, 0.15];

/**
 * A multi-level ruin drawn from its floors. One inch is one 3D unit and Y is up, so a
 * floor's top surface sits at y = z_height, where models standing on it are placed.
 */
function TerrainFloors({ terrain, position }: { terrain: BoardTerrain; position: [number, number, number] }) {
  const floors = [...(terrain.floors ?? [])].sort((a, b) => a.z_height - b.z_height);

  return (
    <group position={position}>
      {floors.map((floor, floorIndex) => {
        const width = Math.max(0.1, floor.footprint.width);
        const depth = Math.max(0.1, floor.footprint.depth);
        const centerX = floor.footprint.x + width / 2 - terrain.width / 2;
        const centerZ = floor.footprint.y + depth / 2 - terrain.depth / 2;
        const key = `${terrain.id}-floor-${floorIndex}`;

        if (floor.z_height <= 0) {
          // Ground floor: rubble underfoot, plus low walls when it blocks line of sight.
          const nextFloor = floors.find(other => other.z_height > 0);
          const wallHeight = Math.max(0.5, Math.min(nextFloor?.z_height ?? terrain.height, terrain.height) * 0.8);
          return (
            <group key={key} position={[centerX, 0, centerZ]}>
              <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.02, 0]} receiveShadow>
                <planeGeometry args={[width, depth]} />
                <meshStandardMaterial color="#3a3d40" roughness={1} />
              </mesh>
              {floor.blocks_los && (
                <>
                  <mesh position={[0, wallHeight / 2, -depth / 2 + PILLAR_SIZE / 2]} castShadow receiveShadow>
                    <boxGeometry args={[width * 0.7, wallHeight, PILLAR_SIZE]} />
                    <meshStandardMaterial color="#62666a" roughness={0.98} />
                    <Edges color="#74766e" />
                  </mesh>
                  <mesh position={[-width / 2 + PILLAR_SIZE / 2, wallHeight * 0.4, 0]} castShadow receiveShadow>
                    <boxGeometry args={[PILLAR_SIZE, wallHeight * 0.8, depth * 0.55]} />
                    <meshStandardMaterial color="#62666a" roughness={0.98} />
                    <Edges color="#74766e" />
                  </mesh>
                </>
              )}
            </group>
          );
        }

        const isTopFloor = floorIndex === floors.length - 1;
        const corners: [number, number][] = [
          [-width / 2 + PILLAR_SIZE / 2, -depth / 2 + PILLAR_SIZE / 2],
          [width / 2 - PILLAR_SIZE / 2, -depth / 2 + PILLAR_SIZE / 2],
          [width / 2 - PILLAR_SIZE / 2, depth / 2 - PILLAR_SIZE / 2],
          [-width / 2 + PILLAR_SIZE / 2, depth / 2 - PILLAR_SIZE / 2],
        ];

        return (
          <group key={key} position={[centerX, 0, centerZ]}>
            <mesh position={[0, floor.z_height - FLOOR_THICKNESS / 2, 0]} castShadow receiveShadow>
              <boxGeometry args={[width, FLOOR_THICKNESS, depth]} />
              <meshStandardMaterial
                color={floor.blocks_los ? '#55595d' : '#6e7276'}
                roughness={0.95}
                transparent={!floor.blocks_los}
                opacity={floor.blocks_los ? 1 : 0.85}
              />
              <Edges color="#8a8c84" />
            </mesh>
            {corners.map(([cornerX, cornerZ], cornerIndex) => {
              // Only the top floor's pillars poke above it; lower ones end at their floor.
              const height = floor.z_height + (isTopFloor ? PILLAR_STUBS[cornerIndex] : 0);
              return (
                <mesh
                  key={cornerIndex}
                  position={[cornerX, height / 2, cornerZ]}
                  castShadow
                  receiveShadow
                >
                  <boxGeometry args={[PILLAR_SIZE, height, PILLAR_SIZE]} />
                  <meshStandardMaterial color="#62666a" roughness={0.98} />
                  <Edges color="#74766e" />
                </mesh>
              );
            })}
          </group>
        );
      })}
    </group>
  );
}

export default function GameBoard3D({
  gameState,
  combatLaser,
  damageEffect,
  selectedUnit,
  deploymentUnit,
  disembarkingUnit,
  disembarkingTransport,
  movingUnit,
  fightMoveUnit,
  fightMovePhase,
  movementAllowance,
  selectedWeapon,
  allowedTargetIds = null,
  targetingUnit,
  activePlayer,
  fightActivePlayer,
  isCharging,
  chargingUnit,
  phase,
  targetingTeam,
  isTargeting,
  onUnitClick,
  onTargetSelect,
  onChargeTarget,
  onBoardClick,
  onModelMove,
  onModelSelect,
}: GameBoard3DProps) {
  const [hoverPos, setHoverPos] = useState<[number, number] | null>(null);
  const [draggedModelId, setDraggedModelId] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [highlightedModelId, setHighlightedModelId] = useState<string | null>(null);
  const [dragError, setDragError] = useState<string | null>(null);
  const [elevationNotice, setElevationNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!elevationNotice) return;
    const timer = window.setTimeout(() => setElevationNotice(null), 1800);
    return () => window.clearTimeout(timer);
  }, [elevationNotice]);
  const [hoveredUnit, setHoveredUnit] =
    useState<GameState['player_1_units'][number] | null>(null);
  const hoverPosRef = useRef<[number, number] | null>(null);
  const modelHighlightTimeout = useRef<number | null>(null);
  const groundRef = useRef<Mesh>(null);
  const units = [...gameState.player_1_units, ...gameState.player_2_units]
    .filter(unit => unit.is_deployed && !unit.is_embarked && unit.current_wounds > 0);
  const movementRangeUnit = movingUnit ?? selectedUnit;
  const previewMovementUnit = movingUnit ?? (phase === 'Movement' ? selectedUnit : null);
  const placementUnit = disembarkingUnit
    ?? fightMoveUnit
    ?? deploymentUnit
    ?? previewMovementUnit;
  const fightUnits = units.filter(unit =>
    unit.current_wounds > 0 && !unit.is_in_reserves
  );

  useEffect(() => {
    if (!dragError) return;
    const timer = window.setTimeout(() => setDragError(null), 3000);
    return () => window.clearTimeout(timer);
  }, [dragError]);

  useEffect(() => () => {
    if (modelHighlightTimeout.current !== null) {
      window.clearTimeout(modelHighlightTimeout.current);
    }
  }, []);

  function updateHoverPosition(position: [number, number] | null) {
    hoverPosRef.current = position;
    setHoverPos(position);
  }

  function toBoardCoordinates(x: number, z: number): [number, number] {
    return [
      (x + BOARD_WIDTH_3D / 2) * BOARD_PIXELS_PER_INCH,
      (z + BOARD_DEPTH_3D / 2) * BOARD_PIXELS_PER_INCH,
    ];
  }

  function isValidGhostPosition(x: number, z: number): boolean {
    const [boardX, boardY] = toBoardCoordinates(x, z);
    if (boardX < 0 || boardX > BOARD_WIDTH || boardY < 0 || boardY > BOARD_HEIGHT) return false;

    if (disembarkingUnit && disembarkingTransport) {
      const destinationX = (boardX - UNIT_CENTER_OFFSET_PIXELS) / BOARD_PIXELS_PER_INCH;
      const destinationY = (boardY - UNIT_CENTER_OFFSET_PIXELS) / BOARD_PIXELS_PER_INCH;
      if (
        destinationX < 0
        || destinationX > 82
        || destinationY < 0
        || destinationY > 58
        || Math.hypot(
          destinationX - disembarkingTransport.x,
          destinationY - disembarkingTransport.y,
        ) > 3
      ) return false;

      return units.every(unit => {
        if (
          unit.instance_id === disembarkingTransport.instance_id
          || unit.instance_id === disembarkingUnit.instance_id
          || !unit.is_deployed
          || unit.is_embarked
          || unit.current_wounds <= 0
        ) return true;
        const minimumSeparation = unit.team === disembarkingUnit.team ? 1.5 : 1;
        return Math.hypot(destinationX - unit.x, destinationY - unit.y) >= minimumSeparation;
      });
    }

    if (deploymentUnit && (
      phase === 'Deployment'
      || (phase === 'Movement' && deploymentUnit.is_in_reserves)
    )) {
      if (deploymentUnit.is_in_reserves) {
        const nearestEnemyDistance = Math.min(
          ...units
            .filter(unit =>
              unit.team !== deploymentUnit.team
              && unit.current_wounds > 0
              && !unit.is_in_reserves
            )
            .map(unit => Math.hypot(
              boardX - (unit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS),
              boardY - (unit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS),
            )),
          Number.POSITIVE_INFINITY,
        );
        return nearestEnemyDistance >= 90 && gameState.turn >= 2;
      }

      const zone = deploymentUnit.team === 1
        ? gameState.player_1_zone
        : gameState.player_2_zone;
      const enemyZone = deploymentUnit.team === 1
        ? gameState.player_2_zone
        : gameState.player_1_zone;
      const isInfiltrator = deploymentUnit.keywords.some(keyword =>
        keyword.toLowerCase().includes('infiltrator')
      );
      if (isInfiltrator) {
        const distanceX = Math.max(
          enemyZone.x - boardX,
          0,
          boardX - enemyZone.x - enemyZone.width,
        );
        const distanceY = Math.max(
          enemyZone.y - boardY,
          0,
          boardY - enemyZone.y - enemyZone.height,
        );
        return Math.hypot(distanceX, distanceY) > 90;
      }
      return boardX >= zone.x
        && boardX <= zone.x + zone.width
        && boardY >= zone.y
        && boardY <= zone.y + zone.height;
    }

    if (previewMovementUnit && movementAllowance !== null) {
      const destinationX = Math.min(
        BOARD_WIDTH - UNIT_CENTER_OFFSET_PIXELS,
        Math.max(UNIT_CENTER_OFFSET_PIXELS, boardX),
      );
      const destinationY = Math.min(
        BOARD_HEIGHT - UNIT_CENTER_OFFSET_PIXELS,
        Math.max(UNIT_CENTER_OFFSET_PIXELS, boardY),
      );
      const distance = Math.hypot(
        destinationX - (
          previewMovementUnit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS
        ),
        destinationY - (
          previewMovementUnit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS
        ),
      );
      return !previewMovementUnit.has_moved
        && distance <= movementAllowance * BOARD_PIXELS_PER_INCH;
    }
    if (fightMoveUnit && fightMovePhase) {
      const currentDistance = Math.min(
        ...fightUnits
          .filter(unit => unit.team !== fightMoveUnit.team)
          .map(unit => Math.hypot(
            (fightMoveUnit.x - unit.x) * BOARD_PIXELS_PER_INCH,
            (fightMoveUnit.y - unit.y) * BOARD_PIXELS_PER_INCH,
          )),
        Number.POSITIVE_INFINITY,
      );
      const destinationDistance = Math.min(
        ...fightUnits
          .filter(unit => unit.team !== fightMoveUnit.team)
          .map(unit => Math.hypot(
            boardX - (unit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS),
            boardY - (unit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS),
          )),
        Number.POSITIVE_INFINITY,
      );
      const distanceMoved = Math.hypot(
        boardX - (fightMoveUnit.x * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS),
        boardY - (fightMoveUnit.y * BOARD_PIXELS_PER_INCH + UNIT_CENTER_OFFSET_PIXELS),
      );
      return Number.isFinite(currentDistance)
        && distanceMoved <= 3 * BOARD_PIXELS_PER_INCH
        && destinationDistance < currentDistance - 0.01;
    }
    return false;
  }

  return (
    <div
      className="game-board-3d"
      style={{ width: '100%', height: '100%', position: 'relative', flex: '1 1 auto', minWidth: 0 }}
    >
      <Canvas
        shadows
        camera={{ position: [72, 64, 86], fov: 42, near: 0.1, far: 240 }}
        gl={{ antialias: true }}
      >
        <BoardPointerHandlers
          groundRef={groundRef}
          onHover={updateHoverPosition}
          onBoardClick={onBoardClick}
          phase={phase}
          fightMovePhase={fightMovePhase}
          isDisembarking={disembarkingUnit !== null}
        />
        <color attach="background" args={['#050507']} />
        <ambientLight intensity={0.65} />
        <directionalLight
          castShadow
          position={[18, 30, 12]}
          intensity={2.2}
          shadow-mapSize-width={2048}
          shadow-mapSize-height={2048}
        />
        <directionalLight color="#6e9cff" position={[-30, 18, -24]} intensity={0.7} />
        <directionalLight color="#ff9b55" position={[28, 12, 24]} intensity={0.55} />
        {combatLaser && (
          <CombatLaser key={combatLaser.id} event={combatLaser} />
        )}
        {damageEffect && (
          <TransientCombatEffect key={damageEffect.id} effect={damageEffect} />
        )}
        <mesh
          ref={groundRef}
          rotation={[-Math.PI / 2, 0, 0]}
          position={[0, -0.02, 0]}
          receiveShadow
        >
          <planeGeometry args={[BOARD_WIDTH_3D, BOARD_DEPTH_3D]} />
          <meshStandardMaterial color="#292b2d" roughness={0.98} metalness={0} />
        </mesh>
        {hoverPos && (
          <mesh
            position={[hoverPos[0], 0.2, hoverPos[1]]}
            raycast={() => null}
          >
            <sphereGeometry args={[0.2, 8, 8]} />
            <meshBasicMaterial color="red" />
          </mesh>
        )}
        <ContactShadows
          position={[0, 0.005, 0]}
          scale={90}
          opacity={0.42}
          blur={2.5}
          far={18}
          resolution={512}
        />
        <Grid
          args={[BOARD_WIDTH_3D, BOARD_DEPTH_3D]}
          position={[0, 0.01, 0]}
          cellSize={1}
          cellThickness={0.6}
          cellColor="#34382f"
          sectionSize={10}
          sectionThickness={1.2}
          sectionColor="#71603d"
          fadeDistance={100}
          fadeStrength={0}
          infiniteGrid={false}
        />
        {movementRangeUnit && phase === 'Movement' && (
          <mesh
            rotation={[-Math.PI / 2, 0, 0]}
            position={[
              movementRangeUnit.x + UNIT_CENTER_OFFSET_INCHES - BOARD_WIDTH_3D / 2,
              0.035,
              movementRangeUnit.y + UNIT_CENTER_OFFSET_INCHES - BOARD_DEPTH_3D / 2,
            ]}
          >
            <circleGeometry args={[movementAllowance ?? movementRangeUnit.movement, 64]} />
            <meshBasicMaterial
              color="green"
              transparent
              opacity={0.2}
              depthWrite={false}
              side={2}
            />
          </mesh>
        )}
        {fightMoveUnit && fightMovePhase && phase === 'Fight' && (
          <mesh
            rotation={[-Math.PI / 2, 0, 0]}
            position={[
              fightMoveUnit.x + UNIT_CENTER_OFFSET_INCHES - BOARD_WIDTH_3D / 2,
              0.04,
              fightMoveUnit.y + UNIT_CENTER_OFFSET_INCHES - BOARD_DEPTH_3D / 2,
            ]}
            raycast={() => null}
          >
            <circleGeometry args={[3, 64]} />
            <meshBasicMaterial
              color={fightMovePhase === 'pile-in' ? '#35ff70' : '#52dcff'}
              transparent
              opacity={0.2}
              depthWrite={false}
              side={2}
            />
          </mesh>
        )}
        {isCharging && chargingUnit && (
          <mesh
            rotation={[-Math.PI / 2, 0, 0]}
            position={[
              chargingUnit.x + UNIT_CENTER_OFFSET_INCHES - BOARD_WIDTH_3D / 2,
              0.04,
              chargingUnit.y + UNIT_CENTER_OFFSET_INCHES - BOARD_DEPTH_3D / 2,
            ]}
            raycast={() => null}
          >
            <circleGeometry args={[12, 96]} />
            <meshBasicMaterial
              color="#ff3030"
              transparent
              opacity={0.18}
              depthWrite={false}
              side={2}
            />
          </mesh>
        )}
        {phase === 'Fight' && fightUnits
          .filter(unit => unit.team !== fightActivePlayer)
          .filter(enemy => fightUnits.some(friendly =>
            friendly.team === fightActivePlayer
            && gameState.fight_available_unit_ids.includes(friendly.instance_id)
            && isWithinEngagementRange(enemy, friendly)
          ))
          .map(enemy => {
            const [x, , z] = to3D(
              enemy.x + UNIT_CENTER_OFFSET_INCHES,
              enemy.y + UNIT_CENTER_OFFSET_INCHES,
            );
            return (
              <mesh
                key={`fight-engagement-${enemy.instance_id}`}
                rotation={[-Math.PI / 2, 0, 0]}
                position={[x, 0.045, z]}
                raycast={() => null}
              >
                <ringGeometry args={[0.88, 1, 48]} />
                <meshBasicMaterial
                  color="#ff3030"
                  transparent
                  opacity={0.9}
                  depthWrite={false}
                  side={2}
                />
              </mesh>
            );
          })}
        {placementUnit
          && hoverPos
          && (
            phase === 'Deployment'
            || phase === 'Movement'
            || (phase === 'Fight' && fightMovePhase !== null)
          ) && (
          <group position={[hoverPos[0], 0, hoverPos[1]]} raycast={() => null}>
            {(() => {
              const modelCount = Math.max(1, Math.floor(placementUnit.model_count));
              const isSingleModel = modelCount === 1;
              const baseSize = Math.max(
                0.5,
                placementUnit.models?.[0]?.base_size ?? placementUnit.base_size ?? 1,
              );
              const color = isValidGhostPosition(hoverPos[0], hoverPos[1])
                ? '#35ff70'
                : '#ff3030';
              const formationRadius = isSingleModel
                ? 0
                : Math.min(2.2, Math.max(0.75, modelCount * 0.21));
              const baseRadius = baseSize / 2;
              const bodyRadius = isSingleModel ? 0.7 : 0.4;
              const modelHeight = isSingleModel ? 1.5 : 0.9;

              return (
                <>
                  {Array.from({ length: modelCount }, (_, modelIndex) => {
                    const angle = (2 * Math.PI * modelIndex) / modelCount;
                    const modelX = Math.cos(angle) * formationRadius;
                    const modelZ = Math.sin(angle) * formationRadius;
                    return (
                      <group
                        key={`ghost-model-${modelIndex}`}
                        position={[modelX, 0, modelZ]}
                        raycast={() => null}
                      >
                        <mesh position={[0, 0.06, 0]} castShadow={false}>
                          <cylinderGeometry args={[baseRadius, baseRadius, 0.12, 24]} />
                          <meshBasicMaterial
                            color={color}
                            transparent
                            opacity={0.4}
                            depthWrite={false}
                          />
                        </mesh>
                        <mesh position={[0, 0.2 + modelHeight / 2, 0]} castShadow={false}>
                          <coneGeometry args={[bodyRadius, modelHeight, 10]} />
                          <meshBasicMaterial
                            color={color}
                            transparent
                            opacity={0.4}
                            depthWrite={false}
                          />
                        </mesh>
                      </group>
                    );
                  })}
                  <mesh
                    rotation={[-Math.PI / 2, 0, 0]}
                    position={[0, 0.035, 0]}
                    raycast={() => null}
                  >
                    <ringGeometry args={[isSingleModel ? 1.2 : 1.8, isSingleModel ? 1.4 : 2, 48]} />
                    <meshBasicMaterial color={color} transparent opacity={0.85} side={2} />
                  </mesh>
                </>
              );
            })()}
          </group>
        )}
        {gameState.phase === 'Deployment' && [gameState.player_1_zone, gameState.player_2_zone].map((zone, index) => {
          const width = zone.width / BOARD_PIXELS_PER_INCH;
          const depth = zone.height / BOARD_PIXELS_PER_INCH;
          const [x, , z] = to3D(
            (zone.x + zone.width / 2) / BOARD_PIXELS_PER_INCH,
            (zone.y + zone.height / 2) / BOARD_PIXELS_PER_INCH,
          );
          const color = index === 0 ? '#00aa44' : '#dd3333';

          return (
            <mesh
              key={`deployment-zone-${index + 1}`}
              rotation={[-Math.PI / 2, 0, 0]}
              position={[x, 0.1, z]}
            >
              <planeGeometry args={[width, depth]} />
              <meshStandardMaterial
                color={color}
                transparent
                opacity={0.2}
                depthWrite={false}
                side={2}
              />
            </mesh>
          );
        })}
        {gameState.objectives.map(objective => {
          const [x, , z] = to3D(objective.x, objective.y);

          return (
            <group key={objective.id} position={[x, 0, z]}>
              <mesh position={[0, 0.12, 0]} receiveShadow>
                <cylinderGeometry args={[1.5, 1.5, 0.12, 32]} />
                <meshStandardMaterial
                  color="gold"
                  emissive="gold"
                  emissiveIntensity={2}
                  roughness={0.35}
                />
              </mesh>
              <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.2, 0]}>
                <torusGeometry args={[1.15, 0.12, 8, 32]} />
                <meshStandardMaterial
                  color="gold"
                  emissive="gold"
                  emissiveIntensity={2}
                />
              </mesh>
            </group>
          );
        })}
        {gameState.terrain.map(terrain => {
          const [x, , z] = to3D(
            terrain.x + terrain.width / 2,
            terrain.y + terrain.depth / 2,
          );
          if (terrain.floors?.length) {
            return <TerrainFloors key={terrain.id} terrain={terrain} position={[x, 0, z]} />;
          }
          const wallWidth = Math.min(0.8, terrain.width);
          const wallDepth = Math.min(0.8, terrain.depth);
          const fullHeight = Math.max(0.5, terrain.height);
          const walls = [
            {
              key: 'front',
              x: 0,
              z: -terrain.depth / 2 + wallDepth / 2,
              width: terrain.width,
              depth: wallDepth,
              height: fullHeight,
            },
            {
              key: 'left',
              x: -terrain.width / 2 + wallWidth / 2,
              z: terrain.depth * 0.12,
              width: wallWidth,
              depth: terrain.depth * 0.65,
              height: Math.max(0.5, fullHeight * 0.78),
            },
            {
              key: 'back',
              x: terrain.width * 0.27,
              z: terrain.depth / 2 - wallDepth / 2,
              width: terrain.width * 0.46,
              depth: wallDepth,
              height: Math.max(0.5, fullHeight * 0.58),
            },
            {
              key: 'right',
              x: terrain.width / 2 - wallWidth / 2,
              z: -terrain.depth * 0.12,
              width: wallWidth,
              depth: terrain.depth * 0.3,
              height: Math.max(0.5, fullHeight * 0.86),
            },
          ];

          return (
            <group key={terrain.id} position={[x, 0, z]}>
              <mesh
                position={[0, 0.16, 0]}
                rotation={[-0.04, 0.18, 0.03]}
                castShadow
                receiveShadow
              >
                <boxGeometry args={[
                  Math.max(0.5, terrain.width * 0.55),
                  0.32,
                  Math.max(0.5, terrain.depth * 0.5),
                ]} />
                <meshStandardMaterial color="#383b3e" roughness={1} />
                <Edges color="#65686b" />
              </mesh>
              {walls.map(wall => (
                <mesh
                  key={wall.key}
                  position={[wall.x, wall.height / 2, wall.z]}
                  castShadow
                  receiveShadow
                >
                  <boxGeometry args={[wall.width, wall.height, wall.depth]} />
                  <meshStandardMaterial color="#62666a" roughness={0.98} metalness={0} />
                  <Edges color="#74766e" />
                </mesh>
              ))}
              <mesh
                position={[
                  -terrain.width * 0.06,
                  Math.min(fullHeight * 0.22, 0.65),
                  terrain.depth * 0.05,
                ]}
                rotation={[0.08, -0.24, 0.12]}
                castShadow
                receiveShadow
              >
                <boxGeometry args={[
                  Math.max(0.35, terrain.width * 0.22),
                  Math.max(0.25, fullHeight * 0.35),
                  Math.max(0.35, terrain.depth * 0.18),
                ]} />
                <meshStandardMaterial color="#45494c" roughness={1} />
                <Edges color="#676a6d" />
              </mesh>
            </group>
          );
        })}
        {selectedWeapon
          && phase === 'Shooting'
          && targetingUnit
          && hoveredUnit
          && hoveredUnit.team !== targetingUnit.team
          && (() => {
            const attackerPosition = to3D(
              targetingUnit.x + UNIT_CENTER_OFFSET_INCHES,
              targetingUnit.y + UNIT_CENTER_OFFSET_INCHES,
            );
            const targetPosition = to3D(
              hoveredUnit.x + UNIT_CENTER_OFFSET_INCHES,
              hoveredUnit.y + UNIT_CENTER_OFFSET_INCHES,
            );
            const hasValidLineOfSight = hasLineOfSight(
              targetingUnit,
              hoveredUnit,
              gameState.terrain,
            );
            return (
              <Line
                points={[
                  [attackerPosition[0], 0.5, attackerPosition[2]],
                  [targetPosition[0], 0.5, targetPosition[2]],
                ]}
                color={hasValidLineOfSight ? '#32ff64' : '#ff3030'}
                lineWidth={2}
                raycast={() => null}
              />
            );
          })()}
        {units.map(unit => {
          const auraColor = getProjectedAuraColor(unit);
          if (!auraColor) return null;
          const [x, , z] = to3D(
            unit.x + UNIT_CENTER_OFFSET_INCHES,
            unit.y + UNIT_CENTER_OFFSET_INCHES,
          );
          return (
            <group
              key={`${unit.instance_id}-aura`}
              position={[x, 0.03, z]}
              rotation={[-Math.PI / 2, 0, 0]}
            >
              <mesh raycast={() => null}>
                <circleGeometry args={[AURA_RANGE_INCHES, 64]} />
                <meshBasicMaterial color={auraColor} transparent opacity={0.07} depthWrite={false} side={2} />
              </mesh>
              <mesh raycast={() => null}>
                <ringGeometry args={[AURA_RANGE_INCHES - 0.06, AURA_RANGE_INCHES, 96]} />
                <meshBasicMaterial color={auraColor} transparent opacity={0.45} depthWrite={false} side={2} />
              </mesh>
            </group>
          );
        })}
        {units.map(unit => {
          const [x, , z] = to3D(
            unit.x + UNIT_CENTER_OFFSET_INCHES,
            unit.y + UNIT_CENTER_OFFSET_INCHES,
          );
          const playerColor = unit.team === 1 ? '#3d9b54' : '#c84646';
          const isSelected = selectedUnit?.instance_id === unit.instance_id;
          const livingModels = unit.models?.filter(model => model.wounds > 0) ?? [];
          const renderedModels = livingModels.length > 0
            ? livingModels
            : [{
                model_id: `${unit.instance_id}-fallback`,
                x: unit.x,
                y: unit.y,
                wounds: 1,
                base_size: unit.base_size ?? 1,
              }];
          const modelCount = renderedModels.length;
          const isSingleModel = modelCount === 1;
          const isVehicle = unit.keywords.some(keyword =>
            ['vehicle', 'titanic'].includes(keyword.toLowerCase()),
          );
          const modelHeight = isSingleModel && isVehicle ? 1.4 : isSingleModel ? 1.5 : 0.9;
          const selectionRadius = Math.max(
            1.3,
            ...renderedModels.map(model =>
              Math.hypot(model.x - unit.x, model.y - unit.y) + model.base_size / 2 + 0.3,
            ),
          );
          const chargeDistance = chargingUnit
            ? Math.hypot(unit.x - chargingUnit.x, unit.y - chargingUnit.y)
            : Number.POSITIVE_INFINITY;
          const isChargeValidTarget = isCharging
            && chargingUnit !== null
            && unit.team !== chargingUnit.team
            && unit.current_wounds > 0
            && chargeDistance <= 12;
          const isChargeFriendly = isCharging
            && chargingUnit !== null
            && unit.team === chargingUnit.team;
          const isFightEligibleFriendly = phase === 'Fight'
            && unit.team === fightActivePlayer
            && gameState.fight_available_unit_ids.includes(unit.instance_id)
            && fightUnits.some(enemy =>
              enemy.team !== fightActivePlayer
              && isWithinEngagementRange(enemy, unit)
            );
          const weaponRange = Number.parseFloat(String(selectedWeapon?.range ?? ''));
          const weaponDistance = targetingUnit
            ? Math.hypot(unit.x - targetingUnit.x, unit.y - targetingUnit.y)
            : Number.POSITIVE_INFINITY;
          const isWeaponEnemyTarget = selectedWeapon !== null
            && phase === 'Shooting'
            && targetingUnit !== null
            && unit.team !== targetingUnit.team
            && unit.current_wounds > 0
            && unit.is_deployed
            && Number.isFinite(weaponRange)
            && weaponRange > 0
            && weaponDistance <= weaponRange
            && (allowedTargetIds === null || allowedTargetIds.includes(unit.instance_id))
            && hasLineOfSight(targetingUnit, unit, gameState.terrain);
          const isEnemyTarget = isTargeting
            && phase === 'Shooting'
            && targetingTeam !== null
            && unit.team !== targetingTeam
            && isWeaponEnemyTarget;
          const isWeaponFriendly = selectedWeapon !== null
            && phase === 'Shooting'
            && unit.team === activePlayer;
          const handleUnitSelection = () => {
            if (disembarkingUnit) return;
            if (isCharging) {
              if (chargingUnit && unit.team !== chargingUnit.team) {
                onChargeTarget(unit);
              }
              return;
            }
            if (phase === 'Fight' && fightMovePhase) return;
            if (phase === 'Fight' && unit.team === fightActivePlayer) {
              onUnitClick(unit);
              return;
            }
            if (selectedWeapon && phase === 'Shooting') {
              if (unit.team !== activePlayer) onTargetSelect(unit);
              return;
            }
            onUnitClick(unit);
          };
          const handleModelClick = (modelId: string) => {
            setHighlightedModelId(modelId);
            onModelSelect?.(unit.instance_id, modelId);
            if (modelHighlightTimeout.current !== null) {
              window.clearTimeout(modelHighlightTimeout.current);
            }
            modelHighlightTimeout.current = window.setTimeout(
              () => setHighlightedModelId(current => current === modelId ? null : current),
              900,
            );
            handleUnitSelection();
          };

          return (
            <group
              key={unit.instance_id}
              userData={{ boardUnit: true }}
              onClick={event => {
                event.stopPropagation();
                handleUnitSelection();
              }}
              onPointerDown={event => event.stopPropagation()}
              onPointerUp={event => event.stopPropagation()}
              onPointerEnter={() => setHoveredUnit(unit)}
              onPointerLeave={() => {
                setHoveredUnit(current =>
                  current?.instance_id === unit.instance_id ? null : current
                );
              }}
            >
              {renderedModels.map((model, modelIndex) => {
                const modelBaseSize = Math.max(0.5, model.base_size || unit.base_size || 1);
                const baseRadius = modelBaseSize / 2;
                const bodyRadius = Math.min(1, baseRadius * 0.68);
                const modelElevation = model.z ?? unit.z ?? 0;
                const isHull = isVehicle && modelBaseSize >= 2.4;
                const dragKey = `${unit.instance_id}/${model.model_id || modelIndex}`;
                const isModelHighlighted =
                  draggedModelId === dragKey || highlightedModelId === dragKey;
                const isModelDraggable =
                  phase === 'Movement'
                  && selectedUnit?.instance_id === unit.instance_id
                  && unit.team === activePlayer;

                return (
                  <ModelDragControls
                    key={dragKey}
                    position={[
                      model.x + UNIT_CENTER_OFFSET_INCHES - BOARD_WIDTH_3D / 2,
                      modelElevation,
                      model.y + UNIT_CENTER_OFFSET_INCHES - BOARD_DEPTH_3D / 2,
                    ]}
                    backendOrigin={[
                      BOARD_WIDTH_3D / 2 - UNIT_CENTER_OFFSET_INCHES,
                      BOARD_DEPTH_3D / 2 - UNIT_CENTER_OFFSET_INCHES,
                      0,
                    ]}
                    draggable={isModelDraggable}
                    showRing={draggedModelId === dragKey}
                    surfaceHeightAt={(boardX, boardY) => surfaceHeightAt(gameState.terrain, boardX, boardY)}
                    squadmates={renderedModels
                      .filter(other => other.model_id !== model.model_id)
                      .map(other => [other.x, other.y, other.z ?? unit.z ?? 0])}
                    onMove={async (nextX, nextY, nextZ) => {
                      await onModelMove(unit.instance_id, model.model_id, nextX, nextY, nextZ);
                      const level = Number(nextZ.toFixed(1));
                      if (Math.abs(nextZ - modelElevation) > 0.01) {
                        setElevationNotice(nextZ > modelElevation ? `Climbed to Z: ${level}` : `Dropped to Z: ${level}`);
                      }
                    }}
                    onError={error => {
                      setDragError(error.message);
                    }}
                    onDragStart={() => {
                      setDraggedModelId(dragKey);
                      setIsDragging(true);
                    }}
                    onDragEnd={() => {
                      setDraggedModelId(null);
                      setIsDragging(false);
                    }}
                  >
                    <mesh
                      position={[0, 0.06, 0]}
                      castShadow
                      receiveShadow
                      onPointerDown={event => {
                        if (!isModelDraggable) event.stopPropagation();
                      }}
                      onClick={event => {
                        event.stopPropagation();
                        handleModelClick(dragKey);
                      }}
                    >
                      <cylinderGeometry args={[baseRadius, baseRadius, 0.12, 24]} />
                      <meshStandardMaterial color="#111" roughness={0.72} />
                    </mesh>
                    <mesh
                      position={[0, 0.14, 0]}
                      castShadow
                      receiveShadow
                      onPointerDown={event => {
                        if (!isModelDraggable) event.stopPropagation();
                      }}
                      onClick={event => {
                        event.stopPropagation();
                        handleModelClick(dragKey);
                      }}
                    >
                      <cylinderGeometry args={[baseRadius * 0.88, baseRadius * 0.88, 0.04, 24]} />
                      <meshStandardMaterial color="#484b48" roughness={0.94} />
                    </mesh>
                    <mesh
                      position={[0, 0.2 + modelHeight / 2, 0]}
                      castShadow
                      onPointerDown={event => {
                        if (!isModelDraggable) event.stopPropagation();
                      }}
                      onClick={event => {
                        event.stopPropagation();
                        handleModelClick(dragKey);
                      }}
                    >
                      {isHull
                        ? <boxGeometry args={[modelBaseSize * 0.86, modelHeight, modelBaseSize * 0.62]} />
                        : <coneGeometry args={[bodyRadius, modelHeight, 10]} />}
                      <meshStandardMaterial
                        color={isWeaponFriendly ? '#27402d' : playerColor}
                        transparent={isWeaponFriendly}
                        opacity={isWeaponFriendly ? 0.4 : 1}
                        roughness={0.78}
                        emissive={
                          isModelHighlighted
                            ? '#52dcff'
                            : isSelected
                            ? '#ffd84a'
                            : isChargeValidTarget
                            ? '#ff1010'
                            : isChargeFriendly
                              ? '#14752b'
                              : isFightEligibleFriendly
                                ? '#b58a25'
                                : isWeaponEnemyTarget
                                  ? '#ff1010'
                                  : isWeaponFriendly
                                    ? '#14752b'
                                    : isEnemyTarget
                                      ? '#b40000'
                                      : '#000000'
                        }
                        emissiveIntensity={
                          isModelHighlighted
                            ? 1.5
                            : isSelected
                            ? 1.1
                            : isChargeValidTarget
                            ? 0.65
                            : isChargeFriendly
                              ? 0.28
                              : isFightEligibleFriendly
                                ? 0.45
                                : isWeaponEnemyTarget
                                  ? 0.75
                                  : isWeaponFriendly
                                    ? 0.28
                                    : isEnemyTarget
                                      ? 0.65
                                      : 0
                        }
                      />
                    </mesh>
                    {!isHull && (
                      <mesh
                        position={[0, 0.2 + modelHeight * 0.82, 0]}
                        castShadow
                        onPointerDown={event => {
                          if (!isModelDraggable) event.stopPropagation();
                        }}
                        onClick={event => {
                          event.stopPropagation();
                          handleModelClick(dragKey);
                        }}
                      >
                        <sphereGeometry args={[isSingleModel ? 0.28 : 0.17, 10, 8]} />
                        <meshStandardMaterial
                          color={isSingleModel ? '#c1a55a' : unit.team === 1 ? '#9dbb87' : '#d8a09a'}
                          transparent={isWeaponFriendly}
                          opacity={isWeaponFriendly ? 0.4 : 1}
                          roughness={0.72}
                          metalness={isSingleModel ? 0.35 : 0}
                          emissive={isModelHighlighted ? '#52dcff' : isSelected ? '#ffd84a' : '#000000'}
                          emissiveIntensity={isModelHighlighted ? 1.5 : isSelected ? 1.1 : 0}
                        />
                      </mesh>
                    )}
                    {isSingleModel && !isHull && (
                      <mesh
                        position={[0, 0.23, 0]}
                        rotation={[-Math.PI / 2, 0, 0]}
                        castShadow
                        onPointerDown={event => {
                          if (!isModelDraggable) event.stopPropagation();
                        }}
                        onClick={event => {
                          event.stopPropagation();
                          handleModelClick(dragKey);
                        }}
                      >
                        <torusGeometry args={[0.78, 0.07, 8, 24]} />
                        <meshStandardMaterial color="#d3ad55" metalness={0.65} roughness={0.35} />
                      </mesh>
                    )}
                    {modelElevation > 0 && (
                      <Billboard position={[0, 0.2 + modelHeight + 0.45, 0]}>
                        <Text
                          fontSize={0.5}
                          color="#9fe8ff"
                          outlineWidth={0.05}
                          outlineColor="#05070a"
                          anchorX="center"
                          anchorY="bottom"
                          raycast={() => null}
                        >
                          {`Z: ${Number(modelElevation.toFixed(1))}`}
                        </Text>
                      </Billboard>
                    )}
                  </ModelDragControls>
                );
              })}
              {(isSelected || isEnemyTarget || isWeaponEnemyTarget || isChargeValidTarget) && (
                <mesh
                  rotation={[-Math.PI / 2, 0, 0]}
                  position={[x, (unit.z ?? 0) + 0.035, z]}
                  raycast={() => null}
                >
                  <ringGeometry args={[selectionRadius, selectionRadius + 0.18, 48]} />
                  <meshBasicMaterial
                    color={
                      isEnemyTarget || isWeaponEnemyTarget || isChargeValidTarget
                        ? '#ff2727'
                        : '#f1c84b'
                    }
                    transparent
                    opacity={0.9}
                    side={2}
                  />
                </mesh>
              )}
              <Html center position={[x, (unit.z ?? 0) + modelHeight + 0.7, z]} distanceFactor={14}>
                <div
                  style={{
                    display: 'grid',
                    gap: '2px',
                    minWidth: 'max-content',
                    padding: '4px 7px',
                    border: '1px solid rgba(196, 160, 82, 0.7)',
                    background: 'rgba(5, 5, 7, 0.88)',
                    color: '#f0e8d0',
                    font: '11px sans-serif',
                    textAlign: 'center',
                    pointerEvents: 'none',
                  }}
                >
                  <span>{unit.name}</span>
                  <span>{unit.current_wounds}/{unit.max_wounds} W</span>
                  {unit.judgement_tokens > 0 && (
                    <span
                      style={{
                        justifySelf: 'center',
                        padding: '0 5px',
                        border: '1px solid #ffb0b0',
                        background: unit.team === 1 ? '#2f7d44' : '#a33a3a',
                        color: '#fff',
                        fontWeight: 700,
                      }}
                    >
                      J: {unit.judgement_tokens}
                    </span>
                  )}
                </div>
              </Html>
            </group>
          );
        })}
        {dragError && (
          <Html fullscreen>
            <div
              role="alert"
              style={{
                position: 'absolute',
                top: 20,
                left: '50%',
                transform: 'translateX(-50%)',
                padding: '10px 16px',
                border: '1px solid #e85a5a',
                borderRadius: 6,
                background: 'rgba(40, 8, 8, 0.94)',
                color: '#fff',
                font: 'bold 13px sans-serif',
                pointerEvents: 'none',
              }}
            >
              {dragError}
            </div>
          </Html>
        )}
        {elevationNotice && !dragError && (
          <Html fullscreen>
            <div
              role="status"
              style={{
                position: 'absolute',
                top: 20,
                left: '50%',
                transform: 'translateX(-50%)',
                padding: '10px 16px',
                border: '1px solid #52dcff',
                borderRadius: 6,
                background: 'rgba(5, 22, 30, 0.94)',
                color: '#e6faff',
                font: 'bold 13px sans-serif',
                pointerEvents: 'none',
              }}
            >
              {elevationNotice}
            </div>
          </Html>
        )}
        <OrbitControls
          makeDefault
          enabled={!isDragging}
          enablePan={true}
          enableZoom={true}
          enableRotate={true}
          target={[0, 0, 0]}
          minDistance={10}
          maxDistance={200}
          maxPolarAngle={Math.PI / 2.1}
        />
      </Canvas>
    </div>
  );
}
