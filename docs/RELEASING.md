# Releasing and updating OpenAuteur

See also the step-by-step [owner checklist](OWNER_TODO.md).

This is the checklist for Claude (any session, any machine) and for the owner. **Read it before changing a version, building an installer or publishing a release.** The owner works from many machines and mostly through the cloud chat, so everything below must work with only GitHub and a browser.

## Roles

| Claude does | The owner does (in the GitHub web UI) |
|---|---|
| Code, docs and version changes on a branch, tests, open a pull request | Merge the pull request |
| Explain the next click-by-click steps | Publish the Release (new tag) |
| Read Actions logs (`gh api`) and fix failures | Repo settings (About, topics, Pages) and secrets |

Claude cannot merge to `master`, create tags or releases from the chat's proxy, or change repo settings. Never ask the owner to move files between machines, Google Drive or a USB drive: the repo is the source of truth and the exe is built in the cloud.

## Version numbers (semver, still 0.x)

One number, kept equal in these places. `backend/tests/test_updates.py::test_version_has_one_source_of_truth` fails if they drift:

1. `backend/version.py` -> `APP_VERSION = "X.Y.Z"` (single source; the installer and the update check read it)
2. `desktop/package.json` -> `"version"`
3. `desktop/package-lock.json` -> the two `"version"` lines at the top (lines 3 and 9)
4. `installer/build.py` -> the `--version` example in the docstring

Rules: bug fix = patch (0.3.0 -> 0.3.1); new feature = minor (0.3.x -> 0.4.0); a breaking change to saved projects/settings = bump minor and note it. Every release must be **higher** than the previous one. Add one line to `docs/PROGRESS.md` for the bump.

Also bump when relevant: `COMFYUI_PINNED_VERSION` in `backend/version.py` (only after re-checking the bundled workflows against that ComfyUI; see `docs/COMFYUI.md`).

## The release flow

1. **Claude:** make sure the work is on a branch cut from the latest `master` (if the branch's earlier PR was merged, `git merge --ff-only origin/master` first). Run the checks: `cd backend && python -m pytest`; `cd frontend && npx tsc -b && npx vitest run && npm run build`; `cd desktop && node --test test/engine.test.js`.
2. **Claude:** bump the version (all four places), update `docs/PROGRESS.md` (and `README`/`landing/` if behaviour or screenshots changed), push the branch and open a PR. Check the PR contains every commit before telling the owner to merge (anything pushed after a merge needs a new PR).
3. **Owner:** merge the PR on GitHub.
4. **Owner:** Releases -> Draft a new release -> **Create new tag `vX.Y.Z`** (must equal `APP_VERSION`) targeting `master` -> title `OpenAuteur X.Y.Z` -> **leave pre-release unticked** (the in-app update check reads `releases/latest`, which ignores pre-releases) -> Publish. No files need attaching.
5. **GitHub Actions** (also uploads the same installer as `OpenAuteur-Setup.exe`, the fixed name the README and landing-page Download buttons link to via `releases/latest/download/`; older versioned releases stay for rollbacks) (`.github/workflows/release.yml`) builds `OpenAuteur-Setup-X.Y.Z.exe` on a Windows runner, adds a `.sha256` file and the release notes. It refuses a tag that does not match `APP_VERSION`. Takes about 10-20 minutes.
6. **Claude (when asked):** check the run with `gh api repos/labjankiness/OpenAuteur/actions/runs` and read the failing step's log with `gh api repos/labjankiness/OpenAuteur/actions/jobs/<id>/logs` if it is red.

`.github/workflows/ci.yml` runs the backend, frontend and desktop tests on every push and PR. The installer is unsigned (SmartScreen may warn); signing is in `installer/signing.py`.

## Other things that live on GitHub

- **Landing page:** `landing/` is deployed by `.github/workflows/pages.yml` when `landing/**` changes on `master` (Settings -> Pages -> Source: GitHub Actions). URL: https://labjankiness.github.io/OpenAuteur/
- **README and screenshots:** `README.md`, `docs/images/`. Real screenshots come from running the app in mock mode with Playwright; replace them with real renders when available.
- **Repo "About" box** (description, website, topics) and the social preview image (`docs/images/social.png`) are set by the owner in Settings.

## Style for talking to the owner

Brief and plain. Give numbered, click-by-click steps with the exact link, say what they should see when it worked, and ask for the red error text if something fails.


## AMD beta (pre-release, optional)

Separate installer for AMD / older GPUs (see [AMD.md](AMD.md)). It never touches the main release: its tag starts with `amd-v`, it is marked as a **pre-release** (so `releases/latest`, the README Download button and the in-app update check ignore it) and its file is `OpenAuteur-AMD-Setup-X.Y.Z.exe`.

1. The version must already be merged (same `APP_VERSION` as the main build).
2. **Owner:** Releases -> Draft a new release -> **new tag `amd-vX.Y.Z-beta.N`** (lowercase, e.g. `amd-v0.3.1-beta.1`) on `master` -> title e.g. `OpenAuteur AMD beta` -> **tick "Set as a pre-release"** -> Publish. (Or Actions -> *Release AMD beta* -> Run workflow with an existing tag.)
3. `.github/workflows/release-amd.yml` builds it (`installer/build.py --edition amd`) and attaches the exe plus its `.sha256`.

## macOS build

`.github/workflows/mac-build.yml` builds `OpenAuteur-<v>-arm64.dmg` on a GitHub Apple Silicon runner (`installer/build.py --target mac`). On a `v*` release, `release.yml` runs it after the Windows job and attaches the DMG, its `.sha256` and the fixed-name `OpenAuteur-mac.dmg` to the same release. Run it by hand (Actions -> Mac build -> Run workflow) for a test build: the DMG is then a run artifact, not a release file. Ad-hoc signed only; see [MAC.md](MAC.md).
