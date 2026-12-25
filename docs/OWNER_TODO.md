# Owner checklist

Everything only the owner can do, step by step. Click a line to open it. Claude does the code and opens pull requests; you click the GitHub and Cloudflare buttons. (See also [RELEASING.md](RELEASING.md).)

## Do now

<details open>
<summary><b>▶ Resume here next time: Mac test round 2 (updated 2026-12-25)</b></summary>

Done since the first test (all merged): Kokoro/Whisper fix, ⌘Q quit fix, 6 h clip limit, Mac memory detection (M1 Max shown as 32 GB, Mac model defaults, no false "No GPU" / "--lowvram" warnings), real progress with time left.

1. Note how the overnight render ended (finished? any error text?).
2. Run a **new Mac build**: Actions → **Mac build** → Run workflow (master). Replace the app, Open Anyway.
3. Check: Settings → Models shows "Apple M1 Max (32 GB unified memory)" and no "--lowvram" warning.
4. Make the same 10 s video. Watch the progress card ("clip 1/x · step n/m · about N min left") and note the total time.
5. Press ⌘Q: the app should ask (if there are unsaved changes) and close fully; fans should calm down.
6. Tell Claude the results and timings. Then: Mac plan step 3 (faster settings), and the 0.3.3 release ([draft](release-notes/v0.3.3-draft.md)).
</details>

<details>
<summary><b>1. Merge the open pull request(s)</b></summary>

1. GitHub -> **Pull requests**.
2. Open each open PR (for example "Add SECURITY.md") -> wait for the green checks -> **Merge pull request** -> **Confirm**.
</details>

<details>
<summary><b>2. Turn on private security reports</b></summary>

1. Repo -> **Settings** -> **Code security** (may be called "Advanced Security").
2. Find **Private vulnerability reporting** -> **Enable**.
3. Check: the repo's **Security** tab now shows **Report a vulnerability**.
</details>

<details>
<summary><b>3. Delete the stray tags</b></summary>

1. Repo -> **Code** -> the branch dropdown -> **Tags** (or open `.../tags`).
2. Delete `0.3.1` and `V0.3.1` (trash icon). **Keep** `v0.3.0` and `v0.3.1` (lowercase v).
</details>

<details>
<summary><b>4. Close the test feedback issue</b></summary>

1. **Issues** -> open "[Bug report] Hello Hello Testing 1 2" -> **Close issue** (or **Delete issue** in the sidebar).
</details>

## When you have a GPU session

<details>
<summary><b>5. Test "Set up everything" on a clean install</b></summary>

1. Download **OpenAuteur-Setup.exe** from the website (Windows warns: **More info** -> **Run anyway**).
2. Install, open the app, go to **Setup check** -> **Set up everything** -> confirm.
3. Let it finish (it shows each step). Then **Make video** with a short idea -> **Approve**.
4. Tell Claude what failed (screenshot of the red step, or `ComfyUI\comfyui.log`).
</details>

<details>
<summary><b>6. Send real renders for the website</b></summary>

1. Record the screen while making a video (Windows: **Win + G**, or any recorder), 30-60 seconds.
2. Send the file (or a few exported frames) to Claude in this chat. Claude swaps it into the website demo and README and adds a gallery.
</details>

<details>
<summary><b>Test the Mac build (M1 Max)</b></summary>

1. GitHub -> **Actions** -> **Mac build** (left list) -> **Run workflow** -> branch `master` -> **Run workflow**. About 15 minutes.
2. Open the finished run -> **Artifacts** -> download **OpenAuteur-mac** (a zip) -> unzip -> open the `.dmg`.
3. Follow [MAC.md](MAC.md): drag to Applications, then System Settings -> Privacy & Security -> **Open Anyway**.
4. Install first: `brew install ffmpeg-full python@3.12`, and Ollama.
5. In the app: Setup check -> **Set up everything** -> make a short video. Tell Claude what failed (screenshot, or **Help -> Show engine log**).
</details>

## When a new version is needed

<details>
<summary><b>7. Publish a new release (new exe)</b></summary>

1. Ask Claude: "bump to X.Y.Z". Claude opens a PR.
2. Merge that PR.
3. **Releases** -> **Draft a new release** -> **Choose a tag** -> type `vX.Y.Z` (**lowercase v**) -> **Create new tag** -> target `master`.
4. Title `OpenAuteur X.Y.Z`. Leave **pre-release** unticked. **Publish release**.
5. Wait 10-20 minutes (Actions -> **Release**). The exe appears on the release, and the website Download button serves it.
</details>

<details>
<summary><b>8. Publish the AMD beta (only after someone tests it)</b></summary>

1. Releases -> Draft a new release -> new tag `amd-vX.Y.Z-beta.1` (must match the current version) on `master`.
2. Tick **Set as a pre-release**. Publish.
3. Details: [AMD.md](AMD.md), [RELEASING.md](RELEASING.md).
</details>

## Occasionally

<details>
<summary><b>9. Feedback relay and token</b></summary>

- Website feedback arrives as GitHub issues labelled `from-website`.
- If the GitHub token for the relay expires or is revoked: GitHub -> Settings -> Developer settings -> Fine-grained tokens -> new token (this repo only, **Issues: read and write**) -> Cloudflare -> Workers & Pages -> `openauteur-feedback` -> Settings -> Variables and Secrets -> edit `GITHUB_TOKEN` (Secret) -> Deploy.
- The relay code is in `landing/feedback-worker/`.
</details>

## Optional

<details>
<summary><b>10. Code signing (removes the Windows warning)</b></summary>

Skipped for cost. If you change your mind, tell Claude. It needs a signing certificate or Azure Trusted Signing (eligibility depends on country), then GitHub secrets, then Claude wires it into the release workflow. See [DESKTOP.md](DESKTOP.md).
</details>

<details>
<summary><b>11. Your name in the licence notice</b></summary>

`NOTICE` says "The OpenAuteur contributors". Tell Claude the exact wording you want.
</details>
