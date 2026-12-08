"""Convert an approved ``ProductionPlan`` into a ``Timeline`` (mapping documented in shared/README.md)."""

from __future__ import annotations

from models.plan import ProductionPlan
from models.settings import AppSettings
from models.presets import apply_preset
from models.timeline import CaptionStyle, Clip, ExportSettings, GpuConfig, Thumbnail, Timeline, Tracks

MUSIC_BED_DB = -18.0
SFX_DB = -6.0


def _caption_chunks(text: str, start: float, duration: float, max_words: int = 6) -> list[tuple[str, float, float]]:
    """Split narration into evenly timed caption chunks (placeholder until Whisper word timings land)."""
    words = text.split()
    if not words:
        return []
    chunks = [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]
    step = duration / len(chunks)
    return [(chunk, start + i * step, step) for i, chunk in enumerate(chunks)]


def plan_to_timeline(
    plan: ProductionPlan,
    settings: AppSettings | None = None,
    export_settings: ExportSettings | None = None,
    caption_style: CaptionStyle | None = None,
) -> Timeline:
    """Build the timeline; the plan's platform preset sets export settings unless the caller passes its own."""
    settings = settings or AppSettings()
    tracks = Tracks()
    cursor = 0.0
    for scene in sorted(plan.scenes, key=lambda s: s.order):
        sid = scene.id
        tracks.video_main.append(
            Clip(
                id=f"vid_{sid}",
                type="ai_video",
                start_sec=round(cursor, 3),
                duration_sec=scene.duration_sec,
                prompt=f"{scene.visual_prompt.rstrip().rstrip('.')}. Camera: {scene.camera}" if scene.camera else scene.visual_prompt,
                requires_3d=scene.requires_3d,
                requires_sim=scene.requires_sim,
                transition_in="none" if cursor == 0 else "crossfade",
            )
        )
        if scene.narration.strip():
            tracks.voiceover.append(
                Clip(
                    id=f"vo_{sid}",
                    type="tts",
                    start_sec=round(cursor, 3),
                    duration_sec=scene.duration_sec,
                    text=scene.narration.strip(),
                    prompt=plan.audio.voice,
                )
            )
            if plan.audio.generate_captions:
                for n, (chunk, start, dur) in enumerate(_caption_chunks(scene.narration, cursor, scene.duration_sec)):
                    tracks.overlay_text.append(
                        Clip(
                            id=f"cap_{sid}_{n:02d}",
                            type="caption",
                            start_sec=round(start, 3),
                            duration_sec=round(dur, 3),
                            text=chunk,
                            status="planned",
                            transform={"x": 0, "y": 0, "scale": 1.0, "rotation": 0},
                        )
                    )
        if scene.on_screen_text:
            tracks.overlay_text.append(
                Clip(
                    id=f"txt_{sid}",
                    type="text",
                    start_sec=round(cursor, 3),
                    duration_sec=scene.duration_sec,
                    text=scene.on_screen_text,
                    status="ready",
                )
            )
        # A scene's effects play one after another: stacked full-length clips hide each other on the
        # track, and shorter clips generate faster (AudioGen time grows with length).
        slot = scene.duration_sec / max(len(scene.sfx), 1)
        for n, effect in enumerate(scene.sfx):
            tracks.sfx.append(
                Clip(
                    id=f"sfx_{sid}_{n:02d}",
                    type="sfx",
                    start_sec=round(cursor + n * slot, 3),
                    duration_sec=round(slot, 3),
                    prompt=effect,
                    volume_db=SFX_DB,
                )
            )
        cursor += scene.duration_sec

    if plan.audio.music_prompt.strip() and cursor > 0:
        tracks.music.append(
            Clip(
                id="music_bed",
                type="music",
                start_sec=0.0,
                duration_sec=round(cursor, 3),
                prompt=plan.audio.music_prompt,
                volume_db=MUSIC_BED_DB,
            )
        )
    tracks.overlay_text.sort(key=lambda c: c.start_sec)

    timeline = Timeline(
        project_id=plan.project_id,
        title=plan.title,
        aspect_ratio=plan.aspect_ratio,
        gpu_config=GpuConfig(
            mode=settings.gpu_mode,
            primary_visual_device=settings.primary_visual_device,
            secondary_audio_llm_device=settings.secondary_audio_llm_device,
        ),
        tracks=tracks,
        thumbnail=Thumbnail(prompt=plan.thumbnail.prompt),
    )
    apply_preset(timeline, plan.platform_preset)
    timeline.aspect_ratio = plan.aspect_ratio  # the plan's frame wins over the preset's
    if cursor > 0:
        timeline.target_duration_sec = round(cursor, 3)
    if export_settings is not None:
        timeline.export_settings = export_settings
    if caption_style is not None:
        timeline.caption_style = caption_style
    return timeline
