import React, { useEffect, useState } from 'react';

const TASK_NAMES = {
  images: '分镜生图', cover_generate: '封面生成', cover_extract: '封面提取',
  audio_align_upload: '录音识别与分镜对齐', whisper_align_apply: '分镜音频切分',
  tts: 'AI 配音', audio_import: '导入音频', subtitle_match: '分段匹配',
  split: '拆分分镜', prompts: '绘图提示词', intake: '视频采集', rewrite: '文案处理',
  video_titles: '生成标题', export: '剪映草稿导出', whisper_transcribe: '语音识别',
  whisper_calibrate: '字幕校准', lab_image: '生图', lab_tts: 'AI 配音',
};

export const PHASE_NAMES = {
  submit: '正在提交', upload: '上传文件', receive: '服务端接收文件', prepare: '准备任务',
  prepare_audio: '处理音轨', recognize: '语音识别', audio_process: '整理音频或字幕',
  calibrate: '字幕校准', match: '分镜匹配', confirm: '待确认分镜对齐', cut: '逐镜切分',
  write: '写入项目', tts_render: '生成配音', image_prompts: '补齐提示词',
  image_render: '生成镜头图片', image_write: '写入分镜图片', cover_render: '生成封面',
  cover_write: '写入封面', cover_extract: '提取副标题和画面内容',
};

export const ACTIVE_TASK_STATES = ['queued', 'running', 'cancelling'];

export function taskName(task, shots = []) {
  if (task.title) return task.title;
  const index = shots.findIndex((shot) => shot.id === task.operation);
  const name = TASK_NAMES[task.type] || '后台任务';
  if (index !== -1) return `第 ${index + 1} 镜 · ${name}`;
  if (task.operation === 'batch') return task.type === 'images' ? '批量生图' : 'AI 批量配音';
  return name;
}

export function taskWaitText(task, shots = []) {
  if (task.waiting_for?.length) {
    const [first, ...others] = task.waiting_for;
    return `等待${taskName(first, shots)}完成${others.length ? `，前方另有 ${others.length} 项任务` : ''}`;
  }
  return task.status === 'queued' ? '等待开始执行' : '';
}

export function taskButtonText(status, action, running = '进行中') {
  if (status === 'submitting') return '提交中…';
  if (status === 'queued') return '已排队';
  if (status === 'cancelling') return '正在停止…';
  if (status === 'waiting_confirmation') return '等待确认';
  if (status === 'running') return running;
  return action;
}

export function uploadTaskProgress(update, loaded, total, sent) {
  if (sent) {
    update({ phase: 'receive', work: null, message: '文件传输完成，等待工作台接收' });
  } else {
    update({ phase: 'upload', work: total ? { completed: loaded, total, unit: 'bytes' } : null, message: '正在上传文件' });
  }
}

function elapsedLabel(value, current) {
  const seconds = Math.max(0, Math.floor((current - Date.parse(value)) / 1000));
  if (!Number.isFinite(seconds)) return '';
  return seconds < 60 ? `${seconds} 秒` : `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
}

const STATE_NAMES = {
  queued: '已排队', running: '进行中', cancelling: '正在停止', waiting_confirmation: '等待确认',
  succeeded: '已完成', failed: '失败', cancelled: '已取消', interrupted: '已中断',
};

export function TaskProgressCard({ task, shots = [], action, compact = false }) {
  const [now, setNow] = useState(Date.now);
  const inFlight = ACTIVE_TASK_STATES.includes(task.status);
  useEffect(() => {
    if (!inFlight) return undefined;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [inFlight]);
  const phase = PHASE_NAMES[task.phase] || '';
  const elapsed = elapsedLabel(task.status === 'queued' ? task.created : task.phase_started || task.created, now);
  const detail = task.status === 'queued' ? taskWaitText(task, shots) : task.message;
  const work = task.status === 'queued' ? null : task.work;
  const ratio = work?.total > 0 ? Math.round(work.completed / work.total * 100) : null;
  const trail = task.trail;
  const failed = task.status === 'failed' || task.status === 'interrupted';
  return (
    <div className={`rounded-lg border px-3 py-2 text-xs ${failed ? 'border-rose-200 bg-rose-50 text-rose-900' : 'border-slate-200 bg-slate-50 text-slate-700'}`}>
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div aria-live="polite" className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <strong className="font-semibold text-slate-900">{taskName(task, shots)}</strong>
          <span className="rounded bg-white px-1.5 py-0.5 font-medium">{STATE_NAMES[task.status] || task.status}</span>
          {phase && task.status !== 'queued' ? <span>{phase}</span> : null}
        </div>
        {inFlight && elapsed ? <span aria-hidden="true" className="tabular-nums text-slate-600">{task.status === 'queued' ? '已等待' : phase ? '当前步骤已用时' : '已用时'} {elapsed}</span> : null}
      </div>
      {task.connection_lost ? <p role="status" className="mt-1 text-amber-800">暂时无法更新状态，正在重新连接工作台</p> : null}
      {detail ? <p aria-live="polite" className="mt-1 break-words leading-relaxed">{detail}</p> : null}
      {ratio !== null ? (
        <div className="mt-1 flex items-center gap-2">
          <progress aria-label={work.unit === 'bytes' ? '上传百分比' : '已完成数量'} className="h-1.5 w-24" value={work.completed} max={work.total} />
          <span className="tabular-nums">{work.unit === 'bytes' ? `${ratio}%` : `${work.completed}/${work.total} ${work.unit}`}</span>
        </div>
      ) : null}
      {!compact && trail?.length ? (
        <ol className="mt-1.5 flex flex-wrap gap-x-2 gap-y-1 text-[11px]" aria-label="任务步骤">
          {trail.map((key) => (
            <li key={key} aria-current={task.phase === key ? 'step' : undefined}
              className={task.phase === key ? 'font-semibold text-indigo-800' : 'text-slate-600'}>
              {PHASE_NAMES[key]}
            </li>
          ))}
        </ol>
      ) : null}
      {task.errors?.length ? <ul className="mt-1 list-inside list-disc text-rose-800">{task.errors.map((error, index) => <li key={index}>{error}</li>)}</ul> : null}
      {action}
    </div>
  );
}
