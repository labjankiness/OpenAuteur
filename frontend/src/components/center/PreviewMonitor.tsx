import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type RefObject } from 'react';
import { mediaUrl } from '../../lib/api';
import {
  clipsAt,
  crossfadeHeldClips,
  dbToGain,
  findClip,
  formatTimecode,
  isTrackActive,
  timelineDuration,
  transformAt,
  transitionProgress,
} from '../../lib/timelineOps';
import { useTimelineStore } from '../../store/timelineStore';
import {
  ASPECT_RATIOS,
  AUDIO_TRACKS,
  OUTPUT_RESOLUTION,
  VISUAL_TRACKS,
  type CaptionStyle,
  type Clip,
  type TrackName,
  type Transform,
} from '../../types/timeline';
import { Button, NumberInput, ToggleButton } from '../ui';

/** Fit a box of the given aspect inside the container. */
function useFittedStage(aspect: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => {
      const { clientWidth: w, clientHeight: h } = el;
      const width = Math.min(w, h * aspect);
      setSize({ width, height: width / aspect });
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [aspect]);
  return { ref, ...size };
}

/**
 * Keep an <audio>/<video> element in sync with the playhead, play state, mute/solo and clip gain.
 * `heldAt` freezes the element on that clip-local time (a crossfade's held last frame).
 */
function useMediaSync(ref: RefObject<HTMLMediaElement | null>, clip: Clip, track: TrackName, heldAt?: number) {
  const playhead = useTimelineStore((s) => s.playhead);
  const isPlaying = useTimelineStore((s) => s.isPlaying && heldAt === undefined);
  const muted = useTimelineStore((s) => heldAt !== undefined || !isTrackActive(s.timeline, track));
  const local = heldAt ?? playhead - clip.start_sec;
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const desired = clip.source_in_sec + local;
    // While playing, only seek on drift so playback isn't interrupted every frame; while paused
    // (scrubbing, frame stepping), land on the exact frame.
    if (Math.abs(el.currentTime - desired) > (isPlaying ? 0.25 : 0.01)) el.currentTime = desired;
    el.muted = muted;
    el.volume = Math.min(1, dbToGain(clip.volume_db));
    if (isPlaying && el.paused) void el.play().catch(() => undefined);
    if (!isPlaying && !el.paused) el.pause();
  }, [ref, local, isPlaying, muted, clip.source_in_sec, clip.volume_db]);
}

function AudioLayer({ clip, track }: { clip: Clip; track: TrackName }) {
  const ref = useRef<HTMLAudioElement>(null);
  useMediaSync(ref, clip, track);
  const url = mediaUrl(clip.source_path);
  return url ? <audio ref={ref} src={url} preload="auto" /> : null;
}

/** Plays every audio-track clip under the playhead (voiceover, SFX, music). */
function AudioEngine() {
  const timeline = useTimelineStore((s) => s.timeline);
  const playhead = useTimelineStore((s) => s.playhead);
  return (
    <>
      {AUDIO_TRACKS.flatMap((track) =>
        clipsAt(timeline, track, playhead)
          .filter((clip) => clip.source_path)
          .map((clip) => <AudioLayer key={clip.id} clip={clip} track={track} />),
      )}
    </>
  );
}

/**
 * One visual clip. `held` renders the clip frozen on its last frame (the outgoing side of a
 * crossfade). `transition_in` is previewed over its transition_duration_sec (capped at the clip length) like the FFmpeg export:
 * crossfade = alpha fade-in over the held clip, fade_black / dip_white = colour fade, wipe_left =
 * reveal from the right edge.
 */
/** Mirrors the exporter's `bold_centered` captions: centre x, usable width, bottom of the text block (fractions). */
const BOLD_CAPTION = { vertical: { cx: 0.45, w: 0.72, bottom: 0.7 }, other: { cx: 0.5, w: 0.8, bottom: 0.86 } };

