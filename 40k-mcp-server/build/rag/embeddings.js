let extractor = null;
async function getExtractor() {
    if (!extractor) {
        console.error("Loading embedding model (first run downloads ~80MB)...");
        const { pipeline } = await import("@huggingface/transformers");
        extractor = (await pipeline("feature-extraction", "Xenova/all-MiniLM-L6-v2", { dtype: "fp32" }));
        console.error("Embedding model loaded.");
    }
    return extractor;
}
export async function embedText(text) {
    const ext = await getExtractor();
    const output = await ext(text, { pooling: "mean", normalize: true });
    const result = output.tolist();
    return result[0];
}
export async function embedBatch(texts) {
    const ext = await getExtractor();
    const results = [];
    // Process in batches of 32 to avoid OOM
    const batchSize = 32;
    for (let i = 0; i < texts.length; i += batchSize) {
        const batch = texts.slice(i, i + batchSize);
        const output = await ext(batch, { pooling: "mean", normalize: true });
        const list = output.tolist();
        results.push(...list);
        if (texts.length > batchSize) {
            console.error(`  Embedded ${Math.min(i + batchSize, texts.length)}/${texts.length} chunks`);
        }
    }
    return results;
}
