# AMD beta (experimental)

A separate installer for **AMD and older GPUs on Windows** (for example an RX 580), published as a GitHub **pre-release** named like `amd-v0.3.1-beta.1`. The main download is unchanged and stays the recommended build for NVIDIA.

| | Main build | AMD beta |
|---|---|---|
| GPU | NVIDIA (CUDA) | any DirectX 12 GPU, via DirectML |
| ComfyUI start flags | VRAM tier flags | `--directml --lowvram` |
| Starter pack | Wan 2.1 video + voice + chat | SDXL Lightning image model + voice + chat (no video) |
| Speed | seconds per image | **minutes per image** |
| Install folder | `...\Programs\OpenAuteur` | `...\Programs\OpenAuteur-AMD` (can sit next to the main build) |

**Status: untested on real hardware.** It was written from the code and docs, not run on an AMD card. Expect rough edges; please report what breaks (installer log, `ComfyUI\comfyui.log`, the Setup check screen).

How it works: the AMD installer writes `edition.txt` (`amd`) next to the exe; the desktop app passes it to the engine as `OPENAUTEUR_EDITION=amd`. In that edition the PyTorch index `directml` is picked automatically on Windows with an AMD GPU (`torch-directml`, which pins torch 2.4.1), ComfyUI starts with `--directml`, and the starter pack offers an image model instead of a video model. The `directml` index can also be chosen by hand in the main build's ComfyUI/voice-package install pickers. Override ComfyUI flags with `OPENAUTEUR_COMFYUI_FLAGS`.

Known limits: video generation (Wan/LTX) is not practical on cards of this class; torch 2.4.1 is old, so a newer ComfyUI may need a newer pin; FP16 can misbehave on very old GPUs (try `OPENAUTEUR_COMFYUI_FLAGS="--directml --lowvram --force-fp32"`).

Releasing it: see "AMD beta" in [RELEASING.md](RELEASING.md).
