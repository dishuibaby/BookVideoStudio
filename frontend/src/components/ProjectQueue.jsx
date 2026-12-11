import React, { useState } from 'react';
import { api } from '../api';
import { formatQueueTaskTitle } from '../taskLabels';

const planStatus = {
  queued: '排队中',
  running: '执行中',
  paused: '已暂停',
  waiting_confirmation: '待确认',
  review_required: '结果待核对',
  failed: '部分失败',
  succeeded: '已完成',
  cancelled: '已取消',
};

export function ProjectQueueEntry({ projectId, save, notify, onQueued }) {
  const [mode, setMode] = useState('materials');
  const [preview, setPreview] = useState(null);
  const [open, setOpen] = useState(false);
  const [regenerate, setRegenerate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const route = `/api/projects/${projectId}/queue`;

  async function handlePreview() {
    setBusy(true);
    setError('');
    try {
      if (!(await save())) throw new Error('请先保存项目');
      setPreview(await api.post(`${route}/preview`, { mode }));
      setRegenerate(false);
    } catch (err) {
      setError(err.message || '无法检查项目');
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit() {
    setBusy(true);
    setError('');
    try {
      await api.post(route, { mode, signature: preview.signature, regenerate_stale: regenerate });
      setOpen(false);
      setPreview(null);
      notify?.('项目已加入队列', 'success');
      onQueued?.();
    } catch (err) {
      setError(err.message || '项目入队失败');
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className="wb-btn-secondary py-1.5 text-xs">
        加入队列
      </button>
    );
  }

  const stale = Boolean(Object.keys(preview?.stale || {}).length);
  return (
    <section aria-label="项目入队" className="wb-card col-span-full basis-full space-y-3 px-4 py-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className="grid gap-1 text-xs font-medium text-slate-700">
          本次任务
          <select className="wb-select text-xs" value={mode} disabled={busy} onChange={(event) => {
            setMode(event.target.value);
            setPreview(null);
            setError('');
          }}>
            <option value="materials">生成素材</option>
            <option value="export">生成素材并导出草稿</option>
          </select>
        </label>
        <button type="button" className="wb-btn-secondary py-1.5 text-xs" disabled={busy} onClick={handlePreview}>
          入队预览
        </button>
        <button type="button" className="wb-btn-secondary py-1.5 text-xs" disabled={busy} onClick={() => {
          setOpen(false);
          setPreview(null);
          setError('');
        }}>
          收起
        </button>
      </div>
      {error ? <p role="alert" className="text-xs text-rose-700">{error}</p> : null}
      {preview ? (
        <div className="space-y-2 text-xs text-slate-700">
          <p>共 {preview.progress.total} 镜 · 补图 {preview.images.length} 镜 · 补配音 {preview.tts.length} 镜 · 补提示词 {preview.missing_prompts.length} 镜</p>
          {stale ? (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={regenerate} onChange={(event) => setRegenerate(event.target.checked)} />
              确认重新生成过期素材
            </label>
          ) : null}
          <button type="button" className="wb-btn-primary py-1.5 text-xs" disabled={busy || (stale && !regenerate)} onClick={handleSubmit}>
            确认入队
          </button>
        </div>
      ) : null}
    </section>
  );
}

export function ProjectQueueList({ plans, onControl, onOpen }) {
  if (!plans.length) {
    return <p className="rounded-lg border border-dashed border-slate-200 px-3 py-5 text-center text-xs text-slate-600">当前没有项目入队</p>;
  }
  return (
    <ul className="divide-y divide-slate-200">
      {plans.map((plan) => {
        const { total, images, tts } = plan.progress || {};
        const canResume = ['paused', 'failed', 'waiting_confirmation', 'review_required'].includes(plan.status);
        const active = ['queued', 'running'].includes(plan.status);
        const jobs = Object.values(plan.jobs || {});
        return (
          <li key={plan.id} className="min-h-[6.75rem] space-y-2 py-3 text-xs">
            <div className="flex items-start justify-between gap-3">
              <button type="button" className="min-w-0 break-words text-left font-semibold text-indigo-800 hover:underline"
                onClick={() => onOpen(plan.project_id)}>{plan.title || '未命名项目'}</button>
              <span className="shrink-0 font-medium text-slate-700">{planStatus[plan.status] || plan.status}</span>
            </div>
            <p className="tabular-nums text-slate-600">
              图片 {images}/{total} · 配音 {tts}/{total}{plan.mode === 'export' ? ' · 导出草稿' : ''}
            </p>
            {plan.message !== planStatus[plan.status] ? <p className="break-words text-slate-700">{plan.message}</p> : null}
            {plan.export_path ? <p className="break-all text-slate-600">{plan.export_path}</p> : null}
            {jobs.length ? (
              <details className="text-slate-700">
                <summary className="cursor-pointer">查看步骤（{jobs.length}）</summary>
                <ul className="mt-1 space-y-1">
                  {jobs.map((job) => (
                    <li key={job.id} className="break-words">
                      {formatQueueTaskTitle(job)} · {planStatus[job.status] || job.status}
                      {job.message ? ` · ${job.message}` : ''}
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {active ? <button type="button" className="wb-btn-secondary py-1 text-xs" onClick={() => onControl(plan, 'pause')}>暂停</button> : null}
              {canResume ? <button type="button" className="wb-btn-secondary py-1 text-xs" onClick={() => onControl(plan, 'resume')}>
                {plan.status === 'failed' ? '重试失败项' : '继续'}
              </button> : null}
              {active || canResume ? <button type="button" className="wb-btn-secondary py-1 text-xs" onClick={() => onControl(plan, 'cancel')}>取消</button> : null}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
