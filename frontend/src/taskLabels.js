const TASK_LABELS = new Map([
  ['intake', { queue: '视频抓取与转写', progress: '视频采集' }],
  ['rewrite', { queue: 'AI 文案改写', progress: '文案处理' }],
  ['book_recreation', { queue: '图书二创' }],
  ['book_cover_titles', { queue: '二创封面标题' }],
  ['book_voice_script', { queue: '二创配音版' }],
  ['split', { queue: '拆分分镜' }],
  ['video_titles', { queue: '生成视频标题', progress: '生成标题' }],
  ['prompts', { queue: '生成分镜提示词', progress: '绘图提示词' }],
  ['images', { queue: '分镜生图', batch: '批量生图' }],
  ['audio_import', { queue: '导入单镜音频', progress: '导入音频' }],
  ['cover_extract', { queue: '提取封面方案', progress: '封面提取' }],
  ['cover_generate', { queue: '生成封面图', progress: '封面生成' }],
  ['tts', { queue: 'AI 配音', batch: 'AI 批量配音' }],
  ['export', { queue: '导出剪映草稿', progress: '剪映草稿导出' }],
  ['whisper_transcribe', { queue: '语音转字幕', progress: '语音识别' }],
  ['whisper_calibrate', { queue: '字幕校准' }],
  ['shot_subtitle_align', { queue: '分镜字幕校准', progress: '校准字幕', batch: '批量校准字幕' }],
  ['whisper_align_apply', { queue: '写入对齐音频字幕', progress: '分镜音频切分' }],
  ['audio_align_upload', { queue: '录音识别对齐', progress: '录音识别与分镜对齐' }],
  ['subtitle_match', { queue: '字幕匹配项目', progress: '分段匹配' }],
  ['lab_image', { queue: '独立生图', progress: '生图' }],
  ['lab_tts', { queue: '独立配音', progress: 'AI 配音' }],
]);

export function formatQueueTaskTitle(task) {
  if (task.type === 'intake' && task.operation?.startsWith('fetch:')) return '抓取视频信息';
  const label = TASK_LABELS.get(task.type);
  if (task.operation === 'batch' && label?.batch) return label.batch;
  return task.title || label?.queue || task.type || '后台任务';
}

export function taskName(task, shots = []) {
  if (task.title) return task.title;
  if (task.type === 'intake' && task.operation?.startsWith('fetch:')) return '抓取视频信息';
  const label = TASK_LABELS.get(task.type);
  const name = label?.progress || label?.queue || '后台任务';
  const index = shots.findIndex((shot) => shot.id === task.operation);
  if (index !== -1) return `第 ${index + 1} 镜 · ${name}`;
  return (task.operation === 'batch' && label?.batch) || name;
}
