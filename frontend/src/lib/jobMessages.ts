/** Beginner-mode wording for export progress: the backend's messages name the FFmpeg path and encoder. */
export function friendlyExportMessage(message: string): string {
  const pct = /^Encoding (\d+)%/.exec(message);
  if (pct) return `Encoding video… ${pct[1]}%`;
  if (message.startsWith('Encoding')) return 'Encoding video…';
  return message;
}
