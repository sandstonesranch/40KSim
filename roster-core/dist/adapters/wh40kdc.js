/**
 * WH40KDC Adapter
 *
 * Maps wh40kdc (Warhammer 40k Data Catalogue) data to roster-core types.
 * This allows using the community-maintained WH40K data with our roster builder.
 */
/**
 * Convert wh40kdc catalogue to roster-core CatalogueIndex
 */
export function createCatalogueIndex(wh40kdc) {
    const definitions = new Map();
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
        getDefinition: (id) => definitions.get(id),
    };
}
function addFactionToDefinitions(faction, definitions, catalogue) {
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
function addUnitToDefinitions(unit, definitions, parentId) {
    const unitDef = {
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
        const compDef = {
            id: `${unit.id}/composition`,
            name: 'Unit Composition',
            type: undefined,
            children: unit.composition.options.map(opt => opt.id),
            modifiers: [{ field: 'bundles-models', value: true }],
        };
        definitions.set(compDef.id, compDef);
        unitDef.children.push(compDef.id);
        for (const opt of unit.composition.options) {
            const optDef = {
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
        const choiceDef = {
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
                const optDef = {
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
        const abilityDef = {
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
        const transportDef = {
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
        const leaderDef = {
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
        const bodyguardDef = {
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
function addDetachmentToDefinitions(detachment, definitions) {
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
function addEnhancementToDefinitions(enhancement, definitions) {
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
function addStratagemToDefinitions(stratagem, definitions) {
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
export function buildCombatInput(unit, options, target) {
    const weapons = unit.profiles
        .filter(p => p.type === 'weapon')
        .map(p => profileToCombatWeapon(p, unit));
    return {
        target,
        weapons,
        options,
    };
}
function profileToCombatWeapon(profile, unit) {
    const chars = profile.characteristics;
    return {
        count: 1,
        attacks: parseDiceExpression(chars.attacks) ?? { dice: 1, sides: 6, bonus: 0 },
        skill: parseInt(chars.bs) ?? 3,
        strength: parseInt(chars.strength) ?? 4,
        ap: parseInt(chars.ap) ?? 0,
        damage: parseDiceExpression(chars.damage) ?? { dice: 1, sides: 6, bonus: 0 },
        torrent: chars.torrent === 'true',
        lethal: chars.lethalHits === 'true',
        sustained: parseDiceOrNumber(String(chars.sustainedHits)) ?? 0,
        devastating: chars.devastatingWounds === 'true',
        criticalWound: parseInt(chars.criticalWound) ?? 6,
        criticalHit: parseInt(chars.criticalHit) ?? 6,
        range: parseInt(chars.range) ?? 0,
        blast: parseInt(chars.blast) ?? 0,
    };
}
function parseDiceExpression(str) {
    if (!str)
        return null;
    const match = /^(\d*)[dD]([36])(?:\+(\d+))?$/.exec(str.replace(/\s/g, ''));
    if (!match)
        return null;
    return {
        dice: match[1] ? parseInt(match[1], 10) : 1,
        sides: parseInt(match[2], 10),
        bonus: parseInt(match[3] ?? '0', 10),
    };
}
function parseDiceOrNumber(str) {
    if (!str)
        return 0;
    const dice = parseDiceExpression(str);
    if (dice)
        return dice;
    const num = parseInt(str, 10);
    return isNaN(num) ? 0 : num;
}
/**
 * Create a default BuildContext from wh40kdc data
 */
export function createBuildContext(wh40kdc, roster) {
    return {
        depth: 10,
        roster,
        primaryCatalogueId: 'wh40kdc',
    };
}
