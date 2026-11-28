import assert from 'node:assert/strict';
import { test } from 'node:test';
import { pollTask } from '../frontend/src/api.js';
import { formatQueueTaskTitle, taskName } from '../frontend/src/taskLabels.js';
import { getTaskOutcome, isActiveTaskListStatus, isActiveTaskStatus } from '../frontend/src/taskStatus.js';

test('task lists recognize legacy active states without changing strict in-flight checks', () => {
  for (const status of ['queued', 'running', 'cancelling']) {
    assert.equal(isActiveTaskStatus(status), true);
    assert.equal(isActiveTaskListStatus(status), true);
    assert.equal(isActiveTaskListStatus(status.toUpperCase()), true);
  }
  for (const status of ['pending', 'PENDING', 'QUEUED']) {
    assert.equal(isActiveTaskStatus(status), false);
    assert.equal(isActiveTaskListStatus(status), true);
    assert.equal(getTaskOutcome(status), undefined);
  }
  for (const status of ['waiting_confirmation', 'submitting', 'interrupted', 'succeeded', 'cancelled', 'unknown', null]) {
    assert.equal(isActiveTaskStatus(status), false);
    assert.equal(isActiveTaskListStatus(status), false);
  }
});

test('queue and progress share task labels and preserve their display rules', () => {
  const exportTask = { type: 'export' };
  assert.equal(formatQueueTaskTitle(exportTask), '导出剪映草稿');
  assert.equal(taskName(exportTask), '剪映草稿导出');
  assert.equal(formatQueueTaskTitle({ type: 'split' }), taskName({ type: 'split' }));
  assert.equal(taskName({ type: 'audio_import', operation: 'shot' }, [{ id: 'other' }, { id: 'shot' }]), '第 2 镜 · 导入音频');

  for (const [type, label] of [['images', '批量生图'], ['tts', 'AI 批量配音']]) {
    const task = { type, operation: 'batch' };
    assert.equal(formatQueueTaskTitle(task), label);
    assert.equal(taskName(task), label);
    const titled = { ...task, title: '手动标题' };
    assert.equal(formatQueueTaskTitle(titled), label);
    assert.equal(taskName(titled), '手动标题');
  }
  assert.equal(formatQueueTaskTitle({ type: 'future_task' }), 'future_task');
  assert.equal(taskName({ type: 'future_task', operation: 'batch' }), '后台任务');
});

test('polling preserves historical terminal aliases and their task payloads', async (t) => {
  let current;
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url === '/api/session') return new Response(null, { status: 204 });
    assert.equal(url, '/api/tasks/history');
    return Response.json(current.shift());
  });

  for (const status of ['succeeded', 'DONE', 'completed', 'success']) {
    current = [{ status: 'pending' }, { status: 'waiting_confirmation' }, { status }];
    const observed = [];
    assert.deepEqual(await pollTask('history', (task) => observed.push(task.status), { intervalMs: 0 }), { status });
    assert.deepEqual(observed, ['pending', 'waiting_confirmation', status]);
  }
  for (const [status, message] of [
    ['failed', '任务执行失败'], ['ERROR', '任务执行失败'],
    ['cancelled', '任务已取消'], ['canceled', '任务已取消'], ['interrupted', '工作台已重启，任务中断'],
  ]) {
    current = [{ status }];
    await assert.rejects(pollTask('history', undefined, { intervalMs: 0 }), { message, task: { status } });
  }
});
