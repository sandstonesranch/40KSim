# Warscribe 40K — Adeptus Mechanicus Cogitator Design System

## Purpose and scope

This design system documents the grimdark, industrial interface used across Warscribe 40K, including the Roster Builder and Game Simulator. It is grounded in the shared styles in `client/src/App.css`, the base styles in `client/src/index.css`, and the React components in `client/src`.

The interface should resemble a field cogitator assembled from blackened steel, brass, and luminous telemetry. Keep the visual treatment functional and restrained: game information is dense, so typography, hierarchy, and status colors must remain legible.

## Design principles

1. **Industrial utility:** Treat controls as mechanical interfaces and content panels as armored data slates.
2. **Readable telemetry:** Use monospace for points, stats, and data-heavy readouts.
3. **Purposeful color:** Gold marks structure and command; toxic green marks active/valid telemetry; blood red marks destructive or critical states.
4. **Angular construction:** Use square geometry and clipped chamfers rather than rounded cards.
5. **Explicit status:** Pair state color with a label or icon; never rely on color alone.
6. **Responsive operation:** Preserve access to controls and data on narrow screens by wrapping and stacking rather than clipping.

## Color tokens

The primary tokens are defined in `client/src/App.css`:

| Token | Value | Role |
|---|---|---|
| `--bg-main` | `#0a0a0c` | Application void and primary canvas |
| `--bg-panel` | `#121216` | Main panels and sidebar surfaces |
| `--border-metal` | `#3a3a3f` | Neutral steel borders and dividers |
| `--border-gold` | `#c4a052` | Brass framing, headings, and command emphasis |
| `--accent-red` | `#8a0303` | Destructive, warning, or critical-action emphasis |
| `--accent-green` | `#4f9300` | Active controls and validated/healthy telemetry |
| `--text-main` | `#d4d4d8` | Primary readable text |
| `--surface-card` | `#18181d` | Card surfaces |
| `--surface-raised` | `#1d1d23` | Raised headers and active panels |
| `--surface-inset` | `#09090b` | Recessed controls and data slots |
| `--text-muted` | `#92929a` | Supporting labels |
| `--accent-green-bright` | `#64bc00` | High-visibility healthy telemetry |
| `--accent-red-bright` | `#b20a0a` | High-visibility critical state |

Use the main green and red sparingly. Gold and steel should frame the interface; large surfaces remain charcoal or near-black.

## Typography

- **Stencil display:** `Black Ops One`, sans-serif, through `--font-stencil`. Use for `h1`–`h4`, primary display titles, and command badges. Headings are uppercase with generous tracking.
- **Cogitator data:** `Share Tech Mono`, monospace, through `--font-mono`. Use for body copy, navigation controls, numerical readouts, points, stats, tables, and labels.
- Import both from Google Fonts in `client/index.html`; retain generic fallbacks so the interface remains usable if the font request fails.
- Use tabular numerals for points and stat readouts so changing values stay aligned.
- Preserve comfortable line height for long rules text.

## Geometry, borders, and texture

- Standard corners are square (`border-radius: 0`); use angled chamfers where a card or control should resemble an armored plate.
- Chamfers should be small (roughly 5–12px) and must not clip text or focus rings.
- Use thin gunmetal borders for secondary grouping and thicker brass borders for high-value frames, especially the Roster Builder top bar and Datacard modal.
- Use left-edge stripes for roster cards: blood red for standard units and brass/gold for a Warlord.
- Buttons should look like mechanical controls: compact, uppercase labels, clear borders, and a 4–6px corner notch.
- Use subtle scanline/repeating-linear gradients and low-opacity brass/red radial glows for texture. Texture must never reduce text contrast.
- Avoid rounded pills, glossy gradients, bright large-area fills, and decorative texture over rules text.

## Shared application navigation

- Use a dark, textured navigation plate with a fine metal divider.
- The Warscribe mark and wordmark sit to the left; navigation links form a row of compact mechanical buttons.
- Inactive links use muted telemetry text. Hover uses steel/brass emphasis.
- The current page is identified by an underline: green for general/navigation and red for Roster Builder or Simulator command surfaces.
- Keep keyboard focus distinct from the active underline.
- At narrow widths, stack the brand and navigation links and let links wrap.

## Home screen

- Present the product name as a large brass stencil heading, with a small monospace system eyebrow and a concise muted description.
- Arrange module cards in a responsive grid for Roster Builder, Codex, and Simulator.
- Each card uses a charcoal surface, metal border, restrained brass/green details, and a short action label.
- Cards are navigation affordances, so preserve clear hover, focus, and click feedback.

## Roster Builder

### Header

