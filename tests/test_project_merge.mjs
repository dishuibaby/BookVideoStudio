import assert from 'node:assert/strict';
import { mergeProjectEdit, applyProjectValue, isCurrentProjectSnapshot, rebaseProjectEdit, resolveProjectEdit, saveProjectOnce, updateProjectLocal } from '../frontend/src/projectMerge.js';

const original = { title: 'old', book_name: 'existing', shots: [{ id: 's1', text: 'old narration', image: 'old.png' }] };
const editor = { ...original, title: 'my title', book_name: 'my book', shots: [{ ...original.shots[0], text: 'my narration' }] };
const task = { ...original, title: 'task title', updated: 'new', shots: [{ ...original.shots[0], image: 'task.png' }] };
const { project, conflicts } = mergeProjectEdit(original, editor, task);
assert.equal(project.book_name, 'my book');
assert.equal(project.title, 'my title');
assert.equal(project.shots[0].text, 'my narration');
assert.equal(project.shots[0].image, 'task.png');
assert.deepEqual(conflicts, [{ path: ['title'], remote: 'task title' }]);
assert.equal(applyProjectValue(project, conflicts[0].path, conflicts[0].remote).title, 'task title');
const replaced = mergeProjectEdit(original, editor, { ...task, shots: [{ id: 'other', text: 'new storyboard' }] });
assert.equal(replaced.project.shots[0].id, 's1');
assert(replaced.conflicts.some(({ path }) => path.length === 1 && path[0] === 'shots'));
console.log('PASS: concurrent field merge, explicit conflict resolution and no position-based storyboard overwrite');

const modelBase = { style_id: 'old-style', art_style: 'old-style', speed: 1, speech_speed: 1, speech_rate: 1 };
const modelEdit = { ...modelBase, style_id: 'editor-style', speed: 1.2 };
const modelRemote = {
  style_id: 'saved-style', art_style: 'saved-style', speed: 1.4, speech_speed: 1.4, speech_rate: 1.4,
};
const modelMerge = mergeProjectEdit(modelBase, modelEdit, modelRemote);
assert.equal(modelMerge.project.style_id, 'editor-style');
assert.equal(modelMerge.project.speed, 1.2);
assert.deepEqual(modelMerge.conflicts, [
  { path: ['style_id'], remote: 'saved-style' },
  { path: ['speed'], remote: 1.4 },
]);
const resolvedModels = modelMerge.conflicts.reduce((project, item) =>
  applyProjectValue(project, item.path, item.remote), modelMerge.project);
assert.deepEqual(resolvedModels, modelRemote);
console.log('PASS: canonical edits produce one conflict per setting even when the server echoes aliases');


const cueA = { id: 'cue-a', start_us: 0, end_us: 500000, text: '原字幕' };
const cueB = { id: 'cue-b', start_us: 500000, end_us: 1000000, text: '第二条' };
const subtitleBase = { shots: [{ id: 'first', subtitles: [cueA, cueB] }] };
const subtitleEdit = { shots: [{ id: 'first', subtitles: [{ ...cueA, text: '人工字幕' }, cueB] }] };
const reorderedProperties = { text: cueA.text, end_us: cueA.end_us, start_us: cueA.start_us, id: cueA.id };
const subtitleRemote = { shots: [{ id: 'first', subtitles: [reorderedProperties, cueB] }], updated: 'server-version' };
const mergedSubtitles = mergeProjectEdit(subtitleBase, subtitleEdit, subtitleRemote);
assert.deepEqual(mergedSubtitles.conflicts, []);
assert.equal(mergedSubtitles.project.shots[0].subtitles[0].text, '人工字幕');
assert.equal(mergedSubtitles.project.updated, 'server-version');

const reorderedCues = { shots: [{ id: 'first', subtitles: [cueB, cueA] }] };
const conflictingSubtitles = mergeProjectEdit(subtitleBase, subtitleEdit, reorderedCues);
assert.deepEqual(conflictingSubtitles.conflicts, [{
  path: ['shots', 'first', 'subtitles'], remote: [cueB, cueA],
}]);
console.log('PASS: project merge ignores object key order while preserving ordered cue arrays');

