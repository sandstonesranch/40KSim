# 40Ksim Project Blueprint

**Source-verified state:** November 18, 2026

This document describes the repository as it exists now. It is derived from the current FastAPI engine, React/Vite client, embedded/standalone faction data, tests, and launch/deployment files. It does not assume planned features are complete.

## 1. Project Vision & Design Philosophy

### Core goal

40Ksim is intended to be a free, rules-enforcing, browser-based Warhammer 40,000 simulator that competes with tabletop-in-browser tools such as Tabletop Simulator without becoming merely a permissive 3D sand table.

The project separates:

- **A server-enforced rules engine**: movement, coherency, combat, unit state, and turn actions.
- **A visual battlefield**: WebGL terrain, models, movement, targeting, and true line of sight.
- **A community-maintained data layer**: factions, units, weapons, detachments, enhancements, stratagems, and rules metadata.
- **A clean roster and field-manual interface**: fast army construction and readable rule presentation.

The central product goal is that the computer, not social trust, prevents illegal movement and combat resolutions. The browser is a presentation and input terminal; it must not hold authoritative movement or game state.

### IP and data guardrail

The engine and UI are open-source software. Community data and generated summaries may be used only as a data layer or mechanical shorthand; the project should not copy or redistribute Games Workshop's verbatim rules text in bulk.

Current implementation consequences:

- The MCP/rules layer is not the rules engine. It provides faction/unit/detachment metadata and rule descriptions.
- Raw or MCP rules text is cleaned and structured for display where available.
- When source text is missing or untranslated, the backend can return translations or summaries derived from the local Ability DSL instead.
- Future data ingestion must preserve attribution and avoid storing or reproducing copyrighted rule text beyond what is necessary and lawfully available.

## 2. System Architecture & Tech Stack

### Development environment

- Host: Windows PC / PowerShell workflow, with a Bash development script retained for Unix-like environments.
- Backend: Python, FastAPI, Uvicorn, Pydantic, `wh40kdc`.
- Frontend: React, TypeScript, Vite.
- 3D: React Three Fiber, Three.js, and `@react-three/drei`/`@react-three/rapier`.
- Data: embedded `wh40kdc` data plus local MCP/server JSON under `40k-mcp-server/data/`.
- Current development ports:
  - Backend: `127.0.0.1:8000`
  - Frontend: `localhost:5173`
- Windows launch: `dev.ps1`
- Cross-platform launch: `dev.sh`

The backend and frontend are separate processes. The client calls `VITE_API_URL`/the configured backend URL and does not send a full `GameState` to mutate itself.

### Primary packages and services

- `roster_creator/`: FastAPI application, Pydantic action schemas, in-memory game sessions, rules engine, validator, storage helpers, and server-side action handlers.
- `client/`: React/Vite application.
- `40k-mcp-server/`: local Node/MCP server and JSON data for factions, units, detachments, enhancements, stratagems, and faction rules.
- `packages/`, `scraper/`, and `depot-mcp/`: supporting tooling/data packages. They are not the core FastAPI game loop.

### Server-authoritative architecture

`ACTIVE_GAMES` is backed by `GameStore` in `game_sessions.py`.

Each active game has:

- A random `game_id`.
- A six-character alphanumeric `join_code` used by Player 2.
- A server-owned `state` dictionary containing the authoritative `GameState`.
- A player-faction map.
- A private bearer token for each assigned player, with only the recipient's token returned by game creation/join.
- A Player 2 joined flag and WebSocket room keyed by `game_id`.
- A lock for thread-safe action processing.
- Pending combat state.
- Turn-local advance rolls, model movement origins, melee/charge tracking, and heroic interventions.
- At the end of Movement, the server offers Overwatch before entering Shooting when an opposing unit moved and a legal firing option exists.
- A last-used timestamp and automatic idle eviction.

`GameStore` keeps sessions in memory for request handling and debounces mutations into background snapshots of the ignored `roster_creator/active_games.json` file. Each snapshot is written to a temporary file and atomically replaced; malformed JSON is logged and quarantined on startup. `MAX_ACTIVE_GAMES` is 500 and idle games expire after six hours. A single backend restart reloads unexpired sessions, including join codes, player tokens, pending combat, and turn-local tracking.

The client follows this flow:

