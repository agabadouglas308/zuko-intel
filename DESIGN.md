---
version: alpha
colors:
  canvas: "#0f172a"
  panel: "#0c1a2a"
  panel-raised: "#102238"
  border: "#223d58"
  text: "#e0edf7"
  muted: "#8da8bd"
  primary: "#12c99c"
  info: "#29c8ed"
  warning: "#f5ad35"
  danger: "#ff5b61"
typography:
  body:
    fontFamily: "ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
    fontSize: "0.875rem"
    lineHeight: "1.45"
  data:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"
    fontSize: "0.7rem"
    lineHeight: "1.4"
rounded:
  panel: "0.28rem"
  control: "0.3rem"
spacing:
  panel: "0.8rem"
  section: "0.9rem"
components:
  operations-panel:
    backgroundColor: "#0c1a2a"
    borderColor: "#223d58"
    borderRadius: "0.28rem"
  primary-action:
    backgroundColor: "#12c99c"
    foregroundColor: "#041711"
    borderRadius: "0.3rem"
---

## Overview

### Creative North Star

ZukoIntel is an operator's mission console: the visual language borrows from field-ready navigation instruments, using a quiet navy frame, fine blue steel dividers, and bright operational marks that stay legible over a map.

### Product context and register

- **Audience and primary job:** Mission operators and approvers monitoring autonomous missions, fleet telemetry, tracks, and airspace constraints.
- **Target market(s) and evidence:** Defense and autonomous-systems operations, based on the project scope in `SECURITY.md` and mission lifecycle in `API.md`.
- **Locale(s) and language policy:** The product has an active locale provider. Dashboard labels currently follow the existing English operational vocabulary; values and timestamps use browser locale formatting.
- **Usage scene:** Dense desktop control room view, with a responsive single-column layout for tablets and phones.
- **Register:** Authenticated product interface.
- **Memorable signature:** A live CARTO map forms the visual center, with asset, track, and restricted-zone overlays.
- **Restraint:** Use motion only for live/refresh states. Reserve teal for active/healthy, amber for pending, and red for critical or restricted states.
- **Anti-references:** Marketing dashboards with decorative KPI cards, gradients that obscure data, and fake controls that imply actions the backend does not support.
- **Token ownership/runtime mapping:** The existing Tailwind palette and `frontend/src/index.css` remain canonical for the application shell. Mission-control surface tokens are scoped in `frontend/src/pages/Dashboard.css`; the map URL and attribution are owned by `frontend/src/mapConfig.ts`. Keep this file aligned with those runtime values.

## Colors

Use the dark navy canvas and blue-steel panel borders for the application frame. The dashboard's scoped panel colors define the map-console surface. Teal marks healthy links, active assets, and the primary action; cyan distinguishes information; amber marks pending decisions; red marks critical state and restricted airspace. Text values must remain visible without relying on color alone.

## Typography

Use the operating system sans-serif stack for titles and explanatory copy. Use the system monospace stack for coordinates, timestamps, counts, and event labels. Keep data labels compact but readable, and allow longer mission names and event descriptions to wrap or remain available in their link text.

## Layout

The authenticated shell owns navigation. The dashboard places a compact status header above a three-column desktop view: decision queue, dominant map, and mission event feed. The mission board follows the live view. At narrower widths the feed moves below the map; at phone widths the content becomes one column and the shell navigation becomes a horizontal, scrollable row. Map controls remain operable and visible. Scrollbars remain visible with a restrained dark track and clear thumb.

## Elevation & Depth

Use tonal panel separation and one-pixel borders instead of heavy shadows. Map overlays use translucent ink surfaces so labels remain readable over CARTO tiles.

## Shapes

Prefer small, consistent corner radii and crisp dividers, matching the utilitarian map-console reference. Avoid pills for data panels; use compact status marks with text labels.

## Components

### Foundational visual states

Controls have a visible cyan keyboard focus ring. Disabled controls reduce contrast and do not respond. Loading and refresh use a restrained spinner; reduced-motion preferences suppress animation.

### Buttons and actions

The New mission action is the single filled teal primary control. Layer filters and feed filters use quiet outlined or text treatments. Dangerous operations remain on their dedicated workflows, outside this read-only dashboard.

### Navigation and data display

Dashboard panels link to the existing mission, vehicle, and threat-map routes. The event feed and mission board use live API data and preserve tenant-scoped navigation. Attribution stays visible on the CARTO map.

### Forms and overlays

The dashboard adds no data-entry form or modal. Existing workflows own mutations and their feedback.

### Iconography

Use the existing Lucide React icon set. Icons supplement visible text labels and never carry status meaning alone.

### Motion

Short transitions clarify hover and filter selection. The refresh indicator may rotate; all motion respects `prefers-reduced-motion`.

### Content and data visualization

Use sentence case and direct operational labels. Display only values returned by the API; unavailable data is shown as unavailable instead of inferred as zero. Use CARTO dark basemaps with OpenStreetMap and CARTO attribution.

## Do's and Don'ts

- **Do:** Keep the live operating picture dominant and make data freshness visible.
- **Do:** Distinguish unavailable telemetry from an empty fleet.
- **Don't:** Present a map action or status as real-time control unless a backend operation supports it.
- **Don't:** remove CARTO or OpenStreetMap attribution from the basemap.
