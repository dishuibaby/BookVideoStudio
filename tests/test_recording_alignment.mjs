import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createAlignmentRows, editAlignmentRow, validateAlignmentRows } from '../frontend/src/recordingAlignment.js';

test('prefers integral microseconds to rounded seconds and accepts short adjacent intervals', () => {
  const rows = createAlignmentRows([
    { index: 0, start: 0, end: 0, start_us: 0, end_us: 501, matched_text: '短句' },
    { index: 1, start: 0, end: 1, start_us: 501, end_us: 1_000_000 },
    { index: 2, start: 1, end: '1.25' },
  ]);
  assert.deepEqual(rows.map(({ start, end }) => [start, end]), [[0, 0.000501], [0.000501, 1], [1, 1.25]]);
  assert.equal(rows[0].subtitle_text, '短句');
  assert.deepEqual(validateAlignmentRows(rows), ['', '', '']);

  const overlaps = editAlignmentRow(rows[1], { start: 0.0005 });
  assert.equal(overlaps.start_us, 500);
  assert.deepEqual(validateAlignmentRows([rows[0], overlaps]), ['', '与上一镜时间重叠']);
  assert.equal(validateAlignmentRows([editAlignmentRow(rows[0], { end: 0 })])[0], '结束时间必须大于开始时间');
});

test('edits require another confirmation and an empty time cannot be submitted', () => {
  const [row] = createAlignmentRows([{ start: 0, end: 1, confirmed: true, needs_confirmation: true }]);
  const edited = editAlignmentRow(row, { subtitle_text: '改过的字幕' });
  assert.equal(edited.confirmed, false);
  assert.equal(edited._edited, true);
  assert.equal(editAlignmentRow(edited, { confirmed: true }, true).confirmed, true);
  assert.equal(editAlignmentRow(row, { start: 0.0000014 }).start_us, 1);
  assert.equal(validateAlignmentRows([editAlignmentRow(row, { end: NaN })])[0], '时间不能为负数或空值');
});