1. It sends a roster and starts a game with `/api/engine/start-game`.
2. The server creates a `GameSession`, builds the authoritative state, and returns `{ game_id, game_state, join_code }`.
3. Player 2 submits the code to `/api/engine/join-game/{join_code}` and receives the same game and current state.
4. Both clients connect to `/ws/game/{game_id}/{player_id}` for a state snapshot and broadcasts after successful actions.
5. Subsequent action requests send only `game_id` plus action-specific fields.
6. FastAPI validates those fields against Pydantic models and rejects unexpected state fields.
7. The server hydrates a rules object, executes the action, filters the result into allowed state fields, and stores a deep copy.
8. The HTTP response and connected clients receive the updated server state.

The frontend never uses its local copy as permission to mutate. Examples include movement, Advance rolls, charge rolls, damage, combat rerolls, Army Rule activation, and secondary mission drawing.

The combat pipeline also uses staged server state: pending hit/wound/save results are only revealed stage by stage, and a pending combat is committed if a later action is started. Session ownership and action authorization still need to be enforced by player identity.

## 3. The Rules Engine (Current State)

### Core combat mechanics

The engine supports a server-resolved attack pipeline:

- Attack count, including attack characteristics expressed with dice.
- Hit rolls and Hit modifiers.
- Wound rolls and wound modifiers.
- Armour Saves and invulnerable saves.
- Cover modifiers.
- Feel No Pain rolls.
- Damage allocation by model.
- Mortal wounds.
- Devastating Wound handling.
- Battle-shock checks.
- Objective-control and primary objective scoring.
- Staged damage confirmation and reveal of hit/wound/save results.
- Melee resolution through the same shooting/combat calculation path.

Normal damage is applied by model, with each model's remaining wounds considered independently. `Damage` values are split across models. Feel No Pain can prevent wounds both for normal damage and mortal damage.

Battle-shock is based on half-strength and model-count, plus Leadership. Units below half strength are tested and may become battle-shocked. The Chaos Daemons Shadow of Chaos aura adds a Battle-shock-test bonus. Battle-shocked units do not contribute to objective control.

Battle-shock tests are triggered when fewer than half of a unit's starting models remain. A failed test sets the unit's Objective Control to 0 and prevents it from using Stratagems. At the unit's next Command phase it recovers if it passes the test or is no longer below half-strength.

Both players gain 1 Command Point at the start of each Command phase, up to the existing 6 CP storage cap.

Primary mission control is implemented as a server-side objective check at the end of the Command phase. Primary scoring is limited to 15 VP per player per battle round and 45 VP per player for the battle; Secondary VP is tracked separately from the Primary cap. The primary mission and mission-mode data include a disposition matrix and deployment-map-specific objectives, although some mission descriptions are explicitly placeholders.

### Cover and saves

Cover detection checks crater, ruin, forest/woods, and barricade terrain near the target. Weapons with `Ignores Cover` avoid the cover benefit. Cover is currently represented in the combat calculation as a Hit-roll penalty path, and target terrain is sent to the server with the attack.

Saves use the target's Armour Save and can use its invulnerable save. The engine applies Feel No Pain after failed saves and for mortal damage.

### Weapon keywords

The engine currently detects:

- **Sustained Hits**: critical Hits generate additional hits.
- **Lethal Hits**: critical Hits automatically wound.
- **Devastating Wounds**: critical Wounds bypass saves and become mortal wounds.
- **Twin-linked**: failed Wound rolls may be re-rolled.
- **Rapid Fire**: bonus attacks at half range.
- **Blast**: bonus attacks based on target model count.
- **Melta**: damage modifier at half range.
- **Torrent**: automatic Hits.
- **Pistol**: represented in weapon keyword data and UI/engine keyword handling.
- **Lance**: charge-turn wound modifiers.
- **Indirect Fire**: represented in keyword metadata/rule handling.
- **Precision**: represented in weapon keyword metadata.
- **Hazardous**: represented in rule metadata and self-inflicted mortal wounds.
- **Heavy**: represented in rule metadata and stationary hit modifiers.
- **Ignores Cover**.
- **Anti**: critical-Wound thresholds for matching keywords.
- **One Shot**.
- **Psychic**.
- **Close Quarters**.
- Mortal-wound weapon characteristics and explicit mortal-wound keywords.