function VisualLayer({
  clip,
  track,
  pxPerUnit,
  fps,
  held = false,
  captionStyle = 'standard',
  vertical = false,
}: {
  clip: Clip;
  track: TrackName;
  pxPerUnit: number;
  fps: number;
  held?: boolean;
  captionStyle?: CaptionStyle;
  vertical?: boolean;
}) {
  const playhead = useTimelineStore((s) => s.playhead);
  const videoRef = useRef<HTMLVideoElement>(null);
  const heldAt = held ? Math.max(0, clip.duration_sec - 1 / fps) : undefined;
  useMediaSync(videoRef, clip, track, heldAt);
  const local = heldAt ?? playhead - clip.start_sec;
  const t = transformAt(clip, local);
  const url = mediaUrl(clip.source_path);
  const isVideo = url && (clip.type === 'media_video' || clip.type === 'ai_video');
  // The export scales AI clips to cover the frame (crop) and fits imported media inside it.
  const fit = clip.type === 'ai_video' || clip.type === 'ai_image' ? 'object-cover' : 'object-contain';

  const progress = held ? null : transitionProgress(clip, local);
  const style: CSSProperties = {
    transform: `translate(${t.x * pxPerUnit}px, ${t.y * pxPerUnit}px) scale(${t.scale}) rotate(${t.rotation}deg)`,
  };
  let colourFade: string | null = null;
  const isText = clip.type === 'text' || clip.type === 'caption';
  if (progress !== null) {
    // Titles have no frame of their own to colour-fade or wipe, so every transition is a fade-in.
    if (isText || clip.transition_in === 'crossfade') style.opacity = progress;
    else if (clip.transition_in === 'wipe_left') style.clipPath = `inset(0 0 0 ${(1 - progress) * 100}%)`;
    else if (clip.transition_in === 'fade_black') colourFade = 'black';
    else if (clip.transition_in === 'dip_white') colourFade = 'white';
  }
  const fadeOverlay = colourFade && progress !== null && (
    <div className="absolute inset-0" style={{ background: colourFade, opacity: 1 - progress }} />
  );

  if (clip.type === 'caption' && captionStyle === 'bold_centered') {
    const zone = vertical ? BOLD_CAPTION.vertical : BOLD_CAPTION.other;
    const outline = Math.max(1, 6 * pxPerUnit);
    return (
      <div className="pointer-events-none absolute inset-0" style={style}>
        <span
          data-testid="bold-caption"
          className="absolute text-center font-extrabold leading-[1.3] text-white"
          style={{
            left: `${zone.cx * 100}%`,
            bottom: `${(1 - zone.bottom) * 100}%`,
            width: `${zone.w * 100}%`,
            transform: 'translateX(-50%)',
            fontSize: Math.max(10, 81 * pxPerUnit),
            WebkitTextStroke: `${outline}px black`,
            paintOrder: 'stroke fill',
          }}
        >
          {clip.text}
        </span>
      </div>
    );
  }
  if (isText) {
    return (
      <div className="pointer-events-none absolute inset-0 flex items-end justify-center" style={style}>
        <span
          className="mb-[8%] rounded bg-black/55 px-2 py-1 text-center font-semibold text-white"
          style={{ fontSize: Math.max(10, 56 * pxPerUnit) }}
        >
          {clip.text}
        </span>
      </div>
    );
  }
  return (
    <div className="pointer-events-none absolute inset-0 flex items-center justify-center" style={style}>
      {isVideo ? (
        <video ref={videoRef} src={url ?? undefined} className={`h-full w-full ${fit}`} playsInline preload="auto" />
      ) : url ? (
        <img src={url} alt="" className={`h-full w-full ${fit}`} />
      ) : (
        <div className="flex h-full w-full flex-col items-center justify-center gap-1 bg-gradient-to-br from-zinc-800 to-zinc-900 p-4 text-center">
          <span className="text-[10px] uppercase tracking-widest text-zinc-500">
            {clip.type} · {clip.status}
          </span>
          <span className="line-clamp-3 text-xs text-zinc-300">{clip.prompt || clip.id}</span>
        </div>
      )}
      {fadeOverlay}
    </div>
  );
}

function SafeZones({ aspect }: { aspect: string }) {
  return (
    <div className="pointer-events-none absolute inset-0">
      {/* action safe 90% / title safe 80% */}
      <div className="absolute inset-[5%] border border-dashed border-cyan-400/50" />
      <div className="absolute inset-[10%] border border-dashed border-amber-400/50" />
      <div className="absolute left-1/2 top-1/2 h-4 w-px -translate-x-1/2 -translate-y-1/2 bg-white/40" />
      <div className="absolute left-1/2 top-1/2 h-px w-4 -translate-x-1/2 -translate-y-1/2 bg-white/40" />
      {aspect === '9:16' && (
        <>
          {/* Typical short-form platform UI: top bar, bottom caption/CTA area, right action rail */}
          <div className="absolute inset-x-0 top-0 h-[8%] bg-rose-500/15" />
          <div className="absolute inset-x-0 bottom-0 h-[20%] bg-rose-500/15" />
          <div className="absolute bottom-[20%] right-0 top-[45%] w-[14%] bg-rose-500/15" />
        </>
      )}
    </div>
  );
}