const editBase = { id: 'project', updated: '1', title: '旧标题', comment_guide: '' };
const editState = { base: editBase, local: { ...editBase, title: '本地标题' }, conflicts: [] };
const pending = rebaseProjectEdit(editState, { ...editBase, updated: '2', title: '后台标题' });
assert.deepEqual(pending.conflicts, [{ path: ['title'], remote: '后台标题' }]);
const stillPending = rebaseProjectEdit(pending, { ...pending.base, updated: '3', comment_guide: '附加引导' });
assert.deepEqual(stillPending.conflicts, pending.conflicts);
const alignedLocally = updateProjectLocal(stillPending, { ...stillPending.local, title: '后台标题' });
assert.deepEqual(alignedLocally.conflicts, []);
assert.equal(alignedLocally.local, stillPending.base);
const converged = { ...stillPending.base, updated: '4', title: '本地标题' };
const resolved = rebaseProjectEdit(stillPending, converged);
assert.deepEqual(resolved.conflicts, []);
assert.equal(resolved.local, converged);
assert.equal(rebaseProjectEdit(resolved, pending.base), resolved);
assert.equal(rebaseProjectEdit(resolved, { id: converged.id }), resolved);
assert.equal(rebaseProjectEdit(resolved, { ...converged, id: 'other-project' }), resolved);
assert.equal(isCurrentProjectSnapshot(converged, stillPending.base), true);
assert.equal(isCurrentProjectSnapshot(stillPending.base, converged), false);
assert.equal(isCurrentProjectSnapshot(null, null), false);
console.log('PASS: conflicts remain active only while local and remote values differ');


const initialStoryboard = { id: 'story', updated: '1', shots: [{ id: 'old', text: '原旁白' }] };
const editingStoryboard = { ...initialStoryboard, shots: [{ id: 'old', text: '手工旁白' }] };
const storyboardEdit = { base: initialStoryboard, local: editingStoryboard, conflicts: [] };
const conflictingShot = rebaseProjectEdit(storyboardEdit, {
  ...initialStoryboard, updated: '2', shots: [{ id: 'old', text: '后台旁白' }],
});
assert.deepEqual(conflictingShot.conflicts.map((entry) => entry.path), [['shots', 'old', 'text']]);
const newStoryboard = { ...initialStoryboard, updated: '3', shots: [{ id: 'new', text: '新分镜' }] };
const pendingStoryboard = rebaseProjectEdit(conflictingShot, newStoryboard);
assert.deepEqual(pendingStoryboard.conflicts, [{ path: ['shots'], remote: newStoryboard.shots }]);
assert.deepEqual(pendingStoryboard.local.shots, editingStoryboard.shots);
assert.equal(resolveProjectEdit(pendingStoryboard, true, ['shots', 'old', 'text']), pendingStoryboard);
const keptStoryboard = resolveProjectEdit(pendingStoryboard, false);
assert.deepEqual(keptStoryboard.local.shots, editingStoryboard.shots);
assert.deepEqual(keptStoryboard.conflicts, []);
const acceptedStoryboard = resolveProjectEdit(pendingStoryboard, true);
assert.equal(acceptedStoryboard.local, newStoryboard);
assert.deepEqual(acceptedStoryboard.conflicts, []);

const revisedTitle = rebaseProjectEdit(pending, { ...pending.base, updated: '3', title: '后台最新标题' });
const acceptedTitle = resolveProjectEdit(revisedTitle, true, ['title']);
assert.equal(acceptedTitle.local, revisedTitle.base);
assert.equal(acceptedTitle.local.title, '后台最新标题');
assert.deepEqual(acceptedTitle.conflicts, []);
console.log('PASS: structural conflicts supersede child conflicts and resolution uses the latest remote value');


const pendingSaves = new Map();
let completeFirstSave;
let submitted = 0;
const firstSave = saveProjectOnce(pendingSaves, editBase, () => {
  submitted += 1;
  return new Promise((resolve) => { completeFirstSave = resolve; });
});
const joinedSave = saveProjectOnce(pendingSaves, editBase, () => {
  assert.fail('duplicate project snapshot was submitted');
});
assert.equal(joinedSave, firstSave);
const changedSnapshot = { ...editBase, title: '新内容' };
const updatedSave = saveProjectOnce(pendingSaves, changedSnapshot, () => {
  submitted += 1;
  return changedSnapshot;
});
assert.equal(await updatedSave, changedSnapshot);
assert.equal(pendingSaves.size, 1);
completeFirstSave(editBase);
assert.equal(await joinedSave, editBase);
assert.equal(submitted, 2);
assert.equal(pendingSaves.size, 0);
await assert.rejects(saveProjectOnce(pendingSaves, editBase, () => { throw new Error('offline'); }), /offline/);
assert.equal(pendingSaves.size, 0);
assert.equal(await saveProjectOnce(pendingSaves, editBase, () => editBase), editBase);
console.log('PASS: equal pending save requests share one submission, with distinct snapshots and retry preserved');
