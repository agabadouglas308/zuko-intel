# ZukoIntel UX Contract

## Product context

- **Audience:** Authenticated operators and mission approvers.
- **Primary jobs:** Plan and review missions, monitor vehicles and tracks, and inspect mission events.
- **Target market(s):** Autonomous-system and defense operations, per `SECURITY.md`.
- **Active locales:** English fallback plus locales managed by `frontend/src/i18n/I18nProvider.tsx`.
- **Timezone/calendar policy:** Store API timestamps as supplied and display them in the browser's local timezone.
- **Accessibility target:** WCAG 2.2 AA baseline.

## Business-context sources

| Domain / scope | Authoritative source | Source type | Reviewed date |
|---|---|---|---|
| Mission states, events, and routes | `API.md` | API contract | 2026-10-19 |
| Roles, tenant scope, and approval rules | `SECURITY.md` | Permission policy | 2026-10-19 |

## Visual contract

- **Project `DESIGN.md`:** `DESIGN.md`.
- **Token ownership:** Existing Tailwind/global shell values remain canonical; dashboard-specific tokens live in `frontend/src/pages/Dashboard.css`.
- **Map configuration:** Shared CARTO tile URL and attribution live in `frontend/src/mapConfig.ts`; the API key is supplied by `frontend/.env.local` as `VITE_CARTO_API_KEY`.
- **Responsive shell:** `frontend/src/components/Layout.tsx` remains the navigation owner; at phone widths `frontend/src/index.css` changes the sidebar to a horizontally scrollable labeled navigation row.
- **Supported theme:** Dark operational console.

## Canonical UI Map

| Capability | Canonical owner | Source of truth | Allowed variants | Verification |
|---|---|---|---|---|
| Navigation shell | `frontend/src/components/Layout.tsx` | Existing routes and i18n provider | Sidebar route links | Keyboard and responsive browser check |
| Map basemap | `frontend/src/mapConfig.ts` | CARTO key and attribution setup | Dark raster tiles | Frontend build and rendered map |
| Dashboard event feed | `frontend/src/pages/Dashboard.tsx` | Tenant-scoped mission event API | Severity filter | Loading, empty, partial failure, browser check |
| Mission status links | Existing mission routes | `API.md` mission lifecycle | Read-only dashboard links | Route navigation |

Table selection, selects, forms, and destructive dialogs are not part of the dashboard surface; their existing workflows remain canonical.

## Dashboard behavior

- The dashboard is read-only. It refreshes health, mission, vehicle telemetry, airspace, and track data every 10 seconds.
- Feed filters change only the visible event severity. Events and missions link to their existing detail/list routes.
- `awaiting_approval` missions are counted as pending review. The dashboard does not approve, deny, launch, pause, or abort missions.
- A failed source is reported as unavailable, with a retry action. Failed vehicle telemetry is counted as a telemetry gap; it is not described as a confirmed comms-loss event.
- Missing mission/track/fleet responses do not become a zero count. Empty successful responses show a clear empty state.
- The dashboard performs no client-side write or offline queue.
- Map layer filters have native button semantics, `aria-pressed`, hover, and visible keyboard focus.
- The route title is `Mission control — ZukoIntel` while the dashboard is mounted.

## Verification

- **Build:** `cd frontend && npm run build`.
- **Browser:** Check desktop and phone-width layout, map layer toggles, feed filters, route links, keyboard focus, and reduced motion.
- **Failure states:** Inspect initial loading, an empty dataset, and a failed source with retry.
