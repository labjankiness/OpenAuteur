import { useCallback, useEffect, useRef, useState } from 'react';
import { api, mediaUrl } from '../../lib/api';
import { useTimelineStore } from '../../store/timelineStore';
import type { MediaItem } from '../../types/api';
import { Button, Section, StatusBadge } from '../ui';

export const MEDIA_DRAG_TYPE = 'application/x-openauteur-media';

export function MediaBin() {
  const projectId = useTimelineStore((s) => s.timeline.project_id);
  const thumbnail = useTimelineStore((s) => s.timeline.thumbnail);
  const addMediaClip = useTimelineStore((s) => s.addMediaClip);
  const [items, setItems] = useState<MediaItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    try {
      setItems(await api.listMedia(projectId));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [projectId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setUploading(true);
    try {
      for (const file of Array.from(files)) await api.uploadMedia(projectId, file);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const addAtPlayhead = (item: MediaItem) => {
    const track = item.kind === 'audio' ? 'music' : 'video_main';
    addMediaClip(track, item, useTimelineStore.getState().playhead);
  };

  const thumbUrl = mediaUrl(thumbnail.source_path);

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <Section title="Thumbnail" actions={<StatusBadge status={thumbnail.status} />}>
        <div className="flex aspect-video items-center justify-center overflow-hidden rounded border border-zinc-800 bg-zinc-900">
          {thumbUrl ? (
            <img src={thumbUrl} alt="Generated thumbnail" className="h-full w-full object-cover" />
          ) : (
            <span className="px-3 text-center text-[11px] text-zinc-500">{thumbnail.prompt || 'No thumbnail yet'}</span>
          )}
        </div>
      </Section>

      <Section
        title="Media Bin"
        actions={
          <div className="flex gap-1">
            <Button variant="ghost" onClick={() => void refresh()} title="Refresh">
              ⟳
            </Button>
            <Button onClick={() => fileRef.current?.click()} disabled={uploading}>
              {uploading ? 'Uploading…' : 'Import'}
            </Button>
          </div>
        }
      >
        <input
          ref={fileRef}
          type="file"
          multiple
          accept="video/*,image/*,audio/*"
          className="hidden"
          onChange={(e) => void upload(e.target.files)}
        />
        {error && <div className="mb-2 text-[11px] text-rose-400">Media unavailable: {error}</div>}
        {items.length === 0 && !error && (
          <div className="text-[11px] text-zinc-500">Import video, image or audio, then drag onto a track.</div>
        )}
        <div className="grid grid-cols-2 gap-2">
          {items.map((item) => (
            <div
              key={item.source_path}
              draggable
              onDragStart={(e) => {
                e.dataTransfer.setData(MEDIA_DRAG_TYPE, JSON.stringify(item));
                e.dataTransfer.effectAllowed = 'copy';
              }}
              onDoubleClick={() => addAtPlayhead(item)}
              title={`${item.name} — drag to a track or double-click to add at playhead`}
              className="cursor-grab overflow-hidden rounded border border-zinc-800 bg-zinc-900 hover:border-indigo-500"
            >
              <div className="flex aspect-video items-center justify-center bg-black text-lg">
                {item.kind === 'image' ? (
                  <img src={mediaUrl(item.source_path) ?? ''} alt="" className="h-full w-full object-cover" />
                ) : item.kind === 'video' ? (
                  <video src={mediaUrl(item.source_path) ?? ''} muted preload="metadata" className="h-full w-full object-cover" />
                ) : (
                  <span>♪</span>
                )}
              </div>
              <div className="truncate px-1 py-0.5 text-[10px] text-zinc-300">{item.name}</div>
            </div>
          ))}
        </div>
      </Section>
    </div>
  );
}
