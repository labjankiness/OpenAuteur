# Website feedback relay

The landing page's feedback form posts to a small Cloudflare Worker (free plan), which files a GitHub issue. The visitor never leaves the site, and no GitHub token is in the page.

Spam protection: a valid email is required (used only for that; **never put in the public issue**), a hidden honeypot field, a "filled in too fast" check, a 20-character minimum, only the website's origin is accepted, and an optional 3-per-hour-per-IP limit.

## Easiest setup: Cloudflare dashboard (no installs)

1. GitHub -> Settings -> Developer settings -> Personal access tokens -> **Fine-grained tokens** -> Generate: Repository access **Only select repositories** -> `OpenAuteur`; Permissions -> Repository -> **Issues: Read and write** (nothing else); pick an expiry; copy the token.
2. dash.cloudflare.com -> **Workers & Pages** -> **Create** -> **Start with Hello World** -> name it `openauteur-feedback` -> **Deploy**.
3. **Edit code**: select everything, paste the whole of `worker.js`, **Deploy**.
4. Worker -> **Settings** -> **Variables and Secrets** -> add: `REPO` = `labjankiness/OpenAuteur` (text), `ALLOW_ORIGIN` = `https://labjankiness.github.io` (text), `GITHUB_TOKEN` = the token (**Secret**). Deploy.
5. Copy the worker's address (`https://openauteur-feedback.<name>.workers.dev`) and send it to Claude (it is not secret).

## Alternative: command line (Wrangler)

1. Create a free Cloudflare account and install Wrangler: `npm i -g wrangler`, then `wrangler login`.
2. GitHub -> Settings -> Developer settings -> Fine-grained tokens: new token, **only this repository**, permission **Issues: Read and write**, nothing else.
3. In this folder: `wrangler deploy`, then `wrangler secret put GITHUB_TOKEN` and paste the token.
4. Copy the worker URL (`https://openauteur-feedback.<you>.workers.dev`) into `FEEDBACK_ENDPOINT` in `landing/index.html` (or tell Claude the URL) and merge.
5. Optional: add a KV namespace and uncomment `[[kv_namespaces]]` in `wrangler.toml` for the rate limit. Create the labels `from-website`, `bug`, `enhancement`, `feedback` in the repo (GitHub ignores unknown labels, but they help sorting).
