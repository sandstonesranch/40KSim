# Stitch Master Prompt — Battlefield Cogitator

Design a high-fidelity, premium dark-mode tactical wargame simulator screen for **Warscribe 40K**, titled **Battlefield Cogitator**. This is a polished human-beta-test interface for a turn-based tabletop battle simulator. Use the existing `.stitch/DESIGN.md` as the design-system source of truth. The screen should feel like an elite Adeptus Mechanicus field command cogitator: grimdark, industrial, precise, and information-dense without being confusing.

## Deliverable

Create one complete, realistic battle screen at a wide desktop viewport (approximately 1440 × 1000), plus responsive behavior for tablet and mobile. The output must look like an implemented product interface, not a mood board, concept art, landing page, or static tabletop illustration. Favor strong hierarchy and usable controls over decorative noise.

## Composition and layout

Build a single coherent battle workspace with these regions:

1. **Top identity header:** Compact `ADEPTUS MECHANICUS // TACTICAL SIMULATION` eyebrow and `BATTLEFIELD COGITATOR` title, framed by a thin brass rule. Keep this restrained so it does not dominate the match.
2. **Always-visible battle HUD:** A horizontal armored instrument plate immediately below the title. Organize into readable cells for:
   - Turn number.
   - Current phase, prominently.
   - Player 1 faction and VP.
   - Player 2 faction and VP.
   - Active player/faction status.
   - Current player's CP.
   - Contextual action buttons: `NEXT PHASE`, `STRATAGEMS`, and `END TURN` (or `FINISH DEPLOYMENT` during setup/deployment). Include a contextual faction rule control only when relevant.
   Show sample state: Turn 2, Charge phase, Player 1 active, Player 1 VP 10, Player 2 VP 5, CP 2. Make active player identity explicit in text as well as color.
3. **Battle workspace:** Under the HUD, use a broad central battlefield as the visual anchor. On the left, show a compact **deployment / reserve sidebar** with unit rows and model counts when applicable. On the right, show the selected-unit Inspector. Do not let either side obscure the playable board.
4. **Tactical battlefield:** Use a crisp rectangular board around a 900:660 aspect ratio. Include a subtle 100px major / 20px minor grid, a labeled `NO MAN'S LAND` region, restrained deployment zones, a few pieces of stylized ruin/building terrain, three luminous circular objective markers, and opposing unit formations. Use clear layers and negative space; keep the board tactical, not photorealistic.
5. **Combat Log:** A compact docked panel near the lower-left of the workspace, with chronological entries, category cues (Movement / Shooting / Charge / Fight / Damage), and an independent scroll affordance. It should not cover objectives or primary actions. On smaller screens it can collapse into a drawer below/over the board.
6. **Unit Inspector:** On desktop, a tall, independently scrolling right-side armored panel. Show a selected unit such as `NECRON WARRIORS`, player identity, a six-cell stats bar **M / T / SV / W / LD / OC**, current/max wounds and a compact health bar, keywords, and expandable weapons. Show weapon rows collapsed by default with name/range; one example can be expanded to show **Range / A / BS or WS / S / AP / D / Keywords**. Add contextual actions at the bottom, e.g. `DECLARE CHARGE` or `DECLARE ATTACK`.
7. **Dice Tray presentation:** Depict the combat tray as a centered modal state over a dimmed battlefield, either as a secondary inset/overlaid panel in the composition or as a clear UI state sample. The tray must have a step heading such as `STEP 1: ROLL TO HIT`, a responsible-player label, dice results, totals/modifiers, and one obvious next/apply action. Also show the special red-accent `MORTAL WOUNDS DEALT` state as a smaller callout/alternate state sample, with Feel No Pain rolls and `APPLY MORTAL WOUNDS`.

## Exact color system

Use these exact hex values. Do not substitute a generic navy/black-and-neon theme or add a competing palette.

### Surfaces and structure

- Application void / darkest backdrop: **`#0a0a0c`**
- Recessed slots and controls: **`#09090b`**
- Battlefield canvas: **`#111111`**
- Main panel: **`#121216`**
- Card surface: **`#18181d`**
- Raised surface / HUD: **`#1d1d23`**
- Steel border/divider: **`#3a3a3f`**
- Battlefield neutral edge: **`#44444a`**
- Brass/gold frame and primary headings: **`#c4a052`**
- Objective brass highlight: **`#d6ae47`**

### Text and telemetry

- Main text: **`#d4d4d8`**
- Muted labels: **`#92929a`**
- Player 1 / healthy / valid telemetry: **`#4f9300`**, bright highlight **`#64bc00`**, miniature-pip highlight **`#9edb54`**
- Player 2 / danger / damage: **`#8a0303`**, bright red **`#b20a0a`**, wound bar **`#d33b3b`**, miniature-pip red **`#ff8585`**
- Selected unit / amber selection: **`#ffc107`**
- CP / saves / Stratagem accent: **`#35a9e8`**, label text **`#b7e7ff`**
- Dice tray inset: **`#102219`**
- Invalid move / strong danger: **`#ff4d4d`**

Use green and red sparingly; large surfaces remain charcoal, near-black, olive-black, or deep green. Brass and steel frame the interface. Preserve readable text contrast. Every red/green meaning should also have a label, icon, or explicit text.

## Battlefield and unit visual language