Not every weapon keyword should be treated as complete in every combat context; the engine has dedicated implementation for the core attack-resolution keywords and additional parser support for many datasheet characteristics.

### 11th Edition roster building

The roster validator in `validator.py` currently checks:

- Total points against the battle-size limit.
- Exactly one Warlord.
- Warlord Character eligibility.
- Duplicate Epic Heroes.
- Valid unit size for a datasheet.
- Wargear budgets and replacements.
- Battle-size copy limits and Rule of Three behavior.
- Enhancement count.
- Faction mismatch.
- Duplicate enhancements.
- Unknown datasheets.
- Leader attachment eligibility and cycles.
- Selected detachments and detachment faction/subfaction compatibility.
- Detachment Points.
- Subfaction detachment restrictions.
- Enhancement ownership and keyword restrictions.
- Epic Heroes taking enhancements.

Battle-size limits are data/logic-driven. The UI uses 500, 1000, 2000, and 3000 points.

Detachment Points:

- 2 DP for 1000 points or less.
- 3 DP above 1000 points.
- The validator sums the selected detachments and rejects combinations over the battle-size limit.
- Units can belong to individual selected detachments.
- Enhancements must belong to the unit's assigned detachment.
- Subfaction-specific detachments are kept distinct from generic detachments.

Force Dispositions:

- Take and Hold
- Purge the Foe
- Priority Targets
- Reconnaissance
- Disruption

The backend contains a Force-Disposition matrix that determines the primary mission in Matched Play. Open Play selects from a random mission table. The UI is wired for the generated mission, but the complete 11th Edition mission system is not finished.

Secondary Mission Deck:

- The server contains a deck of fixed card objects.
- During the Command phase, the active player can draw until they have two cards.
- Drawing is limited once per player per turn.
- The deck reshuffles discarded cards when exhausted.
- Secondary cards are stored in player-specific hands and are returned as server state.
- Destruction-based cards such as Assassination, Bring it Down, Cull the Horde, and model/unit-destruction cards have scoring hooks.
- Several cards explicitly mark objective-control, action, area-control, or quarter-control scoring as unimplemented.

### Faction rules

The code has named implementations for these faction army rules:

1. Adeptus Astartes - Combat Doctrines
2. Orks - WAAAGH!
3. Necrons - Reanimation Protocols
4. Adeptus Custodes - Martial Ka'tah
5. Chaos Space Marines - Dark Pacts
6. Adeptus Mechanicus - Doctrina Imperatives
7. Aeldari - Strands of Fate
8. World Eaters - Blood Tithe
9. Tyranids - Synaptic Imperatives
10. Chaos Daemons - Shadow of Chaos
11. Leagues of Votann - Judgement Tokens
12. Grey Knights - Teleport Assault
13. Genestealer Cults - Cult Ambush
14. Astra Militarum - Voice of Command
15. Adepta Sororitas - Acts of Faith
16. Drukhari - Power from Pain

The local MCP data layer also contains faction folders and data for many other armies, including Adeptus Mechanicus, Adeptus Custodes, Adeptus Titanicus, Chaos Knights, Death Guard, Emperor's Children, Imperial Agents, Imperial Knights, Thousand Sons, and T'au Empire. Their presence as JSON/MCP data does not guarantee that every datasheet and army-level mechanical behavior is implemented in the engine.

The faction code calls these systems directly in combat/turn handlers where implemented. Examples include Space Marine doctrines, Ork WAAAGH!, Necron reanimation, Aeldari Fate Dice, Tyranid synaptic buffs, Votann judgement modifiers, Astra Militarum orders, and Grey Knights/Genestealer-Cult mobility rules.

## 4. The 3D Engine

### Rendering

The battlefield is a React Three Fiber/WebGL scene built by `GameBoard3D.tsx`.

It supports:

- A board with map zones and objective markers.
- Terrain pieces and models.
- Unit selection and hover states.
- Shooting/charge/fight targeting overlays.
- Combat lasers and damage popups.
- Aura rings.
- Selection rings and team colors.
- A top-down 3D camera and orbit controls.
- React lazy loading with an error boundary that falls back if WebGL/3D rendering fails.

Board coordinates are stored in inches. The 3D conversion uses the project board constants and one 3D unit per inch.

### True Line of Sight

The client and server share line-of-sight utilities.

