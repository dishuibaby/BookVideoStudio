const MICROSECONDS_PER_SECOND = 1_000_000;

export function secondsToMicroseconds(seconds) {
  return Math.round(Number(seconds) * MICROSECONDS_PER_SECOND);
}

export function microsecondsToSeconds(microseconds) {
  return microseconds / MICROSECONDS_PER_SECOND;
}

export function normalizeSubtitleCues(cues) {
  return cues.map(({ start, end, ...cue }) => ({
    ...cue,
    start_us: cue.start_us ?? secondsToMicroseconds(start ?? 0),
    end_us: cue.end_us ?? secondsToMicroseconds(end ?? 0),
  }));
}

export function formatSubtitleTimestamp(microseconds) {
  const msTotal = Math.max(0, Math.round((microsecondsToSeconds(microseconds) || 0) * 1000));
  const hrs = Math.floor(msTotal / 3600000);
  const mins = Math.floor((msTotal % 3600000) / 60000);
  const secs = Math.floor((msTotal % 60000) / 1000);
  const ms = msTotal % 1000;
  return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')},${String(ms).padStart(3, '0')}`;
}

export function formatSubtitleSrt(cues) {
  return cues
    .map(({ start_us, end_us, text }, i) =>
      `${i + 1}\n${formatSubtitleTimestamp(start_us)} --> ${formatSubtitleTimestamp(end_us)}\n${text || ''}\n`
    )
    .join('\n');
}
