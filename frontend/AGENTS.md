# Kanchi frontend: notes for agents

Nuxt 4 single-page app (`ssr: false`) for Kanchi, the Celery monitor. It talks
to the FastAPI backend in `../agent` over REST (`/api/*`) and a WebSocket
(`/ws`). In production FastAPI serves the static build under `/ui/`.

Run every command below from `frontend/` after `npm ci` (Node 22.22 or newer).

## How to verify a change

| Command | What it covers | Time |
|---|---|---|
| `npm run lint` | ESLint with `@nuxt/eslint` and stylistic rules (single quotes, no semicolons). Fails on errors, and when `no-explicit-any` warnings exceed the cap in `package.json` (60); lower the cap when you remove some. `npm run lint:fix` applies autofixes. | ~2 s |
| `npm run typecheck` | `nuxt typecheck` (vue-tsc), including `.vue` templates. Must report zero errors. | ~2–5 s |
| `npm run test:unit` | Vitest in the Nuxt environment: `tests/unit/**/*.spec.ts`. | ~2 s |
| `npm run generate` | Production build of the static site into `.output/public`. | ~3 s |
| `npm run test:e2e:mocked` | Playwright against a `nuxt dev` server it starts on a free port; specs in `tests/e2e-mocked` mock every `/api` call. No backend or Docker. | ~1 min |
| `npm run check:api` | Regenerates the API types into a temporary folder and fails when `app/src/types/api.ts` differs (needs `../agent/.venv` or Poetry). | ~3 s |
| `make test-e2e` (repository root) | Playwright against the full local sandbox (`../scripts/local.py`: Redis from Docker or a local `redis-server`, a Celery worker, FastAPI with sign-in, Nuxt, local OAuth fixture). Specs in `tests/e2e`; helpers for signing in and submitting sample tasks in `tests/e2e/support/sandbox.ts`. Set `KANCHI_LOCAL_{UI,API,OAUTH,REDIS}_PORT` when another sandbox uses the defaults. | ~1 min |

Run the first five and `check:api` before you commit; run `make test-e2e` too
when you touch login, the WebSocket, reruns or anything that needs the real
backend. Browsers for Playwright:
`npx playwright install chromium`. Times are from a recent laptop; first runs
after `npm ci` are slower.

A test marked `it.fails(...)` describes a known bug; when you fix it, change it
to `it(...)`. None are left.

## Writing tests

- Unit tests run with `@nuxt/test-utils`' Nuxt environment (happy-dom), so
  composables and Pinia stores can use auto-imports as the app does.
- Give each test a fresh store: `setActivePinia(createPinia())` in `beforeEach`.
- Mock the API client with `vi.mock('~/services/apiClient', ...)` returning a
  fake `useApiService`. Include `getAuthConfig` in the fake, because the auth
  plugin calls it when the test app starts. See `tests/unit/tasks-store.spec.ts`.
- Mocked browser specs use `tests/e2e-mocked/support/kanchi.ts`: `mockKanchi()`
  answers every `/api` route the dashboard reads as an empty install (override
  one path with a JSON value or a route handler, or change it later with
  `set()`), and `mockSocket()` scripts `/ws` like the backend: it answers
  hello and `set_environment`, frames `send(...)` messages in batches, and
  can drop the socket or refuse new ones. `mockSocket(page, { protocol: 1 })`
  plays a server without protocol 2. Pass `exact: true` to `getByRole` names that are substrings
  of others ("Resolve" is in "1 unresolved").

## Running the app

- `make local` (repository root): the whole stack with hot reload at
  `http://127.0.0.1:13000/ui/`, with a simulated Google login. Prefer this for
  reproducing issues.
- `npm run dev`: Nuxt alone on port 3000. With no backend behind it, `/api`
  requests return the SPA's HTML. `make local` sets `KANCHI_LOCAL_BACKEND_URL`,
  which turns on a Nitro dev proxy for `/api`.

## Layout

```
app/
  pages/          index (dashboard), tasks/, workflows/, settings/, login
  layouts/        default.vue (AppNavbar + page)
  components/     app components; tasks/ and workflows/ hold feature components
    ui/           shadcn-vue components (generated, lightly patched)
    common/       shared custom components; index.ts exports Pill, Tag, IconButton, Select, TimeInput
  stores/         Pinia setup stores (tasks, workers, websocket, environment, ...)
  services/       apiClient.ts (API wrapper), logger.ts
  composables/    filter parser and matcher, environment matcher, time formatting, backend URLs, ...
  utils/          no Vue: liveConnection and liveSession (WebSocket), payload (typed
                  values and markers), argTree (the argument tree and its edits), requestError
  plugins/        auth.client.ts loads the auth config and session before the app renders
  middleware/     auth.global.ts
  types/          hand-written types: live.ts (WebSocket messages), workflow.ts
  src/types/api.ts  generated from the backend OpenAPI schema; never edit by hand
tests/
  unit/           Vitest
  e2e-mocked/     Playwright, API mocked (playwright.mocked.config.ts)
  e2e/            Playwright, full sandbox (playwright.config.ts)
scripts/openapi-schema.py  prints the backend's schema for generate-api-types.sh
```

Only `.vue` files in `components/` are auto-registered (see `nuxt.config.ts`).

## Talking to the backend

