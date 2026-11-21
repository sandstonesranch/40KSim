import { readFile, readdir, stat } from "fs/promises";
import { join, dirname } from "path";
import { fileURLToPath } from "url";
const __dirname = dirname(fileURLToPath(import.meta.url));
const DATA_DIR = join(__dirname, "..", "..", "data");
async function loadJsonFile(filepath) {
    const content = await readFile(filepath, "utf-8");
    return JSON.parse(content);
}
async function fileExists(filepath) {
    try {
        await stat(filepath);
        return true;
    }
    catch {
        return false;
    }
}
async function getFactionDirs() {
    const entries = await readdir(DATA_DIR, { withFileTypes: true });
    return entries
        .filter((e) => e.isDirectory() && e.name !== "index")
        .map((e) => e.name);
}
async function loadFactionData(faction) {
    const dir = join(DATA_DIR, faction);
    const [units, stratagems, enhancements, detachments, factionRules] = await Promise.all([
        loadJsonFile(join(dir, "units.json")).catch(() => []),
        loadJsonFile(join(dir, "stratagems.json")).catch(() => []),
        loadJsonFile(join(dir, "enhancements.json")).catch(() => []),
        loadJsonFile(join(dir, "detachments.json")).catch(() => []),
        loadJsonFile(join(dir, "faction-rules.json")).catch(() => []),
    ]);
    // Inject faction field into items that may not have it from older data
    for (const u of units)
        u.faction = u.faction || faction;
    for (const s of stratagems)
        s.faction = s.faction || faction;
    for (const e of enhancements)
        e.faction = e.faction || faction;
    for (const d of detachments)
        d.faction = d.faction || faction;
    for (const r of factionRules)
        r.faction = r.faction || faction;
    return { units, stratagems, enhancements, detachments, factionRules };
}
export async function loadAllData() {
    const factionDirs = await getFactionDirs();
    const allUnits = [];
    const allStratagems = [];
    const allEnhancements = [];
    const allDetachments = [];
    const allFactionRules = [];
    // Load all factions in parallel
    const factionResults = await Promise.all(factionDirs.map((faction) => loadFactionData(faction)));
    for (const result of factionResults) {
        allUnits.push(...result.units);
        allStratagems.push(...result.stratagems);
        allEnhancements.push(...result.enhancements);
        allDetachments.push(...result.detachments);
        allFactionRules.push(...result.factionRules);
    }
    // Load core rules if available
    const coreRulesPath = join(DATA_DIR, "core-rules.json");
    const coreRules = (await fileExists(coreRulesPath))
        ? await loadJsonFile(coreRulesPath)
        : [];
    console.error(`Loaded ${factionDirs.length} factions: ` +
        `${allUnits.length} units, ${allStratagems.length} stratagems, ` +
        `${allEnhancements.length} enhancements, ${allDetachments.length} detachments, ` +
        `${allFactionRules.length} faction rules, ${coreRules.length} core rules`);
    return {
        units: allUnits,
        stratagems: allStratagems,
        enhancements: allEnhancements,
        detachments: allDetachments,
        factionRules: allFactionRules,
        coreRules,
    };
}