- The top bar is a dark, lightly textured armored strip with a **3px brass bottom border**.
- Keep faction/subfaction, detachment, points limit, current total, import, save, and print controls visually grouped.
- Use green monospace telemetry for a healthy points total. Use blood red for an over-limit state and retain the actual total and limit text.
- Inputs are recessed near-black controls with steel borders and visible focus.
- At small widths, stack the header sections and allow controls to wrap.

### Workspace and unit finder

- Desktop layout: a fixed-width left search pane, a flexible roster pane, and an optional advisor panel.
- Use `--bg-panel` for panes and thin steel borders to separate them from the workspace.
- The search input sits above independently scrolling grouped results.
- Group headers use raised charcoal surfaces and a green or brass structural accent.
- Unit rows show unit name and points; points use monospace. Hover lifts contrast without shifting layout.
- Keep expandable categories and their counts easy to scan.

### Current roster

- Place the current roster title and legality status at the top of the right pane.
- Use a quiet, helpful empty state when no units have been added.
- Each unit appears on a dark data-slate card with an angular profile, fine steel border, and left-side field stripe.
- Unit name and model count lead the card. Points, actions, attachment control, wargear, and enhancement are secondary.
- Show Warlord status in gold. Show quantities explicitly for selected wargear.
- Indicate attached leaders on the bodyguard card and provide only legal attachment options.
- Use green for valid roster state and red for violations, with explanatory text in addition to the color.

### Datacard modal

- Center the card over a dark overlay; use a charcoal body, a strong brass frame, angular corners, and an independent scroll region.
- Use a stencil title, compact monospace keywords, and a six-cell stats strip for M, T, SV, W, LD, and OC.
- Stats use Share Tech Mono and green telemetry emphasis; labels use muted gold.
- Keep ranged/melee weapon profiles in compact tables with aligned numeric columns.
- Separate loadout, abilities, attachment options, and wargear with consistent section labels and subtle borders.
- Use brass for section headings, green for interactive/active details, and red only for hazards or destructive actions.
- Keep modal actions at the bottom, with a clear primary action and neutral cancel action.
- On mobile, allow the weapon table to scroll horizontally and stack footer controls.

## Game Simulator

### Product character and priorities

The Game Simulator is a tactical command surface, not a generic dashboard. Present the battlefield as the dominant visual element, while the HUD, Inspector, deployment list, dice tray, and combat log act as readable instruments around it.

1. **Board first:** Reserve the greatest uninterrupted area for the battlefield. Its terrain, units, objectives, engagement ranges, and deployment areas must remain legible at a glance.
2. **State always visible:** Keep turn, phase, active player, victory points, command points, and phase controls in the HUD; do not hide essential turn state in a modal.
3. **Contextual detail:** The Unit Inspector should appear only when a unit is selected and should not obscure the unit that was selected more than necessary. Show the unit name, M/T/SV/W/LD/OC stats, wounds, keywords, weapon profiles, and relevant actions.
4. **Rules clarity:** Movement, range, deployment, objective control, line of sight, and engagement indicators use distinct visual languages. Add text labels or symbols wherever color alone could be ambiguous.
5. **Combat is staged:** The Dice Tray presents one clear combat step at a time—hit, wound, save, mortal wounds/Feel No Pain, then damage resolution—with the active player's responsibility obvious.
6. **Readable event history:** Keep the Combat Log visible during play, independently scrollable, and visually subordinate to the battlefield.

### Game screen composition

#### Header and HUD

- Place a compact simulator header above the game surface. It includes the product/simulation identity and the `Battlefield Cogitator` title without competing with the match state.
- Directly below it, use a full-width HUD plate divided into compact cells:
  - Turn number.
  - Current phase and the phase-appropriate primary action (`NEXT PHASE`, `FINISH DEPLOYMENT`, or `END TURN / SWITCH PLAYER`).
  - Player 1 and Player 2 faction labels and VP totals.
  - Active player indicator and current CP.
  - Contextual command controls such as Stratagems, faction abilities, or Reserves.
- Clearly mark which player is active. Keep player identity visible alongside faction identity and VP; do not communicate active state through color alone.
- Give the current phase the strongest hierarchy in the HUD. Keep secondary controls grouped and visually quieter.

#### Battlefield and deployment sidebar

