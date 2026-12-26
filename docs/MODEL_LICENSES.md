# Model licences: can I monetise my videos?

OpenAuteur itself is Apache 2.0. **The AI models you download are not**: each has its own licence, and some forbid commercial use or limit where and by whom they can be used. The app's model pickers show each model's licence (`shared/model_catalog.json`, field `license.commercial`: `yes`, `limited` or `no`).

Last checked: 2026-12-24. Licences change, so read the linked licence before you rely on it. This page is a summary, not legal advice.

## Video models

| Model | Licence | Monetised videos? | Notes |
|---|---|---|---|
| **Wan 2.2** (TI2V 5B, T2V/I2V A14B), in the app | Apache 2.0 | ✅ Yes | The safest choice for commercial work. [Licence](https://github.com/Wan-Video/Wan2.2/blob/main/LICENSE.txt) |
| **Wan 2.1** (1.3B, 14B), in the app | Apache 2.0 | ✅ Yes | Without the CausVid LoRA (below). |
| **lightx2v step-distill LoRA** (speeds up the 14B models), in the app | Apache 2.0 | ✅ Yes | [Model page](https://huggingface.co/lightx2v/Wan2.1-T2V-14B-StepDistill-CfgDistill) |
| **CausVid LoRA** (the "fast" preset / "Also download CausVid" checkbox) | CC BY-NC-SA 4.0 | ❌ No | Non-commercial only. Leave the box unticked and use the *quality* preset for monetised videos. [Licence](https://github.com/tianweiy/CausVid/blob/main/LICENSE.md) |
| **LTX-Video / LTX-2** (Lightricks), in the app | LTX Open Weights Licence | ⚠️ Limited | Free, including commercial use, for entities under **US$10M annual revenue**; above that a paid licence. Not allowed in a product that competes with Lightricks. [Licence](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x) |
| **HunyuanVideo 1.5** (Tencent), not in the app | Tencent Hunyuan Community Licence | ⚠️ Limited | Commercial use allowed, but **not in the EU, the UK or South Korea** (outputs included); services above 100M monthly active users need Tencent's permission. [Summary](https://deepwiki.com/Tencent/HunyuanVideo/5-license-and-legal) |
| **Mochi 1** (Genmo), not in the app | Apache 2.0 | ✅ Yes | Needs a very large GPU (H100 class). [Model page](https://huggingface.co/genmo/mochi-1-preview) |
| **CogVideoX-5B** (Zhipu/THUDM), not in the app | CogVideoX Licence | ⚠️ Limited | Free commercial use after registering, up to 1M visits a month. CogVideoX-2B and 1.5-5B are Apache 2.0. [Licence](https://huggingface.co/vdo/CogVideoX-5b/blob/main/LICENSE) |

## Image models (in the app)

| Model | Licence | Monetised? | Notes |
|---|---|---|---|
| **Flux.1 Schnell** | Apache 2.0 | ✅ Yes | |
| **SDXL-Lightning** | CreativeML OpenRAIL++-M | ✅ Yes | Use-based restrictions (no harmful uses). |
| **SDXL-Turbo** | Stability AI Community Licence | ⚠️ Limited | Free under US$1M annual revenue. |
| **Flux.1 Dev** | FLUX.1 [dev] Non-Commercial | ❌ Weights non-commercial | The licence lets you use outputs commercially; read it first. |

## Quick rule for monetised videos

Use **Wan 2.2** (or Wan 2.1 / Flux Schnell for images), keep the **CausVid** box unticked, and use the *quality* video preset. From 0.3.5 **Quality is the default** (Settings → Models → Video speed); ticking CausVid switches to Fast, which is not for monetised videos. Check the licence of any model you add yourself.

Only Wan and LTX were checked against their licence files; the others are from their model pages and licence summaries.
