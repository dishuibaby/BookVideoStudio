import assert from 'node:assert/strict';
import { test } from 'node:test';
import { checkModuleBoundaries } from '../frontend/check-module-boundaries.js';

test('rejects reverse dependencies and cycles in frontend imports', () => {
  assert.doesNotThrow(() => checkModuleBoundaries(new Map([
    ['App.jsx', ['pages/Studio.jsx']],
    ['pages/Studio.jsx', ['components/UiKit.jsx', 'providerModels.js']],
    ['components/UiKit.jsx', ['api.js']],
  ])));
  for (const [source, target, reason] of [
    ['components/UiKit.jsx', 'pages/Studio.jsx', /imports page/],
    ['pages/Studio.jsx', 'App.jsx', /imports application entry/],
    ['projectMerge.js', 'api.js', /imports UI or transport/],
    ['taskStatus.js', 'components/TaskProgress.jsx', /imports UI or transport/],
  ]) {
    assert.throws(() => checkModuleBoundaries(new Map([[source, [target]]])), reason);
  }
  assert.throws(() => checkModuleBoundaries(new Map([
    ['components/First.jsx', ['components/Second.jsx']],
    ['components/Second.jsx', ['components/First.jsx']],
  ])), /First\.jsx -> components\/Second\.jsx -> components\/First\.jsx/);
});

test('rejects forbidden imports reached through intermediate modules', () => {
  assert.throws(() => checkModuleBoundaries(new Map([
    ['taskStatus.js', ['observer.js']],
    ['observer.js', ['api.js']],
  ])), /taskStatus\.js -> observer\.js -> api\.js/);

  assert.throws(() => checkModuleBoundaries(new Map([
    ['components/UiKit.jsx', ['sharedNavigation.js']],
    ['sharedNavigation.js', ['pages/Studio.jsx']],
  ])), /components\/UiKit\.jsx -> sharedNavigation\.js -> pages\/Studio\.jsx/);

  assert.doesNotThrow(() => checkModuleBoundaries(new Map([
    ['components/UiKit.jsx', ['api.js']],
    ['api.js', ['taskStatus.js']],
    ['taskStatus.js', ['helpers.js']],
  ])));
});
