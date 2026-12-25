/** Beginner-mode wording for export progress: the backend's messages name the FFmpeg path and encoder. */
export function friendlyExportMessage(message: string): string {
  const pct = /^Encoding (\d+)%/.exec(message);
  if (pct) return `Encoding video… ${pct[1]}%`;
  if (message.startsWith('Encoding')) return 'Encoding video…';
  return message;
}

/** "about 1 h 25 min left" / "about 8 min left" / "under a minute left"; null when unknown. `guess` marks an
 * estimate from built-in defaults (no past renders on this machine yet). */
export function etaText(etaSec: number | null | undefined, guess = false): string | null {
  if (etaSec == null || !Number.isFinite(etaSec) || etaSec < 0) return null;
  const mins = Math.round(etaSec / 60);
  let text: string;
  if (etaSec < 60) text = 'under a minute left';
  else if (mins < 60) text = `about ${mins} min left`;
  else text = `about ${Math.floor(mins / 60)} h ${mins % 60} min left`;
  return guess ? `${text} (rough guess)` : text;
}
