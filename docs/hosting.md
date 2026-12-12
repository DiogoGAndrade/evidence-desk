# Hosting the demo

The public demo is the `site/` directory served as static files:

<https://evidence-desk.dcsgandrade.workers.dev>

It is hosted on Cloudflare **Workers Static Assets** (not Pages), with `site/` as the
asset directory. There is no Worker script, no backend, no model and no inference endpoint. The
local API in `src/evidence_desk/api.py` is never published; it binds to 127.0.0.1 only.

## What is served
`index.html`, `styles.css`, `app.js`, `404.html`, `data/recorded.json` and `data/benchmark.json`.
`_headers` sets the security headers and is not itself served. Nothing else from the repository is
deployed.

## Production check (2026-12-12)
Run against the deployed site after it went live.

| Check | Result |
|---|---|
| HTTPS | 200 over HTTPS (HTTP/3 advertised) |
| Headers | `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy` |
| Asset integrity | SHA-256 of `index.html`, `styles.css`, `app.js`, `data/recorded.json` and `data/benchmark.json` identical to the files in the audited public snapshot |
| Private files | `_headers`, `.git/config`, `README.md`, `LICENSE`, `package.json`, `wrangler.*` all return 404 |
| Questions | All 47 load. Each shows 4 retrieval modes with 5 passages each, 5 ordered checks, and the recorded, retrieval, benchmark and historical labels |
| Evidence inspection | Citation buttons and retrieval hits open the passage, with the quoted text highlighted. All 47 pages link only to docs.python.org, with `noopener` |
| Benchmark view | 22 expected strings found in the rendered page: the figures from the README tables, the sleep-latency note and the comparability warning |
| Layout | No horizontal overflow at 375 px or on desktop; dark mode follows the system setting |
| Keyboard | Tab reaches every control with a visible focus ring; Enter selects a question and moves focus to it |
| Network and console | Only same-origin requests (page, stylesheet, script, two JSON files); no console messages; no third-party or inference requests |

Two things in that check are not ours: Cloudflare adds `Report-To` / `NEL` response headers, and it
serves a managed `/robots.txt` with content-signal comments. Neither was uploaded from this
repository, and no analytics script is injected into the page.

Not verified: behaviour in browsers other than the Chromium-based one used for the check, and a
screen-reader pass.

## Updating
Rebuild the data with `scripts/export_site.py` (needs the corpus, index and the two retrieval
models), then upload `site/` again. Compare hashes of the deployed files with the repository
before announcing a change.
