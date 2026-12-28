# Babelio metadata plugin for Calibre

A [Calibre](https://calibre-ebook.com/) metadata source plugin that fetches book metadata and
covers from [Babelio](https://www.babelio.com/), the French book community site. It imports title,
authors, ISBN, publisher, publication date, rating, series, tags, and comments, and downloads
covers. The UI is available in English and French.

It stores a `babelio_id` identifier in the same format as the older, unmaintained
[`lrpirlet/cal-babelio_db`](https://github.com/lrpirlet/cal-babelio_db) plugin, so libraries already
populated by that plugin keep working.

## How it works: the `jstsToken` cookie

Babelio challenges some visitors with a security check (a slider to drag). Until it is passed, every
request gets **HTTP 403**. A browser that passes it receives a **`jstsToken`** cookie, and the plugin
can use a copy of that cookie.

The token is **optional**: try the plugin without it first, using **Test connection** in the
settings. If Babelio blocks the plugin, copy a token from your browser.

### Where to get the token

1. Open https://www.babelio.com/ in your browser and complete the security check.
2. Open the developer tools (F12) → **Application** (Chrome/Edge) or **Storage** (Firefox) →
   **Cookies** → `https://www.babelio.com`.
3. Copy the **value** of the cookie named **`jstsToken`**.

The cookie is `HttpOnly`, so it is **not** readable from the JavaScript console; you must copy it
from the Cookies panel. It is also `Secure` (HTTPS only) and host-only to `www.babelio.com`.

### No security check in your browser?

Babelio can let your browser through while blocking the plugin on the same connection. There is then
no `jstsToken` row to copy. Opening Babelio with the plugin's User-Agent may trigger the check. This
isn't guaranteed to work. In Chrome or Edge:

1. Open a private window, then the developer tools (F12) → **⋮** → **More tools** → **Network
   conditions**.
2. Under **User agent**, untick **Use browser default** and paste the User-Agent shown in the
   plugin settings.
3. Keep the developer tools open, load https://www.babelio.com/, complete the check and copy the
   token as above.

### Lifetime and expiry

A pasted token is usable for **about three weeks** (≈ 21 days), though Babelio may invalidate it
sooner after an IP change or abuse. When Babelio blocks a request, identify returns a translated
message saying whether a token is missing or was rejected, and pointing at *Preferences → Metadata
download → Babelio → Configure*. Copy a fresh token from your browser and paste it there.

## Requirements

- Calibre 6.0 or newer.

## Install

- **From a release:** download `babelio.zip` from the
  [Releases](../../releases) page, then in Calibre go to *Preferences → Plugins → Load plugin from
  file* and select the ZIP.
- **From source (development):** `calibre-customize -b src/calibre_babelio/`.

After installing, open *Preferences → Metadata download* and make sure **Babelio** is enabled.

## Configuration

Open *Preferences → Metadata download → Babelio → Configure*:

- **jstsToken**: the cookie value described above (optional; leave blank unless Babelio blocks you).
- **User-Agent**: optional; defaults to a recent Chrome string. Kept as a safety lever in case
  Babelio later binds the token to a User-Agent.
- **Min request interval**: minimum seconds between requests (default 1.2). Each pause is randomly
  extended, up to twice this value. Keep this reasonable.
- **Test connection**: does one live request and reports whether Babelio accepts it.
- **Metadata to import**: toggles for comments, publication date, publisher, rating, series, tags.
- **Max results**, **Allow covers**, **Verbosity**.
- **Tag relevance thresholds**: minimum Babelio relevance for genre / theme / place / period tags.

## Responsible use

Babelio reserves text-and-data-mining rights on its content. Use this plugin for your own personal
library, not for bulk harvesting:

- Keep the request interval at **1.2 s or higher**.
- Keep **Max results** low.
- The plugin trips a **~23 h circuit breaker** after repeated HTTP 403 blocks and refuses further
  requests during that window or until Calibre restarts, to avoid getting your IP banned. A
  successful **Test connection** lifts it early.

## Development

This repository is a development/CI project; the runtime plugin uses only Calibre-bundled libraries.
[`uv`](https://docs.astral.sh/uv/) manages the dev environment.

```sh
uv sync                              # set up the dev environment
uv run ruff check                    # lint
uv run ruff format                   # format (CI runs `ruff format --check`)
uv run mypy                          # type-check
uv run pytest                        # unit tests (no network, no Calibre)
uv run python scripts/build.py       # build dist/babelio.zip
```

The live integration test is opt-in and gated on a real cookie:

```sh
BABELIO_COOKIE=<fresh token> uv run pytest tests/test_integration.py --no-cov
```

`--no-cov` is required because the coverage gate requires 100% over every module testable
off-Calibre, which the network-driven test does not reach on its own. You can optionally set
`BABELIO_UA` to override the User-Agent.

The HTML fixtures in `tests/fixtures/` are real Babelio pages. When Babelio changes its markup,
re-download them with a fresh token (all-or-nothing: nothing is written if any page fails):

```sh
BABELIO_COOKIE=<fresh token> uv run python scripts/refresh_fixtures.py
uv run python scripts/refresh_fixtures.py --token <fresh token> --out /tmp/fixtures  # diff first
uv run python scripts/refresh_fixtures.py --only book_chattam.html search_by_isbn.html
```

The same suite can be run in CI via the **Live integration** workflow (manual `workflow_dispatch`
only). It reads the `jstsToken` from a `BABELIO_COOKIE` **repository secret** (*Settings → Secrets
and variables → Actions*), never from a workflow input, so the token is never exposed in the public
Actions UI. Refresh the secret when the token expires (~3 weeks). The optional `user_agent` input
overrides the User-Agent for the run.

### Releasing

Versioning and the changelog are managed with [changesets](https://github.com/changesets/changesets).
When you make a user-facing change, add a changeset describing it:

```sh
pnpm changeset                       # pick the bump level, write a summary
```

Commit the generated `.changeset/*.md` file alongside your change. On merge to `main`, CI keeps a
**Version Packages** PR open that batches all pending changesets, bumps the version (in
`package.json`, `pyproject.toml`, and the plugin's `version` tuple), and regenerates `CHANGELOG.md`.
Release when ready by merging that PR **through the GitHub UI** (so the merge commit is signed, as
the `main` ruleset requires); that builds `dist/babelio.zip` and cuts the GitHub Release.

## License

[MIT](LICENSE.md) © 2026 Xavier Balloy.
