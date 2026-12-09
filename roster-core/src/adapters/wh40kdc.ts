/**
 * WH40KDC Adapter
 * 
 * Maps wh40kdc (Warhammer 40k Data Catalogue) data to roster-core types.
 * This allows using the community-maintained WH40K data with our roster builder.
 */

import type { 
  CatalogueIndex, 
  Definition, 
  Option,
  Selection,
  UnitSize,
  UnitChoice,
  UnitChoiceOption,
  UnitToggle,
  BuildContext,
  ChoiceOptions,
  RosterPick,
  CombatInput,
  CombatWeapon,
  CombatOptions,
  CombatPhase,
  DiceExpression
} from '../types';

// wh40kdc types (simplified)
export interface WH40KDCatalogue {
  factions: WH40KDFaction[];
  rules: WH40KDRule[];
  detachments: WH40KDDetachment[];
  enhancements: WH40KDEnhancement[];
  stratagems: WH40KDStratagem[];
}

export interface WH40KDFaction {
  id: string;
  name: string;
  subfactions: WH40KDSubfaction[];
  units: WH40KDUnit[];
}

export interface WH40KDSubfaction {
  id: string;
  name: string;
  units: WH40KDUnit[];
}

export interface WH40KDUnit {
  id: string;
  name: string;
  points: number;
  models: number;
  minModels: number;
  maxModels: number;
  keywords: string[];
  profiles: WH40KDProfile[];
  wargear: WH40KDWargear[];
  abilities: WH40KDAbility[];
  composition?: WH40KDComposition;
  transport?: WH40KDTransport;
  leader?: WH40KDLeader;
  bodyguard?: WH40KDBodyguard;
}

export interface WH40KDProfile {
  id: string;
  name: string;
  type: 'model' | 'weapon' | 'ability';
  characteristics: Record<string, number | string>;
}

export interface WH40KDWargear {
  id: string;
  name: string;
  points: number;
  profiles: WH40KDProfile[];
  options?: WH40KDWargearOption[];
}

export interface WH40KDWargearOption {
  id: string;
  name: string;
  points: number;
  replaces?: string;
}

export interface WH40KDAbility {
  id: string;
  name: string;
  description: string;
}

export interface WH40KDComposition {
  options: WH40KDCompositionOption[];
}

export interface WH40KDCompositionOption {
  id: string;
  name: string;
  modelCount: number;
  points: number;
}

export interface WH40KDTransport {
  capacity: number;
  keywords: string[];
}

export interface WH40KDLeader {
  unitId: string;
  keywords: string[];
}

export interface WH40KDBodyguard {
  unitId: string;
  keywords: string[];
}

export interface WH40KDRule {
  id: string;
  name: string;
  description: string;
}

export interface WH40KDDetachment {
  id: string;
  name: string;
  points: number;
  detachmentPoints: number;
  rules: string[];
  enhancements: string[];
}

export interface WH40KDEnhancement {
  id: string;
  name: string;
  description: string;
  cost: number;
  detachmentId: string;
}

export interface WH40KDStratagem {
  id: string;
  name: string;
  description: string;
  cost: number;
  detachmentId?: string;
}

/**
 * Convert wh40kdc catalogue to roster-core CatalogueIndex
 */
export function createCatalogueIndex(wh40kdc: WH40KDCatalogue): CatalogueIndex {
  const definitions = new Map<string, Definition>();
  
  // Add factions as root definitions
  for (const faction of wh40kdc.factions) {
    addFactionToDefinitions(faction, definitions, wh40kdc);
  }
  
  // Add detachments
  for (const detachment of wh40kdc.detachments) {
    addDetachmentToDefinitions(detachment, definitions);
  }
  
  // Add enhancements
  for (const enhancement of wh40kdc.enhancements) {
    addEnhancementToDefinitions(enhancement, definitions);
  }
  
  // Add stratagems
  for (const stratagem of wh40kdc.stratagems) {
    addStratagemToDefinitions(stratagem, definitions);
  }
  
  return {
    definitions,
    getDefinition: (id: string) => definitions.get(id),
  };
}

