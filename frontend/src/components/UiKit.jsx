import React, { useEffect, useRef, useState } from 'react';
import {
  Check,
  CheckCircle2,
  Clock,
  Image as ImageIcon,
  Loader2,
  Sparkles,
  X,
  AlertCircle,
  AlertTriangle,
  Info,
  Wand2,
  Play,
  Square,
  History,
  RotateCcw,
} from 'lucide-react';
import { mediaUrl, formatDuration } from '../api';
import { microsecondsToSeconds, secondsToMicroseconds } from '../subtitleTiming';
import { TaskProgressCard, taskButtonText } from './TaskProgress';

/**
 * Segmented / Chip selector using Indigo Soft Highlight (配色组合 2).
 * NEVER uses pure black for active state.
 */
export function SegGroup({
  options = [],
  value,
  onChange,
  size = 'sm',
  multiple = false,
  className = '',
  disabled = false,
}) {
  const pad = size === 'xs' ? 'px-2.5 py-1 text-xs' : size === 'md' ? 'px-3.5 py-2 text-sm' : 'px-3 py-1.5 text-xs';

  const isSelected = (optVal) => {
    if (multiple) return Array.isArray(value) && value.includes(optVal);
    return value === optVal;
  };

  const handleClick = (optVal) => {
    if (disabled) return;
    if (multiple) {
      const cur = Array.isArray(value) ? value : [];
      if (cur.includes(optVal)) {
        onChange(cur.filter((v) => v !== optVal));
      } else {
        onChange([...cur, optVal]);
      }
    } else {
      onChange(optVal);
    }
  };

  return (
    <div className={`inline-flex flex-wrap items-center gap-1.5 ${className}`}>
      {options.map((opt) => {
        const item = typeof opt === 'string' ? { value: opt, label: opt } : opt;
        const active = isSelected(item.value);
        return (
          <button
            key={String(item.value)}
            type="button"
            disabled={disabled || item.disabled}
            onClick={() => handleClick(item.value)}
            className={`inline-flex items-center gap-1 rounded-lg border transition ${pad} ${
              active
                ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold shadow-[0_1px_2px_rgba(99,102,241,0.12)]'
                : 'bg-white border-[#DCE2EE] text-slate-600 hover:border-slate-300 hover:bg-slate-50 font-medium'
            } disabled:opacity-50 disabled:cursor-not-allowed`}
          >
            {item.icon ? <span className="shrink-0">{item.icon}</span> : null}
            <span>{item.label}</span>
          </button>
        );
      })}
    </div>
  );
}

/**
 * 5-step progress banner with determinate progress bar + live elapsed timer.
 */
