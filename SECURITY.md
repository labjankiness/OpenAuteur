# Security Policy

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Report it privately: open the repository's **Security** tab, click **Report a vulnerability**, and describe what you found (steps to reproduce, the version, and what an attacker could do). Only the maintainer can see the report.

If that button is missing, open a normal issue that says only "I have a security report, please enable private reporting", with no details, and the maintainer will set up a private channel.

This is a small open-source project run by one maintainer, so replies are best effort. Please give a reasonable time to fix a problem before you disclose it publicly.

## Supported versions

Only the **latest release** gets security fixes. Update from the [Releases](https://github.com/labjankiness/OpenAuteur/releases) page.

## What counts

Things we care about most:

- Anything that lets a web page, another local app or another machine on the network control the backend (`127.0.0.1:8000`) or run code through it.
- Reading or writing files outside the project and models folders (path traversal, unsafe archive extraction).
- API keys or tokens leaking: keys belong only in the OS keychain, never in `settings.json`, logs, errors or git.
- Bypassing the human-in-the-loop approval gate so something renders without `POST /api/plan/approve`.
- Tampered downloads: model and installer downloads should be checked (SHA-256 where published).

## Good to know

- OpenAuteur runs locally. ComfyUI is started on `127.0.0.1` only and hidden from the network.
- The Windows installer is not code-signed yet, so Windows SmartScreen warns about it. Releases list a SHA-256 checksum you can compare against.
- Downloads of models, ComfyUI and packages only start after you confirm them in the app.
- AI models you download are third-party software with their own licences; report problems with them to their authors.
