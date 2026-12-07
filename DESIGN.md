---
name: Waypoint
description: A household's travel day on a phone, grey on black, in the iOS dark grouped style.
colors:
  ground: "#000000"
  surface: "#1c1c1e"
  fill: "#2c2c2e"
  fill-raised: "#3a3a3c"
  hairline: "#38383a"
  text: "#ffffff"
  text-secondary: "#aeaeb2"
  text-label: "#98989d"
  primary: "#409cff"
  primary-ink: "#7dbbff"
  action: "#0071e3"
  action-text: "#ffffff"
  focus-ring: "#0a84ff"
  success: "#30d158"
  signal: "#ff9f0a"
  signal-ink: "#ffb340"
  destructive: "#ff6961"
  status-ok-soft: "#0b2e16"
  status-warn-soft: "#33220a"
  status-bad-soft: "#3a1412"
  status-info-soft: "#0a2547"
  status-info-ink: "#64b0ff"
  kind-flight: "#4f9dff"
  kind-stay: "#38c6d9"
  kind-train: "#c79bff"
  kind-car: "#f4d35e"
  kind-cruise: "#ff8fab"
  kind-parking: "#d1d1d6"
typography:
  display:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "4rem"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "-0.035em"
  large-title:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "34px"
    fontWeight: 700
    lineHeight: 1.25
    letterSpacing: "-0.025em"
  time:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "52px"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: "-0.025em"
    fontFeature: "tnum"
  code:
    fontFamily: "Geist Mono, ui-monospace, SF Mono, Menlo, monospace"
    fontSize: "34px"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "0.12em"
    fontFeature: "tnum, zero"
  airport:
    fontFamily: "Geist Mono, ui-monospace, SF Mono, Menlo, monospace"
    fontSize: "2.25rem"
    fontWeight: 800
    lineHeight: 1
    fontFeature: "tnum"
  headline:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "22px"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.025em"
  title:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 650
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  fact:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 700
    lineHeight: 1.2
  heading:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.015em"
  body:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: "-0.006em"
  caption:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.4
  group-header:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.04em"
  field-label:
    fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "11px"
    fontWeight: 600
    letterSpacing: "0.09em"
rounded:
  tile: "10px"
  control: "14px"
  group: "16px"
  hero: "20px"
  sheet: "24px"
  pill: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  card: "20px"
  card-wide: "24px"
  section: "24px"
  column-gap: "32px"
components:
  button-action:
    backgroundColor: "{colors.action}"
    textColor: "{colors.action-text}"
    typography: "{typography.heading}"
    rounded: "{rounded.control}"
    padding: "8px 16px"
    height: "40px"
  button-secondary:
    backgroundColor: "{colors.fill}"
    textColor: "{colors.text}"
    rounded: "{rounded.control}"
    padding: "8px 16px"
    height: "40px"
  button-secondary-hover:
    backgroundColor: "{colors.fill-raised}"
  copy-field:
    backgroundColor: "{colors.fill}"
    textColor: "{colors.text}"
    typography: "{typography.code}"
    rounded: "{rounded.control}"
    padding: "12px 16px"
    height: "64px"
  copy-field-hover:
    backgroundColor: "{colors.fill-raised}"
  next-booking:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.text}"
    rounded: "{rounded.hero}"
    padding: "{spacing.card}"
    width: "34rem"
  grouped-row:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.text}"
    typography: "{typography.body}"
    rounded: "{rounded.group}"
    padding: "10px 16px"
    height: "56px"
  grouped-row-hover:
    backgroundColor: "{colors.fill}"
  status-chip-ok:
    backgroundColor: "{colors.status-ok-soft}"
    textColor: "{colors.success}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
  status-chip-warn:
    backgroundColor: "{colors.status-warn-soft}"
    textColor: "{colors.signal-ink}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
  status-chip-bad:
    backgroundColor: "{colors.status-bad-soft}"
    textColor: "{colors.destructive}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
  tab-item:
    textColor: "{colors.text-secondary}"
    rounded: "{rounded.group}"
    height: "56px"
  tab-item-current:
    backgroundColor: "{colors.fill}"
    textColor: "{colors.text}"
  kind-tile:
    rounded: "{rounded.tile}"
    size: "34px"