function addFactionToDefinitions(
  faction: WH40KDFaction,
  definitions: Map<string, Definition>,
  catalogue: WH40KDCatalogue
): void {
  // Add faction
  definitions.set(faction.id, {
    id: faction.id,
    name: faction.name,
    type: 'unit',
    children: [],
    keywords: [faction.id],
    modifiers: [],
  });
  
  // Add subfactions
  for (const subfaction of faction.subfactions) {
    definitions.set(subfaction.id, {
      id: subfaction.id,
      name: subfaction.name,
      type: 'unit',
      children: [],
      keywords: [faction.id, subfaction.id],
      modifiers: [],
    });
    
    // Add units
    for (const unit of subfaction.units) {
      addUnitToDefinitions(unit, definitions, subfaction.id);
    }
  }
  
  // Add faction-level units
  for (const unit of faction.units) {
    addUnitToDefinitions(unit, definitions, faction.id);
  }
}

function addUnitToDefinitions(
  unit: WH40KDUnit,
  definitions: Map<string, Definition>,
  parentId: string
): void {
  const unitDef: Definition = {
    id: unit.id,
    name: unit.name,
    type: 'unit',
    children: [],
    keywords: unit.keywords,
    points: unit.points,
    modifiers: [
      { field: 'min', value: unit.minModels },
      { field: 'max', value: unit.maxModels },
    ],
    profiles: unit.profiles.map(p => ({
      id: p.id,
      name: p.name,
      typeName: p.type,
      characteristics: p.characteristics,
    })),
  };
  
  // Add composition if present
  if (unit.composition) {
    const compDef: Definition = {
      id: `${unit.id}/composition`,
      name: 'Unit Composition',
      type: undefined,
      children: unit.composition.options.map(opt => opt.id),
      modifiers: [{ field: 'bundles-models', value: true }],
    };
    definitions.set(compDef.id, compDef);
    unitDef.children.push(compDef.id);
    
    for (const opt of unit.composition.options) {
      const optDef: Definition = {
        id: opt.id,
        name: opt.name,
        type: 'model',
        children: [],
        modifiers: [
          { field: 'model-count', value: opt.modelCount },
          { field: 'points', value: opt.points },
        ],
      };
      definitions.set(optDef.id, optDef);
    }
  }
  
  // Add wargear choices
  for (const wargear of unit.wargear) {
    const choiceId = `${unit.id}/wargear/${wargear.id}`;
    const choiceDef: Definition = {
      id: choiceId,
      name: wargear.name,
      type: undefined,
      children: wargear.options?.map(o => o.id) ?? [],
      modifiers: [],
    };
    definitions.set(choiceDef.id, choiceDef);
    unitDef.children.push(choiceId);
    
    if (wargear.options) {
      for (const opt of wargear.options) {
        const optDef: Definition = {
          id: opt.id,
          name: opt.name,
          type: 'upgrade',
          children: [],
          points: opt.points,
          modifiers: opt.replaces ? [{ field: 'replaces', value: opt.replaces }] : [],
        };
        definitions.set(optDef.id, optDef);
      }
    }
  }
  
  // Add abilities
  for (const ability of unit.abilities) {
    const abilityDef: Definition = {
      id: `${unit.id}/ability/${ability.id}`,
      name: ability.name,
      type: 'upgrade',
      children: [],
      modifiers: [
        { field: 'description', value: ability.description },
      ],
    };
    definitions.set(abilityDef.id, abilityDef);
    unitDef.children.push(abilityDef.id);
  }
  
  // Add transport
  if (unit.transport) {
    const transportDef: Definition = {
      id: `${unit.id}/transport`,
      name: 'Transport',
      type: 'upgrade',
      children: [],
      modifiers: [
        { field: 'transport-capacity', value: unit.transport.capacity },
        { field: 'transport-keywords', value: unit.transport.keywords },
      ],
    };
    definitions.set(transportDef.id, transportDef);
    unitDef.children.push(transportDef.id);
  }
  
  // Add leader
  if (unit.leader) {
    const leaderDef: Definition = {
      id: `${unit.id}/leader`,
      name: 'Leader',
      type: 'upgrade',
      children: [unit.leader.unitId],
      modifiers: [
        { field: 'leader-keywords', value: unit.leader.keywords },
      ],
    };
    definitions.set(leaderDef.id, leaderDef);
    unitDef.children.push(leaderDef.id);
  }
  
  // Add bodyguard
  if (unit.bodyguard) {
    const bodyguardDef: Definition = {
      id: `${unit.id}/bodyguard`,
      name: 'Bodyguard',
      type: 'upgrade',
      children: [unit.bodyguard.unitId],
      modifiers: [
        { field: 'bodyguard-keywords', value: unit.bodyguard.keywords },
      ],
    };
    definitions.set(bodyguardDef.id, bodyguardDef);
    unitDef.children.push(bodyguardDef.id);
  }
  
  definitions.set(unit.id, unitDef);
  
  // Add to parent
  const parent = definitions.get(parentId);
  if (parent) {
    parent.children.push(unit.id);
  }
}

