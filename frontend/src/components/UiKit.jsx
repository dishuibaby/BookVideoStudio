import React, { useEffect, useRef, useState } from 'react';
import {
  Check,
  CheckCircle2,
  Copy,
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
  Download,
} from 'lucide-react';
import COVER_STYLES from '../../../assets/cover-styles.json';
import { coverTextLines } from '../coverText';
import { api, mediaUrl, formatDuration, downloadCoverImage } from '../api';
import { createAlignmentRows, editAlignmentRow, validateAlignmentRows } from '../recordingAlignment';
import { TaskProgressCard, taskButtonText } from './TaskProgress';

export async function copyWorkbenchText(text, notify, label = '已复制到剪贴板') {
  try {
    await navigator.clipboard.writeText(text || '');
    notify?.(label, 'success');
  } catch {
    notify?.('复制失败，请手动选中复制', 'error');
  }
}

export function CopyButton({ text, label, onCopy, className = '' }) {
  return (
    <button type="button" disabled={!text?.trim()} aria-label={label ? '复制' + label : '复制'}
      onClick={() => onCopy(text)} className={`wb-btn-secondary shrink-0 px-2 py-1 text-xs ${className}`}>
      <Copy className="h-3.5 w-3.5" aria-hidden="true" />复制
    </button>
  );
}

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
  const stepLabel = steps[Math.min(Math.max(0, Number(currentStep || 0)), Math.max(0, steps.length - 1))] || '';

  return (
    <div className="wb-card border-[#C7D2FE] bg-[#F8FAFF] px-3.5 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          {status === 'running' ? (
            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#0D9488]" />
          ) : status === 'done' ? (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#0D9488]" />
          ) : (
            <AlertCircle className="h-3.5 w-3.5 shrink-0 text-rose-500" />
          )}
          <span className="text-xs font-semibold text-slate-800">{title}</span>
          {stepLabel ? (
            <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-[#4338CA]">
              {Math.min(Number(currentStep || 0) + 1, steps.length)}/{steps.length} {stepLabel}
            </span>
          ) : null}
          {message ? <span className="truncate text-[11px] text-slate-500">· {message}</span> : null}
        </div>
        <div className="flex shrink-0 items-center gap-2.5 text-[11px] text-slate-500">
          <span className="inline-flex items-center gap-1 font-mono text-slate-600">
            <Clock className="h-3 w-3 text-slate-400" />
            {formatDuration(elapsed)}
          </span>
          <span className="font-semibold text-[#4338CA]">{pct}%</span>
          {onCancel && status === 'running' ? (
            <button
              type="button"
              onClick={onCancel}
              className="rounded-md border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-600 hover:bg-rose-100"
            >
              取消
            </button>
          ) : null}
        </div>
      </div>

      <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80">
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
  const errors = toasts.filter((toast) => toast.type === 'error');
  const notices = toasts.filter((toast) => toast.type !== 'error');

  const renderToast = (toast) => {
    const isError = toast.type === 'error';
    const isInfo = toast.type === 'info';
    const Icon = isError ? AlertCircle : isInfo ? Info : CheckCircle2;
    const tone = isError ? 'border-rose-200 bg-rose-50 text-rose-900'
      : isInfo ? 'border-indigo-200 bg-[#EEF2FF]/95 text-[#4338CA]'
        : 'border-teal-200 bg-teal-50/95 text-teal-800';
    return (
      <div
        key={toast.id}
        className={
          'flex min-w-0 items-center gap-2 rounded-xl border shadow-md ' +
          (isError ? 'px-3.5 py-2.5 text-sm ' : 'px-3 py-1.5 text-xs ') +
          tone
        }
      >
        <Icon aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
        <div role={isError ? 'alert' : 'status'} className="min-w-0 flex-1 whitespace-pre-wrap break-words leading-snug">
          {toast.message}
        </div>
        <button type="button" aria-label="关闭提示" onClick={() => onDismiss?.(toast.id)}
          className="shrink-0 rounded p-0.5 text-slate-500 hover:text-slate-800 focus-visible:outline focus-visible:outline-2">
          <X aria-hidden="true" className="h-3.5 w-3.5" />
        </button>
      </div>
    );
  };

  return (
    <>
      {notices.length ? (
        <div className="pointer-events-none fixed left-1/2 top-3 z-[90] -translate-x-1/2 max-w-[min(28rem,calc(100vw-2rem))]">
          <div className="pointer-events-auto flex flex-col gap-1.5">
            {notices.map(renderToast)}
          </div>
        </div>
      ) : null}
      {errors.length ? (
        <div className="pointer-events-none fixed inset-0 z-[120] grid place-items-center p-4" aria-label="错误提示">
          <div className="pointer-events-auto flex max-h-[70dvh] w-full max-w-md flex-col gap-2 overflow-y-auto">
            {errors.map(renderToast)}
          </div>
        </div>
      ) : null}
    </>
  );
}

const DEFAULT_COVER_STYLE = COVER_STYLES[0].name;
const AUTOMATIC_COVER_STYLE = COVER_STYLES.find((style) => style.key === 'auto_style');

const AUTO_COVER_LAYOUT = { direction: 'auto', position: 'auto' };
const COVER_LAYOUT_DIRECTIONS = [
  ['auto', '自动'],
  ['horizontal', '横排'],
  ['vertical', '竖排'],
];
const COVER_LAYOUT_POSITIONS = [
  ['auto', '自动排版'],
  ['top-center', '中上'],
  ['upper-middle', '上半居中'],
  ['middle-center', '居中'],
  ['lower-middle', '下半居中'],
  ['bottom-center', '中下'],
  ['middle-left', '左中/靠左'],
  ['middle-right', '靠右'],
  ['top-left', '左上角'],
  ['top-right', '右上角'],
  ['bottom-left', '左下角'],
  ['bottom-right', '右下角'],
  ['custom', '自定义'],
];