---

# Design System: Waypoint

## Overview

**Creative North Star: "The Wallet at the Gate"**

Waypoint is the category standard for a day-of-travel app, played straight: true black, iOS dark grouped greys, one blue, Inter with tabular numerals, and Geist Mono for the strings a person reads aloud to an agent (confirmation codes, airport codes, seats). Its quality bar is Flighty, Apple Wallet and the best airline apps. It looks native rather than themed. There is no travel costume and no dashboard of glowing cards; each screen is a large title over grouped inset lists with hairline separators.

The phone is the primary surface, held in one hand on the move. One module carries the hierarchy: the next booking, with its local time in very large type, the city that time belongs to, a countdown, and the confirmation code in a field you can tap to copy. Everything else steps down from that to ordinary grouped rows. Density is comfortable. Rows are at least 56px tall and every target is at least 44px. On desktop a 240px sidebar replaces the tab bar, and the next-booking module sits beside the day list.

Colour carries state and identity only. Greys build the structure. Blue is for actions, links and progress. Green, orange and red report state. Each booking kind has its own icon colour.

**Key Characteristics:**
- True-black ground (#000) under #1C1C1E grouped surfaces and #2C2C2E fills; depth comes from tone, not shadow.
- Large titles (34px on phones, 64px on desktop) over grouped inset lists with hairline separators.
- Times are always in the place's own zone, set large and tabular, and labelled with the city.
- Codes are set in Geist Mono, uppercase, widely tracked, with a slashed zero.
- A progress line appears only while a booking is under way, and stays 2px thin.
- Dark only. There is no light palette, and lint rejects `dark:` variants.

## Colors

The palette is greys on black with one blue and three state colours, plus a quiet set of kind colours used only on icons.

### Primary
- **System Blue** (primary): link text, the Copy affordance, the current tab icon, progress lines, the "Next" day dot. On black it is used as ink and as a thin stroke, never as a large fill.
- **Pressed Blue** (action): the fill behind primary buttons (Directions, Check in, Connect Gmail), with white text at 4.7:1. It is darker than System Blue so that white text on it stays legible.
- **Pale Blue** (primary-ink): blue text that sits on a blue tint, where System Blue would fall below 4.5:1.
- **Focus Blue** (focus-ring): the 3px focus halo, drawn at 50% opacity.

### Secondary (states)
- **Go Green** (success): confirmed, on time, saved for offline, good news.
- **Signal Orange** (signal / signal-ink): changed, delayed, needs attention, the countdown to the next booking, review badges. `signal` fills badges and dots (with black text); `signal-ink` is the text form.
- **Soft Red** (destructive): cancelled, diverted, errors.
- Each state has a **soft** background (status-*-soft) and an **ink** foreground so that it can be drawn as a chip. Info chips use status-info-ink (#64b0ff) on status-info-soft.

### Tertiary (kinds)
- **Kind colours** (kind-flight, kind-stay, kind-train, kind-car, kind-cruise, kind-parking) are used as the icon stroke on kind tiles, and the filled tile tints the same colour at 15% opacity. They identify what a booking is, never how it is going. The car and stay colours are tested never to match a state colour.

### Neutral
- **True Black** (ground): the page, the tab bar, the sidebar, the photo lightbox.
- **Grouped Grey** (surface): grouped lists, the next-booking module, sheets, popovers.
- **Fill Grey** (fill): secondary buttons, the copy field, the current tab, tile backgrounds inside a surface.
- **Raised Fill** (fill-raised): input strokes, and the hover state of fills.
- **Hairline** (hairline): row separators, card and sheet borders, the inactive progress track.
- **White** (text): primary text. **Secondary Grey** (text-secondary): sublines and meta. **Label Grey** (text-label): field labels, chevrons, struck-out times. Every grey is at least 4.5:1 on the ground, the surface and the fill, and `app.css.test.ts` enforces this.

### Named Rules
**The Colour Means Something Rule.** Greys build every structure. Blue means you can act on it or it is moving. Green, orange and red report state. A kind colour names the kind of booking. Nothing is tinted for decoration.

**The Two Blues Rule.** Fill buttons with Pressed Blue and draw blue text and strokes in System Blue. Never put white text on System Blue.

## Typography

**Display Font:** Inter (variable, self-hosted), with ui-sans-serif and system-ui as fallbacks
**Body Font:** Inter
**Label/Mono Font:** Geist Mono (variable, self-hosted), with ui-monospace and SF Mono as fallbacks

**Character:** Inter stands in for SF Pro. It is tight, neutral and uses tabular numerals for every `<time>`. Geist Mono marks the strings a person has to read exactly: codes, airport codes, flight times on the hero, seats.

### Hierarchy
- **Display** (800, 4rem, line-height 1): the page title on desktop only (Upcoming, Trip).
- **Large Title** (700, 34px, 1.25): the page title on phones. A plain date line sits under it in secondary grey, never a label above it.
- **Time** (600, 52px, 1): the local time of the next booking. It is the largest thing in the viewport, and the day and city follow underneath at 15px.
- **Code** (Geist Mono 600, 34px, 0.12em, uppercase, slashed zero): the confirmation code inside the copy field.
- **Airport** (Geist Mono 800, 2.25rem, rising to 2.75rem in a wide container): the IATA codes on the flight hero.
- **Headline** (600, 22px, 1.25): the booking's name in the next-booking module and the hero sentence on the flight hero.
- **Title** (650, 1.5rem): section and trip names ("Trip to London", "Later").
- **Fact** (700, 1.375rem): values in the flight hero's facts strip (terminal, gate, seat).
- **Heading** (600, 1.0625rem): headings inside dialogs and sheets.
- **Body** (400, 0.9375rem / 15px, 1.55): row titles (in semibold), fact rows, prose. Prose is capped at `max-w-prose`.
- **Caption** (400, 0.8125rem): sublines under row titles, trip date ranges.
- **Group header** (600, 0.75rem, 0.04em, uppercase, label grey): the header above a grouped list ("FRI, JUN 19", "ALSO UNDER WAY"), as in iOS grouped tables.
- **Field label** (600, 11px, 0.09em, uppercase, label grey): the label above a value in the flight hero's facts strip, as on a boarding pass.

### Named Rules
**The Time Is the Headline Rule.** On the next booking, the local time is set larger than the booking's name and always appears with the day and "<City> time". A time is never shown without its place.

**The Read-It-Aloud Rule.** Anything a person reads to an agent or types into a kiosk (a confirmation code, an airport code, a seat) is set in Geist Mono, with tabular figures and a slashed zero.

**The Header Labels a Group Rule.** Uppercase small type is used only as a group header above a grouped list or as a field label above a value. It never sits above a page or card headline as a kicker.

## Layout

The layout is phone first. A page is a large title, then stacked modules, then grouped lists. Pages use a 16px side gutter on phones and 32px from `md` up. Modules are separated by 24px (`mb-6`), and the next-booking module and the flight hero use 20px of inner padding (24px in a wide container). Grouped rows are at least 56px tall, with 16px horizontal padding, a 76px time column, a 34 to 36px kind or brand tile, and a trailing chevron or "Show code" action.

Breakpoints are named variants. `phone` is a width up to 767px, or a short coarse-pointer landscape screen. Below `lg` (1024px) the 56px sticky top bar (surface at 80% opacity with a backdrop blur) and the fixed bottom tab bar are shown. From `lg` up, a 240px sticky sidebar on true black replaces both. Content is capped (`max-w-3xl`, and `lg:max-w-5xl` on Upcoming). The Upcoming body is a container: from a 900px container width it splits into two columns with a 32px gap, the next-booking module on the left and the day list on the right. Below that width it is a single column.

On phones, the buttons in a module's footer stretch to share the width equally (`flex-1`).

## Elevation & Depth

The system is flat. Depth comes from tone: black ground, then the #1C1C1E surface, then the #2C2C2E fill. Cards and grouped lists have no shadow (`--shadow` is transparent). Shadows are kept for things that float over content.

### Shadow Vocabulary
- **Float** (`box-shadow: 0 18px 40px -18px rgb(0 0 0 / 80%)`): elevation-2, for raised menus.
- **Sheet** (`box-shadow: 0 28px 60px -20px rgb(0 0 0 / 90%)`): elevation-3, for bottom and side sheets and the tab bar's More menu.

### Named Rules
**The Tone Not Shadow Rule.** Anything that lies in the page is lifted by a step of grey, not by a shadow. A shadow means the element floats over the page and can be dismissed.

## Shapes

Corners are continuous and generous, in the iOS register. The scale is 10px for kind tiles and small buttons, 14px for controls (buttons, the copy field, sidebar items), 16px for grouped lists and booking cards (`rounded-booking`, the base `--radius`), 20px for the next-booking module and the flight hero (`rounded-hero`), and 24px for sheet tops and passes. Chips, badges, dots and avatars are fully round. Rows inside a group are not rounded on their own: the group clips them, and only the first and last rows take the group's corners for their press state.

The booking pass in detail sheets (24px corners) has one Wallet-style device: a 1.5px dashed tear line with a 22px half-circle notch at each edge. It appears nowhere else.

Edges are drawn with tone. Inside a group, rows are separated by 1px hairlines. The facts in the next-booking module are separated by hairlines too, and the flight hero's facts strip sits below a hairline rule.

## Components

### Buttons
Buttons are solid and quiet, with one emphatic fill per module.
- **Shape:** 14px corners. They are 40px tall, with a minimum of 44px on phones. Labels are 14px semibold.
- **Action:** Pressed Blue with white text, used for the module's main act (Directions, Check in).
- **Secondary:** Fill Grey with white text (Open trip, Call, Add a booking).
- **Outline:** Fill Grey with a Raised Fill stroke, for small actions in sheets.
- **Hover / Focus:** fills fade to 90% or 80% on hover. Focus is a 3px Focus Blue halo at 50% opacity.

### Copy Field (signature)
The copy field shows the confirmation code. It is a full-width, 64px-tall Fill Grey button with 14px corners. A 13px "Confirmation code" label sits above the code, set in the Code style, and a blue "Copy" with a copy icon is on the right. Tapping it copies the code and confirms with a toast. Hover raises it to Raised Fill. When a booking has several codes, the fields stack 8px apart, each labelled with its own code.

### Next-Booking Module (signature)
The next-booking module is a Grouped Grey block with 20px corners, at most 34rem wide. From top to bottom it holds:
- the kind tile and kind word ("Check-in", "Pick-up"), with status chips and the countdown in signal-ink on the right;
- the booking name in Headline;
- the local time in Time, with "<Day> · <City> time" underneath;
- the copy field or fields;
- fact rows (label in secondary grey on the left, value in medium weight on the right, separated by hairlines, at least 44px tall);
- the progress line, only while the booking is under way;
- the footer buttons.

It never shows travellers or cost. A cancelled booking is never shown (the server leaves it out).

### Flight Hero
The flight hero is the flight form of the next-booking module, used for timed flights that aren't cancelled. A carrier line and a status top-line sit above a sentence and a large time. Below them, the copy field, then an origin and destination row in Airport type with mono times. Between the two airports is a dotted arc with a plane on it while the flight is in the air, the travelled part solid blue and the plane turned along the curve, or a label-grey arrow before departure and after landing. At the bottom is a three-column facts strip with field labels.

### Progress Line
A 2px hairline track with a System Blue fill and a 10px blue dot at the current position, used for stays, cars, trains and cruises; a flight in the air draws the arc with a plane instead (see Flight Hero). The top card of a flight's own page does the same between its two airport codes, with the flight's length under the arc and no bar under the headline; there the thin bar (6px, rounded, a Surface 3 track with an info-ink fill) remains before departure and after landing. It is drawn only while a booking is under way, labelled for screen readers ("LHR to JFK, under way"), with the endpoints in 13px secondary grey underneath. It is never animated decoratively.

### Grouped Lists / Rows
Grouped lists are a Grouped Grey block with 16px corners, 1px hairlines between rows and `overflow: hidden`. Each row is at least 56px, with a 15px semibold time in a 76px column, a kind or brand tile, a semibold title with a 13px secondary subline, and a label-grey chevron. The whole row is the link target. Hover fills it with Fill Grey, and press mixes Fill Grey with the hairline over 120ms. A Group header sits above each list, with a 24px gap before it.

### Chips
- **Style:** fully round pill: a 6px dot in the current colour, then the label in semibold 11 to 12px. Each chip takes a soft background and the ink colour of its state.
- **State:** a booking chip appears only for an exception (Changed), and the live chip only when live flight status is on. When the label changes, the chip settles in (opacity and scale, 220ms).

### Kind Tile
A 28 to 44px rounded square (8 to 13px corners) with the kind colour at 15% behind a Lucide icon in the full kind colour. Inside grouped rows the outline form (the icon alone, in the kind colour, 26px, stroke 1.9) takes its place. When the vendor's brand logo is known, it replaces the tile.

### Navigation
- **Tab bar (below `lg`):** fixed to the bottom on true black, with a hairline top border and the safe-area inset. It holds four tabs and More. Each item is 56px tall with a 24px icon over a 12px medium label. The current tab gets a Fill Grey pill with 16px corners, white text and a System Blue icon. Other tabs are secondary grey. Review shows a signal-orange count badge. More opens a Grouped Grey menu with 16px corners and the Sheet shadow.
- **Sidebar (`lg` up):** 240px wide on true black, with a hairline right border. Items are 44px tall with 14px corners. The current item gets a Grouped Grey fill and a blue icon. The signed-in person is pinned at the bottom.
- **Top bar (below `lg`):** 56px tall and sticky, Grouped Grey at 80% opacity with a backdrop blur, holding the logo and wordmark and the avatar.

### Sheets
Bottom sheets rise with 24px top corners and a 40px grip (260ms, cubic-bezier(0.2, 0.8, 0.2, 1)). Side sheets slide in at up to 34rem, or 460px for panels. Both sit over a 60% black overlay. Inside a sheet, grouped rows lose their own surface and border.

## Do's and Don'ts

### Do:
- **Do** put the local time first and large (52px) on the next booking, always with "<City> time".
- **Do** give every confirmation code a copy field: Geist Mono at 34px, uppercase, tracked 0.12em, with a slashed zero.
- **Do** build lists as grouped inset blocks (Grouped Grey, 16px corners, 1px hairlines, rows at least 56px).
- **Do** keep touch targets at least 44px on phones (`min-h-11`), and keep the 3px Focus Blue halo on every interactive element.
- **Do** use Pressed Blue for filled buttons and System Blue for blue text, icons and progress.
- **Do** draw the progress line only while a booking is under way, 2px thin.
- **Do** respect reduced motion: `app.css` turns every animation and transition off.

### Don't:
- **Don't** add a light palette, a `dark:` variant or `prefers-color-scheme`. Waypoint is dark only.
- **Don't** put shadows on cards or grouped lists. Use a step of grey. Shadows are only for sheets and menus that float.
- **Don't** use green, orange or red for anything except state, or a kind colour for anything except the kind's icon and tile.
- **Don't** put an uppercase kicker above a headline. Uppercase small type is only a group header or a field label.
- **Don't** show travellers or cost on the Upcoming next-booking module.
- **Don't** wrap the app in a travel theme (paper textures, stamps, departure-board type). It should look like the platform.