The terrain model includes:

- `blocks_los`.
- Terrain type.
- Height.
- Breachable terrain.
- Optional floor footprints.
- Per-floor `blocks_los` data.

The engine rejects shooting/targeting conditions that fail server-side line-of-sight rules. The client also draws/uses LOS tests for interactive targeting feedback.

### Model-level dragging

Individual living model meshes use Drei `DragControls` during the Movement phase when:

- The unit is the selected unit.
- The unit belongs to the active player.
- The game is in the Movement phase.
- The model is living.

Dragging:

- Moves one model, not the unit center.
- Disables orbit controls while the drag is active.
- Locks movement to the board drag plane and computes `x/y/z`.
- Snaps the model to the highest valid surface/floor beneath it.
- Shows a 2-inch coherency ring.
- Colors the ring blue when locally coherent and red when the candidate position appears incoherent.
- Calls `/api/engine/move-model` on drop.

The server verifies:

- Movement phase and active unit.
- Battlefield boundaries.
- The model belongs to the unit and is alive.
- Movement-origin tracking for the turn.
- Movement range.
- Horizontal-plus-vertical movement cost.
- Supported ground/floor elevation.
- Solid terrain and breachable-terrain rules.
- Unit coherency.

On a server rejection, the client performs a 0.32-second eased snap-back to the model's original position and displays the server error.

Successful movement updates the unit center and average elevation from server model positions.

### Unit coherency

The server's canonical coherency function is:

- Living units with one model: coherent.
- Vehicles and Monsters: coherency rule bypass as canonicalized by the current implementation.
- Every model may be no more than 9 inches from every other model horizontally.
- Vertical distance may be no more than 5 inches.
- Each model must have at least one partner within 2 inches horizontally and 5 inches vertically.
- Coherency uses a model-level graph of living models.

Vehicles/Monsters are excluded from the normal infantry coherency chain. The user's earlier requested two-inch/9-inch rules are satisfied by this server implementation.

### Z-axis and multi-level terrain

The terrain dataclass supports floors with:

- `z_height`.
- A rectangular footprint.
- `blocks_los`.

The supplied ruin maps include a ground floor and a 3-inch second floor for western/eastern ruins, and a 3-inch central ruin for Hammer and Anvil.

The server:

- Requires a model's `z` to match the ground or a terrain-floor height within 0.05 inches.
- Rejects unsupported elevation.
- Counts horizontal plus vertical distance for movement allowance.
- Checks vertical coherency up to 5 inches.
- Checks per-floor/terrain line of sight.

The client mirrors supported-floor heights and lifts/drops dragged models onto the highest valid surface at their position.

## 5. The Roster Builder UI

### Roster flow

The Roster Builder:

- Loads faction/subfaction metadata.
- Lists faction units by category.
- Applies wargear selections and unit sizes.
- Supports editing existing roster entries.
- Applies Enhancements and detachment assignment.
- Supports leader/Bodyguard attachment selection.
- Supports Warlord designation.
- Imports and exports JSON roster files.
- Prints a simple roster.
- Starts the 3D simulator with the selected roster.
- Displays validation diagnostics.

### Field Manual

The current detachment Field Manual is a tabbed modal:

- Army Rule
- Detachment Rules
- Enhancements
- Stratagems

It uses structured cards and readable descriptions instead of dumping raw JSON. Missing MCP text is represented as unavailable/pending copy, and Ability DSL source text is labeled as a mechanical summary or structured rule data.

The modal closes through the existing close control and uses dialog/tab semantics.

### Compact roster cards

Roster cards are structurally compact:

- Unit name, model size, Warlord badge, detachment badge, and points are grouped in a top row.
- Character attachment uses a smaller inline `Attach to` select.
- Wargear and Abilities are separate native `<details>/<summary>` accordions.
- Details are lazy-loaded when opened.
- Wargear requests use unit/detachment data; Ability text uses the local Codex lookup.
- Partial load failures can show available Wargear or Ability data while identifying the failed source.

The CSS is responsive and has reduced-height rows for normal and mobile layouts.

## 6. Technical Debt & Known Limitations

### Data and rules text

