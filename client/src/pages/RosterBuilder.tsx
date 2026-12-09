import { startTransition, useState, useEffect, useRef, useMemo, type ChangeEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import '../App.css';

const API_URL = import.meta.env.VITE_API_URL;
import RulesText from '../components/RulesText';
import CanLeadUnitList from '../components/CanLeadUnitList';

const cleanMarkdown = (text: string | undefined | null) => {
  if (!text || typeof text !== 'string') return "";
  return text
    .replace(/#{1,6}\s/g, '')
    .replace(/\*\*/g, '')
    .replace(/\*/g, '')
    .replace(/\^\^/g, '')
    .replace(/\[Mode:.*?\]\n?/gi, '')
    .replace(/Game: Warhammer 40,000.*?\n?/gi, '')
    .replace(/^>.*$/gm, '')
    .replace(/^Effect\n/gi, '')
    .replace(/Detachment Ability:\s?/gi, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
};

type Faction = { id: string; name: string; subfactions: string[]; };
type Detachment = { id: string; name: string; detachment_points?: number; };
type Unit = { id: string; name: string; points: number; };
type GroupedUnits = { [key: string]: Unit[]; };
type WargearSelection = { name: string; replaced: string[]; quantity: number };
type RosterItem = Unit & { instanceId: string; size: number; is_warlord: boolean; wargear: WargearSelection[]; keywords: string[]; enhancement: any | null; attached_to?: string | null; assigned_detachment: string; };

// Used when the API does not send detachment_points for a detachment.
const DEFAULT_DETACHMENT_POINTS = 3;

// 11th Edition DP budget: 2 DP up to 1000 pts (Incursion), 3 DP from 2000 pts (Strike Force).
const getDetachmentPointLimit = (pointsLimit: number) => (pointsLimit > 1000 ? 3 : 2);

// /api/detachments keeps a subfaction's own detachments (e.g. a Chapter's) apart.
type DetachmentList = {
  faction_id: string;
  faction_name: string;
  subfaction: string | null;
  generic_detachments: Detachment[];
  subfaction_detachments: Detachment[];
};

const isDetachmentList = (value: unknown): value is DetachmentList =>
  isRecord(value)
  && Array.isArray(value.generic_detachments)
  && Array.isArray(value.subfaction_detachments);

const readDetachmentList = (data: Record<string, unknown>): string[] | undefined => {
  if (Array.isArray(data.selectedDetachments)) {
    return data.selectedDetachments.filter((id): id is string => typeof id === 'string' && id !== '');
  }
  // Rosters saved before 11th Edition stored a single detachment.
  if (typeof data.selectedDetachment === 'string') {
    return data.selectedDetachment ? [data.selectedDetachment] : [];
  }
  return undefined;
};
type Violation = { code: string; severity: string; message: string; entry_id?: string; };
type Suggestion = { missing_role: string; suggested_unit_id: string; suggested_unit_name: string; points: number; reason: string; };
type WargearOption = {
  replaces: string[];
  choices: string[];
  is_free: boolean;
  model_constraint?: { any_number?: boolean; max_count?: number; model_name?: string };
  quantity_limit_by_size?: Record<string, number>;
};

const normalizeWargear = (wargear: unknown): WargearSelection[] => {
  if (!Array.isArray(wargear)) return [];

  return wargear.flatMap((item): WargearSelection[] => {
    if (typeof item === 'string') return [{ name: item, replaced: [], quantity: 1 }];
    if (
      typeof item === 'object' &&
      item !== null &&
      'name' in item &&
      typeof item.name === 'string'
    ) {
      return [{
        name: item.name,
        replaced: 'replaced' in item && Array.isArray(item.replaced)
          ? item.replaced.filter((name: unknown): name is string => typeof name === 'string')
          : [],
        quantity: 'quantity' in item && typeof item.quantity === 'number' && Number.isInteger(item.quantity) && item.quantity > 0
          ? item.quantity
          : 1,
      }];
    }
    return [];
  });
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

// A RosterItem's enhancement is stored as an object ({ id, name, cost }) from the
// datasheet, but older/imported rosters may store just a name string. The backend
// /api/validate expects a plain string name, so normalize every read through these.
const getEnhancementName = (enhancement: any | null): string | null => {
  if (!enhancement) return null;
  if (typeof enhancement === 'string') return enhancement;
  if (isRecord(enhancement) && typeof enhancement.name === 'string') return enhancement.name;
  return null;
};

const getEnhancementId = (enhancement: any | null): string | null => {
  if (!enhancement) return null;
  if (typeof enhancement === 'string') return enhancement;
  if (isRecord(enhancement) && typeof enhancement.id === 'string') return enhancement.id;
  return null;
};

// Dedup key that matches the backend: duplicate enhancements are compared by name.
const getEnhancementKey = (enhancement: any | null): string | null =>
  getEnhancementId(enhancement) ?? getEnhancementName(enhancement);

const getEnhancementCost = (enhancement: any | null): number => {
  if (!enhancement || typeof enhancement === 'string') return 0;
  return Number(enhancement.cost) || 0;
};

type DetachmentDetails = {
  id?: string;
  name: string;
  army_rule?: { name?: string; description?: string };
  army_rules?: { name?: string; description?: string; source?: string }[];
  rules?: {
    name?: string;
    description?: string;
    source?: 'mcp' | 'ability-dsl' | 'ability-dsl-untranslated' | '40kdc-ability-dsl' | 'pending';
  }[];
  stratagems?: { id?: string; name?: string; cp_cost?: number | string; description?: string }[];
  enhancements?: { id?: string; name?: string; cost?: number | string; description?: string }[];
  error?: string;
};

type UnitDetails = {
  id: string;
  name: string;
  keywords: string[];
  game_version?: { edition?: string; dataslate?: string };
  stats: { M: string; T: string; SV: string; INV: number | null; W: string; LD: string; OC: string; };
  weapons: { id: string; profile_index: number; name: string; stats: any; keywords: string[]; is_melee?: boolean }[];
  wargear_options?: WargearOption[];
  available_enhancements: any[];
  abilities: { name: string; text: string }[];
  points_options: {
    cost: number;
    models: number;
    unit_count_min?: number | null;
    unit_count_max?: number | null;
  }[];
};

const applicablePointsTier = (
  options: UnitDetails['points_options'],
  models: number,
  copyCount: number,
) => options.find(option =>
  option.models === models
  && copyCount >= (option.unit_count_min ?? 1)
  && (option.unit_count_max == null || copyCount <= option.unit_count_max)
);

type RosterExpandedDetails = {
  status: 'loading' | 'loaded' | 'error';
  abilities: { name: string; text: string }[];
  wargearOptions: WargearOption[];
  error?: string;
};

type FieldManualTab = 'army-rule' | 'detachment-rule' | 'enhancements' | 'stratagems';

type SavedRosterData = {
  roster?: RosterItem[];
  selectedFaction?: string;
  selectedDetachments?: string[];
  pointsLimit?: number;
  forceDisposition?: string;
};

/* --- Small inline icons for the datasheet browser and datacard --- */
function IconSearch() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.5-3.5" />
    </svg>
  );
}

function IconChevron({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m9 6 6 6-6 6" />
    </svg>
  );
}

function IconClose() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <path d="M18 6 6 18M6 6l12 12" />
    </svg>
  );
}

function IconCheck() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m20 6-11 11-5-5" />
    </svg>
  );
}

function IconGrid() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" aria-hidden="true">
      <path d="m12 3 9 5-9 5-9-5 9-5Z" />
      <path d="m3 13 9 5 9-5" />
    </svg>
  );
}

function IconCharacters() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" aria-hidden="true">
      <path d="m4 9 3.2 3.6L12 5l4.8 7.6L20 9l-1.8 10H5.8L4 9Z" />
      <path d="M8 19h8" />
    </svg>
  );
}

function IconBattleline() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3 20 6v5.5c0 4.6-3 8.2-8 10-5-1.8-8-5.4-8-10V6l8-3Z" />
      <path d="M12 8v8M9 12h6" />
    </svg>
  );
}

function IconInfantry() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="7.5" r="3.2" />
      <path d="M5 20c0-3.8 3.1-6 7-6s7 2.2 7 6" />
    </svg>
  );
}

function IconVehicles() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 6h11v10H3zM14 9h4l3 3.2V16h-7" />
      <circle cx="7" cy="18" r="2" />
      <circle cx="17.5" cy="18" r="2" />
    </svg>
  );
}

function IconOther() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" aria-hidden="true">
      <path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V18a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-10.5Z" />
      <path d="M3 12h18M8 5v14" />
    </svg>
  );
}

function groupIcon(groupName: string) {
  const group = groupName.toLowerCase();
  if (group === 'characters' || group === 'epic heroes') return <IconCharacters />;
  if (group === 'battleline') return <IconBattleline />;
  if (group === 'infantry') return <IconInfantry />;
  if (group === 'vehicles') return <IconVehicles />;
  return <IconOther />;
}

function categoryIcon(category: string) {
  switch (category) {
    case 'characters':
      return <IconCharacters />;
    case 'battleline':
      return <IconBattleline />;
    case 'infantry':
      return <IconInfantry />;
    case 'vehicle':
      return <IconVehicles />;
    default:
      return <IconGrid />;
  }
}

