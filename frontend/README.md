# Kanchi frontend

The web UI for Kanchi: a Nuxt 4 single-page app (Vue 3, Pinia, Tailwind 3,
shadcn-vue). In production the FastAPI backend in `../agent` serves the static
build under `/ui/`.

## Setup

Node 22.22 or newer.

```bash
npm ci
```

To work on the UI with a real backend, run `make local` from the repository
root and open `http://127.0.0.1:13000/ui/`. `npm run dev` starts Nuxt alone
on port 3000, without an API behind it.

## Verify a change

```bash
npm run lint            # ESLint, ~2 s
npm run typecheck       # vue-tsc via nuxt typecheck, ~2-5 s
npm run test:unit       # Vitest, ~2 s
npm run generate        # production build into .output/public, ~3 s
npm run test:e2e:mocked # Playwright with the API mocked, starts its own dev server, ~1 min
npm run check:api       # fails when app/src/types/api.ts is stale against the backend
make -C .. test-e2e     # Playwright against the full local sandbox (Redis from Docker or redis-server), ~1 min
```

Playwright needs a browser once: `npx playwright install chromium`.

## Other scripts

- `npm run lint:fix`: apply ESLint autofixes.
- `npm run generate:api`: regenerate `app/src/types/api.ts` from the
  backend's schema (no server needed; uses `../agent/.venv` or Poetry).
  `npm run check:api` fails when the file is out of date. Never edit that
  file by hand.
- `npm run build` / `npm run preview`: Nuxt build and preview.
- `npm run test:e2e:ui`: the sandbox suite in Playwright's UI mode.

See [AGENTS.md](AGENTS.md) for the code layout, how the app talks to the
backend, and how to write tests.