- Draw a subtle brass grid over the dark battlefield: major grid lines `rgba(196, 160, 82, 0.085)`, minor lines `rgba(196, 160, 82, 0.035)`. Keep it legible but not dominant.
- Unit tokens are **circular squad footprints** containing small circular model pips in stable formations—not rectangular cards and not painted character portraits. Keep team colors to token rims and pips rather than broad saturated fills.
- Player 1 squad pips use a restrained green radial highlight based on `#9edb54` / `#4f9300`; Player 2 pips use red based on `#ff8585` / `#a32323`.
- Place a compact health readout/bar above each squad footprint. Use a small unit-type glyph; keep full names in the Inspector to avoid clutter.
- Selected unit: strong amber `#ffc107` rim and controlled glow. Valid target: red rim. Out-of-range/blocked: desaturated steel plus text feedback. Destroyed: visibly dim and labeled. Battle-shock and moved states have small distinct glyphs.
- Friendly coherency bubbles are pale, subtle dashed circles. Enemy Engagement Range is a translucent dashed red circle. Weapon range is low-opacity amber; movement allowance is cool blue; Infiltrator exclusion areas are translucent red. Give each a distinct line pattern and concise legend/status label.
- Objectives are circular brass nodes with a numeric marker; controlled objectives switch to the owning player's accent and display owner/status.
- Terrain should be abstract tactical silhouettes with distinct materials: dashed pale stone ruins, solid dark-gray walls/buildings, earthy craters, muted green forest, and steel barricades. Never obscure token silhouettes with high-opacity terrain.

## Type, geometry, and texture

- Display/headline face: **Black Ops One**, with a sans-serif fallback. Use it for the simulator title, panel headings, phase headers, and key action labels. Use uppercase and restrained letter spacing.
- Data/body face: **Share Tech Mono**, with a monospace fallback. Use it for all stats, logs, dice, coordinates, labels, buttons, and dense operational copy. Use tabular numerals.
- Panels and controls are square or lightly chamfered; avoid rounded dashboards, pill buttons, floating glass cards, or playful consumer-app styling. Circular silhouettes are reserved for game tokens, dice tray elements, range zones, and objectives.
- Use thin gunmetal borders, 1–2px brass frames for high-priority modules, restrained inset shadows, subtle scanlines, and very low-opacity brass/red ambient gradients. Avoid bloom that compromises text.
- Maintain comfortable spacing and text size. Dense rules data should remain readable, not reduced to microtype.

## Dice Tray and controls

- Dice Tray: deep forest-green **`#102219`** surface with a 2px brass **`#c4a052`** border, faint texture, dark scrim, and restrained shadow/glow. Maximum visual width around 560px; on mobile, fit the viewport and scroll inside the panel.
- Render D6s as consistent square tiles with large numerals and clear success/failure states:
  - Success: toxic green (`#64bc00` / `#d9ffad`).
  - Save success / CP: blue (`#35a9e8` / `#b7e7ff`).
  - Failed rolls: blood red (`#a83232` / `#ff9a9a`).
  - Variable damage: brass (`#c4a052` / `#f3d37e`).
  - Mortal wounds: dark red inset/callout with a strong `#ff4d4d` marker.
- Use a **single dominant full-width action** per step: bright green for confirm/apply/advance; red for destructive/attack/charge intent; brass for neutral continue; blue for CP or reroll utility. Buttons are compact mechanical controls with strong borders, uppercase labels, and clear hover/focus/disabled states.
- Ensure actions name their consequence: `NEXT: ROLL TO WOUND`, `PLAYER 2: ROLL SAVES`, `APPLY DAMAGE`, `APPLY MORTAL WOUNDS`, `USE COMMAND RE-ROLL (1 CP)`.
- Reroll, cancel, and optional CP controls remain secondary to the main action. Do not imply CP will be spent unless the amount is explicit.

## Beta usability, accessibility, and responsive behavior

- Optimize for fast comprehension during a live tabletop game: always expose phase, active player, CP, VP, and the next legal primary action.
- Never rely on color alone for player identity, objective control, dice outcome, danger, or unit status. Pair color with text/icons and accessible labels.
- Keep keyboard focus highly visible (2px bright green or brass outline) and ensure the focus ring is not clipped by chamfered panels.
- Use large enough hit areas for battlefield tokens, action buttons, modal close controls, and mobile touch. Keep disabled controls visually identifiable and explain why they are disabled.
- Desktop: HUD across the workspace; optional deployment list left, board center, Inspector right; compact log docked lower-left.
- Tablet: let HUD groups wrap; collapse optional sidebars; allow a bounded Inspector drawer; maintain board scale and scroll.
- Mobile: stack HUD and unit lists, keep turn/phase/primary action pinned or immediately reachable, make Inspector a dismissible drawer, collapse the log, and allow horizontal board scrolling rather than shrinking tokens. Keep dialogs within viewport with internal scrolling.
- Avoid excessive animation. Use short, subtle transitions only for selection, hover, and status changes; honor reduced-motion preferences.
- Keep realistic data density: example names, stat values, roll tiles, objective ownership, and log messages should resemble an in-progress match instead of placeholder lorem ipsum.

## Avoid

- No bright white page, generic SaaS dashboard, glossy glassmorphism, rounded cards, neon cyberpunk gradients, sci-fi cockpit clutter, excessive glow, or huge decorative illustrations.
- No hidden essential match state, tiny unreadable stat tables, unlabeled colored dots, board compressed to a thumbnail, or controls covering the board.
- No invented game rules or misleading state. Represent a plausible battle and communicate the UI affordances without asserting new mechanics.
- Do not remove the battlefield grid, circular squad formations, objective markers, Inspector stats/weapons, staged Dice Tray, or chronological Combat Log.