function addDetachmentToDefinitions(detachment: WH40KDDetachment, definitions: Map<string, Definition>): void {
  definitions.set(detachment.id, {
    id: detachment.id,
    name: detachment.name,
    type: 'upgrade',
    children: [],
    points: detachment.points,
    modifiers: [
      { field: 'detachment-points', value: detachment.detachmentPoints },
      { field: 'detachment-rules', value: detachment.rules },
      { field: 'detachment-enhancements', value: detachment.enhancements },
    ],
  });
}

function addEnhancementToDefinitions(enhancement: WH40KDEnhancement, definitions: Map<string, Definition>): void {
  definitions.set(enhancement.id, {
    id: enhancement.id,
    name: enhancement.name,
    type: 'upgrade',
    children: [],
    points: enhancement.cost,
    modifiers: [
      { field: 'enhancement-description', value: enhancement.description },
      { field: 'enhancement-detachment', value: enhancement.detachmentId },
    ],
  });
}

function addStratagemToDefinitions(stratagem: WH40KDStratagem, definitions: Map<string, Definition>): void {
  definitions.set(stratagem.id, {
    id: stratagem.id,
    name: stratagem.name,
    type: 'upgrade',
    children: [],
    points: stratagem.cost,
    modifiers: [
      { field: 'stratagem-description', value: stratagem.description },
      ...(stratagem.detachmentId ? [{ field: 'stratagem-detachment', value: stratagem.detachmentId }] : []),
    ],
  });
}

/**
 * Build a CombatInput from a wh40kdc unit for the simulator
 */
export function buildCombatInput(
  unit: WH40KDUnit,
  options: CombatOptions,
  target: CombatInput['target']
): CombatInput {
  const weapons: CombatWeapon[] = unit.profiles
    .filter(p => p.type === 'weapon')
    .map(p => profileToCombatWeapon(p, unit));
  
  return {
    target,
    weapons,
    options,
  };
}

function profileToCombatWeapon(profile: WH40KDProfile, unit: WH40KDUnit): CombatWeapon {
  const chars = profile.characteristics;
  
  return {
    count: 1,
    attacks: parseDiceExpression(chars.attacks as string) ?? { dice: 1, sides: 6, bonus: 0 },
    skill: parseInt(chars.bs as string) ?? 3,
    strength: parseInt(chars.strength as string) ?? 4,
    ap: parseInt(chars.ap as string) ?? 0,
    damage: parseDiceExpression(chars.damage as string) ?? { dice: 1, sides: 6, bonus: 0 },
    torrent: chars.torrent === 'true',
    lethal: chars.lethalHits === 'true',
    sustained: parseDiceOrNumber(String(chars.sustainedHits)) ?? 0,
    devastating: chars.devastatingWounds === 'true',
    criticalWound: parseInt(chars.criticalWound as string) ?? 6,
    criticalHit: parseInt(chars.criticalHit as string) ?? 6,
    range: parseInt(chars.range as string) ?? 0,
    blast: parseInt(chars.blast as string) ?? 0,
  };
}

function parseDiceExpression(str: string): DiceExpression | null {
  if (!str) return null;
  const match = /^(\d*)[dD]([36])(?:\+(\d+))?$/.exec(str.replace(/\s/g, ''));
  if (!match) return null;
  return {
    dice: match[1] ? parseInt(match[1], 10) : 1,
    sides: parseInt(match[2], 10) as 3 | 6,
    bonus: parseInt(match[3] ?? '0', 10),
  };
}

function parseDiceOrNumber(str: string | undefined): DiceExpression | number {
  if (!str) return 0;
  const dice = parseDiceExpression(str);
  if (dice) return dice;
  const num = parseInt(str, 10);
  return isNaN(num) ? 0 : num;
}

/**
 * Create a default BuildContext from wh40kdc data
 */
export function createBuildContext(
  wh40kdc: WH40KDCatalogue,
  roster?: Selection[]
): BuildContext {
  return {
    depth: 10,
    roster,
    primaryCatalogueId: 'wh40kdc',
  };
}