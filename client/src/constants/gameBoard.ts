export const BOARD_WIDTH = 900;
export const BOARD_HEIGHT = 660;
export const BOARD_PIXELS_PER_INCH = 10;
export const UNIT_CENTER_OFFSET_PIXELS = 40;
export const UNIT_CENTER_OFFSET_INCHES =
  UNIT_CENTER_OFFSET_PIXELS / BOARD_PIXELS_PER_INCH;
export const AURA_RANGE_INCHES = 6;

const SYNAPSE_AURA_COLOR = '#b98cff';
const SHADOW_OF_CHAOS_AURA_COLOR = '#ff6b5e';

/** Colour of the aura a unit projects, or null if it projects none. */
export function getProjectedAuraColor(unit: { keywords: string[]; faction_id: string }): string | null {
  if (unit.keywords.some(keyword => keyword.toLowerCase() === 'synapse')) {
    return SYNAPSE_AURA_COLOR;
  }
  const factionId = unit.faction_id.split('|', 1)[0].trim().toLowerCase().replaceAll(' ', '-');
  return factionId === 'chaos-daemons' ? SHADOW_OF_CHAOS_AURA_COLOR : null;
}