function RosterBuilder() {
  const navigate = useNavigate();
  const [isUnitBrowserCollapsed, setIsUnitBrowserCollapsed] = useState<boolean>(false);
  const [isDatacardCollapsed, setIsDatacardCollapsed] = useState<boolean>(false);
  const [savedData] = useState<SavedRosterData>(() => {
    try {
      const saved = localStorage.getItem('40k_roster_data');
      if (!saved) return {};

      const parsed: unknown = JSON.parse(saved);
      if (!isRecord(parsed)) return {};
      const roster = Array.isArray(parsed.roster)
        ? parsed.roster.flatMap((item): RosterItem[] => {
            if (!isRecord(item)) return [];
            const { id, name, instanceId, size, points } = item;
            if (
              typeof id !== 'string' ||
              typeof name !== 'string' ||
              typeof instanceId !== 'string' ||
              typeof size !== 'number' ||
              !Number.isFinite(size) ||
              typeof points !== 'number' ||
              !Number.isFinite(points)
            ) {
              return [];
            }

            return [{
              id,
              name,
              instanceId,
              size,
              points,
              is_warlord: item.is_warlord === true,
              wargear: normalizeWargear(item.wargear),
              keywords: Array.isArray(item.keywords)
                ? item.keywords.filter((keyword): keyword is string => typeof keyword === 'string')
                : [],
              enhancement: item.enhancement ?? null,
              attached_to: typeof item.attached_to === 'string' ? item.attached_to : null,
              assigned_detachment: typeof item.assigned_detachment === 'string'
                ? item.assigned_detachment
                : typeof parsed.selectedDetachment === 'string' ? parsed.selectedDetachment : '',
            }];
          })
        : [];

      return {
        roster,
        selectedFaction: typeof parsed.selectedFaction === 'string' ? parsed.selectedFaction : undefined,
        selectedDetachments: readDetachmentList(parsed),
        pointsLimit: typeof parsed.pointsLimit === 'number' && Number.isFinite(parsed.pointsLimit)
          ? parsed.pointsLimit
          : undefined,
        forceDisposition: typeof parsed.forceDisposition === 'string'
          ? parsed.forceDisposition
          : undefined,
      };
    } catch (error) {
      console.error('Failed to load saved roster data', error);
      return {};
    }
  });
  const [factions, setFactions] = useState<Faction[]>([]);
  const [forceDispositions, setForceDispositions] = useState<string[]>([]);
  const [forceDispositionError, setForceDispositionError] = useState<string | null>(null);
  const [selectedFaction, setSelectedFaction] = useState<string>(savedData.selectedFaction || "");
  const [selectionStep, setSelectionStep] = useState<'grid' | 'faction' | 'subfaction' | 'subfaction-details'>('grid');
  const [tempFaction, setTempFaction] = useState<any>(null);
  const [factionMeta, setFactionMeta] = useState<any>(null);
  const [previewDetachments, setPreviewDetachments] = useState<any[]>([]);
  const [tempSubfaction, setTempSubfaction] = useState<any>(null);
  const [selectionError, setSelectionError] = useState<string | null>(null);
  const [isLoadingFaction, setIsLoadingFaction] = useState(false);

  // NEW: Detachment & Points State
  const [detachments, setDetachments] = useState<Detachment[]>([]);
  const [detachmentGroups, setDetachmentGroups] = useState<{
    factionName: string;
    subfactionName: string | null;
    generic: Detachment[];
    subfaction: Detachment[];
  }>({ factionName: '', subfactionName: null, generic: [], subfaction: [] });
  const [selectedDetachments, setSelectedDetachments] = useState<string[]>(savedData.selectedDetachments || []);
  const [detachmentDPs, setDetachmentDPs] = useState<Record<string, number>>({});
  const [isDetachmentPickerOpen, setIsDetachmentPickerOpen] = useState(false);
  const [pointsLimit, setPointsLimit] = useState<number>(savedData.pointsLimit || 2000);
  const [forceDisposition, setForceDisposition] = useState<string>(
    savedData.forceDisposition ?? '',
  );

  const [search, setSearch] = useState("");
  const [unitCategoryFilter, setUnitCategoryFilter] = useState("all");
  const [groupedUnits, setGroupedUnits] = useState<GroupedUnits>({});
  const [searchError, setSearchError] = useState<string | null>(null);
  const [openGroups, setOpenGroups] = useState<{ [key: string]: boolean }>({
      Characters: true,
    });

  const [roster, setRoster] = useState<RosterItem[]>(
    savedData.roster || []
  );
  const [violations, setViolations] = useState<Violation[]>([]);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);

  const [selectedUnitDetails, setSelectedUnitDetails] = useState<UnitDetails | null>(null);
  const [unitDetailsError, setUnitDetailsError] = useState<string | null>(null);
  const [canLeadUnits, setCanLeadUnits] = useState<{ id: string; name: string }[]>([]);
  const [legalBodyguardIds, setLegalBodyguardIds] = useState<Record<string, string[]>>({});
  const [leaderAttachmentErrors, setLeaderAttachmentErrors] = useState<Record<string, string>>({});
  const [unitRulesText, setUnitRulesText] = useState<{ name: string; text: string }[]>([]);
  const [selectedSize, setSelectedSize] = useState<number>(0);
  const [selectedWargear, setSelectedWargear] = useState<WargearSelection[]>([]);
  const [selectedEnhancement, setSelectedEnhancement] = useState<any | null>(null);
  const [quickAddBusy, setQuickAddBusy] = useState<string | null>(null);
  const [selectedUnitDetachment, setSelectedUnitDetachment] = useState<string>('');
  const [editingUnitId, setEditingUnitId] = useState<string | null>(null);
  const [detachmentDetails, setDetachmentDetails] = useState<DetachmentDetails | null>(null);
  const [fieldManualTab, setFieldManualTab] = useState<FieldManualTab>('army-rule');
  const [rosterDetailsCache, setRosterDetailsCache] = useState<Record<string, RosterExpandedDetails>>({});
  const rosterDetailsRequests = useRef(new Set<string>());
  const [keywordPopup, setKeywordPopup] = useState<{ name: string; text: string } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const leaders = roster.filter(unit =>
      unit.keywords.some(keyword => keyword.toUpperCase() === 'CHARACTER') &&
      !unit.keywords.some(keyword => ['VEHICLE', 'MONSTER'].includes(keyword.toUpperCase()))
    );
    if (leaders.length === 0) {
      startTransition(() => {
        setLegalBodyguardIds({});
        setLeaderAttachmentErrors({});
      });
      return;
    }

    let active = true;
    Promise.all(leaders.map(async leader => {
      try {
        const response = await fetch(
          `${API_URL}/api/legal-bodyguards/${encodeURIComponent(leader.id)}`
        );
        if (!response.ok) {
          throw new Error(`Legal bodyguard lookup failed with status ${response.status}`);
        }
        const bodyguards: unknown = await response.json();
        if (!Array.isArray(bodyguards) || !bodyguards.every(id => typeof id === 'string')) {
          throw new Error('Legal bodyguard lookup returned an invalid response.');
        }
        return { instanceId: leader.instanceId, bodyguards, error: null };
      } catch (error) {
        console.error(`Failed to load legal bodyguards for ${leader.name}`, error);
        return {
          instanceId: leader.instanceId,
          bodyguards: [],
          error: 'Could not load legal bodyguards. Check the backend and try again.',
        };
      }
    })).then(results => {
      if (!active) return;
      setLegalBodyguardIds(Object.fromEntries(
        results.map(result => [result.instanceId, result.bodyguards])
      ));
      setLeaderAttachmentErrors(Object.fromEntries(
        results
          .filter(result => result.error)
          .map(result => [result.instanceId, result.error as string])
      ));
    });

    return () => {
      active = false;
    };
  }, [roster]);

  // 1. Fetch Factions
  useEffect(() => {
    fetch(`${API_URL}/api/factions`)
      .then(res => res.json())
      .then(data => {
        setFactions(data);
      });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_URL}/api/engine/force-dispositions`, { signal: controller.signal })
      .then(async response => {
        const data: unknown = await response.json().catch(() => null);
        if (!response.ok) {
          throw new Error(`Force dispositions failed to load with status ${response.status}.`);
        }
        if (
          !isRecord(data)
          || !Array.isArray(data.force_dispositions)
          || data.force_dispositions.length === 0
          || !data.force_dispositions.every(
            (disposition): disposition is string => typeof disposition === 'string',
          )
        ) {
          throw new Error('The force disposition response is invalid.');
        }
        return data.force_dispositions;
      })
      .then(dispositions => {
        if (controller.signal.aborted) return;
        setForceDispositions(dispositions);
        setForceDisposition(current =>
          dispositions.includes(current) ? current : dispositions[0],
        );
        setForceDispositionError(null);
      })
      .catch(error => {
        if (error instanceof DOMException && error.name === 'AbortError') return;
        console.error('Failed to load force dispositions', error);
        setForceDispositionError(
          error instanceof Error ? error.message : 'Could not load force dispositions.',
        );
      });

    return () => controller.abort();
  }, []);

  // 2. Fetch Detachments when Faction changes
  useEffect(() => {
    if (!selectedFaction) return;
    const [factionId, subfaction] = selectedFaction.split("|", 2);
    const params = new URLSearchParams({ faction_id: factionId });
    if (subfaction) params.set('subfaction', subfaction);
    fetch(`${API_URL}/api/detachments?${params.toString()}`)
      .then(res => res.json())
      .then((body: unknown) => {
        if (!isDetachmentList(body)) throw new Error('The detachment list response is invalid.');
        const data = [...body.generic_detachments, ...body.subfaction_detachments];
        setDetachments(data);
        setDetachmentGroups({
          factionName: body.faction_name,
          subfactionName: body.subfaction,
          generic: body.generic_detachments,
          subfaction: body.subfaction_detachments,
        });
        setDetachmentDPs(Object.fromEntries(data.map(detachment => [
          detachment.id,
          typeof detachment.detachment_points === 'number' && Number.isFinite(detachment.detachment_points)
            ? detachment.detachment_points
            : DEFAULT_DETACHMENT_POINTS,
        ])));
        // Keep the player's choices that still exist; never pick one on their behalf.
        setSelectedDetachments(current => current.filter(id => data.some(detachment => detachment.id === id)));
      })
      .catch(error => console.error('Failed to load detachments', error));
  }, [selectedFaction]);

  // A unit whose detachment is missing (old saves, or none chosen yet) belongs to the first one.
  const getUnitDetachment = (unit: Pick<RosterItem, 'assigned_detachment'>) =>
    selectedDetachments.includes(unit.assigned_detachment)
      ? unit.assigned_detachment
      : selectedDetachments[0] ?? '';
  const getDetachmentName = (detachmentId: string) =>
    detachments.find(detachment => detachment.id === detachmentId)?.name || detachmentId;
  const getDetachmentDP = (detachmentId: string) => detachmentDPs[detachmentId] ?? DEFAULT_DETACHMENT_POINTS;
  const usedDetachmentPoints = selectedDetachments.reduce((total, id) => total + getDetachmentDP(id), 0);
  const detachmentPointLimit = getDetachmentPointLimit(pointsLimit);
  const isOverDetachmentLimit = usedDetachmentPoints > detachmentPointLimit;
  const primaryDetachment = selectedDetachments[0] || 'none';

  const addDetachment = (detachmentId: string) => {
    // A detachment that would go over the Detachment Point budget cannot be added.
    if (selectedDetachments.includes(detachmentId)) return;
    if (usedDetachmentPoints + getDetachmentDP(detachmentId) > detachmentPointLimit) return;
    setSelectedDetachments([...selectedDetachments, detachmentId]);
    setIsDetachmentPickerOpen(false);
  };

  const removeDetachment = (detachmentId: string) => {
    const remaining = selectedDetachments.filter(id => id !== detachmentId);
    const affected = roster.filter(unit => getUnitDetachment(unit) === detachmentId);
    const losingEnhancements = affected.filter(unit => unit.enhancement);
    if (affected.length > 0) {
      const message = remaining.length > 0
        ? `${affected.length} unit(s) will move to ${getDetachmentName(remaining[0])}`
          + (losingEnhancements.length > 0 ? ` and ${losingEnhancements.length} will lose their Enhancement` : '')
          + '. Continue?'
        : `${affected.length} unit(s) will have no detachment`
          + (losingEnhancements.length > 0 ? ` and ${losingEnhancements.length} will lose their Enhancement` : '')
          + '. Continue?';
      if (!window.confirm(message)) return;
    }
    setSelectedDetachments(remaining);
    setRoster(current => current.map(unit => {
      if (!affected.some(item => item.instanceId === unit.instanceId)) return unit;
      // Enhancements belong to the detachment, so they cannot follow the unit to another one.
      const enhancementCost = unit.enhancement ? Number(unit.enhancement.cost) || 0 : 0;
      return {
        ...unit,
        assigned_detachment: remaining[0] ?? '',
        enhancement: null,
        points: unit.points - enhancementCost,
      };
    }));
  };

  // 3. Fetch Units for Search
  useEffect(() => {
    if (!selectedFaction) {
      startTransition(() => {
        setGroupedUnits({});
        setSearchError(null);
      });
      return;
    }

    let active = true;
    startTransition(() => setSearchError(null));
    fetch(`${API_URL}/api/search?q=${search}&faction_id=${encodeURIComponent(selectedFaction)}`)
      .then(res => {
        if (!res.ok) throw new Error(`Unit search failed with status ${res.status}`);
        return res.json() as Promise<GroupedUnits>;
      })
      .then(data => {
        if (active) setGroupedUnits(data);
      })
      .catch(error => {
        console.error('Failed to search units', error);
        if (active) {
          setGroupedUnits({});
          setSearchError('Could not load units. Check that the backend is running and try again.');
        }
      });

    return () => {
      active = false;
    };
  }, [search, selectedFaction]);

  // 4. Validate Roster & Get Advice
  useEffect(() => {
    if (roster.length === 0) {
      startTransition(() => {
        setViolations([]);
        setValidationError(null);
        setSuggestions([]);
      });
      return;
    }

    let active = true;
    startTransition(() => setValidationError(null));
    const payload = {
      faction_id: selectedFaction.split("|")[0],
      // The validator needs the Chapter to check subfaction detachments.
      subfaction: selectedFaction.split("|")[1] ?? null,
      // detachment_id stays for backends that still expect a single detachment.
      detachment_id: selectedDetachments[0] || 'none',
      detachments: selectedDetachments,
      points_limit: pointsLimit, // Use dynamic points limit
      entries: roster.map(r => ({
        instance_id: r.instanceId,
        datasheet_id: r.id,
        size: r.size,
        wargear: normalizeWargear(r.wargear),
        is_warlord: r.is_warlord,
        enhancement: getEnhancementName(r.enhancement),
        attached_to: r.attached_to ?? null,
        assigned_detachment: selectedDetachments.includes(r.assigned_detachment)
          ? r.assigned_detachment
          : selectedDetachments[0] ?? '',
      }))
    };

    // Validate
    fetch(`${API_URL}/api/validate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
    .then(res => {
      if (!res.ok) throw new Error(`Roster validation failed with status ${res.status}`);
      return res.json() as Promise<{ violations: Violation[] }>;
    })
    .then(data => {
      if (active) setViolations(data.violations);
    })
    .catch(error => {
      console.error('Failed to validate roster', error);
      if (active) {
        setValidationError('Roster validation failed. Please check the backend and try again.');
      }
    });

    // Get AI Advice (We only ask for advice if the list is valid)
    // Note: For now we are hardcoding "gunline" until we add a playstyle selector
    fetch(`${API_URL}/api/advise?archetype=gunline`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => setSuggestions(data.suggestions || []))
    .catch(() => setSuggestions([]));

    return () => {
      active = false;
    };
  }, [roster, selectedFaction, selectedDetachments, pointsLimit]);

  useEffect(() => {
    try {
      localStorage.setItem('40k_roster_data', JSON.stringify({
        roster, selectedFaction, selectedDetachments, pointsLimit, forceDisposition
      }));
    } catch (error) {
      console.error('Failed to save roster data', error);
    }
  }, [roster, selectedFaction, selectedDetachments, pointsLimit, forceDisposition]);

  const fetchUnitDetails = async (unitId: string, detachmentId: string) => {
    const res = await fetch(`${API_URL}/api/units/${encodeURIComponent(unitId)}?detachment_id=${encodeURIComponent(detachmentId)}`);
    if (!res.ok) {
      const errorBody = await res.json().catch(() => null);
      throw new Error(errorBody?.detail || `Unit lookup failed with status ${res.status}.`);
    }
    const data: unknown = await res.json();
    if (!isRecord(data) || typeof data.id !== 'string' || typeof data.name !== 'string' || !Array.isArray(data.keywords)) {
      throw new Error('The unit details response is invalid.');
    }
    return data as UnitDetails;
  };

  // Enhancements come from the unit's own detachment, not the army's first one.
  const changeUnitDetachment = (detachmentId: string) => {
    if (!selectedUnitDetails) return;
    const unitId = selectedUnitDetails.id;
    setSelectedUnitDetachment(detachmentId);
    setSelectedEnhancement(null);

    // Recalculate the edited unit's points immediately when the detachment changes.
    if (editingUnitId) {
      const pointsTier = applicablePointsTier(
        selectedUnitDetails.points_options, selectedSize, selectedUnitCopyCount,
      );
      const baseCost = pointsTier ? pointsTier.cost : selectedUnitDetails.points_options[0].cost;
      setRoster(current => current.map(unit =>
        unit.instanceId === editingUnitId
          ? { ...unit, assigned_detachment: detachmentId, enhancement: null, points: baseCost }
          : unit
      ));
    }

    fetchUnitDetails(unitId, detachmentId)
      .then(data => {
        setSelectedUnitDetails(current => (current && current.id === unitId
          ? { ...current, available_enhancements: data.available_enhancements }
          : current));
      })
      .catch(error => {
        console.error('Failed to load enhancements for detachment', error);
        setSelectedUnitDetails(current => (current && current.id === unitId
          ? { ...current, available_enhancements: [] }
          : current));
      });
  };

  const openUnitModal = (unitId: string, instanceId: string | null = null) => {
    setUnitDetailsError(null);
    setSelectedUnitDetails(null);
    setCanLeadUnits([]);
    const existingUnit = instanceId ? roster.find(r => r.instanceId === instanceId) : undefined;
    const unitDetachment = existingUnit ? getUnitDetachment(existingUnit) : selectedDetachments[0] ?? '';
    setSelectedUnitDetachment(unitDetachment);
    fetchUnitDetails(unitId, unitDetachment)
      .then(data => {
        setSelectedUnitDetails(data);
        setEditingUnitId(instanceId);

        if (data.keywords.some(
          keyword => typeof keyword === 'string' && keyword.toUpperCase() === 'CHARACTER'
        )) {
          fetch(`${API_URL}/api/legal-bodyguards/${encodeURIComponent(unitId)}`)
            .then(async response => {
              if (!response.ok) {
                throw new Error(`Legal bodyguard lookup failed with status ${response.status}`);
              }
              const bodyguardIds: unknown = await response.json();
              if (!Array.isArray(bodyguardIds) || !bodyguardIds.every(id => typeof id === 'string')) {
                throw new Error('Legal bodyguard lookup returned an invalid response.');
              }
              return Promise.all(bodyguardIds.map(async id => {
                const bodyguardResponse = await fetch(
                  `${API_URL}/api/units/${encodeURIComponent(id)}`
                );
                if (!bodyguardResponse.ok) {
                  throw new Error(`Bodyguard unit lookup failed with status ${bodyguardResponse.status}`);
                }
                const bodyguard: unknown = await bodyguardResponse.json();
                if (!isRecord(bodyguard) || typeof bodyguard.name !== 'string') {
                  throw new Error('Bodyguard unit lookup returned an invalid response.');
                }
                return { id, name: bodyguard.name };
              }));
            })
            .then(setCanLeadUnits)
            .catch(error => {
              console.error('Failed to load legal attachment options', error);
              setCanLeadUnits([]);
            });
        } else {
          setCanLeadUnits([]);
        }

        setUnitRulesText([]);
        fetch(`${API_URL}/api/codex/unit/${encodeURIComponent(data.name)}`)
          .then(res => res.json())
          .then(textData => {
            if (textData.abilities && Array.isArray(textData.abilities)) {
              setUnitRulesText(textData.abilities);
            } else {
              setUnitRulesText([]);
            }
          })
          .catch(() => console.error("Failed to fetch abilities"));

        if (instanceId) {
          if (existingUnit) {
            setSelectedSize(existingUnit.size);
            setSelectedWargear(normalizeWargear(existingUnit.wargear));
            // Resolve a stored enhancement (object or plain name string) to the
            // detachment's enhancement object so the modal's select reflects it.
            const storedEnhancement = existingUnit.enhancement;
            const enhancementObject = typeof storedEnhancement === 'string'
              ? data.available_enhancements.find((e: any) => e.name === storedEnhancement) ?? null
              : (storedEnhancement || null);
            setSelectedEnhancement(enhancementObject);
          }
        } else {
          setSelectedWargear([]);
          setSelectedEnhancement(null);
          if (data.points_options && data.points_options.length > 0) {
            setSelectedSize(data.points_options[0].models);
          }
        }
      })
      .catch(error => {
        console.error('Failed to load unit details', error);
        setSelectedUnitDetails(null);
        setUnitDetailsError(error instanceof Error ? error.message : 'Could not load unit details.');
      });
  };

  const openDetachmentDetails = (detachmentId: string) => {
    setFieldManualTab('army-rule');
    fetch(`${API_URL}/api/detachments/${encodeURIComponent(detachmentId)}`)
      .then(async res => {
        if (!res.ok) throw new Error(`Request failed with status ${res.status}`);
        const data: DetachmentDetails = await res.json();
        if (data.error) throw new Error(data.error);
        setDetachmentDetails(data);
      })
      .catch(error => {
        console.error('Failed to load detachment details', error);
        setDetachmentDetails({
          name: 'Detachment details unavailable',
          error: error instanceof Error ? error.message : 'Could not load detachment details.'
        });
      });
  };

  const loadRosterDetails = (unit: RosterItem) => {
    const cachedDetails = rosterDetailsCache[unit.instanceId];
    if (
      rosterDetailsRequests.current.has(unit.instanceId)
      || cachedDetails?.status === 'loading'
      || cachedDetails?.status === 'loaded'
    ) return;

    rosterDetailsRequests.current.add(unit.instanceId);
    setRosterDetailsCache(current => ({
      ...current,
      [unit.instanceId]: {
        status: 'loading',
        abilities: [],
        wargearOptions: [],
      },
    }));
    Promise.allSettled([
      fetchUnitDetails(unit.id, getUnitDetachment(unit) ?? ''),
      fetch(`${API_URL}/api/codex/unit/${encodeURIComponent(unit.name)}`)
        .then(async response => {
          if (!response.ok) {
            throw new Error(`Ability lookup failed with status ${response.status}.`);
          }
          const result: unknown = await response.json();
          if (!isRecord(result) || !Array.isArray(result.abilities)) {
            throw new Error('Ability lookup returned an invalid response.');
          }
          return result.abilities.flatMap((ability): { name: string; text: string }[] => {
            if (
              !isRecord(ability)
              || typeof ability.name !== 'string'
              || typeof ability.text !== 'string'
            ) return [];
            return [{ name: ability.name, text: ability.text }];
          });
        }),
    ])
      .then(([detailsResult, abilitiesResult]) => {
        const errors = [detailsResult, abilitiesResult]
          .filter((result): result is PromiseRejectedResult => result.status === 'rejected')
          .map(result => result.reason instanceof Error
            ? result.reason.message
            : 'Could not load unit details.');
        if (errors.length === 2) {
          throw new Error(errors.join(' '));
        }
        setRosterDetailsCache(current => ({
          ...current,
          [unit.instanceId]: {
            status: 'loaded',
            abilities: abilitiesResult.status === 'fulfilled' ? abilitiesResult.value : [],
            wargearOptions: detailsResult.status === 'fulfilled'
              ? detailsResult.value.wargear_options ?? []
              : [],
            error: errors.length > 0 ? errors.join(' ') : undefined,
          },
        }));
      })
      .catch(error => {
        console.error(`Failed to load expanded roster details for ${unit.name}`, error);
        setRosterDetailsCache(current => ({
          ...current,
          [unit.instanceId]: {
            status: 'error',
            abilities: [],
            wargearOptions: [],
            error: error instanceof Error ? error.message : 'Could not load unit details.',
          },
        }));
      })
      .finally(() => {
        rosterDetailsRequests.current.delete(unit.instanceId);
      });
  };

  const selectWargearChoice = (
    choices: string[],
    replaces: string[],
    choiceName: string,
    quantity: number,
  ) => {
    setSelectedWargear(prev => {
      const withoutOption = prev.filter(w =>
        !choices.includes(w.name) &&
        !(
          replaces.length > 0 &&
          w.replaced.length === replaces.length &&
          w.replaced.every((weapon, index) => weapon === replaces[index])
        )
      );
      return choiceName && quantity > 0
        ? [...withoutOption, { name: choiceName, replaced: replaces, quantity }]
        : withoutOption;
    });
  };

  const setWargearQuantity = (choiceName: string, quantity: number) => {
    setSelectedWargear(prev =>
      prev.map(w => w.name === choiceName ? { ...w, quantity } : w)
    );
  };

  const getSelectedOptionChoice = (choices: string[]) =>
    selectedWargear.find(w => w.quantity > 0 && choices.includes(w.name));

  const exportRoster = () => {
    const dataStr = JSON.stringify({
      selectedFaction,
      selectedDetachments,
      pointsLimit,
      forceDisposition,
      roster
    }, null, 2);

    const blob = new Blob([dataStr], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = "my_40k_roster.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  const printRoster = () => {
    const printWindow = window.open('', '_blank');
    if (!printWindow) {
      window.alert('Please allow pop-ups to print your roster.');
      return;
    }

    const escapeHtml = (value: string) => value.replace(/[&<>"']/g, character => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    })[character] || character);
    const [factionId, subfaction] = selectedFaction.split('|', 2);
    const factionName = factions.find(faction => faction.id === factionId)?.name || factionId;
    const factionLabel = subfaction ? `${factionName} - ${subfaction}` : factionName;
    const detachmentName = selectedDetachments.length > 0
      ? selectedDetachments.map(getDetachmentName).join(', ')
      : 'None';
    const showUnitDetachment = selectedDetachments.length > 1;
    const unitRows = roster.map(unit => {
      const wargear = normalizeWargear(unit.wargear);
      const details = [
        `${unit.size} model${unit.size === 1 ? '' : 's'}`,
        ...(showUnitDetachment ? [`Detachment: ${getDetachmentName(getUnitDetachment(unit))}`] : []),
        ...wargear.map(item => `${item.quantity > 1 ? `${item.quantity}x ` : ''}${item.name}`),
        ...(getEnhancementName(unit.enhancement) ? [`Enhancement: ${getEnhancementName(unit.enhancement)}`] : []),
      ];
      return `<li>
        <div class="unit-heading"><strong>${escapeHtml(unit.name)}</strong><strong>${unit.points} pts</strong></div>
        <div>${details.map(detail => escapeHtml(detail)).join(' · ')}</div>
      </li>`;
    }).join('');

    printWindow.document.write(`<!doctype html>
      <html lang="en">
        <head>
          <meta charset="utf-8">
          <title>${escapeHtml(factionLabel)} Roster</title>
          <style>
            body { font-family: Arial, sans-serif; color: #000; background: #fff; margin: 2rem; }
            h1, p { margin: 0 0 0.75rem; }
            ul { list-style: none; padding: 0; }
            li { padding: 0.75rem 0; border-bottom: 1px solid #ccc; }
            .unit-heading { display: flex; justify-content: space-between; margin-bottom: 0.35rem; }
            @media print { body { margin: 1cm; } }
          </style>
        </head>
        <body>
          <h1>${escapeHtml(factionLabel)} Roster</h1>
          <p><strong>Detachment${selectedDetachments.length > 1 ? 's' : ''}:</strong> ${escapeHtml(detachmentName)} (${usedDetachmentPoints} / ${detachmentPointLimit} DP)</p>
          <p><strong>Total:</strong> ${totalPoints} pts</p>
          <ul>${unitRows}</ul>
        </body>
      </html>`);
    printWindow.document.close();
    printWindow.focus();
    printWindow.print();
  };

  const handleImport = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (e) => {
      try {
        const content = e.target?.result;
        if (typeof content !== 'string') {
          throw new Error('The selected file could not be read as text.');
        }

        const data: unknown = JSON.parse(content);
        const importedDetachments = isRecord(data) ? readDetachmentList(data) : undefined;
        if (!isRecord(data) ||
          typeof data.selectedFaction !== 'string' ||
          !importedDetachments ||
          typeof data.pointsLimit !== 'number' ||
          !Number.isFinite(data.pointsLimit) ||
          !Array.isArray(data.roster)) {
          throw new Error('Invalid roster file format.');
        }

        const importedRoster = data.roster.map((item: unknown) => {
          if (!isRecord(item)) {
            throw new Error('Invalid unit entry in roster file.');
          }

          const { id, name, instanceId, size, points } = item;
          if (
            typeof id !== 'string' ||
            typeof name !== 'string' ||
            typeof instanceId !== 'string' ||
            typeof size !== 'number' ||
            !Number.isFinite(size) ||
            typeof points !== 'number' ||
            !Number.isFinite(points)
          ) {
            throw new Error('Invalid unit entry in roster file.');
          }

          return {
            id,
            name,
            instanceId,
            size,
            points,
            is_warlord: item.is_warlord === true,
            wargear: normalizeWargear(item.wargear),
            keywords: Array.isArray(item.keywords)
              ? item.keywords.filter((keyword): keyword is string => typeof keyword === 'string')
              : [],
            enhancement: item.enhancement ?? null,
            attached_to: typeof item.attached_to === 'string' ? item.attached_to : null,
            assigned_detachment: typeof item.assigned_detachment === 'string'
              ? item.assigned_detachment
              : importedDetachments[0] ?? '',
          };
        });

        setSelectedFaction(data.selectedFaction);
        setSelectedDetachments(importedDetachments);
        setPointsLimit(data.pointsLimit);
        setForceDisposition(
          typeof data.forceDisposition === 'string'
            && forceDispositions.includes(data.forceDisposition)
            ? data.forceDisposition
            : forceDispositions[0] ?? '',
        );
        setRoster(importedRoster);
      } catch (error) {
        console.error('Failed to parse imported roster', error);
        alert(error instanceof Error && error.message === 'Invalid roster file format.'
          ? error.message
          : "Failed to read the file. Make sure it's a valid roster JSON file.");
      }
    };
    reader.onerror = () => {
      console.error('Failed to read imported roster file', reader.error);
      alert('Failed to read the selected roster file.');
    };
    reader.readAsText(file);

    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const saveUnit = () => {
    if (!selectedUnitDetails) return;
    const pointsTier = applicablePointsTier(
      selectedUnitDetails.points_options, selectedSize, selectedUnitCopyCount,
    );
    const baseCost = pointsTier ? pointsTier.cost : selectedUnitDetails.points_options[0].cost;
    const enhancementCost = getEnhancementCost(selectedEnhancement);

    // Pre-validation: warn before saving a unit that would create a roster violation.
    const problems: string[] = [];
    const isCharacter = selectedUnitDetails.keywords.some(
      keyword => keyword.toUpperCase() === 'CHARACTER'
    );

    if (!pointsTier) {
      problems.push(
        `"${selectedUnitDetails.name}" cannot be taken with ${selectedSize} models (invalid unit size).`
      );
    }
    if (selectedEnhancement && !isCharacter) {
      problems.push(
        `"${selectedUnitDetails.name}" cannot take an enhancement (lacks the CHARACTER keyword).`
      );
    }
    if (selectedEnhancement) {
      const enhancementName = getEnhancementName(selectedEnhancement);
      const alreadyTaken = roster.some(
        r => r.instanceId !== editingUnitId && getEnhancementName(r.enhancement) === enhancementName
      );
      if (alreadyTaken) {
        problems.push(`Enhancement "${enhancementName}" is already taken by another unit.`);
      }
    }

    if (problems.length > 0) {
      const proceed = window.confirm(
        problems.join('\n') + '\n\nProceed anyway?'
      );
      if (!proceed) return;
    }

    // With one detachment the unit is auto-assigned; with several the modal's choice is used.
    const unitDetachment = selectedDetachments.includes(selectedUnitDetachment)
      ? selectedUnitDetachment
      : selectedDetachments[0] ?? '';

    if (editingUnitId) {
      setRoster(roster.map(r => r.instanceId === editingUnitId ? {
        ...r,
        size: selectedSize,
        points: baseCost + enhancementCost,
        wargear: selectedWargear,
        enhancement: selectedEnhancement,
        assigned_detachment: unitDetachment,
      } : r));
    } else {
      const newItem: RosterItem = {
        id: selectedUnitDetails.id,
        name: selectedUnitDetails.name,
        points: baseCost + enhancementCost,
        size: selectedSize,
        is_warlord: false,
        wargear: selectedWargear,
        instanceId: crypto.randomUUID(),
        keywords: selectedUnitDetails.keywords,
        enhancement: selectedEnhancement,
        assigned_detachment: unitDetachment,
      };
      setRoster([...roster, newItem]);
    }

    setSelectedUnitDetails(null);
    setEditingUnitId(null);
  };

  // One-click add straight from the browser list, using the same defaults the
  // datasheet modal would apply (first points tier, no wargear, no enhancement).
  // Opening the modal is still there for anyone who wants to configure first.
  const quickAddUnit = async (unitId: string) => {
    if (quickAddBusy) return;
    setQuickAddBusy(unitId);
    try {
      const detachment = selectedDetachments[0] ?? '';
      const data = await fetchUnitDetails(unitId, detachment);
      const firstSize = data.points_options[0]?.models;
      const copies = roster.filter(unit => unit.id === data.id).length + 1;
      const tier = firstSize == null
        ? undefined
        : applicablePointsTier(data.points_options, firstSize, copies);
      if (!tier) throw new Error(`"${data.name}" has no points options.`);
      setRoster(current => [...current, {
        id: data.id,
        name: data.name,
        points: tier.cost,
        size: tier.models,
        is_warlord: false,
        wargear: [],
        instanceId: crypto.randomUUID(),
        keywords: data.keywords,
        enhancement: null,
        assigned_detachment: detachment,
      }]);
    } catch (error) {
      setSearchError(error instanceof Error ? error.message : 'Could not add that unit.');
    } finally {
      setQuickAddBusy(null);
    }
  };

  const removeUnit = (index: number) => {
    const removedInstanceId = roster[index]?.instanceId;
    setRoster(roster
      .filter((_, rosterIndex) => rosterIndex !== index)
      .map(unit => unit.attached_to === removedInstanceId
        ? { ...unit, attached_to: null }
        : unit));
  };

  const setAttachedTo = (characterId: string, bodyguardId: string | null) => {
    setRoster(current => current.map(unit =>
      unit.instanceId === characterId ? { ...unit, attached_to: bodyguardId } : unit
    ));
  };

  const startSimulator = () => {
    if (!selectedFaction || roster.length === 0) return;

    if (violations.length > 0) {
      window.alert(
        'Cannot start the simulator while the roster has violations:\n\n'
        + violations.map(v => `${v.code}: ${v.message}`).join('\n')
      );
      return;
    }

    const [factionId, subfaction] = selectedFaction.split("|", 2);
    const activeGameRoster = {
      faction_id: factionId,
      subfaction: subfaction ?? null,
      detachment_id: primaryDetachment,
      detachments: selectedDetachments,
      points_limit: pointsLimit,
      force_disposition: forceDisposition,
      entries: roster.map(unit => ({
        instance_id: unit.instanceId,
        datasheet_id: unit.id,
        size: unit.size,
        points: unit.points,
        is_warlord: unit.is_warlord,
        wargear: unit.wargear,
        enhancement: getEnhancementName(unit.enhancement),
        enhancement_id: getEnhancementId(unit.enhancement),
        attached_to: unit.attached_to ?? null,
        assigned_detachment: getUnitDetachment(unit),
      })),
    };

    try {
      localStorage.setItem('active_game_roster', JSON.stringify(activeGameRoster));
      navigate('/game');
    } catch (error) {
      console.error('Failed to start simulator with the current roster', error);
      setValidationError('Could not save your roster for the simulator. Check browser storage and try again.');
    }
  };

  const setWarlord = (instanceId: string) => {
    const unit = roster.find(r => r.instanceId === instanceId);
    const isCharacter = unit?.keywords.some(keyword => keyword.toUpperCase() === 'CHARACTER') ?? false;
    if (!isCharacter) {
      window.alert(
        'Only CHARACTER units can be Warlord.'
        + (unit ? ` "${unit.name}" lacks the CHARACTER keyword.` : '')
      );
      return;
    }
    const newRoster = roster.map(r => ({
      ...r,
      is_warlord: r.instanceId === instanceId
    }));
    setRoster(newRoster);
  };

  const toggleGroup = (group: string) => {
    setOpenGroups(prev => ({ ...prev, [group]: !prev[group] }));
  };

  const showKeywordDefinition = (keyword: string) => {
    setKeywordPopup({ name: keyword, text: "Loading definition..." });
    fetch(`${API_URL}/api/keywords/${encodeURIComponent(keyword)}`)
      .then(res => {
        if (!res.ok) throw new Error(`Keyword lookup failed with status ${res.status}`);
        return res.json();
      })
      .then(data => setKeywordPopup({ name: data.keyword, text: data.definition }))
      .catch(() => setKeywordPopup({ name: keyword, text: "Failed to load definition." }));
  };

  const selectedUnitCopyCount = selectedUnitDetails
    ? Math.max(1, roster.filter(unit => unit.id === selectedUnitDetails.id).length + (editingUnitId ? 0 : 1))
    : 1;
  const totalPoints = roster.reduce((sum, unit) => sum + unit.points, 0);
  const remainingPoints = Math.max(pointsLimit - totalPoints, 0);
  const rosterModelCount = roster.reduce((sum, unit) => sum + unit.size, 0);
  const rosterProgress = pointsLimit > 0 ? Math.min((totalPoints / pointsLimit) * 100, 100) : 0;
  // Calculate the live loadout preview for the Datacard
  // 1. Find all weapons that are part of the options (the ones you can swap to)
  const allChoiceNames = selectedUnitDetails?.wargear_options
    ?.flatMap(opt => opt.choices.flatMap(choice => choice.split(' + '))) || [];

  // 2. The base weapons are those on the datasheet that are not optional choices
  const baseWeapons = selectedUnitDetails?.weapons
    .filter(w => !allChoiceNames.includes(w.name))
    .map(w => w.name) || [];

  // 3. Find out which base weapons were replaced
  const activeWargear = selectedWargear.filter(w => w.quantity > 0);
  const replacedWeapons = activeWargear.flatMap(w => w.replaced || []);

  // 4. Remove the replaced weapons from the base list
  const remainingBaseWeapons = baseWeapons.filter(w => !replacedWeapons.includes(w));

  // 5. Add the new weapons the user selected
  const newSelectedWeapons = activeWargear.map(w =>
    w.quantity > 1 ? `${w.quantity}x ${w.name}` : w.name
  );

  // 6. Combine them
  const currentLoadout = Array.from(new Set([...remainingBaseWeapons, ...newSelectedWeapons]));
  const takenEnhancementIds = roster
    .filter(r => r.instanceId !== editingUnitId)
    .map(r => getEnhancementKey(r.enhancement))
    .filter((key): key is string => key !== null);
  const isOverLimit = violations.some(v => v.code === "POINTS_EXCEEDED");
  const omissionText = violations.length === 1 ? '1 omission' : `${violations.length} omissions`;

  // Map backend violations (keyed by entry_id) to the roster unit they belong to,
  // so each roster item can highlight its own violations.
  const unitViolations = useMemo(() => {
      const byUnit: Record<string, Violation[]> = {};
      for (const violation of violations) {
        if (violation.entry_id) {
          byUnit[violation.entry_id] = [...(byUnit[violation.entry_id] ?? []), violation];
        }
      }
      return byUnit;
    }, [violations]);

    // Groups currently visible after the search text and category filter.
    const visibleGroups = useMemo(() => {
      return Object.entries(groupedUnits).flatMap(([groupName, units]) => {
        if (!units || units.length === 0) return [];
        const normalizedGroup = groupName.toLowerCase();
        const matchesFilter = unitCategoryFilter === 'all' ||
          (unitCategoryFilter === 'character' && ['characters', 'epic heroes'].includes(normalizedGroup)) ||
          (unitCategoryFilter === 'battleline' && normalizedGroup === 'battleline') ||
          (unitCategoryFilter === 'infantry' && normalizedGroup === 'infantry') ||
          (unitCategoryFilter === 'vehicle' && normalizedGroup === 'vehicles');
        return matchesFilter ? [[groupName, units] as const] : [];
      });
    }, [groupedUnits, unitCategoryFilter]);

    const totalUnitCount = visibleGroups.reduce((total, [, units]) => total + units.length, 0);
    const rosterIds = useMemo(() => new Set(roster.map(unit => unit.id)), [roster]);

    const resetFilters = () => {
      setSearch('');
      setUnitCategoryFilter('all');
    };

  const handleFactionClick = async (f: Faction) => {
    setTempFaction(f);
    setFactionMeta(null);
    setPreviewDetachments([]);
    setTempSubfaction(null);
    setSelectionError(null);
    setIsLoadingFaction(true);
    setSelectionStep('faction');

    try {
      const [metadataResponse, detachmentsResponse] = await Promise.all([
        fetch(`${API_URL}/api/faction-metadata/${encodeURIComponent(f.id)}`),
        fetch(`${API_URL}/api/detachments?faction_id=${encodeURIComponent(f.id)}`),
      ]);
      if (!metadataResponse.ok) {
        throw new Error(`Faction metadata request failed (${metadataResponse.status})`);
      }
      if (!detachmentsResponse.ok) {
        throw new Error(`Detachment request failed (${detachmentsResponse.status})`);
      }
      const [metadata, detachmentsData] = await Promise.all([
        metadataResponse.json(),
        detachmentsResponse.json(),
      ]);
      if (!isDetachmentList(detachmentsData)) throw new Error('The detachment list response is invalid.');
      setFactionMeta(metadata);
      setPreviewDetachments(detachmentsData.generic_detachments);
    } catch (error) {
      console.error('Failed to load faction details', error);
      setSelectionError('Could not load faction details. Please try again.');
    } finally {
      setIsLoadingFaction(false);
    }
  };

  const handleConfirmFaction = () => {
    const metadataSubfactions = factionMeta?.subfactions ?? {};
    const subfactions = Object.keys(metadataSubfactions).length > 0
      ? metadataSubfactions
      : Object.fromEntries((tempFaction?.subfactions ?? []).map((name: string) => [name, {}]));

    if (Object.keys(subfactions).length > 0) {
      setFactionMeta((current: any) => ({ ...current, subfactions }));
      setSelectionStep('subfaction');
    } else if (tempFaction) {
      setSelectedFaction(tempFaction.id);
      setSearch("");
      setSelectionStep('grid');
    }
  };

  const handleSubfactionClick = (subName: string, subData: any) => {
    setTempSubfaction({ name: subName, ...subData });
    setSelectionStep('subfaction-details');
  };

  const handleConfirmSubfaction = () => {
    if (!tempFaction || !tempSubfaction) return;
    setSelectedFaction(`${tempFaction.id}|${tempSubfaction.name}`);
    setSearch("");
    setSelectionStep('grid');
  };

  const [selectedFactionId, selectedSubfaction] = selectedFaction.split('|', 2);
  const selectedFactionDetails = factions.find(faction => faction.id === selectedFactionId);
  if (!selectedFaction) {
    const subfactions = Object.entries(factionMeta?.subfactions ?? {}) as [string, any][];

    return (
      <div className="faction-selection-screen" style={{ flex: 1 }}>
        <div className="faction-selection-content">
          {selectionStep === 'grid' && (
            <>
              <h1>Select Your Faction</h1>
              <p>Choose the army you want to command.</p>
              <div className="faction-grid">
                {factions.map(f => (
                  <button key={f.id} className="faction-card" onClick={() => handleFactionClick(f)}>
                    <h2>{f.name}</h2>
                    <span>{f.subfactions.length} Subfactions</span>
                  </button>
                ))}
              </div>
            </>
          )}

          {selectionStep === 'faction' && tempFaction && (
            <section>
              <h1>{tempFaction.name}</h1>
              <p>{factionMeta?.lore || 'Faction lore is not available yet.'}</p>
              <p><strong>Playstyle:</strong> {factionMeta?.playstyle || 'Playstyle information is not available yet.'}</p>
              <h2 style={{ marginBottom: '0.5rem' }}>Army Rules</h2>
              {(factionMeta?.army_rules?.length
                ? factionMeta.army_rules
                : factionMeta?.army_rule ? [factionMeta.army_rule] : []).length > 0 ? (
                (factionMeta.army_rules?.length
                  ? factionMeta.army_rules
                  : [factionMeta.army_rule!]).map((rule: { name?: string; description?: string }, index: number) => (
                    <div className="dc-ability-card" key={`${rule.name ?? 'army-rule'}-${index}`}>
                      <strong>{rule.name || 'Army rule'}</strong>
                      <p style={{ whiteSpace: 'pre-wrap', lineHeight: '1.6', marginTop: '0.5rem' }}>
                        {cleanMarkdown(rule.description || 'Structured army rule needs review.')}
                      </p>
                    </div>
                  ))
              ) : (
                <p>Army rule text is not available for this faction.</p>
              )}
              <h2 style={{ marginBottom: '1rem' }}>Available Detachments</h2>
              {isLoadingFaction ? <p>Loading faction details...</p> : (
                <div className="faction-grid">
                  {previewDetachments.map(detachment => (
                    <div className="faction-card" key={detachment.id}>
                      <h2>{detachment.name}</h2>
                    </div>
                  ))}
                </div>
              )}
              {selectionError && <p role="alert" style={{ color: 'var(--accent-red-bright)' }}>{selectionError}</p>}
              <div style={{ display: 'flex', justifyContent: 'center', gap: '1rem', marginTop: '1rem' }}>
                <button className="info-btn" onClick={() => setSelectionStep('grid')}>Back</button>
                <button className="export-btn" onClick={handleConfirmFaction} disabled={isLoadingFaction || !factionMeta}>
                  Continue
                </button>
              </div>
            </section>
          )}

          {selectionStep === 'subfaction' && (
            <section>
              <h1>Choose a {tempFaction?.name} Subfaction</h1>
              <p>Select a subfaction to see its details.</p>
              <div className="faction-grid">
                {subfactions.map(([name, data]) => (
                  <button key={name} className="faction-card" onClick={() => handleSubfactionClick(name, data)}>
                    <h2>{name}</h2>
                    {data.playstyle && <span>{data.playstyle}</span>}
                  </button>
                ))}
              </div>
              <button className="info-btn" onClick={() => setSelectionStep('faction')}>Back</button>
            </section>
          )}

          {selectionStep === 'subfaction-details' && tempSubfaction && (
            <section>
              <h1>{tempSubfaction.name}</h1>
              <p>{tempSubfaction.lore || 'Subfaction lore is not available yet.'}</p>
              <p><strong>Playstyle:</strong> {tempSubfaction.playstyle || 'Playstyle information is not available yet.'}</p>
              <div style={{ display: 'flex', justifyContent: 'center', gap: '1rem', marginTop: '1rem' }}>
                <button className="info-btn" onClick={() => setSelectionStep('subfaction')}>Back</button>
                <button className="export-btn" onClick={handleConfirmSubfaction}>Choose Subfaction</button>
              </div>
            </section>
          )}
        </div>
      </div>
    );
  }

  const handleChangeForce = () => {
    if (roster.length > 0 && !window.confirm("Changing factions will clear your current roster. Are you sure?")) return;
    setRoster([]);
    setSelectedFaction("");
    setSelectedDetachments([]);
    setSelectionStep('grid');
  };


  return (
    <div className="app-container roster-screen">
      {/* ==================== HEADER ==================== */}
      <header className="top-bar">
        <div className="brand-zone">
          <span className="roster-terminal-kicker">ROSTER BUILDER // 10TH EDITION</span>
          <h1>Army Roster Builder</h1>
        </div>

        {/* SELECT FORCE */}
        <div className="force-zone">
          <span className="zone-kicker">FORCE</span>
          <div className="force-display">
            {selectedFaction.includes('|') ? (
              <>
                {selectedFactionDetails?.name || selectedFactionId}
                <span className="force-sep">&#8250;</span>
                {selectedSubfaction}
              </>
            ) : (
              selectedFactionDetails?.name || selectedFaction
            )}
          </div>
          <div className="detachment-chips">
                      {selectedDetachments.length === 0 && (
              <span className="detachment-tag-empty">No detachment</span>
            )}
            {selectedDetachments.map(id => (
              <span className="detachment-tag" key={id}>
                <button
                  type="button"
                  className="detachment-tag-name"
                  onClick={() => openDetachmentDetails(id)}
                  title="Read detachment rules"
                >
                  {getDetachmentName(id)}
                </button>
                <span className="detachment-tag-dp">{getDetachmentDP(id)} DP</span>
                <button
                  type="button"
                  className="detachment-tag-remove"
                  aria-label={`Remove ${getDetachmentName(id)}`}
                  onClick={() => removeDetachment(id)}
                >
                  &#215;
                </button>
              </span>
            ))}
            <button
              type="button"
              className="info-btn add-detachment-btn"
              onClick={() => setIsDetachmentPickerOpen(true)}
              disabled={detachments.length === selectedDetachments.length}
            >
              + Add Detachment
            </button>
          </div>
          <select
            className="points-select"
            value={pointsLimit}
            onChange={(e) => setPointsLimit(Number(e.target.value))}
          >
            <option value={500}>500 pts</option>
            <option value={1000}>1000 pts</option>
            <option value={2000}>2000 pts</option>
            <option value={3000}>3000 pts</option>
          </select>
          <label className="force-disposition-picker">
            <span>FORCE DISPOSITION</span>
            <select
              value={forceDisposition}
              disabled={forceDispositions.length === 0}
              onChange={event => setForceDisposition(event.currentTarget.value)}
            >
              {forceDispositions.map(disposition => (
                <option key={disposition} value={disposition}>{disposition}</option>
              ))}
            </select>
            {forceDispositionError && <p role="alert">{forceDispositionError}</p>}
          </label>
          <button className="btn danger" onClick={handleChangeForce}>
            Change Force
          </button>
        </div>

        {/* TELEMETRY */}
                <div className="telemetry-zone">
                  <span className="zone-kicker">TELEMETRY</span>
                  <div className="telemetry-blocks">
                    <div className="telemetry-block points">
                      <span>TOTAL</span>
                      <strong className={isOverLimit ? 'points-error' : ''}>
                        {totalPoints} / {pointsLimit} pts
                      </strong>
                    </div>
                    <div className="telemetry-block dp">
                      <span title="Detachment points">DP</span>
                      <strong className={isOverDetachmentLimit ? 'dp-over-limit' : ''}>
                        {usedDetachmentPoints} / {detachmentPointLimit} DP
                      </strong>
                    </div>
                    <div className="telemetry-block models">
                      <span>MODELS</span>
                      <strong>{rosterModelCount}</strong>
                    </div>
                    <div className="telemetry-block validation">
                      <span>VALIDATION</span>
                      <strong className={violations.length === 0 ? 'valid' : 'invalid'}>
                        {violations.length === 0 ? 'CLEAR' : omissionText}
                      </strong>
                    </div>
                  </div>
                </div>
      </header>

      {/* ==================== TELEMETRY STRIP ==================== */}
      <div className="telemetry-strip">
        <div className="strip-block points">
          <span className="strip-label">FORCE QUOTA</span>
          <div className="strip-bar">
            <span style={{ width: `${rosterProgress}%` }} />
          </div>
          <span className="strip-value">
            {totalPoints.toLocaleString()} / {pointsLimit.toLocaleString()} pts&#160;&#8212;&#160;{remainingPoints.toLocaleString()} pts surplus
          </span>
        </div>
        <div className="strip-block dp">
          <span className="strip-label">DETACHMENT BUDGET</span>
          <div className="strip-bar">
            <span style={{ width: `${Math.min((usedDetachmentPoints / Math.max(detachmentPointLimit, 1)) * 100, 100)}%` }} />
          </div>
          <span className="strip-value">
            {usedDetachmentPoints} / {detachmentPointLimit} DP&#160;&#8212;&#160;{Math.max(0, detachmentPointLimit - usedDetachmentPoints)} DP remaining
          </span>
        </div>
      </div>

      {/* ==================== WORK AREA ==================== */}
      <div className="work-area">
        {/* LEFT — UNIT BROWSER */}
                <aside
                  id="datasheet-list"
                  className={`unit-browser${isUnitBrowserCollapsed ? ' is-collapsed' : ''}`}
                  aria-label="Datasheet browser"
                >
                  <div className="pane-header">
                    <div className="pane-title">
                      <span className="pane-icon" aria-hidden="true">
                        <IconGrid />
                      </span>
                      <span className="pane-heading">
                        <span className="pane-eyebrow">Datasheets</span>
                        <span className="pane-title-text">Lex Tactica</span>
                      </span>
                    </div>
                    <div className="pane-actions">
                      <span className="record-count">{totalUnitCount}</span>
                      <button
                        type="button"
                        className="pane-toggle"
                        onClick={() => setIsUnitBrowserCollapsed(prev => !prev)}
                        aria-expanded={!isUnitBrowserCollapsed}
                        aria-controls="datasheet-list"
                        aria-label={isUnitBrowserCollapsed ? 'Expand unit browser' : 'Collapse unit browser'}
                        title={isUnitBrowserCollapsed ? 'Expand unit browser' : 'Collapse unit browser'}
                      >
                        <IconChevron />
                      </button>
                    </div>
                  </div>

                  <div className="pane-body">
                    <div className="search-field">
                      <span className="search-icon" aria-hidden="true"><IconSearch /></span>
                      <input
                        type="text"
                        placeholder="Search datasheets..."
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        className="search-input"
                        aria-label="Search datasheets"
                      />
                      {search && (
                        <button
                          type="button"
                          className="search-clear"
                          onClick={() => setSearch('')}
                          aria-label="Clear search"
                        >
                          <IconClose />
                        </button>
                      )}
                    </div>

                    <div className="category-filters" role="group" aria-label="Filter datasheets by type">
                      {[
                        { id: 'all', label: 'All' },
                        { id: 'character', label: 'Characters' },
                        { id: 'battleline', label: 'Battleline' },
                        { id: 'infantry', label: 'Infantry' },
                        { id: 'vehicle', label: 'Vehicles' },
                      ].map(filter => (
                        <button
                          key={filter.id}
                          type="button"
                          className={`category-chip${unitCategoryFilter === filter.id ? ' active' : ''}`}
                          aria-pressed={unitCategoryFilter === filter.id}
                          onClick={() => setUnitCategoryFilter(filter.id)}
                        >
                          <span className="chip-icon" aria-hidden="true">{categoryIcon(filter.id === 'all' ? 'all' : filter.id)}</span>
                          {filter.label}
                        </button>
                      ))}
                    </div>

                    {searchError && <p className="sidebar-error" role="alert">{searchError}</p>}

                    <div className="unit-scroll">
                      {totalUnitCount === 0 ? (
                        <div className="sidebar-empty">
                          <span className="sidebar-empty-icon" aria-hidden="true"><IconSearch /></span>
                          <h3>No datasheets found</h3>
                          <p>Try a different name, or clear the search and filters.</p>
                          <button type="button" className="sidebar-reset" onClick={resetFilters}>
                            Clear search and filters
                          </button>
                        </div>
                      ) : (
                        visibleGroups.map(([groupName, units]) => {
                          const isSearchMode = search.trim().length > 0;
                          const isOpen = isSearchMode || Boolean(openGroups[groupName]);
                          return (
                            <section key={groupName} className={`unit-group${isOpen ? ' is-open' : ''}`}>
                              <button
                                type="button"
                                className="group-header"
                                onClick={() => { if (!isSearchMode) toggleGroup(groupName); }}
                                aria-expanded={isOpen}
                              >
                                <span className="group-chevron" aria-hidden="true"><IconChevron /></span>
                                <span className="group-icon" aria-hidden="true">{groupIcon(groupName)}</span>
                                <span className="group-label">{groupName}</span>
                                <span className="group-count">{units.length}</span>
                              </button>
                              {isOpen && (
                                <div className="group-items">
                                  {units.map(unit => {
                                    const inRoster = rosterIds.has(unit.id);
                                    const inRosterCount = roster.filter(r => r.id === unit.id).length;
                                    const isAdding = quickAddBusy === unit.id;
                                    return (
                                      <div
                                        key={unit.id}
                                        className={`unit-row${inRoster ? ' is-added' : ''}`}
                                      >
                                        <button
                                          type="button"
                                          className="unit-row-open"
                                          onClick={() => openUnitModal(unit.id)}
                                          title={`${unit.name} — open datasheet to configure`}
                                        >
                                          <span className="unit-glyph" aria-hidden="true">{groupIcon(groupName)}</span>
                                          <span className="unit-row-main">
                                            <span className="unit-name">{unit.name}</span>
                                            <span className="unit-meta">
                                              {inRoster ? `In roster${inRosterCount > 1 ? ` \u00d7${inRosterCount}` : ''}` : groupName}
                                            </span>
                                          </span>
                                          <span className={`unit-points${inRoster ? ' is-added' : ''}`}>
                                            {inRoster && <IconCheck />}
                                            {unit.points}
                                          </span>
                                        </button>
                                        <button
                                          type="button"
                                          className="unit-quick-add"
                                          onClick={() => void quickAddUnit(unit.id)}
                                          disabled={isAdding}
                                          title={`Add ${unit.name} to roster`}
                                          aria-label={`Add ${unit.name} to roster`}
                                        >
                                          {isAdding ? '\u2026' : '+'}
                                        </button>
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                            </section>
                          );
                        })
                      )}
                    </div>
                  </div>
                </aside>

        {/* CENTER — ACTIVE ROSTER */}
        <main className="active-roster" id="current-roster">
          <div className="roster-header">
            <div>
              <span className="roster-kicker">ACTIVE MUSTER ROSTER</span>
              <h2>Order of Battle</h2>
              <span className="roster-subtitle">
                {selectedFaction.includes('|') ? selectedFaction.split('|')[1] : factions.find(f => f.id === selectedFaction)?.name}
                {selectedDetachments.length > 0 && ` &#183; ${selectedDetachments.map(getDetachmentName).join(' + ')}`}
              </span>
            </div>
            <div className={`validation-badge ${validationError || violations.length > 0 ? 'invalid' : 'valid'}`}>
                          {validationError ? '⚠ VALIDATION UNAVAILABLE' : violations.length === 0 ? '✓ LEX VALIDATED' : `✗ ${omissionText}`}
                        </div>
          </div>

          {validationError && <p role="alert">{validationError}</p>}
          {unitDetailsError && <p role="alert">{unitDetailsError}</p>}
          {violations.length > 0 && (
            <div className="violations-box">
              {violations.map((v, i) => (
                <div key={i} className="violation-item">
                  <strong>{v.code}:</strong> {v.message}
                </div>
              ))}
            </div>
          )}

          {roster.length === 0 ? (
            <div className="empty-state">
              <span className="empty-icon">+</span>
              <h3>No units mustered yet</h3>
              <p>Select a datasheet from the Lexica on the left to add it to the roster.</p>
            </div>
          ) : (
            <ul className="roster-list">
              {roster.map((unit, index) => {
                const unitVios = unitViolations[unit.instanceId];
                return (
                  <li
                    key={unit.instanceId}
                    className={`roster-item ${unit.is_warlord ? 'warlord' : ''}${unitVios?.length ? ' has-violations' : ''}`}
                  >
                    <div className="roster-item-top-row">
                      <div className="item-info clickable" onClick={() => openUnitModal(unit.id, unit.instanceId)}>
                        <span className="roster-unit-type">
                          {unit.is_warlord
                            ? 'SUPREME WARLORD'
                            : unit.keywords.some(keyword => keyword.toUpperCase() === 'CHARACTER')
                              ? 'CHARACTER'
                              : unit.keywords.some(keyword => keyword.toUpperCase() === 'BATTLELINE')
                                ? 'BATTLELINE'
                                : 'FIELD FORMATION'}
                        </span>
                        <span className="roster-unit-name">{unit.name}</span>
                        <div className="roster-unit-title-line">
                          <span className="item-size">{unit.size} models</span>
                          {unit.is_warlord && <span className="warlord-badge">WARLORD</span>}
                          {unitVios?.length && (
                            <span
                              className="roster-unit-violation"
                              title={unitVios.map(v => `${v.code}: ${v.message}`).join(' · ')}
                            >
                              &#9888; {unitVios.length}
                            </span>
                          )}
                          {getUnitDetachment(unit) && (
                            <span className="roster-unit-detachment">
                              {getDetachmentName(getUnitDetachment(unit))}
                            </span>
                          )}
                          <span className="item-pts">{unit.points} PTS</span>
                        </div>
                      </div>
                    </div>
                    <div className="item-actions roster-item-actions">
                      {unit.keywords.some(keyword => keyword.toUpperCase() === 'CHARACTER') && (
                        <button
                          type="button"
                          className="warlord-btn"
                          aria-label={`Set ${unit.name} as Warlord`}
                          onClick={() => setWarlord(unit.instanceId)}
                        >
                          &#127985;
                        </button>
                      )}
                      <button
                        type="button"
                        className="remove-btn"
                        aria-label={`Remove ${unit.name}`}
                        onClick={() => removeUnit(index)}
                      >
                        &#215;
                      </button>
                    </div>
                  {unit.keywords.some(keyword => keyword.toUpperCase() === 'CHARACTER')
                    && !unit.keywords.some(keyword => ['VEHICLE', 'MONSTER'].includes(keyword.toUpperCase())) && (
                    <div className="roster-item-bottom-row">
                      <label className="roster-attach-control">
                        <span>Attach to</span>
                        <select
                          aria-label={`Attach ${unit.name} to a unit`}
                          value={unit.attached_to ?? ''}
                          onChange={event => setAttachedTo(unit.instanceId, event.target.value || null)}
                        >
                          <option value="">Select Unit</option>
                          {roster
                            .filter(candidate =>
                              legalBodyguardIds[unit.instanceId]?.includes(candidate.id)
                            )
                            .map(candidate => (
                              <option key={candidate.instanceId} value={candidate.instanceId}>
                                {candidate.name}
                              </option>
                            ))}
                        </select>
                      </label>
                    </div>
                  )}
                  {leaderAttachmentErrors[unit.instanceId] && (
                    <p role="alert" className="roster-attachment-error">
                      {leaderAttachmentErrors[unit.instanceId]}
                    </p>
                  )}
                  <div className="roster-expanded-details">
                    <details
                      className="roster-accordion"
                      onToggle={event => {
                        if (event.currentTarget.open) loadRosterDetails(unit);
                      }}
                    >
                      <summary>Wargear</summary>
                      {rosterDetailsCache[unit.instanceId]?.status === 'loading' && (
                        <p className="roster-details-message">Loading wargear and abilities...</p>
                      )}
                      {rosterDetailsCache[unit.instanceId]?.status === 'error' && (
                        <p className="roster-details-message" role="alert">
                          {rosterDetailsCache[unit.instanceId].error}
                        </p>
                      )}
                      {rosterDetailsCache[unit.instanceId]?.status === 'loaded' && (
                        <>
                          {rosterDetailsCache[unit.instanceId].error && (
                            <p className="roster-details-message" role="alert">
                              {rosterDetailsCache[unit.instanceId].error}
                            </p>
                          )}
                          <section className="roster-expanded-section">
                            {unit.wargear.length > 0 ? (
                              <div className="roster-wargear-list">
                                {normalizeWargear(unit.wargear).map((w, wIdx) => (
                                  <div key={`${w.name}-${wIdx}`} className="roster-wargear-entry">
                                    <span className="roster-wargear-marker">+</span>{' '}
                                    <span className="roster-wargear-name">
                                      {w.quantity > 1 ? `${w.quantity}x ` : ''}{w.name}
                                    </span>
                                    {w.replaced.length > 0 && (
                                      <span className="roster-wargear-replaced"> (replaces {w.replaced.join(', ')})</span>
                                    )}
                                  </div>
                                ))}
                              </div>
                            ) : <p className="roster-details-message">No custom wargear selected.</p>}
                            {rosterDetailsCache[unit.instanceId].wargearOptions.length > 0 && (
                              <ul className="roster-wargear-options">
                                {rosterDetailsCache[unit.instanceId].wargearOptions.map((option, optionIndex) => (
                                  <li key={`${option.replaces.join('-')}-${optionIndex}`}>
                                    Replace {option.replaces.join(', ')} with {option.choices.join(', ')}.
                                  </li>
                                ))}
                              </ul>
                            )}
                            {unit.enhancement && (
                              <p className="roster-enhancement">Enhancement: {getEnhancementName(unit.enhancement)}</p>
                            )}
                          </section>
                        </>
                      )}
                    </details>
                    <details
                      className="roster-accordion"
                      onToggle={event => {
                        if (event.currentTarget.open) loadRosterDetails(unit);
                      }}
                    >
                      <summary>Abilities</summary>
                      {rosterDetailsCache[unit.instanceId]?.status === 'loading' && (
                        <p className="roster-details-message">Loading wargear and abilities...</p>
                      )}
                      {rosterDetailsCache[unit.instanceId]?.status === 'error' && (
                        <p className="roster-details-message" role="alert">
                          {rosterDetailsCache[unit.instanceId].error}
                        </p>
                      )}
                      {rosterDetailsCache[unit.instanceId]?.status === 'loaded' && (
                        <>
                          {rosterDetailsCache[unit.instanceId].error && (
                            <p className="roster-details-message" role="alert">
                              {rosterDetailsCache[unit.instanceId].error}
                            </p>
                          )}
                          <section className="roster-expanded-section">
                            {rosterDetailsCache[unit.instanceId].abilities.length > 0 ? (
                              rosterDetailsCache[unit.instanceId].abilities.map((ability, abilityIndex) => (
                                <article key={`${ability.name}-${abilityIndex}`} className="roster-expanded-ability">
                                  <strong>{ability.name}</strong>
                                  <p>{cleanMarkdown(ability.text)}</p>
                                </article>
                              ))
                            ) : <p className="roster-details-message">No ability text is available for this unit.</p>}
                          </section>
                        </>
                      )}
                    </details>
                  </div>
                </li>
              );
            })}
            </ul>
          )}

          {/* AI ADVISOR */}
          {suggestions.length > 0 && (
            <section className="ai-advisor">
              <div className="ai-header">
                <h2>&#129302; AI Advisor</h2>
                <p className="ai-sub">Based on your Gunline playstyle, here is what you are missing:</p>
              </div>
              <div className="suggestion-list">
                {suggestions.map((s, i) => (
                  <div key={i} className="suggestion-card">
                    <div className="suggestion-header">
                      <strong>{s.suggested_unit_name}</strong>
                      <span>{s.points} pts</span>
                    </div>
                    <p className="suggestion-reason">{s.reason}</p>
                    <button className="advisor-add-btn" onClick={() => openUnitModal(s.suggested_unit_id)}>
                      + View Datacard
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}
        </main>

        {/* RIGHT — DATACARD PANEL (docked; replaces the datacard modal) */}
        <aside
                  id="unit-datacard"
                  className={`datacard-panel${selectedUnitDetails ? '' : ' datacard-panel-empty'}${isDatacardCollapsed ? ' is-collapsed' : ''}`}
                  aria-label="Unit datacard"
                >
                  <div className="datacard-panel-header">
                    <span className="datacard-panel-kicker">Unit Datacard</span>
                    <div className="datacard-panel-actions">
                      <button
                        type="button"
                        className="dc-collapse"
                        onClick={() => setIsDatacardCollapsed(prev => !prev)}
                        aria-expanded={!isDatacardCollapsed}
                        aria-controls="unit-datacard"
                        aria-label={isDatacardCollapsed ? 'Expand unit datacard' : 'Collapse unit datacard'}
                        title={isDatacardCollapsed ? 'Expand unit datacard' : 'Collapse unit datacard'}
                      >
                        <IconChevron />
                      </button>
                      <button
                        className="dc-close"
                        onClick={() => setSelectedUnitDetails(null)}
                        title="Close datasheet"
                        aria-label="Close datasheet"
                      >
                        <IconClose />
                      </button>
                    </div>
                  </div>
          <div className="datacard-panel-body">
            {selectedUnitDetails ? (
              <>
                <div className="datacard-panel-title">
                  <h1>{selectedUnitDetails.name}</h1>
                  <div className="dc-keywords">{selectedUnitDetails.keywords.slice(0, 4).join(' · ')}</div>
                  <div className="dc-game-version">
                    Catalogue: {selectedUnitDetails.game_version?.edition
                      ? `${selectedUnitDetails.game_version.edition} Edition`
                      : 'edition not tagged'}
                    {selectedUnitDetails.game_version?.dataslate
                      ? ` · ${selectedUnitDetails.game_version.dataslate}`
                      : ''}
                  </div>
                </div>
                <div className="dc-stats-row">
                  <div className="dc-stat-box"><span>M</span><strong>{selectedUnitDetails.stats.M}&quot;</strong></div>
                  <div className="dc-stat-box"><span>T</span><strong>{selectedUnitDetails.stats.T}</strong></div>
                  <div className="dc-stat-box">
                    <span>SV</span>
                    <strong>{selectedUnitDetails.stats.SV}+</strong>
                    {selectedUnitDetails.stats.INV != null && (
                      <small className="dc-stat-secondary">INV {selectedUnitDetails.stats.INV}+</small>
                    )}
                  </div>
                  <div className="dc-stat-box"><span>W</span><strong>{selectedUnitDetails.stats.W}</strong></div>
                  <div className="dc-stat-box"><span>LD</span><strong>{selectedUnitDetails.stats.LD}+</strong></div>
                  <div className="dc-stat-box"><span>OC</span><strong>{selectedUnitDetails.stats.OC}</strong></div>
                </div>
                <div className="datacard-scroll">
                  {/* RANGED WEAPONS */}
                  <div className="dc-weapon-section">
                    <h3>RANGED WEAPONS</h3>
                    <table className="dc-weapon-table">
                      <thead>
                        <tr><th>WEAPON</th><th>RANGE</th><th>A</th><th>BS</th><th>S</th><th>AP</th><th>D</th><th>KEYWORDS</th></tr>
                      </thead>
                      <tbody>
                        {selectedUnitDetails.weapons.filter(w => !w.is_melee).map((w, i) => (
                          <tr key={i}>
                            <td className="w-name">{w.name}</td>
                            <td>{w.stats?.Range || '-'}</td>
                            <td>{w.stats?.A || '-'}</td>
                            <td>{w.stats?.BS || '-'}</td>
                            <td>{w.stats?.S || '-'}</td>
                            <td>{w.stats?.AP || '-'}</td>
                            <td>{w.stats?.D || '-'}</td>
                            <td style={{ fontSize: '0.75rem', color: 'var(--accent-green-bright)', maxWidth: '150px' }}>
                              {w.keywords && w.keywords.length > 0 ? (
                                w.keywords.map((kw, idx) => (
                                  <span
                                    key={idx}
                                    onClick={() => showKeywordDefinition(kw)}
                                    style={{
                                      cursor: 'pointer',
                                      textDecoration: 'underline',
                                      marginRight: '4px',
                                      display: 'inline-block'
                                    }}
                                    title="Click to read rule"
                                  >
                                    {kw}
                                  </span>
                                ))
                              ) : '-'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {/* MELEE WEAPONS */}
                  {selectedUnitDetails.weapons.some(w => w.is_melee) && (
                    <div className="dc-weapon-section">
                      <h3>MELEE WEAPONS</h3>
                      <table className="dc-weapon-table">
                        <thead>
                          <tr><th>WEAPON</th><th>RANGE</th><th>A</th><th>WS</th><th>S</th><th>AP</th><th>D</th><th>KEYWORDS</th></tr>
                        </thead>
                        <tbody>
                          {selectedUnitDetails.weapons.filter(w => w.is_melee).map((w, i) => (
                            <tr key={i}>
                              <td className="w-name">{w.name}</td>
                              <td>Melee</td>
                              <td>{w.stats?.A || '-'}</td>
                              <td>{w.stats?.WS || '-'}</td>
                              <td>{w.stats?.S || '-'}</td>
                              <td>{w.stats?.AP || '-'}</td>
                              <td>{w.stats?.D || '-'}</td>
                              <td style={{ fontSize: '0.75rem', color: 'var(--accent-green-bright)', maxWidth: '150px' }}>
                                {w.keywords && w.keywords.length > 0 ? (
                                  w.keywords.map((kw, idx) => (
                                    <span
                                      key={idx}
                                      onClick={() => showKeywordDefinition(kw)}
                                      style={{
                                        cursor: 'pointer',
                                        textDecoration: 'underline',
                                        marginRight: '4px',
                                        display: 'inline-block'
                                      }}
                                      title="Click to read rule"
                                    >
                                      {kw}
                                    </span>
                                  ))
                                ) : '-'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  <section className="dc-weapon-section simulator-loadout-section">
                    <h3>SIMULATOR LOADOUT</h3>
                    <p className="dc-loadout-help">Only these equipped weapons are sent to the simulator.</p>
                    <div className="simulator-loadout-rack" aria-label="Weapons equipped in the simulator">
                      <div className="simulator-loadout-rack-heading">
                        <span className="simulator-ready-mark" aria-hidden="true">✓</span>
                        <span>Ready for battle</span>
                        <span className="simulator-loadout-count">{currentLoadout.length} weapons</span>
                      </div>
                      <div className="simulator-loadout-weapons">
                        {currentLoadout.length > 0 ? currentLoadout.map((weapon, index) => (
                          <span className="simulator-loadout-weapon" key={`${weapon}-${index}`}>
                            <span className="simulator-loadout-index">{String(index + 1).padStart(2, '0')}</span>
                            {weapon}
                          </span>
                        )) : <span className="simulator-loadout-empty">No weapons equipped</span>}
                      </div>
                    </div>
                  </section>

                  <div className="dc-abilities-section" style={{ marginTop: '1.5rem' }}>
                    <h3>DATASHEET RULES &amp; ABILITIES</h3>
                    {unitRulesText.length === 0 ? (
                      <p className="dc-empty">No abilities found or loading...</p>
                    ) : (
                      <div className="dc-ability-grid">
                        {unitRulesText.map((ability, index) => (
                          <div key={index} className="dc-ability-card" style={{ borderLeftColor: 'var(--accent-green)', background: 'var(--surface-card)' }}>
                            <strong style={{ fontSize: '1rem', color: 'var(--text-main)' }}>{ability.name}</strong>
                            <p style={{ whiteSpace: 'pre-wrap', lineHeight: '1.6', marginTop: '0.5rem', fontSize: '0.9rem' }}>
                              {ability.text}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {canLeadUnits.length > 0 && (
                    <div className="dc-abilities-section can-lead-section" style={{ marginTop: '1.5rem' }}>
                      <h3>CAN LEAD (ATTACHMENTS)</h3>
                      <CanLeadUnitList
                        units={canLeadUnits}
                        onSelectUnit={unitId => openUnitModal(unitId)}
                      />
                    </div>
                  )}

                  {selectedUnitDetails.wargear_options && selectedUnitDetails.wargear_options.length > 0 && (
                    <div className="dc-abilities-section" style={{ marginTop: '1.5rem' }}>
                      <h3>ARMORY · WEAPON SWAPS</h3>
                      <div className="dc-ability-grid">
                        {selectedUnitDetails.wargear_options.map((opt, i) => (
                          <div key={i} className="wargear-slot">
                            {(() => {
                              const selectedChoice = getSelectedOptionChoice(opt.choices);
                              const groupLabel = `Wargear replacing ${opt.replaces.join(', ') || 'a weapon'}`;
                              return (
                                <>
                                  <div className="wargear-slot-heading">
                                    <span className="wargear-slot-number">{String(i + 1).padStart(2, '0')}</span>
                                    <div className="wargear-slot-copy">
                                      <strong>Equipment slot {i + 1}</strong>
                                      <span>Replaces {opt.replaces.join(' + ') || 'an available weapon slot'}</span>
                                    </div>
                                    <span className={`wargear-slot-status${selectedChoice ? ' is-custom' : ''}`}>
                                      {selectedChoice ? 'Custom' : 'Standard'}
                                    </span>
                                  </div>
                                  <div className="wargear-loadout-control">
                                    <div className="wargear-choice-list" role="group" aria-label={groupLabel}>
                                      <button
                                        type="button"
                                        className={`wargear-choice${selectedChoice ? '' : ' is-selected'}`}
                                        aria-pressed={!selectedChoice}
                                        onClick={() => selectWargearChoice(opt.choices, opt.replaces, '', 0)}
                                      >
                                        <span>Keep standard issue</span>
                                        <small>{selectedChoice ? 'Available' : 'Equipped'}</small>
                                        <span className="wargear-choice-detail">{opt.replaces.length ? opt.replaces.join(' + ') : 'No replacement'}</span>
                                      </button>
                                      {opt.choices.map(choice => {
                                        const isSelected = selectedChoice?.name === choice;
                                        const quantityLimit = opt.quantity_limit_by_size?.[String(selectedSize)] ?? selectedSize;
                                        return (
                                          <button
                                            key={choice}
                                            type="button"
                                            className={`wargear-choice${isSelected ? ' is-selected' : ''}`}
                                            aria-pressed={isSelected}
                                            disabled={quantityLimit < 1}
                                            onClick={() => selectWargearChoice(
                                              opt.choices,
                                              opt.replaces,
                                              choice,
                                              isSelected ? selectedChoice?.quantity ?? 1 : 1,
                                            )}
                                          >
                                            <span>{choice}</span>
                                            <small>{quantityLimit < 1 ? 'Not available at this size' : isSelected ? 'Equipped' : 'Available'}</small>
                                            <span className="wargear-choice-detail">{isSelected ? 'Included in simulator loadout' : quantityLimit < 1 ? 'Choose a larger unit size' : 'Select to equip'}</span>
                                          </button>
                                        );
                                      })}
                                    </div>
                                    {selectedChoice && (
                                      <label className="wargear-quantity-picker">
                                        <span>Times equipped: {selectedChoice.name}</span>
                                        <select
                                          aria-label={`Times equipped: ${selectedChoice.name}`}
                                          value={selectedChoice.quantity}
                                          onChange={event => setWargearQuantity(
                                            selectedChoice.name,
                                            Number(event.target.value),
                                          )}
                                        >
                                          {Array.from({ length: opt.quantity_limit_by_size?.[String(selectedSize)] ?? selectedSize }, (_, index) => index + 1).map(quantity => (
                                            <option key={quantity} value={quantity}>{quantity}</option>
                                          ))}
                                        </select>
                                      </label>
                                    )}
                                  </div>
                                </>
                              );
                            })()}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
                <div className="datacard-panel-footer">
                  <div className="dc-size-picker">
                    <label>UNIT SIZE</label>
                    <select
                      value={selectedSize}
                      onChange={event => {
                        const size = Number(event.target.value);
                        setSelectedSize(size);
                        setSelectedWargear(previous => previous.flatMap(item => {
                          const option = selectedUnitDetails.wargear_options?.find(candidate =>
                            candidate.choices.includes(item.name)
                            && candidate.replaces.length === item.replaced.length
                            && candidate.replaces.every((weapon, index) => weapon === item.replaced[index])
                          );
                          const limit = option?.quantity_limit_by_size?.[String(size)] ?? size;
                          return limit > 0
                            ? [{ ...item, quantity: Math.min(item.quantity, limit) }]
                            : [];
                        }));
                      }}
                    >
                      {selectedUnitDetails.points_options
                        .filter((opt, index, options) => options.findIndex(option => option.models === opt.models) === index)
                        .map(opt => {
                          const price = applicablePointsTier(
                            selectedUnitDetails.points_options, opt.models, selectedUnitCopyCount,
                          )?.cost ?? opt.cost;
                          return (
                          <option key={opt.models} value={opt.models}>
                            {opt.models} model{opt.models > 1 ? 's' : ''} &#8212; {price} pts
                          </option>
                          );
                        })}
                    </select>
                  </div>
                  {selectedDetachments.length > 1 && (
                    <div className="dc-size-picker">
                      <label htmlFor="unit-detachment-select">DETACHMENT</label>
                      <select
                        id="unit-detachment-select"
                        value={selectedUnitDetachment}
                        onChange={event => changeUnitDetachment(event.target.value)}
                      >
                        {selectedDetachments.map(id => (
                          <option key={id} value={id}>{getDetachmentName(id)}</option>
                        ))}
                      </select>
                    </div>
                  )}
                  {selectedUnitDetails.available_enhancements &&
                   selectedUnitDetails.available_enhancements.length > 0 &&
                   selectedUnitDetails.keywords.some(k => k.toUpperCase() === 'CHARACTER') &&
                   !selectedUnitDetails.keywords.some(k => k.toUpperCase() === 'EPIC HERO') && (
                    <>
                      <div className="dc-size-picker">
                        <label style={{ color: 'var(--accent-green-bright)' }}>ENHANCEMENT</label>
                        <select
                          value={selectedEnhancement ? selectedEnhancement.id : ""}
                          onChange={(e) => {
                            const enh = selectedUnitDetails.available_enhancements.find(x => x.id === e.target.value);
                            setSelectedEnhancement(enh || null);
                          }}
                          style={{ borderColor: selectedEnhancement ? 'var(--accent-green-bright)' : 'var(--border-metal)' }}
                        >
                          <option value="">None (0 pts)</option>
                          {selectedUnitDetails.available_enhancements
                            .filter(enh => !takenEnhancementIds.includes(enh.id) && !takenEnhancementIds.includes(enh.name))
                            .map(enh => (
                              <option key={enh.id} value={enh.id}>{enh.name} (+{enh.cost} pts)</option>
                            ))}
                        </select>
                      </div>
                      {selectedEnhancement && (
                        <div style={{ width: '100%', background: 'var(--surface-card)', padding: '1rem', borderRadius: '0', borderLeft: '3px solid var(--accent-green-bright)', marginTop: '1rem' }}>
                          <RulesText
                            type="enhancement"
                            name={selectedEnhancement.name}
                            faction={selectedFaction}
                            detachment={selectedUnitDetachment}
                          />
                        </div>
                      )}
                    </>
                  )}
                  <div className="dc-actions">
                    <button className="dc-cancel" onClick={() => setSelectedUnitDetails(null)}>Close</button>
                    <button className="dc-add" onClick={saveUnit}>
                      {editingUnitId ? 'Save Changes' : 'Add to Roster'} ({(applicablePointsTier(selectedUnitDetails.points_options, selectedSize, selectedUnitCopyCount)?.cost || 0) + (selectedEnhancement ? getEnhancementCost(selectedEnhancement) : 0)} pts)
                    </button>
                  </div>
                </div>
              </>
            ) : (
              <div className="datacard-empty">
                <span className="empty-icon">+</span>
                <h3>Select a unit</h3>
                <p>Click any datasheet in the Lexica to view its full profile, weapons, abilities and wargear options here.</p>
              </div>
            )}
          </div>
        </aside>
      </div>

      {/* ==================== COMMAND BAR ==================== */}
      <div className="command-bar">
        <div className="command-bar-left">
          <input type="file" accept=".json" ref={fileInputRef} onChange={handleImport} style={{ display: 'none' }} />
          <button className="btn import" onClick={() => fileInputRef.current?.click()}>Import List</button>
        </div>
        <div className="command-bar-right">
          <button className="btn save" onClick={exportRoster} disabled={roster.length === 0}>Save List</button>
          <button className="btn print" onClick={printRoster} disabled={roster.length === 0}>&#128428; Print List</button>
          <button className="btn start" onClick={startSimulator} disabled={!selectedFaction || roster.length === 0}>START SIMULATOR</button>
        </div>
      </div>

      {/* DATACARD MODALS (detachment picker, field manual, keyword popup) */}
      {isDetachmentPickerOpen && (
        <div className="modal-overlay" onClick={() => setIsDetachmentPickerOpen(false)}>
          <div
            className="datacard detachment-picker"
            role="dialog"
            aria-modal="true"
            aria-labelledby="detachment-picker-title"
            onClick={event => event.stopPropagation()}
          >
            <div className="dc-header">
              <div className="dc-title">
                <h1 id="detachment-picker-title">Add Detachment</h1>
                <div className="dc-keywords">{pointsLimit.toLocaleString()} PTS BATTLE SIZE</div>
              </div>
              <button className="dc-close" onClick={() => setIsDetachmentPickerOpen(false)}>&#215;</button>
            </div>
            <div
              className={`detachment-picker-total${isOverDetachmentLimit ? ' dp-over-limit' : ''}`}
              role="status"
            >
              <span>Total DP</span>
              <strong>{usedDetachmentPoints} / {detachmentPointLimit}</strong>
              <small>
                {Math.max(0, detachmentPointLimit - usedDetachmentPoints)} DP remaining
              </small>
            </div>
            <div className="dc-scroll-area">
              {[
                { key: 'generic', title: `${detachmentGroups.factionName} Detachments`, items: detachmentGroups.generic },
                ...(detachmentGroups.subfaction.length > 0
                  ? [{
                    key: 'subfaction',
                    title: `${detachmentGroups.subfactionName ?? 'Subfaction'} Detachments`,
                    items: detachmentGroups.subfaction,
                  }]
                  : []),
              ].map(group => (
                <section className="detachment-picker-group" key={group.key} aria-label={group.title}>
                  <h2>{group.title}</h2>
                  <ul className="detachment-picker-list">
                    {group.items.map(detachment => {
                      const cost = getDetachmentDP(detachment.id);
                      const isSelected = selectedDetachments.includes(detachment.id);
                      const wouldExceed = usedDetachmentPoints + cost > detachmentPointLimit;
                      return (
                        <li
                          key={detachment.id}
                          className={`detachment-picker-row${isSelected ? ' selected' : ''}${!isSelected && wouldExceed ? ' over-budget' : ''}`}
                        >
                          <span className="detachment-picker-name">
                            {detachment.name} <span className="detachment-picker-cost">({cost} DP)</span>
                          </span>
                          <button
                            type="button"
                            className="detachment-picker-add"
                            disabled={isSelected || wouldExceed}
                            title={wouldExceed && !isSelected
                              ? `Needs ${cost} DP; ${Math.max(0, detachmentPointLimit - usedDetachmentPoints)} remaining`
                              : undefined}
                            onClick={() => addDetachment(detachment.id)}
                          >
                            {isSelected ? 'Added' : 'Add'}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              ))}
            </div>
          </div>
        </div>
      )}

      {detachmentDetails && (
        <div className="modal-overlay">
          <div
            className="datacard field-manual-card"
            role="dialog"
            aria-modal="true"
            aria-labelledby="field-manual-title"
          >
            <div className="dc-header">
              <div className="dc-title">
                <h1 id="field-manual-title">{detachmentDetails.name}</h1>
                <div className="dc-keywords">FIELD MANUAL</div>
              </div>
              <button className="dc-close" onClick={() => setDetachmentDetails(null)}>&#215;</button>
            </div>

            <div className="dc-scroll-area field-manual-content">
              {detachmentDetails.error ? (
                <p className="dc-empty">{detachmentDetails.error}</p>
              ) : (
                <>
                  <div className="field-manual-tabs" role="tablist" aria-label="Field Manual sections">
                    {([
                      ['army-rule', 'ARMY RULE'],
                      ['detachment-rule', 'DETACHMENT RULES'],
                      ['enhancements', 'ENHANCEMENTS'],
                      ['stratagems', 'STRATAGEMS'],
                    ] as const).map(([tab, label]) => (
                      <button
                        key={tab}
                        type="button"
                        role="tab"
                        id={`field-manual-tab-${tab}`}
                        aria-selected={fieldManualTab === tab}
                        aria-controls="field-manual-panel"
                        className={fieldManualTab === tab ? 'active' : ''}
                        onClick={() => setFieldManualTab(tab)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  <section
                    className="field-manual-panel"
                    id="field-manual-panel"
                    role="tabpanel"
                    aria-labelledby={`field-manual-tab-${fieldManualTab}`}
                    tabIndex={0}
                  >
                    {fieldManualTab === 'army-rule' && (
                      (detachmentDetails.army_rules?.length
                        ? detachmentDetails.army_rules
                        : detachmentDetails.army_rule ? [detachmentDetails.army_rule] : []).length ? (
                        (detachmentDetails.army_rules?.length
                          ? detachmentDetails.army_rules
                          : [detachmentDetails.army_rule!]).map((rule, index) => (
                          <article className="field-manual-rule-card army" key={`${rule.name}-${index}`}>
                            <h2>{rule.name}</h2>
                            <p>{cleanMarkdown(rule.description ?? '')}</p>
                          </article>
                        ))
                      ) : <p className="dc-empty">Army rule unavailable.</p>
                    )}
                    {fieldManualTab === 'detachment-rule' && (
                      detachmentDetails.rules?.length ? detachmentDetails.rules.map((rule, index) => (
                        <article className="field-manual-rule-card detachment" key={`${rule.name}-${index}`}>
                          <h2>{rule.name}</h2>
                          {rule.source === '40kdc-ability-dsl' && (
                            <span className="field-manual-source">Generated from the pinned 11th-edition ability data</span>
                          )}
                          {rule.source === 'ability-dsl' && (
                            <span className="field-manual-source">Mechanical summary from local ability data</span>
                          )}
                          {rule.source === 'ability-dsl-untranslated' && (
                            <span className="field-manual-source">Structured rule data from the local dataset</span>
                          )}
                          <p>{cleanMarkdown(rule.description ?? '')}</p>
                        </article>
                      )) : <p className="dc-empty">No detachment rule is available.</p>
                    )}
                    {fieldManualTab === 'enhancements' && (
                      detachmentDetails.enhancements?.length ? detachmentDetails.enhancements.map((enhancement, index) => (
                        <article className="field-manual-rule-card enhancement" key={enhancement.id ?? `${enhancement.name}-${index}`}>
                          <h2>{enhancement.name} <span>{enhancement.cost} pts</span></h2>
                          <p>{cleanMarkdown(enhancement.description ?? 'Rules text pending update')}</p>
                        </article>
                      )) : <p className="dc-empty">No enhancements are available for this detachment.</p>
                    )}
                    {fieldManualTab === 'stratagems' && (
                      detachmentDetails.stratagems?.length ? detachmentDetails.stratagems.map((stratagem, index) => (
                        <article className="field-manual-rule-card stratagem" key={`${stratagem.name}-${index}`}>
                          <h2>{stratagem.name} <span>{stratagem.cp_cost} CP</span></h2>
                          <p>{cleanMarkdown(stratagem.description ?? '')}</p>
                        </article>
                      )) : <p className="dc-empty">No stratagems are available for this detachment.</p>
                    )}
                  </section>
                </>
              )}
            </div>
          </div>
        </div>
      )}
      {keywordPopup && (
        <div className="modal-overlay" onClick={() => setKeywordPopup(null)}>
          <div
            className="datacard"
            style={{ maxWidth: '400px', padding: '2rem' }}
            onClick={event => event.stopPropagation()}
          >
            <h2 style={{ color: 'var(--accent-green-bright)', marginBottom: '1rem' }}>{keywordPopup.name}</h2>
            <p style={{ lineHeight: '1.6', color: 'var(--text-main)' }}>{keywordPopup.text}</p>
            <button
              className="danger"
              onClick={() => setKeywordPopup(null)}
              style={{ marginTop: '1.5rem', width: '100%' }}
            >
              Close
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export default RosterBuilder;
