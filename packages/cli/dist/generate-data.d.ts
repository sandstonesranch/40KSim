import type { wahapedia, depot } from '@depot/core';
declare const generateData: (data: wahapedia.Data) => {
    factions: depot.Faction[];
    coreStratagems: depot.Stratagem[];
    dataVersion: string | undefined;
};
export default generateData;
