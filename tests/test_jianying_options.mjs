import assert from 'node:assert/strict';
import { test } from 'node:test';
import { jianyingOptions } from '../frontend/src/jianyingOptions.js';

test('Jianying options use the server list and preserve field-level fallbacks', () => {
  const defaults = jianyingOptions();
  assert.equal(defaults.subtitleFonts.length, 5);
  assert.equal(defaults.animationOptions.length, 21);
  assert.deepEqual(defaults.animationOptions[1], { value: '缩放_II', label: '缩放 II' });
  assert.equal(defaults.motionOptions.length, 6);

  const settings = {
    subtitle_fonts: [],
    dynamics_animations: [{ value: 'custom', label: '服务端动画' }],
  };
  assert.deepEqual(jianyingOptions(settings), {
    subtitleFonts: settings.subtitle_fonts,
    animationOptions: settings.dynamics_animations,
    motionOptions: defaults.motionOptions,
  });
});
