import assert from 'node:assert/strict';
import { test } from 'node:test';
import { modelsWithCapability, providerModelOptions } from '../frontend/src/providerModels.js';

test('model choices use declared capabilities and keep provider order and values', () => {
  const providers = [{
    id: 'mixed',
    name: 'Mixed',
    enabled_models: ['unclassified', 'omitted'],
    declared_models: { unclassified: [], scene: ['image'], voice: ['tts'], reader: ['llm', 'vision'] },
  }, {
    id: 'voice',
    name: 'Voice',
    declared_models: { first: ['tts'], second: ['tts'] },
  }, { id: 'empty', name: 'Empty' }];

  assert.deepEqual(modelsWithCapability(providers[0], 'audio'), ['voice']);
  assert.deepEqual(modelsWithCapability(providers[0], 'vision'), ['reader']);
  assert.deepEqual(modelsWithCapability(providers[0], 'image'), ['scene']);
  assert.deepEqual(modelsWithCapability(undefined, 'audio'), []);
  assert.deepEqual(providerModelOptions(providers, 'audio'), [
    { value: 'mixed::voice', label: 'Mixed / voice', providerId: 'mixed', model: 'voice' },
    { value: 'voice::first', label: 'Voice / first', providerId: 'voice', model: 'first' },
    { value: 'voice::second', label: 'Voice / second', providerId: 'voice', model: 'second' },
  ]);
});
