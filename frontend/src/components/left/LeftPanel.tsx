import { useState } from 'react';
import { MediaBin } from './MediaBin';
import { ShowrunnerChat } from './ShowrunnerChat';

type Tab = 'showrunner' | 'media';

export function LeftPanel() {
  const [tab, setTab] = useState<Tab>('showrunner');
  return (
    <div className="flex h-full flex-col">
      <div className="flex border-b border-zinc-800 text-xs">
        {(
          [
            ['showrunner', 'AI Showrunner'],
            ['media', 'Media Bin'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`flex-1 py-2 font-medium ${
              tab === id ? 'border-b-2 border-indigo-500 text-zinc-100' : 'text-zinc-500 hover:text-zinc-300'
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1">{tab === 'showrunner' ? <ShowrunnerChat /> : <MediaBin />}</div>
    </div>
  );
}
