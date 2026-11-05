type PositionedUnit = {
  x: number;
  y: number;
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

export function hasLineOfSight(
  attacker: PositionedUnit,
  target: PositionedUnit,
  terrainList: TerrainBounds[],
) {
  const targetPoints = [
    [target.x, target.y],
    [target.x - 15, target.y - 15],
    [target.x + 15, target.y + 15],
  ] as const;
  const blockingTerrain = terrainList.filter(terrain => terrain.blocks_los);

  return targetPoints.some(([endX, endY]) => {
    const startX = attacker.x;
    const startY = attacker.y;
    const deltaX = (endX - startX) * 0.9;
    const deltaY = (endY - startY) * 0.9;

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
  });
}
