# LAMP54 PAGES CI/CD P4

Date: 2026-12-28. Budget $0. Production HOLD. Authority NONE.
No merge, no Pages deploy, no repository visibility change, no `pai login`, no `pai env submit`, and no official hackathon submission without explicit NEURO approval.

This receipt records the P4 GitHub Pages CI/CD architecture added on top of `main` `4ec3361c5ae63b599b3317d385227c891a1c120c`. The original P4 commits left existing showcase, receipt, qualification, preview, and room-build files unchanged. A later owner commit on this branch, `93d5d4c`, updated `index.html` for the cards-only fallback.

## Architecture mapped to QUALIFICATION.md

`QUALIFICATION.md` already defines the release meanings used here:

- **MEOEQ**: keep the cheaper honest path. The showcase stays a static `index.html` shell with no CDN, no paid browser service, and a gzip budget check. CI uses official GitHub Actions and Python stdlib plus the runner's Chrome, not a third-party browser cloud.
- **STRATA54**: layered gates, each one narrower than a full deploy. Checksums, static assets, secrets, and browser regression run before any artifact is built. Deploy jobs stay behind a second NEURO string gate.
- **FORCEFIELD54**: default-deny. The caller workflow starts at `permissions: {}`. Pull-request runs receive only `contents: read`. Pages write and OIDC token write exist only on the manual-deploy caller. Nested deploy jobs inherit the caller grant: GitHub startup-fails if a reusable job requests `pages: write` while the PR caller only has `contents: read`. Checkouts use `persist-credentials: false`. `${{ inputs.* }}` values are passed through `env:` and never interpolated into `run:` shells.
- **VERITY**: this file is the P4 evidence receipt. Local command output is recorded below. Unverified items stay labeled UNVERIFIED.

## Workflows

| File | Role |
|---|---|
| `.github/workflows/agentropolis-pages-reusable.yml` | `workflow_call` reusable pipeline |
| `.github/workflows/lamp54-pages.yml` | Repository caller: PR validation, optional manual deploy |

Caller triggers:

- `pull_request` targeting `main`: validation only
- `workflow_dispatch` with `deploy` (boolean, default false) and `neuro_authorization` (string, default empty)
- No `push` trigger

Caller jobs:

- `validate`: runs on `pull_request` and `workflow_dispatch` with `permissions: contents: read` and `deploy_requested: false`
- `manual-deploy`: runs only when `workflow_dispatch` and `deploy == true` and `neuro_authorization == 'NEURO-APPROVED-DEPLOY'`, with `contents: read`, `pages: write`, `id-token: write`

Concurrency: `lamp54-pages-${{ github.event_name == 'workflow_dispatch' && inputs.deploy && 'deploy' || github.ref }}`, `cancel-in-progress: false`.

Reusable jobs (STRATA54):

1. `checksum-integrity` — `contents: read` — `scripts/verify_repo_checksums.py`
2. `static-asset-validation` — `contents: read` — `scripts/validate_static_assets.py`
3. `secret-detection` — `contents: read` — `scripts/scan_secrets.py`
4. `browser-regression` — needs static assets — `scripts/browser_regression.py`
5. `build-pages-artifact` — needs all four validation jobs — stages the allowlist into `_site`, then configure/upload Pages artifact. Inherits caller permissions so PR validation never requests Pages write.
6. `deploy-pages` — needs the artifact job — `actions/deploy-pages`. Inherits caller permissions for the same reason.

Jobs 5 and 6 run only when `deploy_requested == true` and `neuro_deploy_authorization == 'NEURO-APPROVED-DEPLOY'`.

Allowlist default: `index.html,.nojekyll,BUILD-RECEIPT.md,DESIGN.md,EVIDENCE.md,QUALIFICATION.md,SHA256SUMS.txt,previews`. The staged site never includes `.git`, `.github`, `scripts`, `rooms`, or `tools`.

## Pinned official GitHub Actions

Every `uses:` line for an official action is pinned to a 40-character commit SHA. Floating tags are not used.

