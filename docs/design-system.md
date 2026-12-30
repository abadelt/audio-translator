# Design System

Feel: **calm, functional, highly legible.** Nothing distracts from listening or from the Operator's control.

## Principles

1. **Status before decoration:** the state of the system (live, Passthrough, failure, Lag) is visible at a glance at all times.
2. **One primary action per screen** on the Listener page.
3. **Usable under live conditions:** dark halls, phones in one hand, an Operator under time pressure.
4. **Accessible:** contrast at least WCAG 2.2 AA, usable with a screen reader, status never shown by color alone (always icon + text too).

## Colors

Defined as CSS custom properties; the values are a starting point.

| Token | Dark (default Listener) | Light | Use |
|---|---|---|---|
| `--bg` | `#0f1115` | `#ffffff` | Background |
| `--surface` | `#1a1d24` | `#f4f5f7` | Cards, tiles |
| `--border` | `#2c313b` | `#d9dce1` | Lines |
| `--text` | `#e8eaed` | `#16181d` | Body text |
| `--text-muted` | `#9aa1ad` | `#5b6270` | Secondary text |
| `--accent` | `#4c8dff` | `#1f5fd6` | Actions, selection |
| `--ok` | `#3fb950` | `#1a7f37` | Healthy / live |
| `--warn` | `#d29922` | `#9a6700` | Degraded, Lag above target, Passthrough |
| `--error` | `#f85149` | `#cf222e` | Failed, connection lost |

- The status colors (`--ok`, `--warn`, `--error`) are used **only** for status, never for decoration or actions.
- Listener page: dark by default, following `prefers-color-scheme` if the user has set light.
- Operator view: follows `prefers-color-scheme`.

## Typography

- **Font:** system font stack (`system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`). No web fonts, so the pages load instantly on the local network.
- **Numbers** (Lag, counters): `ui-monospace, "SF Mono", Menlo, Consolas, monospace` with `font-variant-numeric: tabular-nums`.
- **Sizes:** base 16 px (Listener 18 px). Scale 14 / 16 / 18 / 24 / 32 / 48. Line height 1.5 (text), 1.2 (headings).

## Spacing and Shape

- 4 px grid: 4 / 8 / 12 / 16 / 24 / 32 / 48.
- Corner radius 8 px (tiles, buttons), 999 px (status pills).
- No shadows in dark mode; at most a subtle shadow on tiles in light mode.

## Listener Page (phone)

- **Touch targets at least 56 px high**, full width.
- Flow: open the page → **list of Language Channels** (language name in its own language, e.g. "Deutsch", "English", plus a short code) → tap → **listening screen**.
- Listening screen:
  - large channel name
  - large **status indicator** (pill with icon + text): `Live`, `Original audio` (Passthrough), `Connecting…`, `Connection lost`
  - a single prominent button that toggles "Start listening" / "Stop listening"
  - "Change language" as a smaller secondary button, only when there is more than one Language Channel
  - captions area (later, PROJ-11)
- A start button that unlocks audio ("Start listening"), because mobile browsers allow autoplay only after a user interaction.
- No menus, no settings, no login.

## Operator View (laptop)

- Dense like a control desk. Layout: header with the Session state and the start/stop button; below it a grid of **status tiles**.
- **Source Language switch:** large segmented control at the top. The active language is clearly highlighted, and one click switches.
- **Status tile** per stage (input, VAD, recognition) and per Language Channel: name, health pill (`OK` / `Degraded` / `Failed` / `Passthrough`), current Lag in monospace, sparkline of the last minutes, Listener count.
- Lag shown against the target: `≤ 3 s` normal, `> 3 s` warning (amber), `> 5 s` critical (red).
- Destructive actions (stop the Session, delete records) need a confirmation step in the UI itself (no browser `confirm()` dialog).

## Components (base)

Button (primary / secondary / danger), segmented control, status pill, status tile, sparkline, list item (touch), text input, file upload (Termbase, later), toast for short notices.

## Language of the Interface

- The Listener page is shown in the browser language, with English as the fallback. Supported: de, en (fr and nl with M2).
- The Operator view is in English, with German possible later.