function TransformControls() {
  const selectedId = useTimelineStore((s) => s.selectedClipId);
  const timeline = useTimelineStore((s) => s.timeline);
  const clip = selectedId ? findClip(timeline, selectedId) : null;
  const updateClip = useTimelineStore((s) => s.updateClip);
  if (!clip || !VISUAL_TRACKS.includes(clip.track)) {
    return <span className="text-[11px] text-zinc-500">Select a visual clip to transform</span>;
  }
  const tf = clip.clip.transform;
  const clipId = clip.clip.id;
  const set = (patch: Partial<Transform>) => updateClip(clipId, { transform: { ...tf, ...patch } });
  const disabled = clip.clip.keyframes.length > 0;
  return (
    <div className="flex items-center gap-2 text-[11px] text-zinc-400" title={disabled ? 'Keyframes override static transform — edit keyframes in the Inspector' : ''}>
      {(
        [
          ['X', 'x', 1],
          ['Y', 'y', 1],
          ['Scale', 'scale', 0.05],
          ['Rot', 'rotation', 1],
        ] as const
      ).map(([label, key, step]) => (
        <label key={key} className="flex items-center gap-1">
          {label}
          <div className="w-16">
            <NumberInput value={tf[key]} step={step} disabled={disabled} onChange={(n) => {
                const patch: Partial<Transform> = {};
                patch[key] = n;
                set(patch);
              }} />
          </div>
        </label>
      ))}
      <Button variant="ghost" disabled={disabled} onClick={() => set({ x: 0, y: 0, scale: 1, rotation: 0 })}>
        Reset
      </Button>
    </div>
  );
}

export function PreviewMonitor() {
  const timeline = useTimelineStore((s) => s.timeline);
  const playhead = useTimelineStore((s) => s.playhead);
  const isPlaying = useTimelineStore((s) => s.isPlaying);
  const safeZones = useTimelineStore((s) => s.safeZones);
  const { setAspect, togglePlay, setPlayhead, toggleSafeZones } = useTimelineStore.getState();

  const res = OUTPUT_RESOLUTION[timeline.aspect_ratio];
  const stage = useFittedStage(res.width / res.height);
  const pxPerUnit = stage.width / res.width;
  const duration = timelineDuration(timeline);

  // Bottom → top compositing order: video_main, b_roll, overlay_text. Within a track, a clip held
  // for a crossfade sits under the clip fading in over it.
  const layers: { track: TrackName; clip: Clip; held: boolean }[] = (['video_main', 'b_roll', 'overlay_text'] as const).flatMap(
    (track) =>
      isTrackActive(timeline, track)
        ? [
            ...crossfadeHeldClips(timeline, track, playhead).map((clip) => ({ track, clip, held: true })),
            ...clipsAt(timeline, track, playhead).map((clip) => ({ track, clip, held: false })),
          ]
        : [],
  );

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b border-zinc-800 px-3 py-1.5">
        <span className="text-[11px] uppercase tracking-wider text-zinc-400">Preview</span>
        <div className="flex gap-1">
          {ASPECT_RATIOS.map((ar) => (
            <ToggleButton key={ar} active={timeline.aspect_ratio === ar} onClick={() => setAspect(ar)}>
              {ar}
            </ToggleButton>
          ))}
        </div>
        <ToggleButton active={safeZones} activeClass="bg-cyan-700 text-white" onClick={toggleSafeZones}>
          Safe zones
        </ToggleButton>
        <span className="ml-auto text-[11px] text-zinc-500">
          {res.width}×{res.height} · {timeline.fps} fps
        </span>
      </div>

      <div ref={stage.ref} className="flex min-h-0 flex-1 items-center justify-center bg-black/60 p-3">
        <div className="relative overflow-hidden bg-black shadow-2xl" style={{ width: stage.width, height: stage.height }}>
          {layers.length === 0 && (
            <div className="absolute inset-0 flex items-center justify-center text-xs text-zinc-600">No clip at playhead</div>
          )}
          {layers.map(({ track, clip, held }) => (
            <VisualLayer
              key={clip.id}
              clip={clip}
              track={track}
              pxPerUnit={pxPerUnit}
              fps={timeline.fps}
              held={held}
              captionStyle={timeline.caption_style}
              vertical={timeline.aspect_ratio === '9:16'}
            />
          ))}
          {layers.some(({ clip }) => /_mock\.\w+$/.test(clip.source_path ?? '')) && (
            <div className="pointer-events-none absolute inset-x-0 bottom-2 text-center">
              <span className="rounded bg-black/80 px-2 py-1 text-[11px] text-amber-300">
                Mock placeholder, not AI video. Turn off mock mode in Settings and render again.
              </span>
            </div>
          )}
          {safeZones && <SafeZones aspect={timeline.aspect_ratio} />}
          <AudioEngine />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 border-t border-zinc-800 px-3 py-1.5">
        <div className="flex items-center gap-1">
          <Button variant="ghost" onClick={() => setPlayhead(0)} title="Go to start (Home)">
            ⏮
          </Button>
          <Button variant="primary" onClick={togglePlay} title="Play / Pause (Space)" className="w-14">
            {isPlaying ? '❚❚' : '▶'}
          </Button>
          <Button variant="ghost" onClick={() => setPlayhead(duration)} title="Go to end (End)">
            ⏭
          </Button>
        </div>
        <span className="font-mono text-xs text-zinc-300">
          {formatTimecode(playhead, timeline.fps)} / {formatTimecode(duration, timeline.fps)}
        </span>
        <div className="ml-auto">
          <TransformControls />
        </div>
      </div>
    </div>
  );
}