- Desktop/tablet landscape composition: a narrow station rail on the far left, a persistent roster-integrity/unit list, a central scrolling battlefield, and a right-side Unit Inspector when a unit is selected. The roster list changes to deployment/reserve actions in those phases. Treat the combat log as a docked lower-left utility panel. Keep all of these surfaces inside one coherent battle workspace.
- Let the battlefield dominate the workspace. Its source dimensions are **900 × 660** with a **100px major grid** and **20px minor grid**; preserve this approximately 1.36:1 ratio. Scale the board as available while keeping game coordinates and overlays aligned. At narrow viewports, permit horizontal board scrolling rather than compressing tokens and terrain into unreadability.
- The source workspace is capped at **1120px**. The deployment sidebar is **230px**, the Inspector is **300px**, the Combat Log is up to **360px wide × 250px tall**, and the Dice Tray is up to **560px wide**. Treat these as desktop reference dimensions; responsive layouts may adapt them.
- Board base: `#111111`, with a low-contrast brass grid. Use subtle, crisp lines rather than a bright graph-paper appearance. Distinguish the major grid from the minor grid by opacity and line weight.
- Keep No Man's Land and deployment-zone labels directly on the board, small and unobtrusive. Use translucent tinted deployment areas, including full-board Infiltrator placement with a distinct red exclusion area.
- Represent ruins, buildings, craters, forests, and barricades with readable differences in silhouette, texture, and edge treatment. Maintain enough contrast that miniatures and range indicators remain visible over terrain.
- Add map objective markers as circular brass nodes. Neutral objectives use gold; controlled objectives switch to the owning team's accent and display a clear player/status label.
- Show measurement/targeting overlays as restrained, translucent circles and dashed lines. Use brass/amber for weapon range, cool blue for movement range, pale dashed outlines for friendly coherency, and translucent red for enemy engagement/no-deploy areas. Do not let these overlays obscure terrain or tokens.
- The station rail holds links to the battlefield, datacard, dice telemetry, combat log, and roster builder. Keep labels visible on desktop and allow horizontal scrolling on mobile.
- The roster-integrity sidebar is a compact scrollable list of selectable unit cards. Each card shows unit name, deployment/reserve/destroyed state, model count, current/max wounds, and a health strip; selected and hover states use a bright green telemetry edge. Show an explicit completion status once all units are deployed.

#### Unit tokens

- Units are **circular, selectable squad footprints**, not rectangular cards or realistic character portraits. Base size responds to model count while remaining centered on the board coordinate.
- Inside each footprint, arrange small circular model pips in stable, deterministic squad formations. Player 1 uses a muted toxic-green edge/fill and Player 2 uses a restrained blood-red edge/fill; do not fill the entire token with a saturated color.
- Add a small unit-type glyph and a compact current/max wounds bar/readout adjacent to or just above the footprint. Ensure names/status remain accessible through an Inspector or selected state, not tiny permanent labels on every token.
- States:
  - **Idle:** thin dashed brass-neutral rim and subdued model pips.
  - **Selected:** strong amber/gold outline and controlled glow.
  - **Valid target:** red outline/glow; **out of range / line-of-sight blocked:** desaturated steel treatment plus an explicit explanation.
  - **Destroyed:** visibly dimmed/grayscaled with a readable destroyed label.
  - **Moved / Battle-shocked:** compact, distinct status glyphs with accessible text.
- Preserve visible range, coherency, and engagement bubbles around the token. Each bubble has a distinct line style and legend or label so that overlapping circles can still be understood.

#### Unit Inspector

- Dock the Inspector to the right of the play area on desktop as a tall, independently scrolling armored panel. On narrow screens, present it as a dismissible drawer that does not make the board unusable.
- Start with player identity, unit name, and a horizontal six-stat strip (**M, T, SV, W, LD, OC**). Follow with current/max wounds and a narrow health bar (green for Player 1, muted red for Player 2).
- Show battle-shock, enhancement, transport/passenger status, and unit keywords as concise labeled callouts.
- Render weapons as expandable data-slate rows. Collapsed rows show the weapon name and range; expanded rows show Range, A, BS/WS, S, AP, D, and keyword chips with hover/focus descriptions.
- Place phase-specific actions at the bottom of the Inspector so they remain easy to find. Use green for movement/confirm actions, blood red for attacking/charging, and brass/steel for neutral controls. Explain disabled actions with nearby text or a useful tooltip.

#### Dice Tray and combat

- Use a centered, focused modal over a dark scrim. Target a maximum width near **560px**, with an independent scroll region on smaller screens. The tray should feel like a physical cogitator instrument: deep forest-green inset panel, a **2px brass frame**, fine texture, and restrained glow.
- Its header names the current step and responsible player, e.g. `STEP 1: ROLL TO HIT`, `PLAYER 2: ROLL SAVES`, or `MORTAL WOUNDS DEALT`.
- Display dice in a consistent row/grid of square, high-contrast D6 tiles with clear labels and accessible result text:
  - Success: toxic green.
  - Save success / CP-related information: cool blue.
  - Failure: blood red.
  - Variable/damage rolls: brass.