- Some MCP/40k data fields contain descriptions, but missing or untranslated text falls back to Ability DSL translations or a pending/unavailable message.
- The local MCP server is optional. Roster building can work while Codex text is unavailable.
- Not every datasheet's verbatim rules text is available. The UI intentionally does not assume the DSL summary is full rules text.
- Faction data folders exist for many armies, but that is broader than "fully implemented" engine support.

### Multiplayer

- The backend creates six-character join codes, lets Player 2 join a game, and maintains WebSocket connections in process-local rooms keyed by `game_id`.
- Player 1 receives a secure token when creating a game; Player 2 receives one when joining. HTTP game actions and snapshots require the matching Bearer token, and WebSockets authenticate the token against the player role in the URL.
- Actor unit IDs are checked against the authenticated player's team. Player-specific responses and WebSocket broadcasts redact the opponent's secondary hand and omit the opponent's units in Reserves.
- Browser clients persist their token in `localStorage`, restore the current game after refresh, and retry dropped WebSocket connections with a reconnecting banner.
- Player 2's seat remains assigned while disconnected so the same token can reconnect; explicitly joining again with the room code can issue a replacement token.
- `GameStore` and WebSocket rooms are process-local and are not shared across servers or workers.
- Session data, display names, and tokens are stored in the local JSON snapshot; the file is git-ignored. The session pointer is tab-local.

### Rules completeness

- Some Force Disposition/primary-mission and secondary-mission cases are placeholders.
- Some secondary cards explicitly lack action/area/objective scoring.
- Complete 11th Edition action and scoring rules are not complete.
- Terrain, LOS, coherency, movement, and elevation are more advanced than the mission/scoring layer but still require broader rules coverage.
- Full delegation and all datasheet edge cases are not implemented.
- Weapon keyword support is feature-specific rather than a complete universal expression engine.
- Unit/transport/disembark logic exists, but complete vehicle, terrain, and transport interactions require more testing.
- Army rules are implemented as named/server hooks, not all possible detachments and datasheet interactions.

### Engine and deployment

- The local JSON snapshot survives a single backend restart, but not deletion of its file or loss of ephemeral/container storage.
- WebSocket rooms and locks are process-local; multiple workers or replicas require shared storage and coordination.
- The Dockerfile in the repository currently builds and runs the separate `depot-mcp` package, not the 40Ksim FastAPI application.
- There is no application-level Docker/Compose deployment file for 40Ksim yet.
- No OVH production configuration, reverse proxy, TLS, or persistent session store is present in the current repository.
- CORS is configured for local frontend origins only.
- The FastAPI launch is a local Uvicorn process by default.
- The frontend API URL must be configured correctly for remote deployment.

## 7. Immediate Next Steps

### Phase 4: Multiplayer Follow-up

1. Move sessions from the local JSON snapshot to shared Redis/PostgreSQL for multi-worker or production hosting.
2. Add authoritative turn/active-player enforcement for every reactive action.
3. Add multi-worker-safe locks or database transaction/lease strategies.
4. Expand multiplayer tests to cover concurrent actions and stale state.

### Prepare for OVH deployment

1. Create a production FastAPI container/image for `roster_creator`.
2. Add static React build hosting or serve the built frontend through a reverse proxy.
3. Add a production CORS policy and environment-based API URL.
4. Configure a reverse proxy such as Nginx/Caddy for TLS and routing.
5. Add HTTPS certificates and a production domain.
6. Move `GameStore` data to Redis/PostgreSQL.
7. Add health checks and graceful shutdown.
8. Add secrets/environment configuration for MCP paths and external services.
9. Add centralized logging and crash reporting.
10. Add migrations and backup strategy if persistent roster/game records are introduced.
11. Pin and build the MCP/server data assets into the deployment or mount them read-only.
12. Run backend test suites and a production frontend build in CI.
13. Add deployment health checks for `/docs`, game start, roster validate, and MCP availability.

## Source References

Primary implementation sources:

- `roster_creator/src/roster_creator/api.py`
- `roster_creator/src/roster_creator/engine/state.py`
- `roster_creator/src/roster_creator/validator.py`
- `roster_creator/src/roster_creator/game_sessions.py`
- `client/src/pages/GameBoard.tsx`
- `client/src/components/GameBoard3D.tsx`
- `client/src/pages/RosterBuilder.tsx`
- `client/src/App.css`
- `README.md`
- `dev.ps1`
- `dev.sh`
