# Hands-on test, 2026-12-08 ~20:45 (running app = `master`, without B5/A6)

State left behind: mock mode is now OFF and `audiocraft_python` set (main checkout `backend/settings.json`, which did
not exist before; delete it to restore defaults). Apple Falling 7-scene mock project saved (`proj_lo7gjt`).
Real 1-scene render `job_ffdf6985` started 20:49. Check `GET http://127.0.0.1:8000/api/jobs/job_ffdf6985`.

Worked: Save, MP4 export of the mock project, Ollama 1-scene plan (< 2 min), approve starts rendering.

To fix (not started):
1. "Download MP4" link of the previous project stays after **New** (points at the old project's export).
2. **New** keeps the old Showrunner chat and render progress card.
3. The planner wrote 8 SFX for one 4 s scene; at ~200 s per SFX clip on CPU that is ~27 min. Cap SFX per scene
   (`api/showrunner.py` prompt/schema + `normalize_plan`).
4. The Length input is squeezed to a sliver in the narrow left panel.
5. "1 scenes" should read "1 scene".
6. Mock renders are colour bars with nothing saying they are placeholders.