export function ProgressBanner({
  title = '任务处理中',
  steps = ['准备文件', '语音识别', '文本校准', '分镜对齐', '完成写入'],
  currentStep = 0,
  progress = 0,
  message = '',
  startedAt,
  onCancel,
  status = 'running', // running | done | error
}) {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (status !== 'running') return;
    const base = startedAt || Date.now();
    const tick = () => setElapsed(Math.max(0, Math.floor((Date.now() - base) / 1000)));
    tick();
    const timer = setInterval(tick, 500);
    return () => clearInterval(timer);
  }, [startedAt, status]);

  const pct = Math.min(100, Math.max(0, Math.round(Number(progress || 0))));

  return (
    <div className="wb-card border-[#C7D2FE] bg-gradient-to-r from-[#F8FAFF] to-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {status === 'running' ? (
            <Loader2 className="h-4 w-4 animate-spin text-[#0D9488]" />
          ) : status === 'done' ? (
            <CheckCircle2 className="h-4 w-4 text-[#0D9488]" />
          ) : (
            <AlertCircle className="h-4 w-4 text-rose-500" />
          )}
          <span className="text-sm font-semibold text-slate-800">{title}</span>
          {message ? <span className="text-xs text-slate-500">· {message}</span> : null}
        </div>
        <div className="flex items-center gap-3 text-xs text-slate-500">
          <span className="inline-flex items-center gap-1 font-mono text-slate-600">
            <Clock className="h-3.5 w-3.5 text-slate-400" />
            {formatDuration(elapsed)}
          </span>
          <span className="font-semibold text-[#4338CA]">{pct}%</span>
          {onCancel && status === 'running' ? (
            <button
              type="button"
              onClick={onCancel}
              className="rounded-md border border-rose-200 bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-600 hover:bg-rose-100"
            >
              取消
            </button>
          ) : null}
        </div>
      </div>

      {/* 5-step pills */}
      <div className="mt-3 grid grid-cols-5 gap-1.5">
        {steps.map((label, idx) => {
          const isDone = status === 'done' || idx < currentStep;
          const isActive = status === 'running' && idx === currentStep;
          return (
            <div
              key={label}
              className={`flex items-center justify-center gap-1 rounded-lg border px-2 py-1.5 text-xs transition ${
                isActive
                  ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold'
                  : isDone
                  ? 'bg-teal-50/80 border-teal-200 text-teal-700 font-medium'
                  : 'bg-slate-50 border-[#E5E9F2] text-slate-400'
              }`}
            >
              {isDone ? (
                <Check className="h-3 w-3 shrink-0" />
              ) : (
                <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-white/80 text-[10px] font-bold">
                  {idx + 1}
                </span>
              )}
              <span className="truncate">{label}</span>
            </div>
          );
        })}
      </div>

      {/* Determinate progress bar */}
      <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-200/80">
        <div
          className={`h-full rounded-full transition-all duration-300 ${
            status === 'error'
              ? 'bg-rose-500'
              : 'bg-gradient-to-r from-[#0D9488] via-[#14B8A6] to-[#2563EB]'
          }`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

/**
 * Toast notification stack
 */
export function Toast({ toasts = [], onDismiss }) {
  if (!toasts.length) return null;
  return (
    <div className="fixed right-4 top-4 z-[90] flex flex-col gap-2 max-w-sm">
      {toasts.map((t) => {
        const isErr = t.type === 'error';
        const isInfo = t.type === 'info';
        return (
          <div
            key={t.id}
            className={`flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-sm shadow-lg backdrop-blur-sm ${
              isErr
                ? 'border-rose-200 bg-rose-50/95 text-rose-800'
                : isInfo
                ? 'border-indigo-200 bg-[#EEF2FF]/95 text-[#4338CA]'
                : 'border-teal-200 bg-teal-50/95 text-teal-800'
            }`}
          >
            {isErr ? (
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-500" />
            ) : isInfo ? (
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#6366F1]" />
            ) : (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#0D9488]" />
            )}
            <div className="flex-1 leading-snug">{t.message}</div>
            <button
              type="button"
              onClick={() => onDismiss?.(t.id)}
              className="text-slate-400 hover:text-slate-600"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        );
      })}
    </div>
  );
}

const COVER_STYLES = [
  { value: '撕纸书卷', label: '撕纸书卷', desc: '复古纸张撕裂质感 + 书卷气息' },
  { value: '立体金字', label: '立体金字', desc: '厚重金属烫金大字 + 深色映画' },
  { value: '史诗冲击', label: '史诗冲击', desc: '电影海报大片构图 + 强视觉对比' },
  { value: '人物纪实', label: '人物纪实', desc: '特写人物情绪 + 纪实杂志排版' },
  { value: '山河红签', label: '山河红签', desc: '国风山河水墨 + 朱红竖签印章' },
  { value: '随项目画风', label: '随项目画风', desc: '延续当前分镜画风统一视觉' },
];

const EPISODE_TAGS = ['无', '(上)', '(中)', '(下)', '(上集)', '(下集)', '(番外)', '自定义'];
const PRESET_EPISODE_TAGS = EPISODE_TAGS.filter((t) => t !== '无' && t !== '自定义');

function withCacheBust(url, version) {
  if (!url || /^(data:|blob:)/i.test(url) || !version) return url;
  return `${url}${url.includes('?') ? '&' : '?'}v=${encodeURIComponent(version)}`;
}

/**
 * Cover Generation Modal (AI directly outputs finished cover image with typography, no secondary overlay)
 */
export function CoverModal({
  open,
  onClose,
  project,
  onSuggest,
  onPreview,
  onGenerate,
  onRestore,
  suggesting = false,
  generating = false,
  taskProgress = [],
}) {
  const defaultRatio = project?.aspect_ratio || project?.ratio || '9:16';
  const [ratio, setRatio] = useState(defaultRatio);
  const [resolution, setResolution] = useState(project?.resolution || '2K');
  const [layoutStyle, setLayoutStyle] = useState('撕纸书卷');
  const [mainTitle, setMainTitle] = useState(project?.cover_config?.main_title || project?.book_name || '');
  const [episodeTag, setEpisodeTag] = useState(project?.cover_config?.episode_tag || '无');
  const [customEpisode, setCustomEpisode] = useState('');
  const [subtitle, setSubtitle] = useState(project?.cover_config?.subtitle || '');
  const [visualPrompt, setVisualPrompt] = useState(project?.cover_config?.visual_prompt || '');
  const [coverUrl, setCoverUrl] = useState(project?.cover_image || '');
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [promptPreview, setPromptPreview] = useState(null);

  useEffect(() => {
    if (open && project) {
      const intakeInfo = project.intake || project.intake_info || {};
      setRatio(project.cover_config?.ratio || project.aspect_ratio || project.ratio || '9:16');
      setResolution(project.cover_config?.resolution || project.resolution || '2K');
      setLayoutStyle(project.cover_config?.layout_style || '撕纸书卷');
      setMainTitle(
        project.cover_config?.main_title ||
          intakeInfo.cover_main_title ||
          project.cover_title ||
          project.book_name ||
          project.name ||
          ''
      );
      setSubtitle(project.cover_config?.subtitle || intakeInfo.cover_sub_title || '');
      const tag = String(project.cover_config?.episode_tag || '').trim();
      if (!tag) {
        setEpisodeTag('无');
        setCustomEpisode('');
      } else if (PRESET_EPISODE_TAGS.includes(tag)) {
        setEpisodeTag(tag);
        setCustomEpisode('');
      } else {
        setEpisodeTag('自定义');
        setCustomEpisode(tag);
      }
      setVisualPrompt(project.cover_config?.visual_prompt || '');
      setCoverUrl(project.cover_image || '');
      setPromptPreview(null);
    }
  }, [open, project?.id, project?.cover_image]);

  if (!open) return null;

  const finalEpisodeTag = episodeTag === '无' ? '' : episodeTag === '自定义' ? customEpisode.trim() : episodeTag;
  const coverHistory = Array.isArray(project?.cover_history) ? project.cover_history : [];
  const activeCoverPath = project?.cover_image || '';

  const coverInputs = {
    ratio, resolution, layout_style: layoutStyle, main_title: mainTitle,
    episode_tag: finalEpisodeTag, subtitle, visual_prompt: visualPrompt,
  };
  const previewKey = JSON.stringify(coverInputs);
  const shownPrompt = promptPreview?.key === previewKey ? promptPreview : null;

  const suggestTask = taskProgress.find((task) => task.type === 'cover_extract' || task.title === '提取副标题和画面内容');
  const generateTask = taskProgress.find((task) => task.type === 'cover_generate' || task.title === '封面生成');

  const handleSuggest = async () => {
    if (!onSuggest) return;
    const plan = await onSuggest({ layout_style: layoutStyle, main_title: mainTitle });
    if (plan) {
      setSubtitle(plan.subtitle);
      setVisualPrompt(plan.visual_prompt);
    }
  };

  const handlePreview = async () => {
    if (shownPrompt) {
      setPromptPreview(null);
      return;
    }
    setPreviewing(true);
    try {
      const preview = await onPreview?.(coverInputs);
      if (preview) setPromptPreview({ ...preview, key: previewKey });
    } finally {
      setPreviewing(false);
    }
  };

  const handleGenerate = async () => {
    if (!onGenerate) return;
    const res = await onGenerate({ ...coverInputs, preview_signature: shownPrompt?.signature });
    const outUrl = res?.cover_image || res?.path || res?.image_url || res?.url;
    if (outUrl) {
      setCoverUrl(outUrl);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]">
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-[#E5E9F2] bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#E5E9F2] px-5 py-3.5">
          <div>
            <h3 className="text-base font-bold text-slate-800">生成封面图</h3>
            <p className="text-xs text-slate-500">AI 直出含排版字体的成品封面图，无需二次叠字</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="grid flex-1 grid-cols-1 gap-5 overflow-y-auto p-5 md:grid-cols-12">
          {/* Left Form */}
          <div className="space-y-4 md:col-span-7">
            <div className="flex flex-wrap items-center gap-4">
              <div>
                <div className="mb-1.5 text-xs font-semibold text-slate-600">封面比例</div>
                <SegGroup
                  options={['9:16', '3:4', '16:9', '4:3']}
                  value={ratio}
                  onChange={setRatio}
                  size="xs"
                />
                {ratio !== defaultRatio ? (
                  <p className="mt-1 text-[11px] text-amber-600">与视频画布比例（{defaultRatio}）不同，用作首帧时边缘会被自动裁剪</p>
                ) : null}
              </div>
              <div>
                <div className="mb-1.5 text-xs font-semibold text-slate-600">清晰度</div>
                <SegGroup options={['1K', '2K']} value={resolution} onChange={setResolution} size="xs" />
              </div>
            </div>

            <div>
              <div className="mb-1.5 text-xs font-semibold text-slate-600">参考排版风格（6 种）</div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {COVER_STYLES.map((st) => {
                  const active = layoutStyle === st.value;
                  return (
                    <button
                      key={st.value}
                      type="button"
                      onClick={() => setLayoutStyle(st.value)}
                      className={`rounded-xl border p-2.5 text-left transition ${
                        active
                          ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] shadow-sm'
                          : 'bg-white border-[#DCE2EE] text-slate-700 hover:bg-slate-50'
                      }`}
                    >
                      <div className="text-xs font-semibold">{st.label}</div>
                      <div className="mt-0.5 text-[11px] opacity-75 line-clamp-1">{st.desc}</div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600">
                主标题（支持回车换行，建议 2 行强钩子）
              </label>
              <textarea
                rows={2}
                value={mainTitle}
                onChange={(e) => setMainTitle(e.target.value)}
                placeholder={'例如：\n读完这本奇书\n我彻底戒掉了内耗'}
                className="wb-input resize-none"
              />
            </div>

            <div>
              <div className="mb-1.5 text-xs font-semibold text-slate-600">主标题旁分集标签</div>
              <SegGroup options={EPISODE_TAGS} value={episodeTag} onChange={setEpisodeTag} size="xs" />
              {episodeTag === '自定义' ? (
                <input
                  type="text"
                  value={customEpisode}
                  onChange={(e) => setCustomEpisode(e.target.value)}
                  placeholder="输入自定义分集标签，如 (第1期)"
                  className="wb-input mt-2"
                />
              ) : null}
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600">副标题 / 卖点补充</label>
              <input
                type="text"
                value={subtitle}
                onChange={(e) => setSubtitle(e.target.value)}
                placeholder="例如：豆瓣 9.3 高分神作 · 深度拆解"
                className="wb-input"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600">画面视觉描述（可选）</label>
              <textarea
                rows={2}
                value={visualPrompt}
                onChange={(e) => setVisualPrompt(e.target.value)}
                placeholder="AI 提取后会自动填充主体人物、场景光影与排版构图描述"
                className="wb-input resize-none text-xs"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <button
                type="button"
                onClick={handleSuggest}
                disabled={suggesting || generating || previewing}
                className="wb-btn-secondary"
              >
                {suggesting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4 text-[#6366F1]" />}
                {taskButtonText(suggestTask?.status, 'AI 提取副标题和画面内容', '正在提取')}
              </button>
              <button
                type="button"
                onClick={handleGenerate}
                disabled={generating || suggesting || previewing}
                className="wb-btn-primary"
              >
                {generating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />}
                {taskButtonText(generateTask?.status, '生成封面图', '正在生成封面')}
              </button>
            </div>
            {taskProgress.map((task) => <TaskProgressCard key={task.type || task.title} task={task} compact />)}
            <button
              type="button"
              aria-expanded={Boolean(shownPrompt)}
              onClick={handlePreview}
              disabled={previewing || suggesting || generating}
              className="wb-btn-secondary text-xs"
            >
              {previewing ? '正在加载…' : shownPrompt ? '收起生图提示词' : '查看生图提示词'}
            </button>
            {shownPrompt ? (
              <section aria-label="生图提示词" className="max-h-52 space-y-2 overflow-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
                <p className="whitespace-pre-wrap break-words">{shownPrompt.prompt}</p>
                {shownPrompt.negative_prompt ? (
                  <p className="whitespace-pre-wrap break-words">排除项　{shownPrompt.negative_prompt}</p>
                ) : null}
              </section>
            ) : null}
          </div>

          {/* Right Preview */}
          <div className="flex flex-col space-y-3 md:col-span-5">
            <div className="flex items-center justify-between text-xs font-semibold text-slate-600">
              <span>封面成品预览</span>
              <span className="font-normal text-slate-400">
                {ratio} · {resolution}
              </span>
            </div>

            <div className="rounded-xl border border-indigo-100 bg-[#F8FAFF] px-3 py-2 text-[11px] leading-relaxed text-slate-600">
              <span className="font-semibold text-[#4338CA]">成品用途说明：</span>
              此处管理项目封面成品与历史版本；是否将已选封面插入剪映草稿首帧，请在「5 剪辑 → 导出」单独开关（当前：
              <span className={project?.cover_first_frame ? 'font-semibold text-teal-700' : 'text-slate-500'}>
                {project?.cover_first_frame ? '已启用草稿首帧' : '仅作独立封面'}
              </span>
              ）。
            </div>

            <div className="flex flex-1 items-center justify-center rounded-xl border border-dashed border-[#CBD5E1] bg-[#F5F7FB] p-3 min-h-[280px]">
              {coverUrl ? (
                <img
                  src={withCacheBust(mediaUrl(coverUrl), project?.updated)}
                  alt="封面预览"
                  className="max-h-[380px] w-auto rounded-lg object-contain shadow-md"
                />
              ) : (
                <div className="text-center text-slate-400">
                  <ImageIcon className="mx-auto mb-2 h-10 w-10 opacity-40" />
                  <p className="text-xs">点击左侧按钮提取方案并生成封面</p>
                </div>
              )}
            </div>

            {coverHistory.length > 0 ? (
              <div className="rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-3 space-y-2">
                <button
                  type="button"
                  onClick={() => setHistoryExpanded((v) => !v)}
                  className="flex w-full items-center justify-between text-xs font-bold text-slate-700"
                >
                  <span className="inline-flex items-center gap-1.5">
                    <History className="h-3.5 w-3.5 text-[#6366F1]" />
                    历史封面版本 ({coverHistory.length})
                  </span>
                  <span className="text-[11px] font-medium text-[#4338CA]">
                    {historyExpanded ? '收起' : '展开查看'}
                  </span>
                </button>
                {historyExpanded ? (
                  <div className="max-h-48 space-y-2 overflow-y-auto pt-1">
                    {coverHistory.map((item, idx) => {
                      const itemUrl = item.url || item.path || item.image || '';
                      const isCurrent =
                        (activeCoverPath && itemUrl && (itemUrl === activeCoverPath || mediaUrl(itemUrl) === mediaUrl(activeCoverPath))) ||
                        (project?.cover_id && item.id === project.cover_id);
                      const cfg = item.config || {};
                      return (
                        <div
                          key={item.id || idx}
                          className={`flex items-center gap-2.5 rounded-lg border p-2 text-xs transition ${
                            isCurrent ? 'border-[#6366F1] bg-[#EEF2FF]/60' : 'border-[#E5E9F2] bg-white'
                          }`}
                        >
                          <div className="h-12 w-10 shrink-0 overflow-hidden rounded border border-[#E5E9F2] bg-slate-100 flex items-center justify-center">
                            {itemUrl ? (
                              <img src={mediaUrl(itemUrl)} alt="" className="h-full w-full object-cover" />
                            ) : (
                              <ImageIcon className="h-4 w-4 text-slate-400" />
                            )}
                          </div>
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-1.5">
                              <span className="truncate font-semibold text-slate-800">
                                {cfg.main_title || `封面版本 #${coverHistory.length - idx}`}
                              </span>
                              {isCurrent ? (
                                <span className="shrink-0 rounded bg-[#EEF2FF] px-1.5 py-0.5 text-[10px] font-semibold text-[#4338CA]">
                                  当前使用
                                </span>
                              ) : null}
                            </div>
                            <div className="mt-0.5 truncate text-[11px] text-slate-500">
                              {[cfg.layout_style, cfg.ratio, item.created ? String(item.created).replace('T', ' ').slice(0, 16) : '']
                                .filter(Boolean)
                                .join(' · ') || '兼容旧版封面'}
                            </div>
                          </div>
                          {!isCurrent ? (
                            <button
                              type="button"
                              onClick={() => onRestore?.(item.id)}
                              className="wb-btn-secondary shrink-0 py-1 px-2 text-[11px]"
                            >
                              <RotateCcw className="h-3 w-3" />
                              恢复
                            </button>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * 3-column visual thumbnail gallery modal for picking a shot's historical image.
 */
export function HistoryGalleryModal({ open, onClose, images = [], currentImage, onSelect }) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]">
      <div className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-[#E5E9F2] bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#E5E9F2] px-5 py-3.5">
          <div>
            <h3 className="text-base font-bold text-slate-800">历史图片画廊</h3>
            <p className="text-xs text-slate-500">共 {images.length} 张历史生成图，点击缩略图即可切换为本镜当前画面</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5">
          {!images.length ? (
            <div className="py-16 text-center text-sm text-slate-400">本镜暂无历史图片记录</div>
          ) : (
            <div className="grid grid-cols-3 gap-3.5">
              {images.map((item, idx) => {
                const imgPath = typeof item === 'string' ? item : item.path || item.url || item.image_url;
                const active = imgPath && imgPath === currentImage;
                return (
                  <button
                    key={`${imgPath}-${idx}`}
                    type="button"
                    onClick={() => {
                      onSelect?.(imgPath);
                      onClose?.();
                    }}
                    className={`group relative overflow-hidden rounded-xl border-2 text-left transition ${
                      active
                        ? 'border-[#6366F1] ring-2 ring-[#6366F1]/20'
                        : 'border-[#E5E9F2] hover:border-[#0D9488]'
                    }`}
                  >
                    <div className="aspect-[3/4] w-full bg-slate-100">
                      <img
                        src={mediaUrl(imgPath)}
                        alt={`历史图 ${idx + 1}`}
                        className="h-full w-full object-cover transition group-hover:scale-[1.02]"
                      />
                    </div>
                    <div className="flex items-center justify-between bg-white px-2.5 py-1.5 text-xs">
                      <span className="text-slate-600">版本 #{images.length - idx}</span>
                      {active ? (
                        <span className="rounded bg-[#EEF2FF] px-1.5 py-0.5 text-[11px] font-semibold text-[#4338CA]">
                          当前使用
                        </span>
                      ) : (
                        <span className="text-[11px] text-[#0D9488] opacity-0 group-hover:opacity-100">
                          点击选用
                        </span>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * Modal to confirm shot-by-shot audio slicing & subtitle alignment before writing to all shots.
 */
export function AlignConfirmModal({ open, onClose, alignments = [], onConfirm, applying = false, sourceUrl, progressTask }) {
  const [rows, setRows] = useState([]);
  const [playingIdx, setPlayingIdx] = useState(null);
  const player = useRef(null);
  const playUntil = useRef(0);

  useEffect(() => {
    if (open) {
      setPlayingIdx(null);
      setRows(
        (alignments || []).map((r, i) => {
          const startUs =
            r.start_us !== undefined && r.start_us !== null
              ? Math.round(Number(r.start_us))
              : secondsToMicroseconds(r.start || 0);
          const endUs =
            r.end_us !== undefined && r.end_us !== null
              ? Math.round(Number(r.end_us))
              : secondsToMicroseconds(r.end || 0);
          const st =
            r.start !== undefined && r.start !== null
              ? Number(r.start)
              : Number(microsecondsToSeconds(startUs).toFixed(2));
          const ed =
            r.end !== undefined && r.end !== null
              ? Number(r.end)
              : Number(microsecondsToSeconds(endUs).toFixed(2));
          const matched =
            r.subtitle_text ??
            r.matched_text ??
            r.text ??
            (Array.isArray(r.cues) ? r.cues.map((c) => c.text || '').join(' ').trim() : '') ??
            '';
          return {
            ...r,
            _idx: i,
            _edited: false,
            shot_index: r.shot_index ?? (r.index !== undefined ? Number(r.index) + 1 : i + 1),
            start_us: startUs,
            end_us: endUs,
            start: st,
            end: ed,
            subtitle_text: matched,
          };
        })
      );
    }
  }, [open, alignments]);

  if (!open) return null;

  const updateRow = (idx, patch, isConfirmToggle = false) => {
    setRows((prev) =>
      prev.map((r, i) => {
        if (i !== idx) return r;
        if (isConfirmToggle) return { ...r, ...patch };
        const next = { ...r, ...patch, confirmed: false, _edited: true };
        if ('start' in patch && Number.isFinite(patch.start)) {
          next.start_us = secondsToMicroseconds(patch.start);
        }
        if ('end' in patch && Number.isFinite(patch.end)) {
          next.end_us = secondsToMicroseconds(patch.end);
        }
        return next;
      })
    );
  };

  const togglePlayRow = (idx, start, end) => {
    if (!player.current || !sourceUrl || end <= start) return;
    if (playingIdx === idx && !player.current.paused) {
      player.current.pause();
      setPlayingIdx(null);
      return;
    }
    playUntil.current = end;
    player.current.currentTime = start;
    setPlayingIdx(idx);
    player.current.play().catch(() => setPlayingIdx(null));
  };

  const rowErrors = rows.map((row, idx) => {
    const start = Number(row.start);
    const end = Number(row.end);
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end < 0) return '时间不能为负数或空值';
    if (end <= start) return '结束时间必须大于开始时间';
    if (idx > 0) {
      const prevEnd = Number(rows[idx - 1].end);
      if (Number.isFinite(prevEnd) && start < prevEnd - 0.001) return '与上一镜时间重叠';
    }
    return '';
  });

  const reviewRows = rows.filter((r) => r.needs_confirmation);
  const confirmedReviewCount = reviewRows.filter((r) => r.confirmed).length;
  const unconfirmedCount = reviewRows.length - confirmedReviewCount;
  const invalidCount = rowErrors.filter(Boolean).length;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]">
      <div className="flex max-h-[88vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-[#E5E9F2] bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#E5E9F2] px-5 py-3.5">
          <div>
            <h3 className="text-base font-bold text-slate-800">确认每镜音频切分与字幕对齐（共 {rows.length} 镜）</h3>
            <p className="text-xs text-slate-500">
              检查各分镜对应的时间区间与字幕内容（微秒精度保留），确认后一键切分音频并写入所有分镜
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {reviewRows.length > 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-200 bg-amber-50/90 px-5 py-2.5 text-xs text-amber-900">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
              <span>
                有 <strong>{reviewRows.length}</strong> 镜识别相似度偏低，需试听并勾选确认后才可写入（改动时间或文本后需重新确认）。
              </span>
            </div>
            <span className="rounded-full bg-white px-2.5 py-0.5 font-semibold text-amber-800 border border-amber-200">
              复核进度：{confirmedReviewCount} / {reviewRows.length}
            </span>
          </div>
        ) : null}

        <div className="flex-1 overflow-y-auto p-4">
          {sourceUrl ? (
            <audio
              ref={player}
              src={sourceUrl}
              preload="metadata"
              onTimeUpdate={() => {
                if (player.current && player.current.currentTime >= playUntil.current) {
                  player.current.pause();
                  setPlayingIdx(null);
                }
              }}
              onPause={() => setPlayingIdx(null)}
              onEnded={() => setPlayingIdx(null)}
            />
          ) : null}
          {!rows.length ? (
            <div className="py-12 text-center text-sm text-slate-400">
              未生成有效分镜对齐区间，请检查音频文件或先拆分分镜后再试
            </div>
          ) : (
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[#E5E9F2] bg-[#F8FAFC] text-slate-500">
                  <th className="px-3 py-2 font-semibold w-20">镜头</th>
                  <th className="px-3 py-2 font-semibold w-24">开始(秒)</th>
                  <th className="px-3 py-2 font-semibold w-24">结束(秒)</th>
                  <th className="px-3 py-2 font-semibold w-16">时长</th>
                  <th className="px-3 py-2 font-semibold">匹配字幕文本（可校对）</th>
                  <th className="px-3 py-2 font-semibold w-44">试听与复核状态</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EEF1F7]">
                {rows.map((row, idx) => {
                  const start = Number(row.start ?? 0);
                  const end = Number(row.end ?? 0);
                  const dur = Math.max(0, end - start);
                  const cueCount = Array.isArray(row.cues) ? row.cues.length : 0;
                  const errMsg = rowErrors[idx];
                  const isPlaying = playingIdx === idx;
                  const needsReview = Boolean(row.needs_confirmation);
                  return (
                    <tr
                      key={row.shot_id || idx}
                      className={`transition ${
                        errMsg
                          ? 'bg-rose-50/70'
                          : needsReview && !row.confirmed
                          ? 'bg-amber-50/50'
                          : 'hover:bg-slate-50/70'
                      }`}
                    >
                      <td className="px-3 py-2.5 align-top">
                        <div className="font-semibold text-slate-700">#{row.shot_index ?? idx + 1}</div>
                        <div className="mt-0.5 text-[10px] text-teal-700">{cueCount} 条字幕</div>
                        {Number.isInteger(row.match_percent) ? (
                          <div className="mt-0.5 whitespace-nowrap text-[10px] text-slate-600">文字匹配 {row.match_percent}%</div>
                        ) : null}
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <input
                          type="number"
                          min="0"
                          step="0.01"
                          value={Number.isFinite(start) ? start : ''}
                          onChange={(e) => {
                            const val = e.target.value === '' ? NaN : parseFloat(e.target.value);
                            updateRow(idx, { start: val });
                          }}
                          className={`wb-input py-1 text-xs font-mono ${errMsg ? 'border-rose-400 focus:border-rose-500' : ''}`}
                        />
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <input
                          type="number"
                          min="0"
                          step="0.01"
                          value={Number.isFinite(end) ? end : ''}
                          onChange={(e) => {
                            const val = e.target.value === '' ? NaN : parseFloat(e.target.value);
                            updateRow(idx, { end: val });
                          }}
                          className={`wb-input py-1 text-xs font-mono ${errMsg ? 'border-rose-400 focus:border-rose-500' : ''}`}
                        />
                      </td>
                      <td className="px-3 py-2.5 align-top font-mono text-slate-600">
                        {Number.isFinite(dur) ? `${dur.toFixed(1)}s` : '-'}
                      </td>
                      <td className="px-3 py-2.5 align-top space-y-1">
                        <textarea
                          rows={2}
                          value={row.subtitle_text ?? row.matched_text ?? row.text ?? ''}
                          onChange={(e) => updateRow(idx, { subtitle_text: e.target.value })}
                          className="wb-input py-1 text-xs resize-none leading-relaxed"
                        />
                        {row.shot_text ? (
                          <div className="text-[11px] text-slate-400 line-clamp-1" title={row.shot_text}>
                            原分镜文案：{row.shot_text}
                          </div>
                        ) : null}
                        {errMsg ? (
                          <div className="inline-flex items-center gap-1 text-[11px] font-medium text-rose-600">
                            <AlertCircle className="h-3 w-3" />
                            {errMsg}
                          </div>
                        ) : null}
                      </td>
                      <td className="px-3 py-2.5 align-top space-y-1.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {needsReview ? (
                            row.confirmed ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
                                <CheckCircle2 className="h-3 w-3" />
                                已确认
                              </span>
                            ) : row._edited ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 border border-amber-300 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                                <AlertTriangle className="h-3 w-3" />
                                改动后需重确认
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 text-[10px] font-semibold text-amber-700">
                                <AlertTriangle className="h-3 w-3" />
                                低置信待复核
                              </span>
                            )
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-500">
                              自动匹配
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          {sourceUrl ? (
                            <button
                              type="button"
                              disabled={Boolean(errMsg) || end <= start}
                              onClick={() => togglePlayRow(idx, start, end)}
                              className={`wb-btn-secondary py-1 px-2 text-[11px] ${
                                isPlaying ? 'border-[#6366F1] bg-[#EEF2FF] text-[#4338CA]' : ''
                              }`}
                            >
                              {isPlaying ? <Square className="h-3 w-3" /> : <Play className="h-3 w-3 text-[#0D9488]" />}
                              {isPlaying ? '停止' : '试听区间'}
                            </button>
                          ) : null}
                          {needsReview ? (
                            <label className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-700 cursor-pointer select-none">
                              <input
                                type="checkbox"
                                checked={!!row.confirmed}
                                onChange={(e) => updateRow(idx, { confirmed: e.target.checked }, true)}
                                className="rounded border-slate-300 text-[#0D9488] focus:ring-[#0D9488]"
                              />
                              <span>确认无误</span>
                            </label>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-[#E5E9F2] bg-[#F8FAFC] px-5 py-3">
          {progressTask && (applying || progressTask.status === 'failed') ? (
          <div className="shrink-0 border-t border-slate-100 px-5 pt-2">
            <TaskProgressCard task={progressTask} compact />
          </div>
        ) : null}
        <div className="text-xs">
            {invalidCount > 0 ? (
              <span className="font-semibold text-rose-600">存在 {invalidCount} 处时间越界或重叠，请修正后再写入</span>
            ) : unconfirmedCount > 0 ? (
              <span className="font-semibold text-amber-700">还有 {unconfirmedCount} 镜待复核确认后方可写入</span>
            ) : (
              <span className="text-slate-500">所有分镜区间校验通过，可写入项目</span>
            )}
          </div>
          <div className="flex items-center gap-2.5">
            <button type="button" onClick={onClose} className="wb-btn-secondary">
              取消
            </button>
            <button
              type="button"
              disabled={applying || !rows.length || invalidCount > 0 || unconfirmedCount > 0}
              onClick={() => onConfirm?.(rows)}
              className="wb-btn-primary"
            >
              {applying ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
              {applying ? taskButtonText(progressTask?.status, '正在写入…', '处理中…') : '一键写入所有分镜音频与字幕'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
