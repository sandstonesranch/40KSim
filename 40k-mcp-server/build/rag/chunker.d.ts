import type { GameData } from "../data/types.js";
export interface Chunk {
    text: string;
    metadata: {
        type: "unit_overview" | "unit_weapons" | "unit_abilities" | "stratagem" | "enhancement" | "detachment_rule" | "faction_rule" | "unit_composition" | "core_rule";
        unitName?: string;
        detachment?: string;
        faction: string;
        source: string;
    };
}
export declare function generateAllChunks(data: GameData): Chunk[];
