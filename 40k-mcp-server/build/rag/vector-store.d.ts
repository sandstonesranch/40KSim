import type { Chunk } from "./chunker.js";
export interface ChunkMetadata {
    [key: string]: string;
    text: string;
    type: string;
    unitName: string;
    detachment: string;
    faction: string;
    source: string;
}
export declare function buildIndex(chunks: Chunk[]): Promise<void>;
export interface SearchResult {
    text: string;
    score: number;
    metadata: ChunkMetadata;
}
export declare function queryIndex(query: string, topK?: number, typeFilter?: string): Promise<SearchResult[]>;
export declare function isIndexReady(): Promise<boolean>;
