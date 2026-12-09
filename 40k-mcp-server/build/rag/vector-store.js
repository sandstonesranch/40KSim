import { LocalIndex } from "vectra";
import { join, dirname } from "path";
import { fileURLToPath } from "url";
import { embedText, embedBatch } from "./embeddings.js";
const __dirname = dirname(fileURLToPath(import.meta.url));
const INDEX_DIR = join(__dirname, "..", "..", "data", "index");
let index = null;
function getIndex() {
    if (!index) {
        index = new LocalIndex(INDEX_DIR);
    }
    return index;
}
export async function buildIndex(chunks) {
    const idx = getIndex();
    if (await idx.isIndexCreated()) {
        await idx.deleteIndex();
    }
    await idx.createIndex({
        version: 1,
        metadata_config: {
            indexed: ["type", "faction"],
        },
    });
    console.error(`Generating embeddings for ${chunks.length} chunks...`);
    const texts = chunks.map((c) => c.text);
    const vectors = await embedBatch(texts);
    console.error("Inserting into vector index...");
    await idx.beginUpdate();
    for (let i = 0; i < chunks.length; i++) {
        const chunk = chunks[i];
        await idx.insertItem({
            vector: vectors[i],
            metadata: {
                text: chunk.text,
                type: chunk.metadata.type,
                unitName: chunk.metadata.unitName ?? "",
                detachment: chunk.metadata.detachment ?? "",
                faction: chunk.metadata.faction ?? "",
                source: chunk.metadata.source,
            },
        });
    }
    await idx.endUpdate();
    console.error(`Index built with ${chunks.length} items.`);
}
export async function queryIndex(query, topK = 5, typeFilter) {
    const idx = getIndex();
    if (!(await idx.isIndexCreated())) {
        throw new Error("Vector index not found. Run 'npm run build-index' first.");
    }
    const queryVector = await embedText(query);
    const filter = typeFilter ? { type: { $eq: typeFilter } } : undefined;
    const results = await idx.queryItems(queryVector, query, topK, filter);
    return results.map((r) => ({
        text: r.item.metadata.text,
        score: r.score,
        metadata: r.item.metadata,
    }));
}
export async function isIndexReady() {
    const idx = getIndex();
    return idx.isIndexCreated();
}
