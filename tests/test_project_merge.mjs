import assert from 'node:assert/strict';
import { mergeProjectEdit, applyProjectValue } from '../frontend/src/projectMerge.js';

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