function coverPreviewTextStyle(titleLayout) {
  const pos = titleLayout?.position || 'auto';
  if (pos === 'custom') {
    const left = Math.max(0, Math.min(90, Number(titleLayout.left ?? 12)));
    const top = Math.max(0, Math.min(90, Number(titleLayout.top ?? 12)));
    return {
      position: 'absolute',
      left: `${left}%`,
      top: `${top}%`,
      maxWidth: `calc(100% - ${Math.min(85, left)}% - 6px)`,
    };
  }
  const [row, col] = pos.split('-');
  const style = { position: 'absolute', maxWidth: '86%' };
  if (pos === 'auto' || row === 'top') {
    style.top = '15%';
  } else if (pos === 'upper-middle') {
    style.top = '24%';
  } else if (pos === 'lower-middle') {
    style.top = '66%';
  } else if (row === 'middle') {
    style.top = '50%';
  } else if (row === 'bottom') {
    style.bottom = '15%';
  } else {
    style.top = '15%';
  }

  let transform = row === 'middle' && pos !== 'upper-middle' && pos !== 'lower-middle' ? 'translateY(-50%)' : '';
  if (col === 'left') {
    style.left = '8%';
  } else if (col === 'right') {
    style.right = '8%';
  } else {
    style.left = '50%';
    transform = transform ? `translateX(-50%) ${transform}` : 'translateX(-50%)';
  }
  if (transform) style.transform = transform;
  return style;
}

function CoverTitleLayout({ label, value, onChange, automaticPosition }) {
  const set = (patch) => onChange({ ...value, ...patch });
  const changePosition = (position) => {
    set(position === 'custom'
      ? { position, left: value.left ?? 12, top: value.top ?? 12 }
      : { position });
  };

  return (
    <fieldset aria-label={label + '排版'} className="mt-2 space-y-2.5 text-xs text-slate-600">
      <div className="space-y-1">
        <span className="block font-medium text-slate-600">文字方向</span>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label={label + '文字方向'}>
          {COVER_LAYOUT_DIRECTIONS.map(([key, name]) => {
            const active = (value.direction || 'auto') === key;
            return (
              <button
                key={key}
                type="button"
                aria-pressed={active}
                onClick={() => set({ direction: key })}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
                  active
                    ? 'border-[#6366F1] bg-[#EEF2FF] text-[#4338CA] shadow-xs'
                    : 'border-[#DCE2EE] bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                {name}
              </button>
            );
          })}
        </div>
      </div>

      <div className="space-y-1">
        <span className="block font-medium text-slate-600">位置</span>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label={label + '位置'}>
          {COVER_LAYOUT_POSITIONS.map(([key, name]) => {
            const active = (value.position || 'auto') === key;
            const display = key === 'auto' ? (automaticPosition || name) : name;
            return (
              <button
                key={key}
                type="button"
                aria-pressed={active}
                onClick={() => changePosition(key)}
                className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                  active
                    ? 'border-[#6366F1] bg-[#EEF2FF] text-[#4338CA] shadow-xs'
                    : 'border-[#DCE2EE] bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                {display}
              </button>
            );
          })}
        </div>
      </div>

      {value.position === 'custom' ? (
        <div className="grid grid-cols-2 gap-2 pt-0.5">
          {([['left', '距左侧'], ['top', '距上部']]).map(([key, name]) => (
            <label key={key} className="grid gap-1">
              <span>{name} {value[key]}%</span>
              <input type="range" min={0} max={90} step={1} value={value[key]}
                aria-label={label + name} aria-valuetext={value[key] + '%'}
                onChange={(event) => set({ [key]: Number(event.target.value) })}
                className="w-full accent-indigo-600" />
            </label>
          ))}
        </div>
      ) : null}
    </fieldset>
  );
}

function coverVersionPath(version) {
  return version?.url || version?.path || version?.image || '';
}

const EPISODE_TAGS = ['无', '(上)', '(中)', '(下)', '(上集)', '(下集)', '(番外)', '自定义'];
const PRESET_EPISODE_TAGS = EPISODE_TAGS.filter((t) => t !== '无' && t !== '自定义');

function withCacheBust(url, version) {
  if (!url || /^(data:|blob:)/i.test(url) || !version) return url;
  return `${url}${url.includes('?') ? '&' : '?'}v=${encodeURIComponent(version)}`;
}

/**
 * Cover Generation Modal (AI directly outputs finished cover image with typography, no secondary overlay)
 */
export function CoverDownloadButton({ source, filename, label = '保存封面', notify }) {
  const [saving, setSaving] = useState(false);

  async function saveCover() {
    setSaving(true);
    try {
      await downloadCoverImage(source, filename);
    } catch (error) {
      notify?.(error.message || '保存封面失败', 'error');
    } finally {
      setSaving(false);
    }
  }

  return (
    <button type="button" onClick={saveCover} disabled={saving} className="wb-btn-secondary bg-white py-1 px-2 text-xs">
      <Download className="h-3.5 w-3.5" aria-hidden="true" />
      {saving ? '正在保存…' : label}
    </button>
  );
}