- `services/apiClient.ts` wraps the generated client from
  `src/types/api.ts` and re-exports the generated types under their schema
  names (`TaskEvent`, `TaskActionDetail`, `RerunPreflightResponse`, ...).
  Every method calls a generated method; only the workflow and action-config
  methods still use `this.api.request({ path })` and return `any`. Declare a
  type by hand only for a response the backend's schema leaves undescribed
  (`TaskResolution`, `OAuthAuthorization`, `TaskTrendSummary`, health) and
  say so next to it. Path segments go through `encodeURIComponent` there,
  because the generated client does not escape them.
- URLs come from `composables/useBackendUrls.ts`. By default the API is the
  page's own origin and the WebSocket is `/ws`. FastAPI injects
  `window.__KANCHI_BACKEND_URLS__` when it serves the build; the sandbox
  injects it through `nuxt.config.ts`.
- The live stream speaks WebSocket protocol 2 (`../docs/websocket-protocol.md`)
  in three layers, the first two without Vue and unit-tested with a fake
  socket. `utils/liveConnection.ts` keeps one socket: unlimited retries with
  capped, jittered backoff (longer after 1013), a reconnect when the browser
  comes back online or the tab becomes visible, the `auth` message (URL token
  fallback for an older backend), and the liveness check.
  `utils/liveSession.ts` is the protocol: hello (falling back to protocol 1 on
  an error or no answer), batches, load-then-follow, `resync`,
  `set_environment` and the heartbeat. `stores/websocket.ts` applies each
  batch with one update per store and runs the loaders.
- Pages register what they show with `wsStore.onLoad(({ reason }) => promise)`.
  Loaders run after every (re)connect, after a `resync` and after an
  environment change; live events are held back until they settle and then
  applied on top. Do not refetch on environment changes yourself on a page
  that registers a loader.
- The server filters task and worker events by the active environment; the
  stores do not. On protocol 1 `stores/websocket.ts` filters with
  `composables/useEnvironmentMatcher.ts`.
- The server may coalesce a task's, worker's or action's messages into the
  newest one. Never count events or rely on seeing each step: stores apply
  each message as the latest state, and counts come from the API (the task
  table asks for its total, at most every 1.5 s, after events for tasks it
  does not show). The client never sends `set_mode`, `subscribe` or
  `get_stored`; pausing the task table is only `tasksStore.isLiveMode`.
- Task arguments arrive as JSON, as typed values (`{"__type__": "datetime",
  "__value__": "..."}` for datetime, date, time, uuid, decimal and bytes) and
  as markers for values Kanchi could not rebuild (`__kanchi_placeholder__`
  with `reason` truncated or unreadable, and Celery's `original` text).
  `utils/payload.ts` recognises both; the run panel's argument tree
  (`components/tasks/ArgTree.vue`, read and edited in place) shows them as
  values, and an edited typed value goes back in exactly that two-key shape
  (the backend's `utils/task_payload.py` reads it).
- Rerun sends at once through the task-actions API (`stores/reruns.ts`), and
  the run's panel follows the rerun from live task events. Edit and rerun, and
  filling in cut-off arguments, submit the edited arguments with the
  preflight's fingerprint; numbers nobody changed keep their float type on the
  backend.
- Every status the UI shows has three values: known good, known bad and not
  known. Not known is never drawn as good. `stores/health.ts` reads
  `GET /api/health` (a missing field is not known), `composables/useSystemStatus.ts`
  combines it with the socket state, and stores record `loadedAt` and a
  classified error (`utils/requestError.ts`: unreachable, rejected, failed) so
  pages can show loading, failure and stale data where the data would be.
- Errors nothing handles become notifications (`stores/notifications.ts`,
  `plugins/error-handler.client.ts`); failed reads are shown in place instead.
- Regenerate the API types after a backend schema change with
  `npm run generate:api`; `npm run check:api` fails when they are stale.
  `generate-api-types.sh` reads the schema from the backend's `create_app()`
  (no server, broker or database; `../agent/.venv` or Poetry), or from
  `<url>/openapi.json` when given a URL, and runs swagger-typescript-api's
  axios template with enums as string unions.

## Configuration

Build- and dev-time environment variables read by `nuxt.config.ts`:

- `NUXT_APP_BASE_URL`: base path (the Docker build uses `/ui/`; default `/`).
- `NUXT_PUBLIC_KANCHI_VERSION`: version shown in the UI (default `dev`).
- `KANCHI_LOCAL_BACKEND_URL`, `KANCHI_LOCAL_BUILD_DIR`: set by
  `scripts/local.py` and `playwright.mocked.config.ts`; you do not set them by hand.

`services/logger.ts` (`useLogger()`) logs to the console. Under `nuxt dev` it
also posts each entry to `/api/logs/frontend`; a backend in development mode
writes them to its log file.

## Conventions

- Pinia setup stores hold the data; components call store actions.
- New shadcn components: `npx shadcn-vue@latest add <name>` (goes to
  `components/ui/`). Custom shared components go in `components/common/`.
- Components that export cva variants keep them in a plain `<script>` block
  next to `<script setup>` (see `components/common/Pill.vue`).
- Tailwind 3 through `@nuxtjs/tailwindcss`; theme in `tailwind.config.ts`.
  The entry stylesheet is `assets/css/tailwind.css` (outside `app/`), which
  imports the design tokens from `app/assets/css/tokens.css`. Colours come
  only from the token classes (`text-fg`, `bg-raised`, `border-line-subtle`,
  `text-danger` ...); the old names (`text-text-*`, `bg-background-*`,
  `status-*`, `primary`) are gone.
