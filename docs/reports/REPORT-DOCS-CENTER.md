# ServerPilot 0.1.3 — Documentation Centre

In-app documentation so operators can install, connect, monitor, manage and troubleshoot
ServerPilot without leaving the product or reading the repository.

## Files created (20)

| Path | Bytes | Purpose |
|---|---|---|
| `web/lib/docs/types.ts` | 896 | `DocBlock` union (h2/h3/p/ul/ol/code/note/table), `DocArticle`, `DocCategory` |
| `web/lib/docs/index.ts` | 5 319 | Registry, ordering, `docPath`, `getEntry`, `getNeighbours`, `buildToc`, `slugifyHeading`, `searchDocs` |
| `web/lib/docs/content/getting-started.ts` | 14 039 | 5 articles |
| `web/lib/docs/content/installation.ts` | 18 758 | 7 articles |
| `web/lib/docs/content/quickstart.ts` | 9 205 | 4 articles |
| `web/lib/docs/content/connection.ts` | 20 280 | 6 articles |
| `web/lib/docs/content/monitoring.ts` | 12 364 | 6 articles |
| `web/lib/docs/content/management.ts` | 15 251 | 6 articles |
| `web/lib/docs/content/security.ts` | 13 072 | 7 articles |
| `web/lib/docs/content/troubleshooting.ts` | 11 541 | 7 articles |
| `web/lib/docs/content/faq.ts` | 4 468 | 1 article (9 questions) |
| `web/lib/docs/content/changelog.ts` | 5 594 | 1 article (0.1.0 → 0.1.3) |
| `web/components/docs/doc-blocks.tsx` | 5 797 | Block renderer: inline `` `code` ``/`**bold**`/links, note tones, tables, captioned code |
| `web/components/docs/docs-nav.tsx` | 4 872 | Sidebar (categories + articles), live search, empty state, active highlight |
| `web/components/layout/mobile-nav.tsx` | 1 978 | Scrollable horizontal nav for `< lg` viewports (11 destinations incl. Docs) |
| `web/app/docs/layout.tsx` | 2 274 | Docs shell: header, sticky desktop sidebar, mobile disclosure |
| `web/app/docs/page.tsx` | 2 820 | Docs home: category cards, counts, honesty policy |
| `web/app/docs/[...slug]/page.tsx` | 3 928 | Article: breadcrumb, TOC, body, prev/next, `generateStaticParams` |
| `web/__tests__/docs.test.ts` | 5 505 | 15 unit tests (registry, search, links, anchors, secrets, limitations) |
| `e2e/tests/test_docs.py` | 2 421 | 5 Playwright tests (nav, routing, search, empty state, mobile) |

49 articles, 2 120 lines of typed content.

## Files modified (4)

| File | Change |
|---|---|
| `web/components/layout/sidebar.tsx` | `BookOpen` import + `{ href: "/docs", label: "Docs", icon: BookOpen }` as the last entry |
| `web/components/layout/app-shell.tsx` | renders `<MobileNav />` under the topbar (the sidebar is `hidden lg:block`, so Docs would otherwise be unreachable on phones) |
| `backend/serverpilot/main.py` | dashboard proxy no longer reserves `/docs` and `/redoc` — they shadowed the new route on the single-origin deployment (OpenAPI UI lives under `/api/docs`) |
| `e2e/tests/test_ui.py` | server-detail chart assertion now targets a server that actually has metrics instead of the first table row |

## Categories (10) and article count

| Category | Articles |
|---|---|
| Getting Started | 5 |
| Installation | 7 |
| Quick Start | 4 |
| Server Connection | 6 |
| Monitoring | 6 |
| Server Management | 6 |
| Security | 7 |
| Troubleshooting | 7 |
| FAQ | 1 |
| Changelog | 1 |

## Features implemented

- **Navigation** — `Docs` in the desktop sidebar with a book icon, `aria-current` + accent
  ring when active (`/docs` or any `/docs/**`); horizontal `MobileNav` for small screens.
- **Docs layout** — sticky category sidebar (desktop), native `<details>` disclosure
  (mobile — no extra JS), article column, right-hand TOC from `xl` up.
- **Search** — client-side over title (weight 3), summary (2), keywords (2) and body (1);
  minimum 2 characters, ranked, snippet around the first body match, category label,
  "No articles match …" empty state with a hint.
- **Article page** — breadcrumb `Docs / Category / Article`, summary, rendered blocks,
  per-heading anchors (`scroll-mt-20`), Previous/Next from the flattened registry order,
  `notFound()` for unknown slugs, `generateMetadata` per article.
- **Static generation** — `/docs` prerendered; `/docs/[...slug]` prerenders all 49 paths.

## Tests executed (all commands run in this session)

| Check | Command | Result |
|---|---|---|
| Type check | `npx tsc --noEmit` | clean (0 errors) |
| Lint | `npm run lint` | no warnings or errors |
| Frontend unit | `npx vitest run` | **27 passed** (4 files; 15 new docs tests) |
| Production build | `npm run build` | exit 0, `/docs` static + 49 prerendered article paths |
| Browser E2E | `pytest e2e/tests` | 16 tests → **15 passed, 1 skipped**, 0 failed |
| Docs E2E only | `pytest e2e/tests/test_docs.py` | **5 passed** |
| Backend regression | `pytest tests/` | **172 passed**, 5 deselected |
| Proxy + OpenAPI | `curl /docs`, `/api/docs` | 200, 200 (reservation fix verified) |
| Public origin | `https://…-8000.app.github.dev/docs` | **200**, 128 937 bytes; `/docs/monitoring/cpu` → 200 |

The skipped E2E test is the pre-existing server-detail chart test: no server in this
development database has stored metrics right now (`codespace-host` is offline with
`last_metric_at = null`), so it skips instead of asserting a chart that cannot exist.

## Known limitations

- Docs are reachable **without authentication** (`/docs` has its own layout, not `AppShell`).
  This is deliberate — the docs are the place you read before you have a working login — but
  it means the category list and article text are public on any deployment that exposes the
  dashboard port. Content contains no credentials, hostnames or keys.
- Search is client-side over the in-bundle registry: instant and dependency-free, but it loads
  all article text with the page (~95 kB first load for `/docs`). Fine at 49 articles; a
  server-side index would be needed at a few hundred.
- No deep-linkable search (`?q=`), no "copy link to section" button, no print stylesheet.
- Table of contents is headings-only and appears from `xl`; below that the article is linear.

## Documentation still needing verification

Everything below is written from the code, but has **not** been executed on the target platform:

- systemd service management on a real Debian/Ubuntu host (verified only on this container
  testbed, which has no systemd — the docs say so explicitly).
- Docker management with a non-root user in the `docker` group on a real VPS (the restricted
  sudoers path *was* exercised: `/usr/bin/docker` only, NOPASSWD).
- RHEL/Fedora/Alma/Rocky package names in the installation guide.
- Bare-metal (non-Docker) control-plane install; ARM64 images.
- Kubernetes, HA/multi-replica control plane: documented as unsupported, not tested at all.

Marked in-product as untested where they appear (Supported operating systems, Docker setup).

## Not done

No commit, no push, no remote upload — per the standing instruction.