export function CoverModal({
  open,
  onClose,
  project,
  coverStyles = null,
  defaultCoverStyle,
  onSuggest,
  onPreview,
  onGenerate,
  onRestore,
  onSaveDraft,
  onCopy,
  notify,
  suggesting = false,
  generating = false,
  taskProgress = [],
}) {
  const defaultRatio = project?.aspect_ratio || project?.ratio || '9:16';
  const [ratio, setRatio] = useState(defaultRatio);
  const [resolution, setResolution] = useState(project?.resolution || '2K');
  const [layoutStyle, setLayoutStyle] = useState(DEFAULT_COVER_STYLE);
  const [mainTitle, setMainTitle] = useState(project?.cover_config?.main_title || project?.book_name || '');
  const [episodeTag, setEpisodeTag] = useState(project?.cover_config?.episode_tag || '无');
  const [customEpisode, setCustomEpisode] = useState('');
  const [subtitle, setSubtitle] = useState(project?.cover_config?.subtitle || '');
  const [textMode, setTextMode] = useState('ai');
  const noText = textMode === 'none';
  const [backgrounds, setBackgrounds] = useState(null);
  const [backgroundId, setBackgroundId] = useState('');
  const [uploadingBackground, setUploadingBackground] = useState(false);
  const [styleSelection, setStyleSelection] = useState(null);
  const [visualPrompt, setVisualPrompt] = useState(project?.cover_config?.visual_prompt || '');
  const [titleLayout, setTitleLayout] = useState(AUTO_COVER_LAYOUT);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [previewCoverId, setPreviewCoverId] = useState(null);
  const [previewRatio, setPreviewRatio] = useState('9:16');
  const [previewing, setPreviewing] = useState(false);
  const [promptPreview, setPromptPreview] = useState(null);
  const [syncingTitles, setSyncingTitles] = useState(false);
  const [closing, setClosing] = useState(false);
  const latestInputs = useRef(null);
  const allCoverStyles = Array.isArray(coverStyles) ? coverStyles : COVER_STYLES;
  const visibleCoverStyles = allCoverStyles.filter((style) => !style.hidden);
  const styleOptions = visibleCoverStyles.length ? visibleCoverStyles : allCoverStyles;
  const defaultStyle = styleOptions.find((style) => style.key === defaultCoverStyle) || styleOptions[0] || AUTOMATIC_COVER_STYLE;
  const activeStyle = styleOptions.find((style) => style.name === layoutStyle || style.key === layoutStyle) || defaultStyle;
  const styleDemo = (style) => style.preview_image ? mediaUrl(style.preview_image)
    : style.demo_url || `/demos/cover-styles/${style.key}.png?v=3`;
  const selectedBackground = backgrounds?.find((item) => item.id === backgroundId);
  const missingBackground = Boolean(backgrounds && backgroundId && !selectedBackground);
  const canUseFixedBackground = Boolean(selectedBackground || (!backgroundId && activeStyle.fixed_background));
  const fixedBackgroundPreview = selectedBackground?.url
    || (!backgroundId && activeStyle.fixed_background ? `/demos/cover-presets/${activeStyle.key}.png` : '');
  const inheritedStyle = styleSelection?.inherited;

  const loadInputs = (config, selection = styleSelection) => {
    const intake = project.intake || project.intake_info || {};
    setRatio(config.ratio || project.aspect_ratio || project.ratio || '9:16');
    setResolution(config.resolution || project.resolution || '2K');
    const visual = selection?.style_key || config.style_key || config.layout_style || defaultStyle.name;
    setLayoutStyle(visual);
    setMainTitle(config.main_title_input ?? config.main_title ?? (intake.cover_main_title || project.cover_title || project.book_name || project.name || ''));
    setSubtitle(config.subtitle_input ?? config.subtitle ?? (intake.cover_sub_title || ''));
    setTextMode(config.text_mode || 'ai');
    setBackgroundId(config.background_id || '');
    const tag = (config.episode_tag_input ?? config.episode_tag) || '无';
    const preset = tag === '无' || PRESET_EPISODE_TAGS.includes(tag);
    setEpisodeTag(preset ? tag : '自定义');
    setCustomEpisode(preset ? '' : tag);
    setVisualPrompt(config.visual_prompt || intake.cover_visual_prompt || '');
    setTitleLayout({ ...AUTO_COVER_LAYOUT, ...config.title_layout });
    setPromptPreview(null);
  };

  useEffect(() => {
    if (!open) {
      setStyleSelection(null);
      return;
    }
    if (project) {
      setStyleSelection(null);
      setBackgrounds(null);
      const draft = project.cover_draft || {};
      const config = Object.keys(draft).length ? draft : project.cover_config || {};
      const controller = new AbortController();
      api.get('/api/cover-backgrounds', { signal: controller.signal })
        .then(({ backgrounds: loaded }) => {
          if (!controller.signal.aborted) setBackgrounds((current) => [
            ...loaded, ...(current || []).filter((item) => !loaded.some((other) => other.id === item.id)),
          ]);
        })
        .catch((error) => { if (!controller.signal.aborted) notify?.(error.message || '底图库读取失败', 'error'); });
      api.get(`/api/projects/${project.id}/cover/styles`, { signal: controller.signal }).then((selection) => {
        if (controller.signal.aborted) return;
        setStyleSelection(selection);
        loadInputs(config, selection);
      }).catch(() => {
        if (controller.signal.aborted) return;
        setStyleSelection({});
        loadInputs(config, null);
      });
      return () => controller.abort();
    }
  }, [open, project?.id]);

  const finalEpisodeTag = episodeTag === '无' ? '' : episodeTag === '自定义' ? customEpisode : episodeTag;
  const coverHistory = Array.isArray(project?.cover_history) ? project.cover_history : [];
  const activeCoverPath = project?.cover_image || '';
  const activeCoverPath3x4 = project?.cover_image_3x4 || '';
  const isCurrentCover = (item) => project?.cover_id
    ? Boolean(item && item.id === project.cover_id)
    : Boolean(activeCoverPath && coverVersionPath(item) && mediaUrl(coverVersionPath(item)) === mediaUrl(activeCoverPath));
  const selectedPreview = coverHistory.find((item) => item.id === previewCoverId);
  const historicalPreview = selectedPreview && !isCurrentCover(selectedPreview);
  const previewPath = coverVersionPath(selectedPreview) || activeCoverPath;
  const previewPath3x4 = selectedPreview?.path_3x4 || (historicalPreview ? '' : activeCoverPath3x4);
  const shownPreviewPath = previewRatio === '3:4' && previewPath3x4 ? previewPath3x4 : previewPath;
  const previewConfig = selectedPreview?.config || project?.cover_config || {};
  const previewSpecs = previewPath
    ? [previewRatio === '3:4' && previewPath3x4 ? '3:4' : (previewConfig.ratio || '9:16'), previewConfig.resolution].filter(Boolean).join(' · ')
    : ['9:16 / 3:4', resolution].join(' · ');
  const coverInputs = {
    ratio: '9:16', resolution, layout_style: styleOptions.length ? activeStyle.name : '',
    style_key: styleOptions.length ? activeStyle.key : '', main_title: mainTitle,
    episode_tag: finalEpisodeTag, subtitle, visual_prompt: visualPrompt,
    title_layout: titleLayout,
    subtitle_layout: { direction: titleLayout.direction, position: 'auto' },
    text_mode: textMode,
    background_id: backgroundId,
  };
  latestInputs.current = coverInputs;

  if (!open) return null;

  const previewKey = JSON.stringify(coverInputs);
  const shownPrompt = promptPreview?.key === previewKey ? promptPreview : null;
  const verticalTitle = titleLayout.direction === 'vertical';
  const mainLines = coverTextLines(mainTitle || project.cover_title || project.title || '精彩好书推荐', activeStyle, titleLayout.direction);
  const subLines = coverTextLines(subtitle, activeStyle, titleLayout.direction, true);
  const titleOverLimit = !noText && !verticalTitle && Math.max(mainLines.length, subLines.length) > (activeStyle.title_max_lines || 2);

  const suggestTask = taskProgress.find((task) => task.type === 'cover_extract' || task.title === '提取副标题和画面内容');
  const generateTask = taskProgress.find((task) => task.type === 'cover_generate' || task.title === '封面生成');

  const syncParentTitles = async () => {
    if (!project.parent_project_id) {
      notify?.('尚未关联上集，请先在「基础信息」的「关联项目」中选择上集', 'error');
      return;
    }
    setSyncingTitles(true);
    try {
      const { project: parent } = await api.get(`/api/projects/${encodeURIComponent(project.parent_project_id)}`);
      const intake = parent.intake_info || parent.intake || {};
      const titles = [parent.cover_draft, parent.cover_config,
        { main_title: intake.cover_main_title, subtitle: intake.cover_sub_title }]
        .map((source) => ({
          main: (source?.main_title_input ?? source?.main_title ?? '').trim(),
          sub: (source?.subtitle_input ?? source?.subtitle ?? '').trim(),
        }))
        .find(({ main, sub }) => main || sub);
      if (!titles) {
        notify?.('上集还没有填写封面主副标题', 'error');
        return;
      }
      if (titles.main) setMainTitle(titles.main);
      if (titles.sub) setSubtitle(titles.sub);
      notify?.(titles.main && titles.sub ? '已同步上集主副标题' :
        titles.main ? '已同步上集主标题，保留本集副标题' : '已同步上集副标题，保留本集主标题', 'success');
    } catch {
      notify?.('无法读取上集，请检查关联项目后重试', 'error');
    } finally {
      setSyncingTitles(false);
    }
  };

  const handleSuggest = async (visualOnly = false) => {
    if (!onSuggest) return;
    const keepSubtitle = Boolean(noText || visualOnly || subtitle.trim());
    const plan = await onSuggest({
      layout_style: coverInputs.layout_style,
      style_key: coverInputs.style_key,
      main_title: noText ? '' : mainTitle,
      ...(keepSubtitle ? { subtitle: noText ? '' : subtitle.trim(), visual_only: true } : {}),
    });
    if (plan) {
      const nextSubtitle = keepSubtitle ? subtitle : (plan.subtitle || '');
      const draft = { ...latestInputs.current, subtitle: nextSubtitle, visual_prompt: plan.visual_prompt || '' };
      if (!keepSubtitle) setSubtitle(draft.subtitle);
      setVisualPrompt(draft.visual_prompt);
      await onSaveDraft(draft);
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

  const handleClose = async () => {
    setClosing(true);
    try {
      if (!styleSelection || await onSaveDraft(missingBackground ? { ...coverInputs, background_id: '' } : coverInputs)) onClose();
    } finally {
      setClosing(false);
    }
  };

  const handleGenerate = async () => {
    if (styleSelection && !titleOverLimit && (textMode !== 'fixed' || canUseFixedBackground)) {
      await onGenerate({ ...coverInputs, preview_signature: shownPrompt?.signature });
    }
  };

  async function uploadBackground(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setUploadingBackground(true);
    try {
      const form = new FormData();
      form.append('file', file);
      const { background } = await api.post('/api/cover-backgrounds', form);
      setBackgrounds((items) => [background, ...(items || []).filter((item) => item.id !== background.id)]);
      setBackgroundId(background.id);
      setTextMode('fixed');
      notify?.('底图已保存到图库', 'success');
    } catch (error) {
      notify?.(error.message || '底图上传失败', 'error');
    } finally {
      setUploadingBackground(false);
    }
  }

  const handleRestore = async (item) => {
    if (await onRestore?.(item.id)) {
      const config = item.config || {};
      setPreviewCoverId(null);
      loadInputs(config, inheritedStyle ? styleSelection : null);
      await onSaveDraft(config);
    }
  };

  const visibleTasks = taskProgress.filter((task) => task?.status === 'running' || task?.status === 'failed' || task?.status === 'error');

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]">
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-[#E5E9F2] bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#E5E9F2] px-5 py-3">
          <div>
            <h3 className="text-base font-bold text-slate-800">生成封面图</h3>
            <p className="text-xs text-slate-500">{noText ? '生成不含标题的封面' : textMode === 'fixed' ? '使用选定底图合成标题'
              : textMode === 'typeset' ? '生成无字底图，再合成标题' : '用 AI 同时生成画面和标题'}</p>
          </div>
          <button
            type="button"
            onClick={handleClose}
            disabled={closing || syncingTitles}
            aria-label="保存并关闭封面"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          <div className="space-y-3 rounded-xl border border-[#E5E9F2] bg-[#FAFBFD] p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-semibold text-slate-600">生成尺寸</span>
                <span className="rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                  固定 9:16 生成 · 自动裁剪 3:4 双尺寸
                </span>
                {defaultRatio !== '9:16' && defaultRatio !== '3:4' ? (
                  <span className="text-[11px] text-amber-600">画布 {defaultRatio} 首帧将自动适配裁剪</span>
                ) : null}
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-slate-600">清晰度</span>
                <SegGroup options={['1K', '2K']} value={resolution} onChange={setResolution} size="xs" />
              </div>
            </div>

            {inheritedStyle && <p className="text-xs text-slate-500">系列默认沿用「{styleSelection.series_name}」，可单独更换。</p>}

              <div className="rounded-xl border border-[#DCE2EE] bg-white p-3">
                <div className="mb-2 flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-700">封面画风</span>
                  <span className="truncate rounded-md bg-[#EEF2FF] px-2 py-0.5 text-[11px] font-semibold text-[#4338CA]">
                    {styleOptions.length ? activeStyle.name : '自动搭配'}
                  </span>
                </div>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-12 items-start">
                  <div className="grid max-h-[396px] auto-rows-max grid-cols-4 gap-1.5 overflow-y-auto pr-1 sm:col-span-9 sm:grid-cols-6 md:grid-cols-8">
                    {styleOptions.map((style) => {
                      const active = activeStyle.key === style.key;
                      return (
                        <button
                          key={style.key}
                          type="button"
                          disabled={!styleSelection}
                          onClick={() => setLayoutStyle(style.key)}
                          aria-pressed={active}
                          className={`flex flex-col self-start overflow-hidden rounded-lg border p-1 text-left transition ${
                            active
                              ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] shadow-xs'
                              : 'bg-white border-[#DCE2EE] text-slate-700 hover:bg-slate-50'
                          }`}
                        >
                          <div className="relative w-full overflow-hidden rounded bg-slate-100" style={{ aspectRatio: '3 / 4' }}>
                            <img src={styleDemo(style)} alt="" loading="lazy" decoding="async"
                              className="h-full w-full object-contain" />
                          </div>
                          <div className="mt-1 truncate px-0.5 text-[10px] leading-tight font-semibold" title={style.name}>{style.name}</div>
                        </button>
                      );
                    })}
                  </div>
                  <div aria-label="所选画风预览" className="flex items-center justify-center rounded-lg border border-[#E5E9F2] bg-[#FAFBFD] p-2.5 sm:col-span-3">
                    {styleOptions.length ? <img
                      key={activeStyle.key}
                      src={styleDemo(activeStyle)}
                      onError={(e) => {
                        const svgUrl = `/demos/cover-styles/${activeStyle.key}.svg`;
                        if (!e.currentTarget.src.endsWith('.svg')) {
                          e.currentTarget.src = svgUrl;
                        }
                      }}
                      alt={`${activeStyle.name}排版示例`}
                      className="h-56 sm:h-[374px] w-full rounded border border-slate-200 bg-white object-contain"
                    /> : <span className="text-xs text-slate-500">暂无画风预览</span>}
                  </div>
                </div>
              </div>

          </div>

          {/* 2. Bottom 2-Card Row: Left (Title+Tag+Layout) + Right (AI Scene Top + Cover Preview Bottom) */}
          <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2">
            <div className={`grid content-start gap-3 rounded-xl border border-[#E5E9F2] bg-[#FAFBFD] p-3.5 ${noText ? '' : 'sm:grid-cols-[minmax(0,1fr)_200px]'}`}>
              <div className="min-w-0 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-1 text-xs text-slate-700">
                  <select aria-label="封面文字" className="wb-select w-auto text-xs" value={textMode} disabled={!styleSelection || uploadingBackground || generating || syncingTitles}
                    onChange={(event) => setTextMode(event.target.value)}>
                    <option value="ai">随封面风格 · AI 排字</option>
                    <option value="typeset">底图加程序排字</option>
                    <option value="fixed">固定底图排字</option>
                    <option value="none">不加标题</option>
                  </select>
                  {!noText && (
                    <button type="button" className="wb-btn-secondary px-2 py-1 text-xs"
                      disabled={!styleSelection || syncingTitles || generating || suggesting || closing || previewing}
                      onClick={syncParentTitles}>
                      {syncingTitles ? '同步中…' : '同步上集主副标题'}
                    </button>
                  )}
                </div>
                {!noText && <>
                  <fieldset disabled={syncingTitles} className="grid min-w-0 grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <div className="flex items-center justify-between gap-1 mb-1">
                        <label htmlFor="cover-title" className="text-xs font-semibold text-slate-600" title="主标题（支持换行）">主标题</label>
                        <CopyButton
                          text={mainTitle}
                          label="主标题"
                          onCopy={onCopy}
                          className="!px-1.5 !py-0.5 !text-[10px]"
                        />
                      </div>
                      <textarea
                        id="cover-title"
                        rows={2}
                        value={mainTitle}
                        onChange={(e) => setMainTitle(e.target.value)}
                        placeholder={'例如：\n读完这本奇书\n我彻底戒掉了内耗'}
                        className="wb-input min-h-[54px] resize-none text-xs"
                      />
                    </div>

                    <div>
                      <div className="flex items-center justify-between gap-1 mb-1">
                        <label htmlFor="cover-subtitle" className="text-xs font-semibold text-slate-600" title="副标题 / 卖点补充">副标题</label>
                        <CopyButton
                          text={subtitle}
                          label="副标题 / 卖点补充"
                          onCopy={onCopy}
                          className="!px-1.5 !py-0.5 !text-[10px]"
                        />
                      </div>
                      <textarea
                        id="cover-subtitle"
                        rows={2}
                        value={subtitle}
                        onChange={(e) => setSubtitle(e.target.value)}
                        placeholder="例如：豆瓣 9.3 高分神作"
                        className="wb-input min-h-[54px] resize-none text-xs"
                      />
                    </div>
                  </fieldset>

                  <div>
                    <div className="mb-1 text-xs font-semibold text-slate-600">主标题旁分集标签</div>
                    <SegGroup options={EPISODE_TAGS} value={episodeTag} onChange={setEpisodeTag} size="xs" />
                    {episodeTag === '自定义' ? (
                      <input
                        type="text"
                        value={customEpisode}
                        onChange={(e) => setCustomEpisode(e.target.value)}
                        placeholder="输入自定义分集标签，如 (第1期)"
                        className="wb-input mt-1.5 text-xs"
                      />
                    ) : null}
                  </div>

                  <div className="border-t border-[#E5E9F2] pt-2.5">
                    <div className="text-xs font-semibold text-slate-700">主副标题文字排版（副标题紧跟主标题下方，默认留安全边距）</div>
                    <CoverTitleLayout
                      label="主副标题"
                      value={titleLayout}
                      onChange={setTitleLayout}
                      automaticPosition="自动排版"
                    />
                    {textMode === 'fixed' && (
                      <section aria-label="固定底图" className="mt-2 space-y-2 rounded-lg border border-slate-200 bg-white p-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <label htmlFor="cover-background-choice" className="text-xs font-semibold text-slate-800">选择底图</label>
                          <label className={`wb-btn-secondary px-2 py-1 text-xs focus-within:outline focus-within:outline-2 ${uploadingBackground || generating ? 'opacity-60' : 'cursor-pointer'}`}>
                            {uploadingBackground ? '正在上传…' : '上传底图'}
                            <input className="sr-only" type="file" aria-label="上传封面底图" accept="image/jpeg,image/png,image/webp"
                              disabled={uploadingBackground || generating} onChange={uploadBackground} />
                          </label>
                        </div>
                        <select id="cover-background-choice" value={backgroundId} className="wb-select w-full text-xs"
                          disabled={uploadingBackground || generating} onChange={(event) => setBackgroundId(event.target.value)}>
                          <option value="">{activeStyle.fixed_background ? `使用「${activeStyle.name}」自带底图` : '请选择已上传的底图'}</option>
                          {backgroundId && !selectedBackground && <option value={backgroundId} disabled>{missingBackground ? '原底图已移出图库' : '之前选择的底图'}</option>}
                          {backgrounds?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                        </select>
                        {!canUseFixedBackground && (
                          <p className="text-xs text-slate-600">上传一张图或选择图库里的图片后即可生成。</p>
                        )}
                      </section>
                    )}
                  </div>
                </>}
              </div>
              {!noText && (
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                    <span>文字位置实比例预览</span>
                    <div className="inline-flex rounded-md border border-slate-200 bg-white p-0.5">
                      {['9:16', '3:4'].map((r) => (
                        <button
                          key={r}
                          type="button"
                          onClick={() => setPreviewRatio(r)}
                          className={`rounded px-1.5 py-0.5 text-[10px] font-medium transition ${
                            previewRatio === r ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-50'
                          }`}
                        >
                          {r}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="flex items-center justify-center sm:min-h-[306px] rounded-lg border border-slate-200/80 bg-slate-100/80 p-2.5">
                    <div
                      aria-label="封面文字预览"
                      className={`relative overflow-hidden rounded-lg bg-slate-900 text-white shadow-inner ${
                        previewRatio === '3:4' ? 'w-44' : 'w-40'
                      }`}
                      style={{ aspectRatio: previewRatio === '3:4' ? '3 / 4' : '9 / 16' }}
                    >
                      {previewRatio === '9:16' && (
                        <div
                          className="pointer-events-none absolute inset-x-0 border-y border-dashed border-white/25"
                          style={{ top: '12.5%', bottom: '12.5%' }}
                        >
                          <span className="absolute right-1 top-0.5 text-[9px] text-white/40">3:4 安全区</span>
                        </div>
                      )}
                      <div
                        className={`flex gap-0.5 ${verticalTitle ? 'flex-row-reverse items-start' : 'flex-col'} ${
                          /-left$/.test(titleLayout.position) ? 'text-left items-start' : /-right$/.test(titleLayout.position) ? 'text-right items-end' : 'text-center items-center'
                        }`}
                        style={coverPreviewTextStyle(titleLayout)}
                      >
                        {mainLines.map((line, index) => (
                          <span key={index} className="text-[11px] leading-tight font-bold whitespace-nowrap"
                            style={verticalTitle ? { writingMode: 'vertical-rl' } : undefined}>
                            {line}
                            {index === mainLines.length - 1 && finalEpisodeTag ? (
                              <span className="ml-0.5 text-[9px] font-medium text-amber-300">{finalEpisodeTag}</span>
                            ) : null}
                          </span>
                        ))}
                        {subLines.map((line, index) => (
                          <span key={`sub-${index}`} className="text-[9px] leading-tight text-slate-200 whitespace-nowrap"
                            style={verticalTitle ? { writingMode: 'vertical-rl' } : undefined}>
                            {line}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                  {titleOverLimit && <p role="alert" className="mt-1 text-xs text-rose-700">
                    横排最多 {(activeStyle.title_max_lines || 2)} 行，请合并部分换行。
                  </p>}
                </div>
              )}
            </div>

            <div className="grid gap-3 rounded-xl border border-[#E5E9F2] bg-[#FAFBFD] p-3.5 sm:grid-cols-[minmax(0,1fr)_220px]">
              <div className="min-w-0 space-y-3">
                {textMode === 'fixed' ? (
                  <section aria-label="固定底图预览" className="flex flex-col gap-2">
                    <h3 className="text-xs font-semibold text-slate-700">底图预览</h3>
                    {fixedBackgroundPreview ? (
                      <img src={fixedBackgroundPreview} alt="当前封面底图" className="max-h-44 w-full rounded-lg bg-slate-100 object-contain" />
                    ) : (
                      <p className="rounded-lg border border-dashed border-slate-300 px-3 py-4 text-center text-xs text-slate-600">尚未选择底图</p>
                    )}
                  </section>
                ) : (
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center justify-between gap-1 w-full">
                      <label htmlFor="cover-scene" className="text-xs font-semibold text-slate-700">AI 提取画面内容</label>
                      <CopyButton
                        text={visualPrompt}
                        label="画面视觉描述（可选）"
                        onCopy={onCopy}
                        className="!px-1.5 !py-0.5 !text-[10px]"
                      />
                    </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleSuggest(true)}
                          disabled={syncingTitles || suggesting || generating || previewing}
                          className="wb-btn-secondary py-1 px-2 text-xs"
                        >
                          {suggesting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5 text-[#6366F1]" />}
                          {taskButtonText(suggestTask?.status, '提取内容', '正在提取')}
                        </button>
                        {!noText && <button
                          type="button"
                          onClick={() => handleSuggest(false)}
                          disabled={syncingTitles || suggesting || generating || previewing}
                          className="wb-btn-secondary py-1 px-2 text-xs"
                        >
                          {suggesting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5 text-[#6366F1]" />}
                          {taskButtonText(suggestTask?.status, '提取副标和画面', '正在提取')}
                        </button>}
                      </div>
                    </div>

                    <textarea
                      id="cover-scene"
                      rows={4}
                      value={visualPrompt}
                      onChange={(e) => setVisualPrompt(e.target.value)}
                      placeholder="AI 提取后会自动填充主体人物、场景光影与排版构图描述"
                      className="wb-input w-full sm:h-60 resize-none text-xs leading-relaxed"
                    />
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={handleGenerate}
                    disabled={syncingTitles || !styleSelection || titleOverLimit || generating || suggesting || previewing
                      || uploadingBackground || (textMode === 'fixed' && !canUseFixedBackground)}
                    className="wb-btn-primary flex-1 justify-center"
                  >
                    {generating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />}
                    {taskButtonText(generateTask?.status, '生成封面图', '正在生成封面')}
                  </button>
                  <button
                    type="button"
                    aria-expanded={Boolean(shownPrompt)}
                    onClick={handlePreview}
                    disabled={syncingTitles || !styleSelection || titleOverLimit || previewing || suggesting || generating
                      || uploadingBackground || (textMode === 'fixed' && !canUseFixedBackground)}
                    className="wb-btn-secondary text-xs"
                  >
                    {previewing ? '加载中…' : shownPrompt ? '收起说明' : textMode === 'fixed' ? '合成说明' : '生图提示词'}
                  </button>
                </div>

                {visibleTasks.map((task) => <TaskProgressCard key={task.type || task.title} task={task} compact />)}

                {shownPrompt ? (
                  <section aria-label={textMode === 'fixed' ? '合成说明' : '生图提示词'} className="max-h-32 space-y-2 overflow-auto rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700">
                    <CopyButton text={shownPrompt.prompt} label={textMode === 'fixed' ? '封面合成说明' : '封面生图提示词'} onCopy={onCopy} />
                    <p className="whitespace-pre-wrap break-words">{shownPrompt.prompt}</p>
                    {shownPrompt.negative_prompt ? (
                      <p className="whitespace-pre-wrap break-words">排除项　{shownPrompt.negative_prompt}</p>
                    ) : null}
                  </section>
                ) : null}
              </div>
              <div className="flex min-w-0 flex-col space-y-2.5 border-t border-[#E5E9F2] pt-3 sm:border-l sm:border-t-0 sm:pl-3 sm:pt-0">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-slate-600">
                  <span>{historicalPreview ? '历史封面预览' : '封面成品预览'}</span>
                  <div className="flex items-center gap-2">
                    {previewPath3x4 ? (
                      <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-[11px]">
                        {['9:16', '3:4'].map((r) => (
                          <button
                            key={r}
                            type="button"
                            onClick={() => setPreviewRatio(r)}
                            className={`rounded-md px-2 py-0.5 font-medium transition ${
                              previewRatio === r ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-50'
                            }`}
                          >
                            {r}
                          </button>
                        ))}
                      </div>
                    ) : null}
                    <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                      project?.cover_first_frame ? 'bg-teal-50 text-teal-700' : 'bg-slate-200/70 text-slate-600'
                    }`}>
                      {project?.cover_first_frame ? '首帧已启用' : '仅独立封面'}
                    </span>
                  </div>
                </div>

                <div className="flex flex-1 items-center justify-center rounded-xl border border-dashed border-[#CBD5E1] bg-white p-2.5 min-h-[220px]">
                  {shownPreviewPath ? (
                    <img
                      src={withCacheBust(mediaUrl(shownPreviewPath), project?.updated)}
                      alt="封面预览"
                      className="max-h-[300px] w-full rounded-lg object-contain shadow-sm"
                    />
                  ) : (
                    <div className="text-center text-slate-400 py-6">
                      <ImageIcon className="mx-auto mb-2 h-8 w-8 opacity-40" />
                      <p className="text-[11px]">提取画面后点击生成封面</p>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                  <span>{previewSpecs}</span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {previewPath ? (
                      <CoverDownloadButton
                        source={previewPath}
                        label="保存 9:16"
                        filename={(previewConfig.main_title || project?.name || '项目') + '-封面-9x16'}
                        notify={notify}
                      />
                    ) : null}
                    {previewPath3x4 ? (
                      <CoverDownloadButton
                        source={previewPath3x4}
                        label="保存 3:4"
                        filename={(previewConfig.main_title || project?.name || '项目') + '-封面-3x4'}
                        notify={notify}
                      />
                    ) : null}
                    {historicalPreview ? (
                      <button type="button" onClick={() => setPreviewCoverId(null)} className="wb-btn-secondary py-1 px-2 text-[11px]">
                        当前封面
                      </button>
                    ) : null}
                  </div>
                </div>

              {coverHistory.length > 0 ? (
                <div className="border-t border-[#E5E9F2] pt-2.5 space-y-2">
                  <button
                    type="button"
                    onClick={() => setHistoryExpanded((v) => !v)}
                    className="flex w-full items-center justify-between text-xs font-bold text-slate-700"
                  >
                    <span className="inline-flex items-center gap-1.5">
                      <History className="h-3.5 w-3.5 text-[#6366F1]" />
                      历史版本 ({coverHistory.length})
                    </span>
                    <span className="text-[11px] font-medium text-[#4338CA]">
                      {historyExpanded ? '收起' : '展开'}
                    </span>
                  </button>
                  {historyExpanded ? (
                    <div className="max-h-48 space-y-2 overflow-y-auto pt-1">
                      {coverHistory.map((item, idx) => {
                        const itemUrl = coverVersionPath(item);
                        const isCurrent = isCurrentCover(item);
                        const isPreviewed = selectedPreview ? item === selectedPreview : isCurrent;
                        const cfg = item.config || {};
                        const name = cfg.main_title || '封面版本 #' + (coverHistory.length - idx);
                        return (
                          <div
                            key={item.id || idx}
                            className={'flex items-center gap-1 rounded-lg border p-1.5 text-xs ' +
                              (isPreviewed ? 'border-indigo-500 bg-indigo-50' : 'border-[#E5E9F2] bg-white')}
                          >
                            <button type="button" onClick={() => setPreviewCoverId(item.id)} disabled={!itemUrl}
                              aria-label={'预览封面：' + name} aria-pressed={isPreviewed}
                              className="flex min-w-0 flex-1 items-center gap-2 rounded text-left hover:bg-indigo-100/80">
                              <span className="flex h-10 w-8 shrink-0 items-center justify-center overflow-hidden rounded border border-[#E5E9F2] bg-slate-100">
                                {itemUrl ? <img src={mediaUrl(itemUrl)} alt="" className="h-full w-full object-cover" />
                                  : <ImageIcon className="h-3.5 w-3.5 text-slate-400" />}
                              </span>
                              <span className="min-w-0">
                                <span className="block truncate font-semibold text-slate-800">{name}</span>
                                <span className="block truncate text-[10px] text-slate-500">
                                  {[cfg.layout_style, cfg.ratio].filter(Boolean).join(' · ') || '兼容旧版'}
                                </span>
                              </span>
                            </button>
                            {isCurrent ? (
                              <span className="shrink-0 rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700">
                                当前
                              </span>
                            ) : (
                              <button
                                type="button"
                                onClick={() => handleRestore(item)}
                                aria-label={'设为当前封面：' + name}
                                disabled={syncingTitles || generating || suggesting || !itemUrl}
                                className="wb-btn-secondary shrink-0 py-0.5 px-1.5 text-[10px]"
                              >
                                启用
                              </button>
                            )}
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
export function AlignConfirmModal({ open, onClose, alignments = [], onConfirm, applying = false, sourceUrl, progressTask,
  playbackRate = 1, shotRates = [] }) {
  const [rows, setRows] = useState([]);
  const [playingIdx, setPlayingIdx] = useState(null);
  const player = useRef(null);
  const playUntil = useRef(0);

  useEffect(() => {
    if (open) {
      setPlayingIdx(null);
      setRows(createAlignmentRows(alignments));
    }
  }, [open, alignments]);

  if (!open) return null;

  const updateRow = (idx, patch, isConfirmToggle = false) => {
    setRows((prev) => prev.map((row, i) => i === idx ? editAlignmentRow(row, patch, isConfirmToggle) : row));
  };

  const togglePlayRow = (idx, start, end) => {
    if (!player.current || !sourceUrl || end <= start) return;
    if (playingIdx === idx && !player.current.paused) {
      player.current.pause();
      setPlayingIdx(null);
      return;
    }
    playUntil.current = end;
    player.current.playbackRate = playbackRate * (shotRates[idx] ?? 1);
    player.current.currentTime = start;
    setPlayingIdx(idx);
    player.current.play().catch(() => setPlayingIdx(null));
  };

  const rowErrors = validateAlignmentRows(rows);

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
              <span className="text-slate-500">分镜校验通过</span>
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
              {applying ? taskButtonText(progressTask?.status, '正在写入…', '处理中…') : '一键写入分镜'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