- Include roll targets, successful/failed totals, modifiers, keyword effects, and mortal-wound/Feel No Pain information in the tray's reading order. Make the current decision/action unmistakable.
- Use one dominant full-width confirm action (`NEXT: ROLL TO WOUND`, `APPLY DAMAGE`, etc.) at the end of each step. Show re-roll and optional CP actions as secondary controls. Never make a user infer whether a click advances the phase, applies damage, or spends CP.

#### Combat Log

- Keep a compact docked panel near the lower-left of the battlefield workspace. Use a dark olive-black surface, thin brass frame, and small Share Tech Mono text with comfortable line spacing.
- The heading is a short stencil label (`COMBAT LOG`); entries are chronological, independently scrollable, and appended without covering key board controls.
- Distinguish movement, shooting, charge, fight, and damage events with subtle category glyphs or left-edge accents. Preserve the message text, and pair color with a category label.
- At smaller widths, allow the log to collapse to a compact expandable drawer or move below the board; it must not block tokens or primary actions.

### Game Simulator color and token reference

Use the shared palette above as the source of truth. These additional exact colors are present in the simulator styles and should be used consistently:

| Value | Role |
|---|---|
| `#111111` | Battlefield canvas |
| `#44444a` | Battlefield edge / neutral grid framing |
| `#ffc107` | Selected unit and objective highlight |
| `#d6ae47` | Objective marker brass |
| `#9edb54` | Player 1 model-pip highlight / deployment outline |
| `#a32323` | Player 2 model-pip fill / battle-shock badge |
| `#d33b3b` | Player 2 wound bar |
| `#35a9e8` | Command-point and save/Stratagem telemetry |
| `#ff4d4d` | Invalid movement / danger indicator |
| `#102219` | Dice Tray inset surface |

Use brass and near-black for framing and large surfaces. Reserve green, red, blue, and amber for small status accents, data, and decisions. Avoid introducing extra competing accent hues. Keep the existing square/chamfered panel language; unit tokens, dice, objective markers, and range zones are intentional circular/square exceptions.

### Game Simulator responsive behavior

- **Wide desktop:** HUD spans the battle workspace; deployment list, board, and Inspector use distinct columns; Combat Log is docked and compact.
- **Tablet / narrow desktop:** HUD wraps in logical groups; deployment/reserve list can move above or below the board; keep the Inspector as a bounded side drawer or stacked panel.
- **Mobile:** preserve the board's aspect ratio and allow controlled horizontal scrolling. Keep HUD state and phase action reachable, stack deployment units into a compact list, show the Inspector as a dismissible near-full-width drawer, and collapse the Combat Log. Modal trays fit the viewport with internal scrolling and large touch targets.
- Do not let any layout overflow the viewport horizontally other than the intentionally scrollable battlefield and wide weapon tables.

## Codex

- Preserve the book/archive metaphor while moving it into the cogitator material palette: dark plates, steel dividers, brass book edges, and green active telemetry.
- Faction books use clipped geometry and concise labels.
- Reader tabs use uppercase monospace labels; the active tab receives a green underline.
- Rules and reference panels use near-black or panel backgrounds, readable monochrome text, and brass section headings.
- Long rules remain naturally wrapped with comfortable line spacing.
- At narrow widths, stack reference columns and keep tabs horizontally scrollable.

## Interaction, accessibility, and status

- Buttons, links, inputs, and selects must retain keyboard access and a high-contrast visible focus outline.
- Use text labels and icons alongside green/red state coloring.
- Maintain adequate contrast for muted text; reserve muted color for secondary information, never essential values.
- Disabled controls should remain recognizable, with lower opacity and a disabled cursor.
- Use clear hover states without relying on motion or color alone.
- Chamfer clipping must not obscure labels, focus indicators, or control hit areas.

## Responsive behavior

- At 900px and below, stack the top bar and the main roster/search layout vertically; panes become full width.
- Keep the search pane tall enough to browse results before the roster begins.
- At 700px and below, stack the navigation brand and links and reduce header spacing.
- At 600px and below, tighten modal padding, retain readable stat values, and horizontally scroll wide weapon tables.
- Avoid fixed-width controls that cause horizontal page overflow.

## Implementation references

- Global theme, layout, and component styling: `client/src/App.css`
- Base document sizing and typography fallback: `client/src/index.css`
- Font loading and document metadata: `client/index.html`
- Mechanical navigation: `client/src/components/Navbar.tsx`
- Home module cards: `client/src/pages/Home.tsx`
- Roster builder and Datacard: `client/src/pages/RosterBuilder.tsx`
- Game Simulator UI and state presentation: `client/src/pages/GameBoard.tsx`
- Codex screens and reader content: `client/src/pages/codex.tsx`
- Stitch-ready Simulator master prompt: `.stitch/STITCH_MASTER_PROMPT.md`