| Action | Tag | Commit SHA |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-python` | v7.1.0 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |
| `actions/configure-pages` | v6.0.0 | `45bfe0192ca1faeb007ade9deae92b16b8254a0d` |
| `actions/upload-pages-artifact` | v5.0.1 | `184611a949513b20f61dfa428290541c8711cfdf` |
| `actions/deploy-pages` | v5.0.1 | `368f82528645a54fb793d4d04e342629a3f51346` |

`actions/configure-pages` keeps `enablement` at its default `false`, so the workflow does not turn Pages on.

## Verification scripts

| Script | What it proves |
|---|---|
| `scripts/verify_repo_checksums.py` | Git-tracked `SHA256SUMS.txt` rows match; four `rooms/*/main.py` files are present and locked to the known SHA-256 values; `py_compile` passes on the four room builds and `tools/check_margaret_replays.py`; the 9 local-only untracked manifest rows are logged and do not fail the repo check when absent |
| `scripts/validate_static_assets.py` | Required showcase files exist; four preview PNGs have valid headers and are non-empty; `index.html` has zero external `http://` / `https://` loads; HERMES CITY tokens, ENTITY54 gate, and honest local-practice / UNKNOWN official-score labels are present; gzip(`index.html`) stays within the 8192-byte MEOEQ shell budget |
| `scripts/scan_secrets.py` | Fail-closed repo scan for `.env` files, private keys, named model keys with assigned values, GitHub/Stripe/AWS tokens, `?k=` access keys, and quoted password/secret assignments |
| `scripts/browser_regression.py` | Local `127.0.0.1` server, desktop `1280x800` and phone `390x844`, ENTITY54 gate first, PRESENT SLIP receipt, four room cards, four preview images, FRONT / ORBIT / CARDS-ONLY, zero console errors, zero uncaught page errors, zero failed local requests, zero external network requests. Driver: stdlib Chrome DevTools Protocol, with Playwright only if Chrome is absent and Playwright is already installed |

## `$0` hosting eligibility verdict

Verified 2026-12-28 against live GitHub repository metadata and current GitHub Docs.

- Repository `AGENTROPOLIS-CITY-OF-AGENTS/AGENTROPOLIS-LAMP54` is `private: true` and `has_pages: true`.
- GitHub Pages docs: Pages is available in public repositories with GitHub Free and GitHub Free for organizations, and in public and private repositories with GitHub Pro, GitHub Team, GitHub Enterprise Cloud, and GitHub Enterprise Server.
- GitHub Actions billing docs: standard GitHub-hosted runners are free in public repositories. Private-repository standard-runner usage draws from monthly included compute: `$12` USD on Free / Free for organizations, `$18` USD on Pro / Team. The same docs also list standard runners as free for GitHub Pages jobs; PR validation jobs on this private repository still draw from included compute.
- Organization billing plan: **UNVERIFIED**.

**Verdict: strict `$0` hosting is NOT YET VERIFIED while `AGENTROPOLIS-LAMP54` remains private.** Changing visibility to public, or confirming an existing paid plan that covers private Pages, requires an explicit NEURO decision. This P4 package does not change visibility, does not deploy, and does not enable Pages.

## Local verification (this VM, 2026-12-28)

Commands were run from the repository root on `cursor/lamp54-pages-ci-cd-p4-e599` before the draft PR.

### YAML syntax and pin check

`yaml.safe_load` parsed both workflow files. Every official `uses:` line matched the verified 40-character SHA list. Caller `uses:` lines point at the local reusable workflow. Result: **PASS**.

Pinned `uses:` count in the reusable workflow: 13 official action steps, all SHA-pinned.

### `python3 scripts/verify_repo_checksums.py --manifest SHA256SUMS.txt`

- Exit code: 0
- Tracked manifest hashes verified: 6
- Room locks verified: 4
- Local-only untracked manifest entries logged: 9
- `py_compile` targets: 5
- Result: **PASS**

### `python3 scripts/validate_static_assets.py`

- Exit code: 0
- Checks: 23
- Failures: 0
- `index.html` raw 8028 bytes, gzip 3680 bytes, budget 8192
- Result: **PASS**

### `python3 scripts/scan_secrets.py`

- Exit code: 0
- Text files scanned: 20 (includes this P4 receipt)
- `.env` files found: 0
- Findings: 0
- Result: **PASS**

### `python3 scripts/browser_regression.py`

- Exit code: 0
- Driver: Chrome CDP (`Chrome/157.0.8103.50`)
- Viewports: 2 (desktop 1280x800, phone 390x844)
- Failures: 0
- Result: **PASS**

Desktop and phone both showed the ENTITY54 gate first, kept `#app` hidden until PRESENT SLIP, displayed the receipt, revealed `#app`, loaded all 4 room cards and all 4 preview images, accepted FRONT / ORBIT / CARDS-ONLY, and reported zero console errors, zero uncaught page errors, zero failed local requests, and zero external network requests. After owner commit `93d5d4c`, the receipt text is `LOCAL PREVIEW - NO AUTHORITY` and the fallback button label is `CARDS-ONLY`.

## Preservation

P4 adds files only:

- `.github/workflows/agentropolis-pages-reusable.yml`
- `.github/workflows/lamp54-pages.yml`
- `scripts/verify_repo_checksums.py`
- `scripts/validate_static_assets.py`
- `scripts/scan_secrets.py`
- `scripts/browser_regression.py`
- `docs/LAMP54-PAGES-CI-CD-P4.md`

The original P4 commits left these paths untouched: the four `rooms/*/main.py` builds, `tools/check_margaret_replays.py`, `SHA256SUMS.txt`, `BUILD-RECEIPT.md`, `DESIGN.md`, `EVIDENCE.md`, `QUALIFICATION.md`, `index.html`, `.nojekyll`, `README.md`, and all four `previews/*.png`. Owner commit `93d5d4c` later modified `index.html` on this branch.

## CI note after first draft push

The first pull-request run of `LAMP54 Pages` concluded `startup_failure` with zero jobs. Cause: the reusable deploy jobs requested `pages: write` and `id-token: write`, but the PR `validate` caller grants only `contents: read`. GitHub rejects that nested elevation before any job starts. The follow-up commit makes deploy jobs inherit the caller grant so PR validation stays read-only and manual deploy can still publish.

## PRODUCTION HOLD

This package is a draft CI/CD proposal. It does not merge, does not deploy GitHub Pages, does not change repository visibility, and does not submit the hackathon entry. Official scores remain UNKNOWN. NEURO approval is required before merge, deploy, visibility change, `pai login`, or `pai env submit`.
