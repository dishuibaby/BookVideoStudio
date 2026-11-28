import { microsecondsToSeconds, secondsToMicroseconds } from './subtitleTiming.js';

export function createAlignmentRows(alignments) {
  return (alignments || []).map((row, index) => {
    const startUs = row.start_us == null ? secondsToMicroseconds(row.start || 0) : Math.round(Number(row.start_us));
    const endUs = row.end_us == null ? secondsToMicroseconds(row.end || 0) : Math.round(Number(row.end_us));
    return {
      ...row,
      _idx: index,
      _edited: false,
      shot_index: row.shot_index ?? (row.index !== undefined ? Number(row.index) + 1 : index + 1),
      start_us: startUs,
      end_us: endUs,
      start: microsecondsToSeconds(startUs),
      end: microsecondsToSeconds(endUs),
      subtitle_text: row.subtitle_text ?? row.matched_text ?? row.text ??
        (Array.isArray(row.cues) ? row.cues.map((cue) => cue.text || '').join(' ').trim() : ''),
    };
  });
}

export function editAlignmentRow(row, patch, isConfirmToggle = false) {
  if (isConfirmToggle) return { ...row, ...patch };
  const next = { ...row, ...patch, confirmed: false, _edited: true };
  for (const field of ['start', 'end']) {
    if (Number.isFinite(patch[field])) {
      const microseconds = secondsToMicroseconds(patch[field]);
      next[field + '_us'] = microseconds;
      next[field] = microsecondsToSeconds(microseconds);
    }
  }
  return next;
}

export function validateAlignmentRows(rows) {
  return rows.map((row, index) => {
    if (!Number.isFinite(row.start) || !Number.isFinite(row.end) ||
        !Number.isInteger(row.start_us) || !Number.isInteger(row.end_us) ||
        row.start_us < 0 || row.end_us < 0) return '时间不能为负数或空值';
    if (row.end_us <= row.start_us) return '结束时间必须大于开始时间';
    const previous = rows[index - 1];
    if (previous && Number.isFinite(previous.end) && row.start_us < previous.end_us) return '与上一镜时间重叠';
    return '';
  });
}
