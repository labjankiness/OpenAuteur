# Terminal installs (Homebrew and winget)

Status: **prepared, not live yet.** Owner steps below make them work.

| | Command for users | Gets |
|---|---|---|
| macOS (Apple Silicon) | `brew install --cask labjankiness/openauteur/openauteur` | the newest release's `OpenAuteur-mac.dmg` (first one: 0.3.3) |
| Windows | `winget install OpenAuteur.OpenAuteur` | the newest accepted `OpenAuteur-Setup-<v>.exe` |

Both fetch the newest **release** (tested builds), not unreleased code on master.

## Homebrew (one-time owner setup)

1. Create a **public** repo named exactly `homebrew-openauteur` under `labjankiness`.
2. Add `Casks/openauteur.rb` from `packaging/homebrew/Casks/openauteur.rb` (Claude can push it once the repo exists and is added to the session).
3. Works once a release has `OpenAuteur-mac.dmg` (0.3.3 onwards). The cask uses `releases/latest`, so it never needs editing per release. Users update with `brew upgrade --cask --greedy openauteur`, or through the app's own update notice.

## winget (one-time owner setup)

1. **First version, by hand.** Microsoft reviews it (a few days). On a Windows PC:
   `winget install wingetcreate`, then
   `wingetcreate submit --token <your token> packaging\winget\manifests\o\OpenAuteur\OpenAuteur\0.3.2`
   (or open a PR to microsoft/winget-pkgs with those three files). The token is a GitHub classic token with `public_repo`; paste it only into your own terminal.
2. **Later versions, automatic.** Fork `microsoft/winget-pkgs` to your account, then add the same kind of token as repository secret **`WINGET_TOKEN`** (Settings → Secrets and variables → Actions). The `winget` job in `release.yml` then sends each new release to winget. Without the secret it is skipped.

Unsigned installers are accepted by winget but may get extra review or SmartScreen warnings for users.
