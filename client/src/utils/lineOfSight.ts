type PositionedUnit = {
  x: number;
  y: number;
  base_size?: number;
  models?: {
    x: number;
    y: number;
    wounds: number;
    base_size: number;
  }[];
  keywords?: string[];
};

type TerrainBounds = {
  x: number;
  y: number;
  width: number;
  depth: number;
  blocks_los: boolean;
  type: string;
  height: number;
};

function livingFootprints(unit: PositionedUnit) {
  const models = unit.models?.filter(model => model.wounds > 0) ?? [];
  return models.length > 0
    ? models
    : [{ x: unit.x, y: unit.y, wounds: 1, base_size: unit.base_size ?? 1 }];
}

/**
 * Horizontal distance between the two units' closest models, base edge to base edge.
 * Matches get_closest_model_distance on the server.
 */
export function getClosestModelDistance(unitA: PositionedUnit, unitB: PositionedUnit) {
  let closest = Infinity;
  for (const a of livingFootprints(unitA)) {
    for (const b of livingFootprints(unitB)) {
      const gap = Math.hypot(a.x - b.x, a.y - b.y) - (a.base_size + b.base_size) / 2;
      closest = Math.min(closest, Math.max(0, gap));
    }
  }
  return closest;
}

export const ENGAGEMENT_RANGE_INCHES = 2;

/**
 * The one Engagement Range test: the units' closest bases are within 2".
 * Matches within_engagement_range on the server, for fighting, shooting and moving.
 */
export function isWithinEngagementRange(unitA: PositionedUnit, unitB: PositionedUnit) {
  return getClosestModelDistance(unitA, unitB) <= ENGAGEMENT_RANGE_INCHES + 1e-9;
}

export function hasLineOfSight(
  attacker: PositionedUnit,
  target: PositionedUnit,
  terrainList: TerrainBounds[],
) {
  const baseEdgePoints = (unit: PositionedUnit): [number, number][] => {
    const models = unit.models?.filter(model => model.wounds > 0) ?? [];
    const footprints = models.length > 0
      ? models
      : [{
          x: unit.x,
          y: unit.y,
          wounds: 1,
          base_size: unit.base_size ?? 1,
        }];
    return footprints.flatMap(model =>
      Array.from({ length: 8 }, (_, index) => {
        const angle = (index * Math.PI) / 4;
        const radius = Math.max(0, model.base_size) / 2;
        return [
          model.x + Math.cos(angle) * radius,
          model.y + Math.sin(angle) * radius,
        ];
      })
    );
  };
  const attackerPoints = baseEdgePoints(attacker);
  const targetPoints = baseEdgePoints(target);
  const ignoresDense = attacker.keywords?.some(keyword =>
    ['ignore dense', 'ignores dense', 'ignore obscuring'].includes(keyword.toLowerCase()),
  ) ?? false;
  const blockingTerrain = terrainList.filter(terrain =>
    terrain.blocks_los || (terrain.type.toLowerCase() === 'dense' && !ignoresDense),
  );

  return attackerPoints.some(([startX, startY]) =>
    targetPoints.some(([endX, endY]) => {
      const deltaX = endX - startX;
      const deltaY = endY - startY;

      return !blockingTerrain.some(terrain => {
        if (terrain.type === 'barricade' && terrain.height === 1 && attacker.y > target.y) {
          return false;
        }

        const insetX = Math.min(0.5, terrain.width / 2);
        const insetY = Math.min(0.5, terrain.depth / 2);
        const bounds: [number, number, number, number][] = [
          [startX, deltaX, terrain.x + insetX, terrain.x + terrain.width - insetX],
          [startY, deltaY, terrain.y + insetY, terrain.y + terrain.depth - insetY],
        ];
        let lowerBound = 0;
        let upperBound = 1;

        for (const [origin, direction, minimum, maximum] of bounds) {
          if (direction === 0) {
            if (origin < minimum || origin > maximum) return false;
            continue;
          }
          let entry = (minimum - origin) / direction;
          let exit = (maximum - origin) / direction;
          if (entry > exit) [entry, exit] = [exit, entry];
          lowerBound = Math.max(lowerBound, entry);
          upperBound = Math.min(upperBound, exit);
          if (lowerBound > upperBound) return false;
        }

        return lowerBound <= upperBound;
      });
    })
  );
}
