import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  formatSubtitleSrt, formatSubtitleTimestamp, microsecondsToSeconds, normalizeSubtitleCues, secondsToMicroseconds,
} from '../frontend/src/subtitleTiming.js';

test('normalizes legacy seconds while preserving precise microseconds and cue data', () => {
  const cues = normalizeSubtitleCues([
    { id: 'legacy', start: '0.125001', end: 2.35, text: '第一条' },
    { id: 'current', start: 99, start_us: 0, end_us: 300_004, text: '零起点' },
  ]);
  assert.deepEqual(cues, [
    { id: 'legacy', start_us: 125_001, end_us: 2_350_000, text: '第一条' },
    { id: 'current', start_us: 0, end_us: 300_004, text: '零起点' },
  ]);
  assert.equal(secondsToMicroseconds(microsecondsToSeconds(125_001)), 125_001);
});

test('formats SRT with zero-based time, millisecond rounding and blank lines between cues', () => {
  assert.equal(formatSubtitleTimestamp(59_999_600), '00:01:00,000');
  assert.equal(formatSubtitleSrt([
    { start_us: 0, end_us: 125_001, text: '第一条' },
    { start_us: 1_000_501, end_us: 2_350_000, text: '第二条' },
  ]), '1\n00:00:00,000 --> 00:00:00,125\n第一条\n\n2\n00:00:01,001 --> 00:00:02,350\n第二条\n');
});
