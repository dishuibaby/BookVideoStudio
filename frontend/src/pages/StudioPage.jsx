import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Copy,
  Film,
  FolderOpen,
  Image as ImageIcon,
  Layers,
  Loader2,
  Mic,
  Music,
  Pause,
  Play,
  RefreshCw,
  Save,
  Scissors,
  Sparkles,
  Trash2,
  Type,
  Upload,
  Volume2,
  Wand2,
  History,
  Link2,
  FileAudio,
  Sliders,
  Download,
} from 'lucide-react';
import { api, pollTask, mediaUrl } from '../api';
import { useAutoSavePreference } from '../autoSave';
import { getProjectPathValue, rebaseProjectEdit, resolveProjectEdit, saveProjectOnce, updateProjectLocal } from '../projectMerge';
import { jianyingOptions } from '../jianyingOptions';
import {
  SegGroup,
  ProgressBanner,
  CoverModal,
  CoverDownloadButton,
  CopyButton,
  copyWorkbenchText,
  HistoryGalleryModal,
  AlignConfirmModal,
} from '../components/UiKit';
import ShotSubtitlePanel from '../components/ShotSubtitlePanel';
import BookRecreationPanel from '../components/BookRecreationPanel';
import ProjectCopyPanel from '../components/ProjectCopyPanel';
import DraftReviewModal from '../components/DraftReviewModal';

import {
  TaskProgressCard, taskButtonText, uploadTaskProgress,
} from '../components/TaskProgress';
import { taskName } from '../taskLabels';
import { isActiveTaskStatus } from '../taskStatus';
import { ProjectQueueEntry } from '../components/ProjectQueue';
import CopyOverlapPreview from '../components/CopyOverlapPreview';
import VisualStylePicker from '../components/VisualStylePicker';

const BATCH_IMAGE_TITLE = taskName({ type: 'images', operation: 'batch' });
const BATCH_AUDIO_TITLE = taskName({ type: 'tts', operation: 'batch' });

const RECORDING_TRAIL = ['upload', 'prepare_audio', 'recognize', 'audio_process', 'calibrate', 'match', 'confirm', 'cut', 'write'];

const WORKFLOW_STEPS = [
  { id: 1, label: '1 创建' },
  { id: 2, label: '2 文案' },
  { id: 3, label: '3 分镜' },
  { id: 4, label: '4 剪辑' },
];

function audioMatchLabel(shot, stale) {
  if (!shot.audio_path && !shot.audio_url) return '未配音';
  if (stale) return '配音待确认';
  if (shot.audio_source === 'tts') return '按旁白生成';
  if (Number.isInteger(shot.audio_match_percent)) {
    return `字幕匹配 ${shot.audio_match_percent}%`;
  }
  return '未校验';
}

const TRACK_OPTIONS = [
  { value: 'general', label: '通用口播' },
  { value: 'person', label: '人物故事' },
  { value: 'culture', label: '传统文化（国学）' },
  { value: 'health', label: '健康图书（科普）' },
  { value: 'commerce', label: '电商带货（商品）' },
  { value: 'folk', label: '民间故事' },
  { value: 'inspiration', label: '心灵鸡汤（励志）' },
  { value: 'picturebook', label: '绘本故事' },
  { value: 'emotion_books', label: '情绪管理图书' },
];

const EDIT_SUBTABS = [
  { value: 'motion', label: '动态', icon: <Film className="h-3.5 w-3.5" /> },
  { value: 'subtitle', label: '字幕', icon: <Type className="h-3.5 w-3.5" /> },
  { value: 'title', label: '标题', icon: <Sliders className="h-3.5 w-3.5" /> },
  { value: 'music', label: '音乐', icon: <Music className="h-3.5 w-3.5" /> },
  { value: 'export', label: '导出', icon: <Download className="h-3.5 w-3.5" /> },
];

const FIELD_LABELS = {
  name: '项目名称',
  title: '项目标题',
  book_name: '书籍名称',
  video_url: '参考视频链接',
  category: '内容赛道',
  track: '内容赛道',
  source_text: '原始文案',
  draft_text: '二创工作稿',
  comment_guide: '评论区引导文案',
  orientation: '画布方向',
  aspect_ratio: '画面比例',
  width: '画布宽度',
  height: '画布高度',
  resolution: '清晰度',
  style_id: '视觉画风',
  art_style: '视觉画风',
  llm_model: 'LLM 文本模型',
  llm_profile_id: 'LLM 文本模型',
  image_profile_id: '生图模型',
  tts_profile_id: '配音模型',
  llm_models: '项目文本模型',
  copy: '文案模型',
  storyboard: '分镜模型',
  calibration: '校准模型',
  image_model: '生图模型',
  audio_model: '配音模型',
  voice: '配音音色',
  voice_id: '配音音色',
  speed: '配音语速',
  shots: '分镜列表（结构变更）',
  narration: '旁白口播',
  text: '分镜文本',
  image_prompt: '绘图提示词',
  prompt: '绘图提示词',
  image_url: '分镜图片',
  image_path: '分镜图片',
  audio_url: '分镜配音',
  audio_path: '分镜配音',
  subtitles: '分镜字幕',
  cover_image: '封面图',
  cover_title: '封面标题',
  cover_config: '封面配置',
  cover_first_frame: '封面用作首帧',
  hook_title: '顶部标题',
  hook_title_enabled: '启用顶部标题',
  person_name: '人物名称',
  person_name_enabled: '显示人物名称',
  disclaimer_text: '免责声明',
  disclaimer_enabled: '显示免责声明',
  subtitle_preset: '字幕样式基线',
  subtitle_font: '字幕字体',
  subtitle_size: '字幕字号',
  subtitle_y: '字幕纵向位置',
  subtitle_color: '字幕颜色',
  subtitle_bold: '字幕加粗',
  subtitle_border_width: '字幕描边宽度',
  subtitle_background: '字幕底框',
  subtitle_single_line: '字幕单行显示',
  subtitle_max_chars: '字幕单行字数',
  dynamics_template: '画面动态',
  bgm: '自定义配乐文件',
  bgm_mode: '背景音乐模式',
  bgm_volume: '配乐增益',
  bgm_fade: '配乐淡出',
  intake: '抓取信息',
  cover_main_title: '原封面主标题',
  cover_sub_title: '原封面副标题',
  edit_config: '剪辑配置',
};

function formatConflictLabel(path, shots = []) {
  if (!Array.isArray(path) || !path.length) return '项目数据';
  if (path[0] === 'shots') {
    if (path.length === 1) return FIELD_LABELS.shots;
    const shotIdx = shots.findIndex((s) => s.id === path[1]);
    const shotName = shotIdx >= 0 ? `第 ${shotIdx + 1} 镜` : `镜头 ${path[1]}`;
    if (path.length === 2) return `${shotName}（整镜变更）`;
    const rest = path.slice(2).map((k) => FIELD_LABELS[k] || k).join(' · ');
    return `${shotName} · ${rest}`;
  }
  return path.map((k) => FIELD_LABELS[k] || k).join(' · ');
}

function formatConflictValue(value) {
  if (value === undefined || value === null || value === '') return '（空）';
  if (typeof value === 'boolean') return value ? '已启用' : '未启用';
  if (typeof value === 'number') return String(value);
  if (typeof value === 'string') return value.length > 160 ? `${value.slice(0, 160)}…` : value;
  if (Array.isArray(value)) return `共 ${value.length} 项`;
  try {
    const json = JSON.stringify(value);
    return json.length > 160 ? `${json.slice(0, 160)}…` : json;
  } catch {
    return String(value);
  }
}

export default function StudioPage({
  project,
  copyWorkspace = false,
  onReturnDraft,
  onOpenVersions,
  displayedVersion,
  onShowCandidate,
  returnedCopy,
  onDismissReturnedCopy,
  initialStep = 1,
  onSendCopy,
  onOpenCopyLibrary,
  onProjectUpdated,
  onProjectQueued,
  onDirtyChange,
  settings,
  commentTemplates = [],
  artStyles = [],
  llmModels = [],
  rewriteTemplates = [],
  imageModels = [],
  audioModels = [],
  visionModels = [],
  onReloadConfig,
  notify,
}) {
  const [step, setStep] = useState(copyWorkspace ? 2 : initialStep);
  const [sharedTracks, setSharedTracks] = useState([]);
  const [musicSearch, setMusicSearch] = useState('');
  useEffect(() => {
    if (step !== 4) return;
    const controller = new AbortController();
    api.get('/api/assets/music', { signal: controller.signal })
      .then(({ tracks }) => setSharedTracks(tracks || []))
      .catch((error) => { if (!controller.signal.aborted) notify?.(error.message, 'error'); });
    return () => controller.abort();
  }, [step, notify]);

  const [editState, setEditState] = useState({ local: project, base: project, conflicts: [] });
  const { local: localProj, base: savedProject, conflicts } = editState;
  const setLocalProj = (update) => setEditState((prev) => updateProjectLocal(
    prev, typeof update === 'function' ? update(prev.local) : update,
  ));
  const receiveProject = (fresh, sent = null) => setEditState((prev) => rebaseProjectEdit(prev, fresh, sent));
  const [saving, setSaving] = useState(false);
  const pendingProjectSaves = useRef(new Map());

  // Step 1: Intake & Comment Guide
  const [intakeLoading, setIntakeLoading] = useState(false);
  const [intakeTask, setIntakeTask] = useState(null);
  const [asrEngine, setAsrEngine] = useState('local_whisper'); // local_whisper | doubao
  const [visionModel, setVisionModel] = useState('');
  const [intakeCoverPreview, setIntakeCoverPreview] = useState(null);
  const [aiCalibrate, setAiCalibrate] = useState(true);
  const [selectedTplId, setSelectedTplId] = useState(commentTemplates[0]?.id || '');
  const [renderingGuide, setRenderingGuide] = useState(false);

  // Step 2: Copy
  const [copyLoading, setCopyLoading] = useState(false);
  const [formattingParagraphs, setFormattingParagraphs] = useState(false);
  const [copyCheckReport, setCopyCheckReport] = useState('');
  const [slotErrors, setSlotErrors] = useState({ copy: '', storyboard: '', images: '', audio: '' });
  const [copyCandidate, setCopyCandidate] = useState(null);
  const [similarity, setSimilarity] = useState('');
  const [rewriteMode, setRewriteMode] = useState('multi_round');
  const [rewriteRounds, setRewriteRounds] = useState(3);
  const [embedBook, setEmbedBook] = useState(false);
  const [openingLikeCta, setOpeningLikeCta] = useState(false);
  const [wenppLoading, setWenppLoading] = useState(false);
  const [wenppError, setWenppError] = useState(null);
  const [manualFlaggedText, setManualFlaggedText] = useState('');
  const [showFlaggedInput, setShowFlaggedInput] = useState(false);
  const [showLegacyCopyTools, setShowLegacyCopyTools] = useState(false);
  const [newPronSrc, setNewPronSrc] = useState('');
  const [newPronDst, setNewPronDst] = useState('');
  const [showWenppEvidence, setShowWenppEvidence] = useState(false);
  const [longShotExpanded, setLongShotExpanded] = useState(false);
  const [showFinishedTasks, setShowFinishedTasks] = useState(false);
  const [titleLoading, setTitleLoading] = useState(false);
  const [titleCandidate, setTitleCandidate] = useState(null);

  // Step 3: Shots & Images
  const [rewriteTemplate, setRewriteTemplate] = useState('');
  const [splitMode, setSplitMode] = useState(() => {
    if (project?.storyboard_mode === 'paragraph_natural_v1' || project?.rewrite_report?.mode === 'book_recreation') return 'natural';
    return project?.split_mode === 'paragraph' ? 'paragraph' : 'ai';
  });
  const [minShots, setMinShots] = useState('');
  const [maxShots, setMaxShots] = useState('');
  const [activeShotIdx, setActiveShotIdx] = useState(0);
  const shotEditorRef = useRef(null);
  const shotButtonsRef = useRef(new Map());
  const narrationRef = useRef(null);
  const [shotTask, setShotTask] = useState(null);
  const [pendingSplit, setPendingSplit] = useState(null);
  const [shotBusy, setShotBusy] = useState({});
  const [imageRequests, setImageRequests] = useState({});
  const [remoteTasks, setRemoteTasks] = useState([]);
  const [trackedTasks, setTrackedTasks] = useState({});
  const [coverOpen, setCoverOpen] = useState(false);
  const coverDraftWrites = useRef(Promise.resolve());
  const [coverSuggesting, setCoverSuggesting] = useState(false);
  const [coverGenerating, setCoverGenerating] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const replaceImgRef = useRef(null);

  // Step 4: Audio & Full-Audio Align
  const [playingShotId, setPlayingShotId] = useState(null);
  const [shotAudioTimeUs, setShotAudioTimeUs] = useState(0);
  const [isAudioPlaying, setIsAudioPlaying] = useState(false);
  const audioPlayerRef = useRef(null);
  const [audioBusyByShot, setAudioBusyByShot] = useState({});
  const fullAudioInputRef = useRef(null);
  const singleAudioInputRef = useRef(null);
  const uploadTargetShotRef = useRef(null);
  const [pendingAudioFile, setPendingAudioFile] = useState(null);
  const [alignCalibrateModal, setAlignCalibrateModal] = useState(false);
  const [alignCalibrateMode, setAlignCalibrateMode] = useState('local');
  const [alignLlmModel, setAlignLlmModel] = useState('');
  const [alignConfirmOpen, setAlignConfirmOpen] = useState(false);
  const [alignPreviewRows, setAlignPreviewRows] = useState([]);
  const [alignSessionId, setAlignSessionId] = useState('');
  const [alignSource, setAlignSource] = useState(null);
  const [applyingAlign, setApplyingAlign] = useState(false);

  // Step 5: Edit & Live Preview
  const [editTab, setEditTab] = useState('motion');
  const [previewImgUrl, setPreviewImgUrl] = useState('');
  const [previewLoading, setPreviewLoading] = useState(false);
  const previewRequest = useRef(0);
  const previewAbortRef = useRef(null);
  const [exporting, setExporting] = useState(false);
  const [fallbackExportPath, setFallbackExportPath] = useState('');
  const [exportFolder, setExportFolder] = useState('');
  const [overwriteExisting, setOverwriteExisting] = useState(true);
  const [activePresetId, setActivePresetId] = useState('');
  const [presetEditorMode, setPresetEditorMode] = useState('');
  const [presetNameInput, setPresetNameInput] = useState('');
  const [savingPreset, setSavingPreset] = useState(false);
  const [dynamicsExpanded, setDynamicsExpanded] = useState(false);
  const [pickingExportFolder, setPickingExportFolder] = useState(false);
  const [resegmentingSubtitles, setResegmentingSubtitles] = useState(false);
  const [expandedSubtitleShots, setExpandedSubtitleShots] = useState({});
  const [subtitleBusyShotId, setSubtitleBusyShotId] = useState('');
  const [dirtySubtitleEditors, setDirtySubtitleEditors] = useState({});
  const handleSubtitleDirtyChange = useCallback((editorId, dirty) => {
    setDirtySubtitleEditors((previous) => {
      const next = { ...previous };
      if (dirty) next[editorId] = true;
      else delete next[editorId];
      return next;
    });
  }, []);
  const [previewSubtitlesOpen, setPreviewSubtitlesOpen] = useState(true);
  const [draftReviewOpen, setDraftReviewOpen] = useState(false);
  const [uploadingBgm, setUploadingBgm] = useState(false);
  const [unadoptedMedia, setUnadoptedMedia] = useState(null);
  const [unadoptedOpen, setUnadoptedOpen] = useState(false);
  const [unadoptedLoading, setUnadoptedLoading] = useState(false);
  const [selectedCandidates, setSelectedCandidates] = useState({});
  const [adoptingCandidates, setAdoptingCandidates] = useState(false);
  const [staleExpanded, setStaleExpanded] = useState(true);
  const [duplicateTaskPrompt, setDuplicateTaskPrompt] = useState(null);

  useEffect(() => {
    if (project) receiveProject(project);
  }, [project]);

  const [autoSave, setAutoSave] = useAutoSavePreference();

  useEffect(() => {
    onDirtyChange?.(Boolean(localProj && localProj !== savedProject));
    return () => onDirtyChange?.(false);
  }, [localProj, savedProject, onDirtyChange]);

  useEffect(() => {
    if (!autoSave || !localProj || localProj === savedProject || saving) return undefined;
    const timer = window.setTimeout(() => {
      saveProject(null, true);
    }, 1200);
    return () => window.clearTimeout(timer);
  }, [autoSave, localProj, savedProject, saving]);

  useEffect(() => {
    if (!selectedTplId && commentTemplates.length) {
      setSelectedTplId(commentTemplates[0].id);
    }
  }, [commentTemplates, selectedTplId]);

  const shots = useMemo(() => (Array.isArray(localProj?.shots) ? localProj.shots : []), [localProj?.shots]);
  const activeShot = shots[activeShotIdx] || shots[0] || null;
  const playingShotIndex = shots.findIndex((shot) => shot.id === playingShotId);
  const playingSubtitle = shots[playingShotIndex]?.subtitles?.find(
    (cue) => cue.start_us <= shotAudioTimeUs && shotAudioTimeUs < cue.end_us,
  );
  const activeStale = localProj?.stale_materials?.[activeShot?.id] || [];

  useEffect(() => {
    if (step !== 3) return;
    const el = narrationRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.max(140, Math.min(el.scrollHeight + 4, 420))}px`;
  }, [step, activeShot?.id, activeShot?.narration]);
  const activeTaskStatus = (type, operation) => remoteTasks.find((task) => task.type === type && task.operation === operation)?.status;
  const imageStatus = (operation) => imageRequests[operation] || activeTaskStatus('images', operation);
  const audioTask = trackedTasks.recording;
  const batchAudioTask = trackedTasks['tts-batch'];
  const activeShotImageStatus = imageStatus(activeShot?.id);
  const firstImageStatus = imageStatus(shots[0]?.id);
  const batchImageStatus = imageStatus('batch');

  useEffect(() => {
    const id = localProj?.id;
    if (!id) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    let timer;
    let previous = [];
    let previousArchivePath = localProj.archive_path || '';
    const sync = async () => {
      try {
        const { tasks, archive_path: archivePath = '' } = await api.get(`/api/tasks?active_project_id=${encodeURIComponent(id)}`, { signal });
        if (signal.aborted) return;
        const activeTasks = tasks.filter((task) => task.project_id === id && isActiveTaskStatus(task.status));
        setRemoteTasks(activeTasks);
        const finishedTask = previous.some((task) => !activeTasks.some((active) => active.id === task.id));
        // A batch advances its render count after writing the shot result to the project.
        const batchAdvanced = activeTasks.some((task) => task.type === 'images' && task.operation === 'batch'
          && task.phase === 'image_render'
          && (task.work?.completed || 0) > (previous.find((item) => item.id === task.id)?.work?.completed || 0));
        if (finishedTask || batchAdvanced || archivePath !== previousArchivePath) await refreshProject(signal);
        previous = activeTasks;
        previousArchivePath = archivePath;
      } catch {
        // Retry on the next poll if the local backend is reconnecting.
      } finally {
        if (!signal.aborted) {
          const nextDelay = previous.length > 0 ? 1200 : document.hidden ? 15000 : 5000;
          timer = setTimeout(sync, nextDelay);
        }
      }
    };
    const onVisible = () => {
      if (!document.hidden && !signal.aborted) {
        clearTimeout(timer);
        sync();
      }
    };
    document.addEventListener('visibilitychange', onVisible);
    sync();
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [localProj?.id]);

  const isLandscape = useMemo(() => {
    if (!localProj) return false;
    if (localProj.orientation === 'landscape') return true;
    if (localProj.orientation === 'portrait') return false;
    if (localProj.width && localProj.height) return Number(localProj.width) > Number(localProj.height);
    return localProj.aspect_ratio === '16:9' || localProj.aspect_ratio === '4:3';
  }, [localProj]);

  useEffect(() => {
    if (step !== 3) {
      setPlayingShotId(null);
      setIsAudioPlaying(false);
    }
  }, [step]);

  const editCfg = localProj?.edit_config || {
    motion_type: 'ken_burns',
    motion_strength: 1.08,
    transition: 'crossfade',
    fps: 30,
    subtitle_font: '思源黑体',
    subtitle_size: 46,
    subtitle_color: '#FFFFFF',
    subtitle_stroke_color: '#111827',
    subtitle_stroke_width: 4,
    subtitle_y: 82,
    subtitle_bg: false,
    subtitle_bold: true,
    hook_title_enabled: true,
    hook_title_line1: localProj?.book_name ? `读完《${localProj.book_name}》` : '',
    hook_title_line2: '',
    hook_title_color: '#FDE047',
    hook_title_size: 56,
    bgm_name: '温暖书房钢琴',
    bgm_volume: 18,
    voice_volume: 100,
  };

  const updateField = (patch) => {
    setPendingSplit(null);
    setLocalProj((prev) => ({ ...prev, ...patch }));
  };

  const updateEditCfg = (patch) => {
    setLocalProj((prev) => ({
      ...prev,
      edit_config: { ...(prev.edit_config || editCfg), ...patch },
    }));
  };

  const saveProject = async (overridePatch = null, silent = false) => {
    if (conflicts.length) {
      notify?.('请先处理与后台结果冲突的修改', 'error');
      return null;
    }
    if (silent && !overridePatch && localProj === savedProject) return localProj;
    const payload = overridePatch ? { ...localProj, ...overridePatch } : localProj;
    const pending = pendingProjectSaves.current;
    setSaving(true);
    try {
      const updated = await saveProjectOnce(pending, payload, async () => {
        try {
          const res = await api.put(`/api/projects/${localProj.id}`, payload);
          const saved = res?.project || res || payload;
          receiveProject(saved, localProj);
          onProjectUpdated?.(saved);
          if (saved.mirror_sync_pending) notify?.('项目已保存，副本暂未同步', 'info');
          return saved;
        } catch (err) {
          if (err.status === 409) await refreshProject().catch(() => {});
          notify?.(err.message || '保存失败', 'error');
          return null;
        }
      });
      if (updated && !silent && !updated.mirror_sync_pending) notify?.('项目已保存', 'success');
      return updated;
    } finally {
      setSaving(pending.size > 0);
    }
  };

  const refreshProject = async (signal) => {
    const res = await api.get(`/api/projects/${localProj.id}`, { signal });
    const fresh = res?.project || res;
    if (!signal?.aborted) {
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
    }
    return fresh;
  };

  const copyText = (text, label) => copyWorkbenchText(text, notify, label);
  const copyButton = (text, label) => <CopyButton text={text} label={label} onCopy={copyText} />;

  /* --------------------------- STEP 1 ACTIONS --------------------------- */
  const handleIntake = async (stepMode = 'all', forceFetch = false) => {
    if ((stepMode === 'all' || stepMode === 'fetch') && !localProj.video_url?.trim()) {
      notify?.('请先粘贴视频号或短视频链接', 'error');
      return;
    }
    setIntakeLoading(true);
    const startedAt = Date.now();
    const titleMap = {
      all: asrEngine === 'local_whisper' ? '一键抓取并通过本地 GPU Whisper 识别文案' : '一键抓取并通过豆包云端识别文案',
      fetch: forceFetch ? '强制重新抓取视频信息与封面标题' : '抓取视频信息与封面标题',
      asr: asrEngine === 'local_whisper' ? '本地 GPU Whisper 语音转文案' : '豆包 V3 云端语音转文案',
      calibrate: 'AI 大模型校准原文错别字与标点',
    };
    setIntakeTask({
      title: titleMap[stepMode] || titleMap.all,
      currentStep: 0,
      progress: 10,
      message: '提交任务中...',
      startedAt,
      status: 'running',
    });
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/intake`, {
        video_url: (localProj.video_url || '').trim(),
        asr_engine: asrEngine,
        vision_model: visionModel,
        ai_calibrate: aiCalibrate,
        step: stepMode,
        force_fetch: forceFetch,
      });
      const taskId = res?.task_id || res?.id;
      if (taskId) {
        await pollTask(taskId, (t) => {
          const p = Number(t.progress ?? t.percent ?? 0);
          setIntakeTask((prev) => ({
            ...prev,
            currentStep: Math.min(4, Number(t.stage ?? Math.floor((p / 100) * 5))),
            progress: p,
            message: t.message || '处理中...',
          }));
        });
      }
      const fresh = await refreshProject();
      setIntakeTask({
        title: `${titleMap[stepMode] || '抓取识别'}完成`,
        currentStep: 4,
        progress: 100,
        message: fresh.intake?.pending_transcript ? '已保留当前文案，新转写待确认' : '已更新本次采集结果',
        startedAt,
        status: 'done',
      });
      notify?.('处理完成', 'success');
    } catch (err) {
      setIntakeTask((prev) => ({ ...(prev || {}), status: 'error', message: err.message }));
      notify?.(err.message || '操作失败', 'error');
    } finally {
      setIntakeLoading(false);
    }
  };

  const handleApplyIntake = async () => {
    if (!window.confirm('将新转写应用到左侧原文？右侧已有工作稿和分镜会保留。')) return;
    try {
      if (!(await saveProject(null, true))) return;
      await api.post(`/api/projects/${localProj.id}/intake/apply`);
      await refreshProject();
      notify?.('已更新原文', 'success');
    } catch (err) {
      notify?.(err.message || '应用转写失败', 'error');
    }
  };

  const renderCommentGuideLocal = (tpl) => {
    if (!tpl) return;
    const b = (localProj.book_name || '').trim();
    const bDot = b ? b.split('').join('·') : '';
    const bDash = b ? b.split('').join('-') : '';
    const t = (localProj.intake?.title || localProj.name || '').trim();
    const p = (localProj.person_name || '').trim();
    const rendered = String(tpl.content || '')
      .replace(/\{book_name_dot\}/g, bDot)
      .replace(/\{book_name_dash\}/g, bDash)
      .replace(/\{book_name\}/g, b)
      .replace(/\{title\}/g, t)
      .replace(/\{person_name\}/g, p);
    setSelectedTplId(tpl.id);
    updateField({ comment_guide: rendered });
    notify?.(`已套用「${tpl.name}」（纯本地生成）`, 'success');
  };

  const handleRenderCommentGuide = async () => {
    const tpl = commentTemplates.find((t) => t.id === selectedTplId) || commentTemplates[0];
    if (tpl) {
      renderCommentGuideLocal(tpl);
      return;
    }
    setRenderingGuide(true);
    try {
      const res = await api.post('/api/comment-guide/render', {
        template_id: selectedTplId || undefined,
        book_name: localProj.book_name || '',
        title: localProj.intake?.title || localProj.name || '',
        person_name: localProj.person_name || '',
      });
      const rendered = res?.text ?? res?.rendered ?? res?.content ?? '';
      updateField({ comment_guide: rendered });
      notify?.('已生成评论区引导文案', 'success');
    } catch (err) {
      notify?.(err.message || '生成引导文案失败', 'error');
    } finally {
      setRenderingGuide(false);
    }
  };

  const handleOrientationChange = (ori) => {
    const isLand = ori === 'landscape';
    const nextRatio = isLand ? '16:9' : '9:16';
    updateField({
      orientation: ori,
      aspect_ratio: nextRatio,
      width: isLand ? 1920 : 1080,
      height: isLand ? 1080 : 1920,
    });
  };

  const handleRatioChange = (ratio) => {
    const isLand = ratio === '16:9' || ratio === '4:3';
    updateField({
      aspect_ratio: ratio,
      orientation: isLand ? 'landscape' : 'portrait',
      width: ratio === '16:9' ? 1920 : ratio === '4:3' ? 1440 : ratio === '3:4' ? 1080 : 1080,
      height: ratio === '16:9' ? 1080 : ratio === '4:3' ? 1080 : ratio === '3:4' ? 1440 : 1920,
    });
  };

  /* --------------------------- STEP 2 ACTIONS --------------------------- */
  const handleCopyCheck = async () => {
    setCopyLoading(true);
    setCopyCandidate(null);
    setSlotErrors((prev) => ({ ...prev, copy: '' }));
    setCopyCheckReport('正在调用 AI 检查并整理口播文案，请稍候…');
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/copy/check`, {
        source_text: localProj.source_text || '',
        draft_text: localProj.draft_text || localProj.source_text || '',
        category: localProj.category || localProj.track || 'general',
      });
      let out = res;
      if (res?.task_id) {
        const done = await pollTask(res.task_id, (t) => {
          if (t.message) setCopyCheckReport(t.message);
        });
        out = done?.result || done;
      }
      if (!out.copy_candidate) {
        setSlotErrors((prev) => ({ ...prev, copy: 'AI 检查未返回完整正文，无法采纳' }));
        setCopyCheckReport(`AI 检查未返回完整正文，无法采纳。\n\n${out.copy_review_raw || ''}`);
        notify?.('AI 检查未返回完整正文', 'error');
        return;
      }
      setCopyCandidate({ taskId: res.task_id, ...out.copy_candidate });
      setCopyCheckReport('文案检查已完成，候选稿等待核对。');
      notify?.('AI 文案检查完成', 'success');
    } catch (err) {
      const msg = err.message || 'AI 检查失败';
      setSlotErrors((prev) => ({ ...prev, copy: msg }));
      setCopyCheckReport(`AI 检查失败：${msg}`);
      notify?.(msg, 'error');
    } finally {
      setCopyLoading(false);
    }
  };

  const handleCopyClean = async () => {
    setCopyLoading(true);
    setCopyCandidate(null);
    setSlotErrors((prev) => ({ ...prev, copy: '' }));
    setCopyCheckReport('正在整理对标稿（按主题分段、修正错别字、清理引流残句）…');
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/copy/clean`, {});
      let out = res;
      if (res?.task_id) {
        const done = await pollTask(res.task_id, (t) => {
          if (t.message) setCopyCheckReport(t.message);
        });
        out = done?.result || done;
      }
      if (out.copy_candidate) setCopyCandidate({ taskId: res.task_id, ...out.copy_candidate });
      setCopyCheckReport('对标稿整理完成，请核对后应用到左侧原文。');
      notify?.('对标稿整理完成', 'success');
    } catch (err) {
      const msg = err.message || '整理对标稿失败';
      setSlotErrors((prev) => ({ ...prev, copy: msg }));
      setCopyCheckReport(`整理对标稿失败：${msg}`);
      notify?.(msg, 'error');
    } finally {
      setCopyLoading(false);
    }
  };

  const handleCopyRewrite = async (sourceMode) => {
    setCopyLoading(true);
    setCopyCandidate(null);
    setSlotErrors((prev) => ({ ...prev, copy: '' }));
    setCopyCheckReport(
      rewriteMode === 'multi_round'
        ? `正在执行 ${rewriteRounds} 轮跨模型接力改写与本地预查重，请稍候…`
        : '正在调用 AI 大模型生成二创文案，请稍候…',
    );
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/copy/rewrite`, {
        source_mode: sourceMode,
        prompt_id: rewriteTemplate,
        rewrite_mode: rewriteMode,
        rounds: rewriteRounds,
        embed_book: embedBook,
        opening_like_cta: openingLikeCta,
      });
      let out = res;
      if (res?.task_id) {
        const done = await pollTask(res.task_id, (t) => {
          if (t.message) setCopyCheckReport(t.message);
        });
        out = done?.result || done;
      }
      if (out.copy_candidate) setCopyCandidate({ taskId: res.task_id, ...out.copy_candidate });
      setCopyCheckReport('二创候选稿已生成，请核对高亮重合与事实提醒。');
      notify?.('AI 二创改写完成', 'success');
    } catch (err) {
      const msg = err.message || 'AI 改写失败';
      setSlotErrors((prev) => ({ ...prev, copy: msg }));
      setCopyCheckReport(`AI 改写失败：${msg}`);
      notify?.(msg, 'error');
    } finally {
      setCopyLoading(false);
    }
  };

  const handleTargetedRevise = async (phrases) => {
    const list = Array.isArray(phrases)
      ? phrases
      : String(phrases || '')
          .split(/\r?\n+/)
          .map((s) => s.trim())
          .filter(Boolean);
    setCopyLoading(true);
    setSlotErrors((prev) => ({ ...prev, copy: '' }));
    setCopyCheckReport('正在按标红重合片段执行局部定向降重（保留已通过段落）…');
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/copy/targeted-revise`, {
        flagged_phrases: list,
        prompt_id: rewriteTemplate,
        embed_book: embedBook,
        opening_like_cta: openingLikeCta,
      });
      let out = res;
      if (res?.task_id) {
        const done = await pollTask(res.task_id, (t) => {
          if (t.message) setCopyCheckReport(t.message);
        });
        out = done?.result || done;
      }
      if (out.copy_candidate) setCopyCandidate({ taskId: res.task_id, ...out.copy_candidate });
      setCopyCheckReport('定向降重候选稿已生成，请核对。');
      notify?.('定向降重完成', 'success');
    } catch (err) {
      const msg = err.message || '定向降重失败';
      setSlotErrors((prev) => ({ ...prev, copy: msg }));
      setCopyCheckReport(`定向降重失败：${msg}`);
      notify?.(msg, 'error');
    } finally {
      setCopyLoading(false);
    }
  };

  const handleWenppCheck = async () => {
    setWenppLoading(true);
    setWenppError(null);
    setSlotErrors((prev) => ({ ...prev, copy: '' }));
    setCopyCheckReport('正在通过 Ego Lite 后台访问文PP（http://www.wenpipi.com/sim）执行全文检测…');
    try {
      const saved = await saveProject(null, true);
      if (!saved) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${saved.id}/copy/wenpp-check`, {});
      let out = res;
      if (res?.task_id) {
        const done = await pollTask(res.task_id, (t) => {
          if (t.message) setCopyCheckReport(t.message);
        });
        out = done?.result || done;
      }
      const nextWenpp = out?.wenpp_check || null;
      if (nextWenpp) {
        if (nextWenpp.status === 'completed') {
          const fresh = await refreshProject();
          if (nextWenpp.stale || fresh.wenpp_check?.stale
              || fresh.wenpp_check?.source_sha256 !== nextWenpp.source_sha256
              || fresh.wenpp_check?.copy_sha256 !== nextWenpp.copy_sha256) {
            const msg = '文PP结果已过期，请对当前稿件重新检测';
            setCopyCheckReport(msg);
            notify?.(msg, 'error');
            return;
          }
          // A completed check updates settings without changing the draft revision.
          setEditState((current) => {
            if (current.base?.id !== fresh.id || current.base?.updated !== fresh.updated) return current;
            const base = { ...current.base, wenpp_check: fresh.wenpp_check };
            const local = current.local === current.base ? base : { ...current.local, wenpp_check: fresh.wenpp_check };
            return { ...current, base, local };
          });
          if (nextWenpp.similarity != null) setSimilarity(String(nextWenpp.similarity));
          if (Array.isArray(nextWenpp.flagged_phrases) && nextWenpp.flagged_phrases.length) {
            setManualFlaggedText(nextWenpp.flagged_phrases.join('\n'));
          }
          const msg = nextWenpp.passed
            ? `文PP实测通过：相似度 ${nextWenpp.similarity}%（< 10%）`
            : `文PP实测未达标：相似度 ${nextWenpp.similarity}%（需严格 < 10%，可点击定向降重）`;
          setCopyCheckReport(msg);
          notify?.(msg, nextWenpp.passed ? 'success' : 'error');
        } else {
          setWenppError(nextWenpp);
          const errMsg = nextWenpp.message || '文PP检测未完成';
          setSlotErrors((prev) => ({ ...prev, copy: `文PP：${errMsg}` }));
          setCopyCheckReport(errMsg);
          notify?.(errMsg, 'error');
        }
      }
    } catch (err) {
      const msg = err.message || '文PP检测失败';
      setSlotErrors((prev) => ({ ...prev, copy: `文PP：${msg}` }));
      setCopyCheckReport(`文PP检测失败：${msg}`);
      notify?.(msg, 'error');
    } finally {
      setWenppLoading(false);
    }
  };

  const handleCopyPreflight = async () => {
    setCopyLoading(true);
    setCopyCandidate(null);
    setSlotErrors((prev) => ({ ...prev, copy: '' }));
    setCopyCheckReport('正在进行保守合规预审，请稍候…');
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/copy/preflight`, {});
      let out = res;
      if (res?.task_id) {
        const done = await pollTask(res.task_id, (t) => {
          if (t.message) setCopyCheckReport(t.message);
        });
        out = done?.result || done;
      }
      if (out.copy_candidate) setCopyCandidate({ taskId: res.task_id, ...out.copy_candidate });
      setCopyCheckReport('合规预审已完成，请核对下方结果。');
      notify?.('文案合规预审完成', 'success');
    } catch (err) {
      const msg = err.message || '合规预审失败';
      setSlotErrors((prev) => ({ ...prev, copy: msg }));
      setCopyCheckReport(`合规预审失败：${msg}`);
      notify?.(msg, 'error');
    } finally {
      setCopyLoading(false);
    }
  };

  const applyCopyCandidate = async () => {
    try {
      if (!copyCandidate || !(await saveProject(null, true))) return;
      await api.post(`/api/projects/${localProj.id}/copy/apply`, { task_id: copyCandidate.taskId });
      await refreshProject();
      setCopyCandidate(null);
      setCopyCheckReport('候选已应用到工作稿。');
    } catch (error) {
      notify?.(error.message, 'error');
    }
  };

  const confirmCopy = async () => {
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      await api.post(`/api/projects/${saved.id}/copy/confirm`, { updated: saved.updated, similarity: similarity === '' ? null : Number(similarity) });
      await refreshProject();
      notify?.('当前口播稿已确认', 'success');
    } catch (error) {
      notify?.(error.message, 'error');
    }
  };

  const videoTitleText = (localProj?.draft_text?.trim() || localProj?.source_text?.trim() || '');
  const savedTitleText = (savedProject?.draft_text?.trim() || savedProject?.source_text?.trim() || '');
  const videoTitlesStale = Boolean(localProj?.hook_title || localProj?.person_name)
    && (localProj.video_titles_stale || (localProj.title_source_hash && videoTitleText !== savedTitleText));

  const generateVideoTitles = async () => {
    setTitleLoading(true);
    setTitleCandidate(null);
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      const res = await api.post(`/api/projects/${saved.id}/video-titles`);
      const done = await pollTask(res.task_id);
      setTitleCandidate({ ...done.result.title_candidate, taskId: res.task_id, projectId: saved.id });
    } catch (error) {
      notify?.(error.message || '生成视频标题失败', 'error');
    } finally {
      setTitleLoading(false);
    }
  };

  const applyVideoTitles = async (keepCurrent) => {
    setTitleLoading(true);
    try {
      const saved = await saveProject(null, true);
      if (!saved || (!keepCurrent && titleCandidate?.projectId !== saved.id)) return;
      await api.post(`/api/projects/${saved.id}/video-titles/apply`, {
        updated: saved.updated,
        task_id: keepCurrent ? undefined : titleCandidate.taskId,
        keep_current: keepCurrent,
      });
      await refreshProject();
      setTitleCandidate(null);
      notify?.(keepCurrent ? '已确认沿用当前视频标题' : '已应用视频标题候选', 'success');
    } catch (error) {
      notify?.(error.message || '确认视频标题失败', 'error');
    } finally {
      setTitleLoading(false);
    }
  };

  const handleFormatSourceParagraphs = async () => {
    const raw = (localProj.source_text || '').trim();
    if (!raw) {
      notify?.('请先填写或抓取原始文案', 'error');
      return;
    }
    setFormattingParagraphs(true);
    try {
      const res = await api.post(`/api/projects/${localProj.id}/copy/format-paragraphs`, {
        text: raw,
      });
      if (res?.text) {
        updateField({ source_text: res.text });
        notify?.(res.used_ai ? '已用 AI 完成原始文案智能分段' : '已按句意规则完成原始文案分段', 'success');
      }
    } catch (err) {
      notify?.(err.message || '智能分段失败', 'error');
    } finally {
      setFormattingParagraphs(false);
    }
  };

  /* --------------------------- STEP 3 ACTIONS --------------------------- */
  const handleSplitShots = async () => {
    const text = (localProj.draft_text || localProj.source_text || '').trim();
    if (!text) {
      notify?.('请先在「2 文案」填写或生成口播文案', 'error');
      return;
    }
    if (splitMode === 'ai') {
      if ([minShots, maxShots].some((value) => value && (!/^\d+$/.test(value) || Number(value) < 1 || Number(value) > 100))) {
        notify?.('镜数须为 1～100 的整数，留空为自动', 'error');
        return;
      }
      if (minShots && maxShots && Number(minShots) > Number(maxShots)) {
        notify?.('最少镜数不能大于最多镜数', 'error');
        return;
      }
    }
    const regenerate = Boolean(shots.length);
    setPendingSplit(null);
    setShotBusy((b) => ({ ...b, split: true }));
    const startedAt = Date.now();
    setShotTask({
      title: regenerate ? '重新生成分镜' : splitMode === 'ai' ? 'AI 智能拆分分镜' : '按段落拆分分镜',
      currentStep: 0,
      progress: 15,
      message: '正在拆分口播文案为分镜脚本…',
      startedAt,
      status: 'running',
    });
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const splitPayload = { mode: splitMode, text, regenerate };
      if (splitMode === 'ai' && minShots) splitPayload.min_shots = Number(minShots);
      if (splitMode === 'ai' && maxShots) splitPayload.max_shots = Number(maxShots);
      const res = await api.post(`/api/projects/${localProj.id}/shots/split`, splitPayload);
      if (res?.task_id) {
        const done = await pollTask(res.task_id, (t) => {
          const p = Number(t.progress ?? t.percent ?? 0);
          setShotTask((prev) => ({
            ...prev,
            currentStep: Math.min(4, Math.floor((p / 100) * 5)),
            progress: p,
            message: t.message || '正在拆分分镜…',
          }));
        });
        if (done.result?.split_candidate) {
          setPendingSplit({ id: res.task_id, count: done.result.shot_count, warning: done.result.warning, shots: done.result.split_candidate.shots });
          setShotTask(null);
          notify?.('新分镜已生成，等待确认应用', 'info');
          return;
        }
      }
      const fresh = await refreshProject();
      setActiveShotIdx(0);
      setShotTask({
        title: '分镜拆分完成',
        currentStep: 4,
        progress: 100,
        message: `已生成 ${(fresh?.shots || []).length} 个分镜`,
        startedAt,
        status: 'done',
      });
      notify?.(`分镜拆分完成，共 ${(fresh?.shots || []).length} 镜`, 'success');
    } catch (err) {
      setShotTask((prev) => ({ ...(prev || {}), status: 'error', message: err.message }));
      notify?.(err.message || '分镜拆分失败', 'error');
    } finally {
      setShotBusy((b) => ({ ...b, split: false }));
    }
  };

  const handleApplySplit = async () => {
    if (!pendingSplit || !window.confirm(`将当前分镜替换为 ${pendingSplit.count} 个新分镜？`)) return;
    try {
      await api.post(`/api/projects/${localProj.id}/shots/apply-split`, { task_id: pendingSplit.id });
      await refreshProject();
      setActiveShotIdx(0);
      setPendingSplit(null);
      notify?.('已应用新分镜', 'success');
    } catch (err) {
      notify?.(err.message || '应用分镜失败', 'error');
    }
  };

  const handleBatchPrompts = async () => {
    const startedAt = Date.now();
    setShotTask({
      title: '批量补齐分镜画面提示词',
      currentStep: 1,
      progress: 15,
      message: '正在调用 LLM 生成各镜画面描述...',
      startedAt,
      status: 'running',
    });
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/shots/prompts`);
      const taskId = res?.task_id || res?.id;
      let message = '画面提示词已补齐';
      if (taskId) {
        const done = await pollTask(taskId, (t) => {
          const p = Number(t.progress ?? 0);
          setShotTask((prev) => ({
            ...prev,
            currentStep: Math.min(4, Math.floor((p / 100) * 5)),
            progress: p,
            message: t.message || '生成提示词中...',
          }));
        });
        message = done.message || message;
      }
      await refreshProject();
      setShotTask({
        title: '批量提示词生成完成',
        currentStep: 4,
        progress: 100,
        message,
        startedAt,
        status: 'done',
      });
      notify?.(message, 'success');
    } catch (err) {
      await refreshProject().catch(() => {});
      setShotTask((prev) => ({ ...(prev || {}), status: 'error', message: err.message }));
      notify?.(err.message || '批量提示词失败', 'error');
    }
  };

  const beginTask = (key, title, phase = 'submit', message = '正在提交任务', trail = null) => {
    const now = new Date().toISOString();
    setTrackedTasks((previous) => ({
      ...previous, [key]: { title, phase, trail, message, status: 'running', created: now, phase_started: now },
    }));
  };

  const updateTask = (key, details) => {
    setTrackedTasks((previous) => {
      const task = previous[key];
      if (!task) return previous;
      return { ...previous, [key]: {
        ...task,
        ...(details.phase && details.phase !== task.phase ? { phase_started: new Date().toISOString(), work: null } : {}),
        ...details,
      } };
    });
  };

  const followTask = (key, response, onStatus) => {
    const report = (task) => {
      const { id, status, phase, phase_started, waiting_for, work, message, result, created } = task;
      updateTask(key, { id, status, phase, phase_started, waiting_for, work, message, errors: result?.errors, created });
      onStatus?.(status);
    };
    if (response.task) report(response.task);
    else if (response.task_id) updateTask(key, { id: response.task_id, status: response.status || 'running' });
    return pollTask(response.task_id, report, { onConnection: (connected) => updateTask(key, { connection_lost: !connected }) });
  };

  const failTask = (key, error) => {
    updateTask(key, { status: error.task?.status || 'failed', message: error.message });
  };

  const uploadOptions = (key) => ({
    onUploadProgress: (...args) => uploadTaskProgress((details) => updateTask(key, details), ...args),
  });

  const isReplacedCancel = (err) =>
    String(err?.task?.message || err?.message || '').includes('覆盖');

  const chooseDuplicatePolicy = (type, operation, title) => {
    const queued = remoteTasks.some(
      (task) => task.type === type && task.operation === operation && task.status === 'queued'
    ) || (type === 'images' && imageRequests[operation] === 'queued');
    if (!queued) return Promise.resolve('dedup');
    return new Promise((resolve) => {
      setDuplicateTaskPrompt({
        title,
        resolve: (choice) => {
          setDuplicateTaskPrompt(null);
          resolve(choice);
        },
      });
    });
  };

  const handleGenerateImages = async (kind) => {
    const batch = kind === 'batch';
    const first = kind === 'first';
    const shot = first ? shots[0] : activeShot;
    const operation = batch ? 'batch' : shot?.id;
    const curStatus = imageStatus(operation);
    if (!operation || (curStatus && curStatus !== 'queued')) return;
    const title = batch ? BATCH_IMAGE_TITLE : first ? '生成首镜参考图' : taskName({ type: 'images', operation }, shots);
    const duplicate_policy = await chooseDuplicatePolicy('images', operation, title);
    if (!duplicate_policy) return;
    const key = `image:${operation}`;
    const showProgress = batch || first;
    const setRequest = (status) => setImageRequests((requests) => ({ ...requests, [operation]: status }));
    setRequest('submitting');
    beginTask(key, title);
    const projectPath = `/api/projects/${localProj.id}/shots`;
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = batch ? await api.post(`${projectPath}/batch-images`, { duplicate_policy })
        : first ? await api.post(`${projectPath}/first-image`, { duplicate_policy })
          : await api.post(`${projectPath}/${shot.id}/image`, { image_prompt: shot.image_prompt ?? shot.prompt, duplicate_policy });
      if (!showProgress && res.status === 'queued') {
        notify?.(duplicate_policy === 'replace' ? '已覆盖上一个排队任务并重新排队' : duplicate_policy === 'wait' ? '已加入队列，等待上一个任务完成' : '本镜已排队', 'info');
      }
      const done = await followTask(key, res, (status) => {
        if (isActiveTaskStatus(status)) setRequest(status);
      });
      await refreshProject();
      const { generated, retained = [], errors = [] } = done.result || {};
      const message = retained.length || errors.length ? done.message
        : generated ? (batch ? `已写入 ${generated} 镜图片` : '本镜图片已生成')
          : '当前没有待补图片';
      updateTask(key, { message });
      if (retained.length) await loadUnadoptedMedia();
      if (first && generated) setActiveShotIdx(0);
      notify?.(message, errors.length ? 'error' : retained.length || !generated ? 'info' : 'success');
    } catch (err) {
      if (isReplacedCancel(err)) return;
      await refreshProject().catch(() => {});
      failTask(key, err);
      if (err.task?.unadopted) {
        await loadUnadoptedMedia();
        notify?.('已保留生成图片，请查看待采纳素材', 'info');
      } else {
        notify?.(err.message || '生图失败', 'error');
      }
    } finally {
      setRequest(null);
      setRemoteTasks((tasks) => tasks.filter((task) => task.type !== 'images' || task.operation !== operation));
    }
  };

  const updateActiveShot = (patch) => {
    if (!activeShot) return;
    setPendingSplit(null);
    setLocalProj((prev) => ({
      ...prev,
      shots: (prev.shots || []).map((s, idx) => (idx === activeShotIdx ? { ...s, ...patch } : s)),
    }));
  };

  const handleSingleShotPrompt = async () => {
    if (!activeShot) return;
    setShotBusy((b) => ({ ...b, onePrompt: true }));
    try {
      const res = await api.post(`/api/projects/${localProj.id}/shots/${activeShot.id}/prompt`, {
        narration: activeShot.narration,
      });
      if (res?.task_id) {
        await pollTask(res.task_id);
      }
      await refreshProject();
      notify?.('本镜提示词已生成', 'success');
    } catch (err) {
      notify?.(err.message || '生成本镜提示词失败', 'error');
    } finally {
      setShotBusy((b) => ({ ...b, onePrompt: false }));
    }
  };

  const handleSaveSingleShot = async () => {
    if (!activeShot) return;
    setShotBusy((b) => ({ ...b, saveOne: true }));
    try {
      const { project: fresh } = await api.put(`/api/projects/${localProj.id}/shots/${activeShot.id}`, {
        narration: activeShot.narration,
        image_prompt: activeShot.image_prompt ?? activeShot.prompt,
      });
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
      notify?.('本镜修改已保存', 'success');
    } catch (err) {
      notify?.(err.message || '保存本镜失败', 'error');
    } finally {
      setShotBusy((b) => ({ ...b, saveOne: false }));
    }
  };

  const handleUploadReplaceImage = async (file) => {
    if (!file || !activeShot) return;
    setShotBusy((b) => ({ ...b, uploadImg: true }));
    try {
      const form = new FormData();
      form.append('file', file);
      await api.post(`/api/projects/${localProj.id}/shots/${activeShot.id}/upload-image`, form);
      await refreshProject();
      notify?.('已替换本镜图片', 'success');
    } catch (err) {
      notify?.(err.message || '替换图片失败', 'error');
    } finally {
      setShotBusy((b) => ({ ...b, uploadImg: false }));
    }
  };

  const handleSelectHistoryImage = async (imgPath) => {
    if (!activeShot || !imgPath) return;
    try {
      await api.post(`/api/projects/${localProj.id}/shots/${activeShot.id}/select-image`, { image_path: imgPath });
      await refreshProject();
      notify?.('已切换为所选历史图', 'success');
    } catch (err) {
      notify?.(err.message || '切换历史图失败', 'error');
    }
  };

  /* --------------------------- STEP 4 ACTIONS --------------------------- */
  const handleStartFullAudioAlign = async () => {
    if (!pendingAudioFile) return;
    setAlignCalibrateModal(false);
    beginTask('recording', '整段录音与分镜对齐', 'upload', '正在准备上传录音',
      alignCalibrateMode === 'none' ? RECORDING_TRAIL.filter((phase) => phase !== 'calibrate') : RECORDING_TRAIL);

    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const form = new FormData();
      form.append('file', pendingAudioFile);
      form.append('calibrate_mode', alignCalibrateMode);
      if (alignCalibrateMode === 'llm' && alignLlmModel) {
        form.append('llm_model', alignLlmModel);
      }

      const res = await api.post(`/api/projects/${localProj.id}/audio/align-upload`, form, uploadOptions('recording'));
      const taskId = res?.task_id || res?.id;
      const finalResult = taskId ? (await followTask('recording', res)).result : res;
      updateTask('recording', {
        status: 'waiting_confirmation', phase: 'confirm', work: null,
        message: `已匹配 ${finalResult?.alignments?.length || 0} 镜，确认后继续切分和写入`,
      });
      setAlignSessionId(finalResult?.session_id || finalResult?.audio_path || '');
      setAlignSource({ text: finalResult?.cues?.map((cue) => cue.text).join('\n') || finalResult?.text,
        updated: finalResult?.project_updated, taskId });
      setAlignPreviewRows(finalResult?.alignments || []);
      setAlignConfirmOpen(true);
    } catch (err) {
      failTask('recording', err);
      notify?.(err.message || '录音识别对齐失败', 'error');
    }
  };

  const handleApplyAlignment = async (rows) => {
    setApplyingAlign(true);
    updateTask('recording', { phase: 'submit', status: 'running', work: null, message: '正在提交切分和写入' });
    try {
      const res = await api.post(`/api/projects/${localProj.id}/audio/apply-alignment`, {
        session_id: alignSessionId,
        alignments: rows,
        full_text: alignSource?.text,
        project_updated: alignSource?.updated,
        preview_task_id: alignSource?.taskId,
      });
      if (res?.status === 'queued') notify?.('录音对齐已排队', 'info');
      if (res?.task_id) await followTask('recording', res);
      else updateTask('recording', { status: 'succeeded', phase: 'write', message: '音频和字幕已写入分镜' });
      await refreshProject();
      setAlignConfirmOpen(false);
      notify?.('已一键切分音频并写入所有分镜字幕！', 'success');
    } catch (err) {
      failTask('recording', err);
      notify?.(err.message || '写入分镜音频失败', 'error');
    } finally {
      setApplyingAlign(false);
    }
  };

  const handleTogglePlayShot = (shot) => {
    const player = audioPlayerRef.current;
    const audioSrc = shot?.audio_url || shot?.audio_path;
    if (!audioSrc || !player) return;
    const url = mediaUrl(audioSrc);
    if (player.getAttribute('src') !== url) {
      player.src = url;
      setShotAudioTimeUs(0);
    } else if (!player.paused) {
      player.pause();
      return;
    }
    setPlayingShotId(shot.id);
    player.play().catch((error) => {
      if (error.name !== 'AbortError') notify?.('无法播放这段音频', 'error');
    });
  };

  const setShotAudioBusy = (id, busy) => setAudioBusyByShot((previous) => ({ ...previous, [id]: busy }));

  const openShotAudio = (shot) => {
    uploadTargetShotRef.current = shot.id;
    singleAudioInputRef.current?.click();
  };

  const handleBatchTts = async () => {
    const key = 'tts-batch';
    beginTask(key, BATCH_AUDIO_TITLE);
    try {
      const duplicate_policy = await chooseDuplicatePolicy('tts', 'batch', BATCH_AUDIO_TITLE);
      if (!duplicate_policy) return;
      beginTask(key, 'AI 批量配音');
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/audio/batch`, { duplicate_policy });
      const { result: outcome } = await followTask(key, res);
      await refreshProject();
      if (outcome?.retained?.length) await loadUnadoptedMedia();
      const failed = outcome?.errors?.length || 0;
      const message = outcome?.retained?.length ? `已写入 ${outcome.generated} 镜，请查看待采纳配音`
        : failed ? `已写入 ${outcome.generated} 镜，${failed} 镜失败`
        : outcome?.generated ? `已补齐 ${outcome.generated} 镜音频` : '当前没有待补音频';
      updateTask(key, { message });
      notify?.(message, failed ? 'error' : 'success');
    } catch (err) {
      if (isReplacedCancel(err)) return;
      failTask(key, err);
      notify?.(err.message || '批量配音失败', 'error');
    }
  };

  const handleSingleShotTts = async (shot) => {
    const title = taskName({ type: 'tts', operation: shot.id }, shots);
    const duplicate_policy = await chooseDuplicatePolicy('tts', shot.id, title);
    if (!duplicate_policy) return;
    const key = `tts:${shot.id}`;
    beginTask(key, title);
    setShotAudioBusy(shot.id, true);
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const res = await api.post(`/api/projects/${localProj.id}/shots/${shot.id}/audio`, { duplicate_policy });
      const { result } = await followTask(key, res);
      await refreshProject();
      if (result?.retained?.length) {
        await loadUnadoptedMedia();
        notify?.('已保留本镜配音，请查看待采纳素材', 'info');
      } else {
        notify?.('本镜配音已生成', 'success');
      }
    } catch (err) {
      if (isReplacedCancel(err)) return;
      failTask(key, err);
      notify?.(err.message || '配音失败', 'error');
    } finally {
      setShotAudioBusy(shot.id, false);
    }
  };

  const handleUploadSingleAudio = async (file) => {
    const shotId = uploadTargetShotRef.current;
    if (!file || !shotId) return;
    const key = `import:${shotId}`;
    beginTask(key, taskName({ type: 'audio_import', operation: shotId }, shots), 'upload', '正在准备上传音频');
    setShotAudioBusy(shotId, true);
    try {
      const form = new FormData();
      form.append('file', file);
      form.append('background', 'true');
      const res = await api.post(`/api/projects/${localProj.id}/shots/${shotId}/upload-audio`, form, uploadOptions(key));
      if (res?.task_id) await followTask(key, res);
      else updateTask(key, { status: 'succeeded', phase: 'write', message: '已导入本镜音频' });
      await refreshProject();
      notify?.('已导入单镜音频', 'success');
    } catch (err) {
      failTask(key, err);
      notify?.(err.message || '导入音频失败', 'error');
    } finally {
      setShotAudioBusy(shotId, false);
    }
  };

  /* --------------------------- STEP 5 ACTIONS --------------------------- */
  const renderLivePreview = async (projOverride, shotIndex = activeShotIdx) => {
    const srcProj = projOverride || localProj;
    if (!srcProj?.id) return;
    previewAbortRef.current?.abort();
    const controller = new AbortController();
    previewAbortRef.current = controller;
    const requestId = ++previewRequest.current;
    setPreviewLoading(true);
    try {
      const res = await api.post(`/api/projects/${srcProj.id}/preview-frame`, {
        shot_index: shotIndex,
        subtitle_preset: srcProj.subtitle_preset,
        subtitle_font: srcProj.subtitle_font,
        subtitle_size: srcProj.subtitle_size,
        subtitle_y: srcProj.subtitle_y,
        subtitle_color: srcProj.subtitle_color,
        subtitle_bold: srcProj.subtitle_bold,
        subtitle_border_width: srcProj.subtitle_border_width,
        subtitle_background: srcProj.subtitle_background,
        subtitle_background_color: srcProj.subtitle_background_color,
        subtitle_background_alpha: srcProj.subtitle_background_alpha,
        title_template_version: srcProj.title_template_version,
        cover_title: srcProj.cover_title,
        subtitle_single_line: srcProj.subtitle_single_line,
        subtitle_max_chars: srcProj.subtitle_max_chars,
        hook_title: srcProj.hook_title,
        hook_title_enabled: srcProj.hook_title_enabled,
        person_name: srcProj.person_name,
        person_name_enabled: srcProj.person_name_enabled,
        disclaimer_text: srcProj.disclaimer_text,
        disclaimer_enabled: srcProj.disclaimer_enabled,
        disclaimer_opacity: srcProj.disclaimer_opacity,
      }, { signal: controller.signal });
      if (requestId !== previewRequest.current) return;
      if (res instanceof Blob) {
        const blobUrl = URL.createObjectURL(res);
        setPreviewImgUrl(blobUrl);
      } else if (res?.url || res?.image_url || res?.data_url) {
        setPreviewImgUrl(res.data_url || mediaUrl(res.url || res.image_url));
      }
    } catch (err) {
      if (err?.name === 'AbortError' || controller.signal.aborted) return;
      if (requestId === previewRequest.current) notify?.(err.message || '渲染预览画面失败', 'error');
    } finally {
      if (requestId === previewRequest.current) setPreviewLoading(false);
    }
  };

  const applyJianyingPreset = (preset) => {
    if (!preset) return;
    const patch = {
      subtitle_preset: preset.subtitle_preset || 'reference',
      subtitle_font: preset.subtitle_font || 'default',
      subtitle_intro: preset.subtitle_intro || '',
      subtitle_outro: preset.subtitle_outro || '',
      subtitle_loop: preset.subtitle_loop || '',
      subtitle_size: Number(preset.subtitle_size ?? 12),
      subtitle_y: Number(preset.subtitle_y ?? -0.215),
      subtitle_color: preset.subtitle_color || '#FFDE00',
      subtitle_bold: Boolean(preset.subtitle_bold),
      subtitle_border_width: Number(preset.subtitle_border_width ?? 0),
      subtitle_background: Boolean(preset.subtitle_background ?? true),
      subtitle_background_color: preset.subtitle_background_color || '#000000',
      subtitle_background_alpha: Number(preset.subtitle_background_alpha ?? 0.5),
      subtitle_single_line: Boolean(preset.subtitle_single_line ?? true),
      subtitle_max_chars: Number(preset.subtitle_max_chars ?? 9),
      dynamics_template: preset.dynamics_template || { animation: ['缩放'], motion: [], strength: 1.0 },
      visual_assets: preset.visual_assets || { effect: '', filter: '', transition: '', animation: '' },
      bgm_mode: preset.bgm_mode || 'auto_reference',
      bgm_volume: Number(preset.bgm_volume ?? 3),
      bgm_fade: Number(preset.bgm_fade ?? 2),
      disclaimer_enabled: Boolean(preset.disclaimer_enabled ?? true),
      disclaimer_text: preset.disclaimer_text || localProj.disclaimer_text || '',
      disclaimer_opacity: Number(preset.disclaimer_opacity ?? localProj.disclaimer_opacity ?? 0.26),
      person_name_enabled: Boolean(preset.person_name_enabled ?? true),
      hook_title_enabled: Boolean(preset.hook_title_enabled ?? true),
      title_template_version: preset.title_template_version ?? 1,
    };
    const nextProj = { ...localProj, ...patch };
    setLocalProj(nextProj);
    setActivePresetId(preset.id);
    setPresetEditorMode('');
  };

  const buildPresetFromCurrent = (name, existing = {}) => ({
    ...existing,
    name: String(name || '').trim(),
    subtitle_preset: localProj.subtitle_preset || 'reference',
    subtitle_font: localProj.subtitle_font || 'default',
    subtitle_intro: localProj.subtitle_intro || '',
    subtitle_outro: localProj.subtitle_outro || '',
    subtitle_loop: localProj.subtitle_loop || '',
    subtitle_size: Number(localProj.subtitle_size ?? 12),
    subtitle_y: Number(localProj.subtitle_y ?? -0.215),
    subtitle_color: localProj.subtitle_color || '#FFDE00',
    subtitle_bold: Boolean(localProj.subtitle_bold),
    subtitle_border_width: Number(localProj.subtitle_border_width ?? 0),
    subtitle_background: Boolean(localProj.subtitle_background ?? true),
    subtitle_background_color: localProj.subtitle_background_color || '#000000',
    subtitle_background_alpha: Number(localProj.subtitle_background_alpha ?? 0.5),
    subtitle_single_line: Boolean(localProj.subtitle_single_line ?? true),
    subtitle_max_chars: Number(localProj.subtitle_max_chars ?? 9),
    dynamics_template: localProj.dynamics_template || { animation: ['缩放'], motion: [], strength: 1.0 },
    visual_assets: {
      effect: localProj.visual_assets?.effect || '',
      filter: localProj.visual_assets?.filter || '',
      transition: localProj.visual_assets?.transition || '',
      animation: localProj.visual_assets?.animation || '',
    },
    bgm_mode: localProj.bgm_mode || 'auto_reference',
    bgm_volume: Number(localProj.bgm_volume ?? 3),
    bgm_fade: Number(localProj.bgm_fade ?? 2),
    disclaimer_enabled: Boolean(localProj.disclaimer_enabled ?? true),
    disclaimer_text: localProj.disclaimer_text || '图片由AI生成与网络下载\n科普视频，无不良引导',
    disclaimer_opacity: Number(localProj.disclaimer_opacity ?? 0.26),
    person_name_enabled: Boolean(localProj.person_name_enabled ?? true),
    hook_title_enabled: Boolean(localProj.hook_title_enabled ?? true),
    title_template_version: localProj.title_template_version ?? 1,
  });

  const handleSaveJianyingPreset = async (mode) => {
    const currentList = Array.isArray(settings?.jianying_presets) ? settings.jianying_presets : [];
    const targetPreset = currentList.find((p) => p.id === activePresetId);
    const trimmedName = String(presetNameInput || '').trim();
    if (mode === 'new' && !trimmedName) {
      notify?.('请输入新方案名称', 'error');
      return;
    }
    if (mode === 'update' && !targetPreset) return;

    const finalName = trimmedName || targetPreset?.name || '';
    let nextList;
    let targetId = activePresetId;
    if (mode === 'update') {
      const updated = buildPresetFromCurrent(finalName, targetPreset);
      nextList = currentList.map((p) => (p.id === activePresetId ? updated : p));
    } else {
      targetId = `preset_${Date.now().toString(36)}`;
      const created = buildPresetFromCurrent(finalName, { id: targetId });
      nextList = [...currentList, created];
    }

    setSavingPreset(true);
    try {
      const res = await api.put('/api/settings/jianying-presets', { presets: nextList });
      await onReloadConfig?.();
      const savedItem = (res?.presets || []).find((p) => p.name === finalName) || (res?.presets || []).slice(-1)[0];
      if (savedItem?.id) setActivePresetId(savedItem.id);
      else setActivePresetId(targetId);
      setPresetEditorMode('');
      setPresetNameInput('');
      notify?.(mode === 'update' ? `已更新方案「${finalName}」` : `已保存新方案「${finalName}」`, 'success');
    } catch (err) {
      notify?.(err.message || '保存预设方案失败', 'error');
    } finally {
      setSavingPreset(false);
    }
  };

  const handleDeleteJianyingPreset = async () => {
    const currentList = Array.isArray(settings?.jianying_presets) ? settings.jianying_presets : [];
    const targetPreset = currentList.find((p) => p.id === activePresetId);
    if (!targetPreset) return;
    if (!window.confirm(`确定删除剪辑预设方案「${targetPreset.name}」吗？`)) return;
    const nextList = currentList.filter((p) => p.id !== targetPreset.id);
    setSavingPreset(true);
    try {
      await api.put('/api/settings/jianying-presets', { presets: nextList });
      await onReloadConfig?.();
      setActivePresetId('');
      setPresetEditorMode('');
      setPresetNameInput('');
      notify?.(`已删除方案「${targetPreset.name}」`, 'success');
    } catch (err) {
      notify?.(err.message || '删除预设方案失败', 'error');
    } finally {
      setSavingPreset(false);
    }
  };

  const activePreviewShot = localProj?.shots?.[activeShotIdx];
  const previewSignature = useMemo(
    () =>
      JSON.stringify([
        localProj?.id,
        activeShotIdx,
        activePreviewShot?.image_path,
        activePreviewShot?.selected_image,
        activePreviewShot?.text,
        activePreviewShot?.subtitles,
        localProj?.subtitle_preset,
        localProj?.subtitle_font,
        localProj?.subtitle_size,
        localProj?.subtitle_y,
        localProj?.subtitle_color,
        localProj?.subtitle_bold,
        localProj?.subtitle_border_width,
        localProj?.subtitle_background,
        localProj?.subtitle_background_color,
        localProj?.subtitle_background_alpha,
        localProj?.subtitle_single_line,
        localProj?.subtitle_max_chars,
        localProj?.title_template_version,
        localProj?.cover_title,
        localProj?.hook_title,
        localProj?.hook_title_enabled,
        localProj?.person_name,
        localProj?.person_name_enabled,
        localProj?.disclaimer_text,
        localProj?.disclaimer_enabled,
        localProj?.disclaimer_opacity,
      ]),
    [localProj, activeShotIdx, activePreviewShot],
  );

  useEffect(() => {
    if (step !== 4 || !localProj?.id) return undefined;
    const timer = setTimeout(() => renderLivePreview(), 300);
    return () => clearTimeout(timer);
  }, [step, previewSignature]);

  useEffect(() => () => {
    if (previewImgUrl.startsWith('blob:')) URL.revokeObjectURL(previewImgUrl);
  }, [previewImgUrl]);

  if (!localProj) {
    return (
      <div className="wb-card mx-auto max-w-2xl p-12 text-center text-slate-500">
        <p className="text-base font-semibold text-slate-700">当前未打开任何项目</p>
        <p className="mt-1 text-xs">请在首页选择项目，或点击左上角「+ 项目」新建</p>
      </div>
    );
  }

  const handleExportJianying = async () => {
    setExporting(true);
    setFallbackExportPath('');
    try {
      if (!(await saveProject(null, true))) return;
      const res = await api.post(`/api/projects/${localProj.id}/export/jianying`, {
        edit_config: editCfg,
        overwrite_existing: overwriteExisting,
        ...(exportFolder.trim() && { draft_root: exportFolder.trim() }),
      });
      let out = res;
      if (res?.task_id) {
        const done = await pollTask(res.task_id);
        out = done?.result || done;
      }
      if (!out?.export_path) throw new Error('导出未返回草稿路径');
      if (!out.project?.latest_export) setFallbackExportPath(out.export_path);
      if (out.project) {
        receiveProject(out.project);
        onProjectUpdated?.(out.project);
      }
      notify?.('剪映草稿已成功生成！', 'success');
    } catch (err) {
      notify?.(err.message || '导出剪映草稿失败', 'error');
    } finally {
      setExporting(false);
    }
  };

  const handlePickExportFolder = async () => {
    setPickingExportFolder(true);
    try {
      const res = await api.post('/api/system/pick-folder', {
        initial_dir: exportFolder.trim() || latestExport?.path || '',
      });
      if (res?.path) {
        setExportFolder(res.path);
        notify?.('已选择草稿输出目录', 'success');
      }
    } catch (err) {
      notify?.(err.message || '打开目录选择弹窗失败', 'error');
    } finally {
      setPickingExportFolder(false);
    }
  };

  const handleAlignShotSubtitles = async (shot) => {
    if (Object.keys(dirtySubtitleEditors).length) {
      notify?.('请先保存正在编辑的字幕', 'info');
      return;
    }
    const key = 'shot-subtitle-align';
    const title = shot ? taskName({ type: 'shot_subtitle_align', operation: shot.id }, shots) : '批量校准字幕';
    beginTask(key, title, 'recognize');
    try {
      if (!(await saveProject(null, true))) throw new Error('请先保存项目');
      const response = await api.post(`/api/projects/${localProj.id}/subtitles/align`, shot ? { shot_id: shot.id } : {});
      const { result } = await followTask(key, response);
      if (result.updated_shots) {
        const fresh = await refreshProject();
        renderLivePreview(fresh);
      }
      const errors = result.errors || [];
      if (errors.length) setShowFinishedTasks(true);
      const summary = shot ? '本镜字幕已校准'
        : `已校准 ${result.updated_shots} 镜，跳过 ${result.skipped_shots} 镜，失败 ${errors.length} 镜`;
      notify?.(summary, errors.length ? 'error' : 'success');
    } catch (err) {
      failTask(key, err);
      notify?.(err.message || '校准字幕失败', 'error');
    }
  };

  const handleResegmentSubtitles = async () => {
    setResegmentingSubtitles(true);
    try {
      if (!(await saveProject(null, true))) return;
      const res = await api.post(`/api/projects/${localProj.id}/subtitles/resegment`, {
        max_chars: Number(localProj.subtitle_max_chars || 9),
      });
      if (res?.project) {
        receiveProject(res.project);
        onProjectUpdated?.(res.project);
        renderLivePreview(res.project);
      }
      notify?.(`已按新规则重排 ${res?.updated_shots || 0} 镜（共 ${res?.total_cues || 0} 条字幕）`, 'success');
    } catch (err) {
      notify?.(err.message || '一键重排字幕失败', 'error');
    } finally {
      setResegmentingSubtitles(false);
    }
  };

  const handleSaveShotSubtitles = async (shot, nextCues) => {
    if (!shot?.id) return;
    setSubtitleBusyShotId(shot.id);
    try {
      const res = await api.put(`/api/projects/${localProj.id}/shots/${shot.id}`, {
        subtitles: nextCues,
      });
      if (res?.project) {
        receiveProject(res.project);
        onProjectUpdated?.(res.project);
        renderLivePreview(res.project);
      }
      notify?.('本镜字幕已保存', 'success');
    } catch (err) {
      notify?.(err.message || '保存字幕失败', 'error');
    } finally {
      setSubtitleBusyShotId('');
    }
  };

  const handleResegmentSingleShot = async (shot) => {
    if (!shot?.id) return;
    setSubtitleBusyShotId(shot.id);
    try {
      const res = await api.post(`/api/projects/${localProj.id}/subtitles/resegment`, {
        shot_id: shot.id,
        max_chars: Number(localProj.subtitle_max_chars || 9),
      });
      if (res?.project) {
        receiveProject(res.project);
        onProjectUpdated?.(res.project);
        renderLivePreview(res.project);
      }
      notify?.(`本镜字幕已重排（共 ${res?.total_cues || 0} 条）`, 'success');
    } catch (err) {
      notify?.(err.message || '重排本镜字幕失败', 'error');
    } finally {
      setSubtitleBusyShotId('');
    }
  };

  const handleOptimizeShotSubtitles = async (shot, mode = 'local') => {
    if (!shot?.id) return;
    setSubtitleBusyShotId(shot.id);
    try {
      const res = await api.post(`/api/projects/${localProj.id}/subtitles/optimize`, {
        shot_id: shot.id,
        mode,
        max_chars: Number(localProj.subtitle_max_chars || 9),
      });
      if (res?.project) {
        receiveProject(res.project);
        onProjectUpdated?.(res.project);
        renderLivePreview(res.project);
      }
      const modeLabel = mode === 'llm' ? 'AI 优化' : '优化';
      notify?.(`本镜字幕${modeLabel}完成（共 ${res?.total_cues || 0} 条）`, 'success');
    } catch (err) {
      notify?.(err.message || '优化字幕失败', 'error');
    } finally {
      setSubtitleBusyShotId('');
    }
  };

  const toggleShotSubtitles = (shotId) => {
    setExpandedSubtitleShots((prev) => ({ ...prev, [shotId]: !prev[shotId] }));
  };

  const toggleAllShotSubtitles = () => {
    const withSubs = shots.filter((s) => Array.isArray(s.subtitles) && s.subtitles.length > 0);
    if (!withSubs.length) return;
    const allOpen = withSubs.every((s) => Boolean(expandedSubtitleShots[s.id]));
    const next = {};
    if (!allOpen) {
      for (const s of withSubs) next[s.id] = true;
    }
    setExpandedSubtitleShots(next);
  };

  const handleBgmUpload = async (event) => {
    const selected = event.target.files?.[0];
    event.target.value = '';
    if (!selected) return;
    setUploadingBgm(true);
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      const body = new FormData();
      body.append('file', selected);
      body.append('updated', saved.updated);
      const { project: fresh } = await api.post(`/api/projects/${saved.id}/bgm`, body);
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
      notify?.('配乐已保存', 'success');
    } catch (error) {
      notify?.(error.message, 'error');
    } finally {
      setUploadingBgm(false);
    }
  };

  const saveCoverDraft = (draft) => {
    const pending = coverDraftWrites.current.then(async () => {
      try {
        await api.put(`/api/projects/${localProj.id}/cover/draft`, draft);
        return true;
      } catch (err) {
        notify?.(err.message || '保存封面设置失败', 'error');
        return false;
      }
    });
    coverDraftWrites.current = pending;
    return pending;
  };

  const selectCover = async (patch) => {
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      const { project: fresh } = await api.put(`/api/projects/${saved.id}/cover/selection`, { ...patch, updated: saved.updated });
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
      return true;
    } catch (error) {
      notify?.(error.message, 'error');
    }
  };

  const renameCachedTrack = async (track) => {
    const title = window.prompt('配乐名称', track.name)?.trim();
    if (!title || title === track.name) return;
    try {
      const renamed = await api.put('/api/assets/music/title', { filename: track.filename, title });
      setSharedTracks((tracks) => tracks.map((item) => item.filename === renamed.filename
        ? { ...item, name: renamed.title } : item));
      notify?.('配乐名称已保存', 'success');
    } catch (error) {
      notify?.(error.message, 'error');
    }
  };

  const selectBgm = async (paths) => {
    if (!paths.length) return;
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      const { project: fresh } = await api.put(`/api/projects/${saved.id}/bgm`, { paths, updated: saved.updated });
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
    } catch (error) {
      notify?.(error.message, 'error');
    }
  };

  const acceptMaterial = async (shotId, kind) => {
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      const { project: fresh } = await api.post(`/api/projects/${saved.id}/shots/${shotId}/accept-material`, { kind, updated: saved.updated });
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
      notify?.('已确认沿用素材', 'success');
    } catch (error) {
      notify?.(error.message, 'error');
    }
  };

  const candidateSlot = (item) => `${item.kind}:${item.shot_id}`;
  const candidateKey = (item) => `${item.task_id}:${candidateSlot(item)}`;
  const loadUnadoptedMedia = async () => {
    setUnadoptedLoading(true);
    setUnadoptedOpen(true);
    try {
      const { items } = await api.get(`/api/projects/${localProj.id}/unadopted-media`);
      const defaults = {};
      for (const item of items) defaults[candidateSlot(item)] ??= item;
      setUnadoptedMedia(items);
      setSelectedCandidates(defaults);
    } catch (error) {
      notify?.(error.message, 'error');
    } finally {
      setUnadoptedLoading(false);
    }
  };

  const adoptCandidates = async (items) => {
    if (!items.length || adoptingCandidates) return;
    setAdoptingCandidates(true);
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      const latest = await refreshProject();
      const { project: fresh, adopted } = await api.post(`/api/projects/${saved.id}/unadopted-media`, {
        items, updated: latest.updated,
      });
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
      await loadUnadoptedMedia();
      notify?.(`已采纳 ${adopted} 项素材`, 'success');
    } catch (error) {
      notify?.(error.message, 'error');
    } finally {
      setAdoptingCandidates(false);
    }
  };

  const seenTaskIds = new Set(Object.values(trackedTasks).map((task) => task.id));
  const activeCards = remoteTasks.filter((task) => !seenTaskIds.has(task.id));
  const localCards = Object.entries(trackedTasks);
  const runningCards = localCards.filter(([, task]) => isActiveTaskStatus(task.status) || task.status === 'waiting_confirmation');
  const finishedCards = localCards.filter(([, task]) => !isActiveTaskStatus(task.status) && task.status !== 'waiting_confirmation')
    .sort(([, left], [, right]) => Date.parse(right.created) - Date.parse(left.created)).slice(0, 3);
  const pendingShotCard = shotTask && isActiveTaskStatus(shotTask.status)
    && !remoteTasks.some((task) => ['split', 'prompts'].includes(task.type));
  const taskCards = [
    ...(pendingShotCard ? [['storyboard-task', shotTask]] : []),
    ...runningCards,
    ...activeCards.map((task) => [task.id, task]),
    ...finishedCards,
  ];

  const activeAllTasks = [
    ...runningCards.map(([, task]) => task),
    ...activeCards,
  ];
  const findSlotTask = (types) => activeAllTasks.find((t) => types.includes(t?.type)) || null;
  const copySlotTask = findSlotTask(['rewrite', 'book_recreation', 'copy_clean', 'copy_targeted_revise', 'copy_preflight', 'wenpp_check', 'intake', 'video_titles']);
  const storyboardSlotTask = findSlotTask(['split', 'prompts']);
  const imageSlotTask = findSlotTask(['images', 'cover']);
  const audioSlotTask = findSlotTask(['tts', 'audio', 'recording', 'align', 'export']);
  const aligningShotSubtitles = isActiveTaskStatus(trackedTasks['shot-subtitle-align']?.status)
    || remoteTasks.some((task) => task.type === 'shot_subtitle_align');

  const draftChars = (localProj.draft_text || '').trim().length;
  const sourceChars = (localProj.source_text || '').trim().length;
  const activeWenpp = wenppError || savedProject?.wenpp_check;
  const wenppStale = activeWenpp?.stale
    || localProj.source_text?.trim() !== savedProject?.source_text?.trim()
    || localProj.draft_text?.trim() !== savedProject?.draft_text?.trim();
  const promptCount = shots.filter((s) => String(s?.prompt || s?.image_prompt || '').trim()).length;
  const imageCount = shots.filter((s) => Boolean(s?.image_url || s?.image)).length;
  const audioCount = shots.filter((s) => Boolean(s?.audio_url || s?.audio)).length;
  const hasCover = Boolean(localProj.cover_url || localProj.cover_image);
  const statusSlots = [
    {
      key: 'copy',
      label: '文案',
      targetStep: 2,
      task: copySlotTask,
      ready: Boolean(localProj.copy_review?.confirmed && localProj.draft_text === savedProject?.draft_text),
      summary: draftChars
        ? `${localProj.copy_review?.confirmed ? '已确认' : '待确认'} · ${draftChars} 字`
        : sourceChars
          ? `仅原文 · ${sourceChars} 字`
          : '未填写',
    },
    {
      key: 'storyboard',
      label: '分镜',
      targetStep: 3,
      task: storyboardSlotTask,
      ready: shots.length > 0 && promptCount === shots.length,
      summary: shots.length ? `共 ${shots.length} 镜 · 提示词 ${promptCount}/${shots.length}` : '未拆镜',
    },
    {
      key: 'images',
      label: '图片',
      targetStep: 3,
      task: imageSlotTask,
      ready: shots.length > 0 && imageCount === shots.length && hasCover,
      summary: shots.length
        ? `分镜图 ${imageCount}/${shots.length} · 封面${hasCover ? '已就绪' : '未生成'}`
        : hasCover
          ? '封面已就绪'
          : '未生图',
    },
    {
      key: 'audio',
      label: '音频',
      targetStep: 3,
      task: audioSlotTask,
      ready: shots.length > 0 && audioCount === shots.length,
      summary: shots.length ? `配音 ${audioCount}/${shots.length} 段` : '未配音',
    },
  ];
  const speechSpeed = Number(localProj.speed) || Number(localProj.speech_speed) || 1;
  const intake = localProj.intake || {};
  const latestExport = localProj.latest_export;

  if (copyWorkspace) {
    return <BookRecreationPanel project={localProj} updateProject={updateField} llmModels={llmModels}
      saveProject={saveProject} refreshProject={refreshProject} notify={notify} disabled={copyLoading}
      onAdopted={() => setCopyCandidate(null)} onReturnDraft={onReturnDraft} onOpenVersions={onOpenVersions}
      displayedVersion={displayedVersion} onShowCandidate={onShowCandidate} />;
  }

  return (
    <div className={`mx-auto space-y-4 ${step === 3 ? 'flex h-full flex-col [&>*]:shrink-0' : 'max-w-[1440px]'}`}>
      {/* Top Workflow Bar */}
      {!copyWorkspace && <div className="wb-card sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 bg-white px-4 py-3">
        <div className="flex items-center gap-3 min-w-0">
          <span className="truncate text-sm font-bold text-slate-800 max-w-[220px]">
            {localProj.name || '未命名项目'}
          </span>
          <span className="rounded-md bg-[#EEF2FF] px-2 py-0.5 text-[11px] font-semibold text-[#4338CA]">
            {isLandscape ? '横屏' : '竖屏'} · {localProj.aspect_ratio || '9:16'}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {WORKFLOW_STEPS.map((s) => {
            const active = step === s.id;
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => setStep(s.id)}
                className={`rounded-lg border px-3 py-1.5 text-xs transition ${
                  active
                    ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold shadow-sm'
                    : 'bg-white border-[#DCE2EE] text-slate-600 hover:bg-slate-50 font-medium'
                }`}
              >
                {s.label}
              </button>
            );
          })}
        </div>

        <label className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium cursor-pointer transition ${
          autoSave ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-slate-200 bg-slate-50 text-slate-600'
        }`}>
          <input
            type="checkbox"
            checked={autoSave}
            onChange={(e) => setAutoSave(e.target.checked)}
            className="rounded border-slate-300 text-emerald-600"
          />
          <span>自动保存</span>
        </label>
        <span className="text-[11px] text-slate-500">
          {saving ? '保存中…' : localProj !== savedProject ? '未保存' : '已保存'}
        </span>
        <button type="button" disabled={saving} onClick={() => saveProject()} className="wb-btn-secondary py-1.5 text-xs">
          {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
          保存项目
        </button>
        <ProjectQueueEntry projectId={localProj.id} save={() => saveProject(null, true)}
          notify={notify} onQueued={onProjectQueued} />
      </div>}

      {!copyWorkspace && step !== 3 ? (
        <section aria-label="项目进度概览" className="grid grid-cols-2 gap-2 lg:grid-cols-4">
          {statusSlots.map((slot) => {
            const active = Boolean(slot.task);
            const errorText = !active ? slotErrors[slot.key] : '';
            const pct = active && typeof slot.task.percent === 'number' ? Math.max(0, Math.min(100, Math.round(slot.task.percent))) : null;
            return (
              <div
                key={slot.key}
                onClick={() => setStep(slot.targetStep)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') setStep(slot.targetStep); }}
                title={errorText || (active ? (slot.task.message || slot.summary) : slot.summary)}
                className={`wb-card cursor-pointer flex flex-col justify-between gap-1 px-3 py-2 text-left transition hover:border-[#6366F1]/50 ${
                  errorText
                    ? 'border-rose-300 bg-rose-50/70'
                    : active
                      ? 'border-indigo-200 bg-[#F8FAFF]'
                      : 'bg-white'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold text-slate-700">{slot.label}</span>
                  {active ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
                      <Loader2 className="h-2.5 w-2.5 animate-spin" />
                      {pct == null ? '进行中' : `${pct}%`}
                    </span>
                  ) : errorText ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-700">
                      出错
                      <button
                        type="button"
                        aria-label={`清除${slot.label}报错`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setSlotErrors((prev) => ({ ...prev, [slot.key]: '' }));
                        }}
                        className="ml-0.5 text-rose-600 hover:text-rose-900"
                      >
                        ×
                      </button>
                    </span>
                  ) : (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        slot.ready ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'
                      }`}
                    >
                      {slot.ready ? '已就绪' : '待处理'}
                    </span>
                  )}
                </div>
                <div className={`truncate text-[11px] ${errorText ? 'font-medium text-rose-700' : 'text-slate-600'}`}>
                  {errorText || (active ? (slot.task.message || '正在处理…') : slot.summary)}
                </div>
              </div>
            );
          })}
        </section>
      ) : null}

      {savedProject?.mirror_sync_pending ? (
        <p role="status" className="wb-card px-4 py-2 text-sm">
          项目已保存，副本暂未同步。下次保存或启动时会自动补写。
        </p>
      ) : null}

      {localProj.data_warning ? (
        <div
          role="alert"
          className="wb-card border-rose-200 bg-rose-50/90 px-4 py-3 text-xs text-rose-800 flex flex-wrap items-center justify-between gap-3"
        >
          <div className="flex items-start gap-2.5 min-w-0">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            <div className="space-y-0.5">
              <div className="font-bold text-rose-900">项目数据存在异常</div>
              <p className="leading-relaxed">{localProj.data_warning}</p>
            </div>
          </div>
          {localProj.structure_repair_required ? (
            <button
              type="button"
              className="wb-btn-danger shrink-0 bg-white hover:bg-rose-100"
              disabled={saving}
              onClick={() =>
                window.confirm('备份原项目清单并保留可读分镜后保存？') &&
                saveProject({ confirm_structure_repair: true })
              }
            >
              确认修复分镜结构
            </button>
          ) : null}
        </div>
      ) : null}

      {(() => {
        const staleEntries = shots.flatMap((shot, index) =>
          (localProj.stale_materials?.[shot.id] || []).map((kind) => ({
            shotId: shot.id,
            index,
            kind,
          }))
        );
        if (!staleEntries.length) return null;
        return (
          <section
            className="wb-card border-amber-200 bg-amber-50/75 px-4 py-3 text-xs text-amber-900 space-y-2.5"
            aria-label="需要确认的素材"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div role="status" className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <div>
                  <span className="font-bold">有 {staleEntries.length} 项素材与当前输入不再匹配</span>
                  <span className="ml-1.5 text-amber-800">
                    （受分镜文案、提示词、画风、画幅、模型或音色变更影响，导出前需确认沿用或重新生成）
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setStaleExpanded((v) => !v)}
                className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-800 hover:bg-amber-50"
              >
                {staleExpanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                {staleExpanded ? '收起列表' : '展开确认'}
              </button>
            </div>
            {staleExpanded ? (
              <div className="flex flex-wrap gap-2 pt-0.5">
                {staleEntries.map(({ shotId, index, kind }) => (
                  <button
                    key={`${shotId}-${kind}`}
                    type="button"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs font-medium text-amber-900 shadow-sm transition hover:bg-amber-100/60"
                    onClick={() => acceptMaterial(shotId, kind)}
                  >
                    {kind === 'image' ? (
                      <ImageIcon className="h-3.5 w-3.5 text-[#0D9488]" />
                    ) : (
                      <Mic className="h-3.5 w-3.5 text-[#6366F1]" />
                    )}
                    沿用第 {index + 1} 镜{kind === 'image' ? '图片' : '配音'}
                  </button>
                ))}
              </div>
            ) : null}
          </section>
        );
      })()}

      {conflicts.length > 0 ? (
        <section
          className="wb-card border-indigo-200 bg-[#F8FAFF] px-4 py-3.5 text-xs space-y-3"
          aria-label="编辑冲突"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div role="status" className="flex items-start gap-2 text-slate-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#6366F1]" />
              <div>
                <div className="font-bold text-[#3730A3]">
                  发现 {conflicts.length} 处编辑冲突（你的本地修改已保留）
                </div>
                <p className="text-slate-600">
                  后台任务保存了新结果，请逐项对比并选择保留版本，处理完成后即可正常保存项目。
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                onClick={() => setEditState((prev) => resolveProjectEdit(prev, false))}
              >
                全部保留我的修改
              </button>
              <button
                type="button"
                className="wb-btn-secondary py-1 px-2.5 text-[11px] border-[#6366F1]/40 text-[#4338CA]"
                onClick={() => setEditState((prev) => resolveProjectEdit(prev, true))}
              >
                全部采用后台版本
              </button>
            </div>
          </div>

          <div className="space-y-2">
            {conflicts.map((item) => {
              const key = JSON.stringify(item.path);
              const localVal = getProjectPathValue(localProj, item.path);
              const resolve = (useRemote) =>
                setEditState((prev) => resolveProjectEdit(prev, useRemote, item.path));
              return (
                <div
                  key={key}
                  className="rounded-xl border border-[#DCE2EE] bg-white p-3 space-y-2 shadow-sm"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-slate-800">{formatConflictLabel(item.path, shots)}</span>
                      <code className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                        {item.path.join(' / ')}
                      </code>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                        onClick={() => resolve(false)}
                      >
                        保留我的修改
                      </button>
                      <button
                        type="button"
                        className="rounded-lg border border-[#6366F1]/40 bg-[#EEF2FF] px-2.5 py-1 text-[11px] font-semibold text-[#4338CA] hover:bg-[#E0E7FF]"
                        onClick={() => resolve(true)}
                      >
                        采用后台版本
                      </button>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <div className="rounded-lg border border-teal-100 bg-teal-50/50 p-2">
                      <div className="mb-0.5 text-[10px] font-semibold text-teal-700">我的修改（当前）</div>
                      <div className="whitespace-pre-wrap break-all text-[11px] text-slate-700">
                        {formatConflictValue(localVal)}
                      </div>
                    </div>
                    <div className="rounded-lg border border-indigo-100 bg-[#EEF2FF]/50 p-2">
                      <div className="mb-0.5 text-[10px] font-semibold text-[#4338CA]">后台保存版本</div>
                      <div className="whitespace-pre-wrap break-all text-[11px] text-slate-700">
                        {formatConflictValue(item.remote)}
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {step === 3 && unadoptedOpen ? (
        <section className="wb-card px-4 py-2.5 text-xs space-y-2.5" aria-label="未采纳素材">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-slate-700">
              <History className="h-3.5 w-3.5 text-[#6366F1]" />
              <span className="font-semibold">未采纳的后台生成素材</span>
              <span className="text-[11px] text-slate-400">
                预览已保留的图片、配音和封面
              </span>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={unadoptedLoading}
                className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                onClick={loadUnadoptedMedia}
              >
                {unadoptedLoading ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <RefreshCw className="h-3 w-3" />
                )}
                {unadoptedMedia === null ? '查看未采纳素材' : '刷新'}
              </button>
              {unadoptedOpen && unadoptedMedia?.length > 0 ? (
                <button
                  type="button"
                  disabled={unadoptedLoading || adoptingCandidates || !Object.values(selectedCandidates).some(Boolean)}
                  onClick={() => adoptCandidates(Object.values(selectedCandidates).filter(Boolean))}
                  className="wb-btn-primary py-1 px-2.5 text-[11px]"
                >
                  {adoptingCandidates ? '正在采纳…' : '一键批量采纳'}
                </button>
              ) : null}
              {unadoptedOpen ? (
                <button
                  type="button"
                  onClick={() => setUnadoptedOpen(false)}
                  className="text-[11px] text-slate-400 hover:text-slate-600 px-1"
                >
                  收起
                </button>
              ) : null}
            </div>
          </div>
          {unadoptedOpen ? (
            unadoptedMedia?.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 bg-[#F8FAFC] py-4 text-center text-slate-400">
                没有可采用的未采纳素材
              </div>
            ) : unadoptedMedia?.length ? (
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {unadoptedMedia.map((item) => {
                  const shotIdx = shots.findIndex((s) => s.id === item.shot_id);
                  const kindLabel = item.kind === 'audio' ? '配音' : item.kind === 'cover' ? '封面' : '图片';
                  const slot = candidateSlot(item);
                  const selected = selectedCandidates[slot] && candidateKey(selectedCandidates[slot]) === candidateKey(item);
                  return (
                    <div
                      key={candidateKey(item)}
                      className="flex items-center gap-3 rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-2.5"
                    >
                      <input
                        type="checkbox"
                        checked={Boolean(selected)}
                        disabled={adoptingCandidates}
                        aria-label={`选择${shotIdx >= 0 ? `第 ${shotIdx + 1} 镜` : ''}${kindLabel}用于批量采纳`}
                        onChange={(event) => {
                          const value = event.target.checked ? item : null;
                          setSelectedCandidates((previous) => ({ ...previous, [slot]: value }));
                        }}
                      />
                      {item.kind === 'audio' ? (
                        <div className="min-w-0 flex-1 space-y-1.5">
                          <div className="flex items-center gap-1.5">
                            <span className="rounded bg-[#EEF2FF] px-1.5 py-0.5 text-[10px] font-semibold text-[#4338CA]">
                              {shotIdx >= 0 ? `第 ${shotIdx + 1} 镜` : item.shot_id || '项目'} · {kindLabel}
                            </span>
                          </div>
                          <audio controls preload="none" src={mediaUrl(item.url)} className="h-8 w-full" />
                        </div>
                      ) : (
                        <>
                          <img
                            className="h-16 w-16 shrink-0 rounded-lg border border-[#E5E9F2] object-cover bg-slate-100"
                            src={mediaUrl(item.url)}
                            alt={item.text || '未采纳图片'}
                          />
                          <div className="min-w-0 flex-1 space-y-1">
                            <span className="inline-block rounded bg-teal-50 border border-teal-200 px-1.5 py-0.5 text-[10px] font-semibold text-teal-700">
                              {item.kind === 'cover' ? '项目封面' : shotIdx >= 0 ? `第 ${shotIdx + 1} 镜 · 图片` : `${item.shot_id || '镜头'} · 图片`}
                            </span>
                            {item.text ? (
                              <p className="truncate text-[11px] text-slate-500">{item.text}</p>
                            ) : null}
                          </div>
                        </>
                      )}
                      <button
                        type="button"
                        className="wb-btn-secondary shrink-0 py-1 px-2.5 text-[11px]"
                        disabled={adoptingCandidates || unadoptedLoading}
                        onClick={() => adoptCandidates([item])}
                      >
                        采用此素材
                      </button>
                    </div>
                  );
                })}
              </div>
            ) : null
          ) : null}
        </section>
      ) : null}

      {/* ================================================================= */}
      {/* STEP 1: 创建                                                      */}
      {/* ================================================================= */}
      {step === 1 ? (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* Left: Basic Info + Video Intake + Comment Guide */}
            <div className="space-y-4 lg:col-span-7">
              <div className="wb-card p-5 space-y-4">
                <div className="text-sm font-bold text-slate-800">基础信息与视频号链接抓取</div>
                <div className="flex flex-wrap gap-3">
                  <div className="w-full sm:w-64">
                    <label className="mb-1 block text-xs font-semibold text-slate-600">项目名称</label>
                    <input
                      type="text"
                      value={localProj.name || ''}
                      onChange={(e) => updateField({ name: e.target.value })}
                      placeholder="例如：活着深度拆解-第1期"
                      className="wb-input"
                    />
                  </div>
                  <div className="w-full sm:w-64">
                    <label className="mb-1 block text-xs font-semibold text-slate-600">书籍名称</label>
                    <input
                      type="text"
                      value={localProj.book_name || ''}
                      onChange={(e) => updateField({ book_name: e.target.value })}
                      placeholder="例如：活着"
                      className="wb-input"
                    />
                  </div>
                </div>

                <div className="space-y-2.5">
                  <label className="block text-xs font-semibold text-slate-600">视频号 / 短视频参考链接</label>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      value={localProj.video_url || ''}
                      onChange={(e) => updateField({ video_url: e.target.value })}
                      placeholder="粘贴视频号分享链接或抖音/小红书链接..."
                      className="wb-input w-full sm:w-80"
                    />
                    <button
                      type="button"
                      disabled={intakeLoading}
                      onClick={() => handleIntake('all', false)}
                      className="wb-btn-primary shrink-0"
                    >
                      {intakeLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Link2 className="h-4 w-4" />}
                      一键抓取并识别
                    </button>
                    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-[#E5E9F2] bg-[#F8FAFC] px-2.5 py-1.5">
                      <span className="text-[11px] font-semibold text-slate-500">语音转写：</span>
                      <SegGroup
                        size="xs"
                        value={asrEngine}
                        onChange={setAsrEngine}
                        options={[
                          { value: 'local_whisper', label: '本地 GPU Whisper (推荐)' },
                          { value: 'doubao', label: '豆包 V3 云端' },
                        ]}
                      />
                      {asrEngine === 'local_whisper' ? (
                        <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 cursor-pointer pl-1">
                          <input
                            type="checkbox"
                            checked={aiCalibrate}
                            onChange={(e) => setAiCalibrate(e.target.checked)}
                            className="rounded border-slate-300 text-[#0D9488] focus:ring-[#0D9488]"
                          />
                          <span>转写后 AI 校准</span>
                        </label>
                      ) : null}
                    </div>
                  </div>
                  {/* Independent step-by-step action buttons */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] font-semibold text-slate-400">单步独立执行：</span>
                    <button
                      type="button"
                      disabled={intakeLoading}
                      onClick={() => handleIntake('fetch', false)}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      ① 仅抓取信息{intake.video_url || intake.asr_url ? '（复用缓存）' : ''}
                    </button>
                    {(intake.video_url || intake.asr_url) ? (
                      <button
                        type="button"
                        disabled={intakeLoading}
                        onClick={() => handleIntake('fetch', true)}
                        className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                      >
                        重新抓取
                      </button>
                    ) : null}
                    <button
                      type="button"
                      disabled={intakeLoading}
                      onClick={() => handleIntake('asr', false)}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      ② 仅识别语音
                    </button>
                    <button
                      type="button"
                      disabled={intakeLoading}
                      onClick={() => handleIntake('calibrate', false)}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      ③ 仅 AI 校准文案
                    </button>
                  </div>
                </div>

                {intake.pending_transcript && intake.share_url === localProj.video_url?.trim() ? (
                  <div className="rounded-xl border border-amber-200 bg-amber-50/75 p-3.5 space-y-2.5 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 font-bold text-amber-900">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                        新转写文案待确认（当前项目原文已保留）
                      </span>
                      {copyButton(intake.pending_transcript, '待确认转写稿')}
                      <button type="button" onClick={handleApplyIntake} className="wb-btn-primary py-1 px-2.5 text-xs">
                        应用到左侧原文
                      </button>
                    </div>
                    <p className="max-h-28 overflow-auto rounded-lg border border-amber-100 bg-white p-2.5 whitespace-pre-wrap text-slate-700 leading-relaxed">
                      {intake.pending_transcript}
                    </p>
                    {intake.transcript_flags?.length ? (
                      <div className="flex flex-wrap gap-1.5">
                        {intake.transcript_flags.map((flag) => (
                          <span
                            key={flag}
                            className="rounded-md border border-amber-300 bg-amber-100/80 px-2 py-0.5 text-[11px] font-medium text-amber-900"
                          >
                            {flag}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ) : null}
                {intake.transcript_reference ? (
                  <details className="rounded-lg border border-[#E5E9F2] bg-white px-2.5 py-1.5 text-slate-600">
                    <summary className="cursor-pointer font-semibold text-slate-700 select-none">
                      查看校准前的识别原文
                    </summary>
                    {copyButton(intake.transcript_reference, '校准前的识别原文')}
                    <p className="mt-1.5 max-h-28 overflow-auto whitespace-pre-wrap text-[11px] leading-relaxed text-slate-500">
                      {intake.transcript_reference}
                    </p>
                  </details>
                ) : null}
                {intakeTask ? (
                  <ProgressBanner
                    title={intakeTask.title}
                    steps={
                      asrEngine === 'local_whisper'
                        ? ['哼哼猫解析', '下载音轨', '本地Whisper', 'AI校准文案', '写入项目']
                        : ['哼哼猫解析', '提交豆包', '云端转写', '整理分类', '写入项目']
                    }
                    currentStep={intakeTask.currentStep}
                    progress={intakeTask.progress}
                    message={intakeTask.message}
                    startedAt={intakeTask.startedAt}
                    status={intakeTask.status}
                  />
                ) : null}

                {/* Scraped video info card */}
                {(intake.title || intake.author || intake.direct_url || intake.video_url || intake.description || intake.text) ? (() => {
                  const directUrl = intake.direct_url || intake.video_url || intake.asr_url || '';
                  const descText = intake.description || intake.text || '';
                  const catBadge = intake.auto_category_name || intake.category || '';
                  const statsText =
                    typeof intake.stats === 'string'
                      ? intake.stats
                      : intake.stats && typeof intake.stats === 'object'
                      ? Object.entries(intake.stats)
                          .filter(([, v]) => v !== null && v !== undefined && v !== '' && v !== 0)
                          .map(([k, v]) => `${k}: ${v}`)
                          .join(' · ')
                      : '';
                  return (
                  <div className="rounded-xl border border-[#DCE2EE] bg-[#F8FAFC] p-4 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-bold text-slate-700">已抓取视频信息</span>
                        {catBadge ? (
                          <span className="rounded-full bg-[#EEF2FF] border border-[#6366F1]/40 px-2 py-0.5 text-[11px] font-semibold text-[#4338CA]">
                            自动分类：{catBadge}
                          </span>
                        ) : null}
                        {intake.transcript_chars ? (
                          <span className="rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                            已识别 {intake.transcript_chars} 字{intake.ai_calibrated ? ' · AI已校准' : ''}
                          </span>
                        ) : null}
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-[11px] text-slate-500">
                          {intake.platform || intake.site || '视频号'}
                          {intake.duration ? ` · 时长 ${intake.duration}s` : ''}
                        </span>
                        {directUrl ? (
                          <button
                            type="button"
                            onClick={() => copyText(directUrl, '视频直链已复制')}
                            className="wb-btn-secondary py-1 px-2 text-[11px] text-[#0D9488]"
                          >
                            <Copy className="h-3 w-3" />
                            复制视频链接
                          </button>
                        ) : null}
                      </div>
                    </div>
                    <div className="text-sm font-semibold text-slate-800">{intake.title || '-'}</div>
                    {(intake.cover_local_path || intake.cover_url || localProj.cover_url || localProj.cover_image || descText) ? (
                      <div className="grid grid-cols-1 gap-4 pt-1 sm:grid-cols-3 items-start">
                        {(intake.cover_local_path || intake.cover_url) ? (
                          <div className="flex flex-col items-center gap-1.5">
                            <button type="button" aria-label="查看原视频封面" title="查看原视频封面"
                              onClick={() => setIntakeCoverPreview({
                                src: intake.cover_local_path || intake.cover_url,
                                title: '原视频封面大图',
                                filename: (localProj.name || '项目') + '-原视频封面',
                              })}
                              className="w-full overflow-hidden rounded-lg border border-[#E5E9F2] bg-white p-1.5 hover:border-indigo-400">
                              <img src={mediaUrl(intake.cover_local_path || intake.cover_url)} alt="原视频封面"
                                className="h-72 w-full object-contain" />
                            </button>
                            <span className="text-[11px] font-semibold text-slate-700">原视频封面</span>
                          </div>
                        ) : (
                          <div className="hidden sm:block" />
                        )}
                        <div className="min-w-0 space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-slate-700">视频简介</span>
                            {descText ? copyButton(descText, '原视频简介') : null}
                          </div>
                          <p className="whitespace-pre-wrap break-words text-xs leading-6 text-slate-700">
                            {descText || '暂无简介'}
                          </p>
                        </div>
                        {(localProj.cover_url || localProj.cover_image) ? (
                          <div className="flex flex-col items-center gap-1.5">
                            <button type="button" aria-label="查看新生成封面" title="查看新生成封面"
                              onClick={() => setIntakeCoverPreview({
                                src: localProj.cover_url || localProj.cover_image,
                                title: '新生成封面大图',
                                filename: (localProj.name || '项目') + '-新生成封面',
                              })}
                              className="w-full overflow-hidden rounded-lg border border-[#E5E9F2] bg-white p-1.5 hover:border-indigo-400">
                              <img src={mediaUrl(localProj.cover_url || localProj.cover_image)} alt="新生成封面"
                                className="h-72 w-full object-contain" />
                            </button>
                            <span className="text-[11px] font-semibold text-[#0D9488]">新生成封面</span>
                          </div>
                        ) : (
                          <div className="hidden sm:block" />
                        )}
                      </div>
                    ) : null}
                    <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500">
                      {intake.author ? <span>作者：{intake.author}</span> : null}
                      {statsText ? <span>数据：{statsText}</span> : null}
                      {intake.likes != null ? <span>赞 {intake.likes}</span> : null}
                      {intake.comments != null ? <span>评 {intake.comments}</span> : null}
                    </div>
                  </div>
                  );
                })() : null}
              </div>

              {/* Comment guide copy (pure local rule rendering, 3 quick default styles + full dropdown) */}
              <div className="wb-card p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-bold text-slate-800">评论区引导文案（本地模板 · 无需 AI）</span>
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      value={selectedTplId}
                      onChange={(e) => {
                        const tpl = commentTemplates.find((t) => t.id === e.target.value);
                        if (tpl) renderCommentGuideLocal(tpl);
                      }}
                      className="wb-select py-1.5 text-xs"
                    >
                      {commentTemplates.length ? (
                        commentTemplates.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.name}
                          </option>
                        ))
                      ) : (
                        <option value="">默认书单引导模板</option>
                      )}
                    </select>
                    <button
                      type="button"
                      onClick={() => copyText(localProj.comment_guide || '', '引导文案已复制')}
                      className="wb-btn-secondary py-1.5 text-xs"
                    >
                      <Copy className="h-3.5 w-3.5" />
                      复制
                    </button>
                  </div>
                </div>
                {commentTemplates.length ? (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] font-semibold text-slate-400">常用样式一键生成：</span>
                    {commentTemplates.slice(0, 3).map((tpl, idx) => (
                      <button
                        key={tpl.id}
                        type="button"
                        onClick={() => renderCommentGuideLocal(tpl)}
                        className={`rounded-lg border px-2.5 py-1 text-xs transition ${
                          selectedTplId === tpl.id
                            ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold'
                            : 'bg-[#F8FAFC] border-[#DCE2EE] text-slate-600 hover:bg-slate-100'
                        }`}
                      >
                        样式 {idx + 1}：{tpl.name.split('（')[0]}
                      </button>
                    ))}
                  </div>
                ) : null}
                <textarea
                  rows={4}
                  value={localProj.comment_guide || ''}
                  onChange={(e) => updateField({ comment_guide: e.target.value })}
                  placeholder="点击上方样式按钮或下拉选择模板，本地秒级替换 {book_name} / {book_name_dot} / {book_name_dash}..."
                  className="wb-input resize-none text-xs leading-relaxed"
                />
              </div>
            </div>

            {/* Right: Canvas, Visual & Audio Settings */}
            <div className="wb-card p-5 space-y-4 lg:col-span-5 flex flex-col justify-between">
              <div className="space-y-4">
                <div className="text-sm font-bold text-slate-800">画面与配音设置</div>

                <div>
                  <div className="mb-1.5 text-xs font-semibold text-slate-600">画布方向</div>
                  <SegGroup
                    value={isLandscape ? 'landscape' : 'portrait'}
                    onChange={handleOrientationChange}
                    options={[
                      { value: 'portrait', label: '竖屏 (手机短视频)' },
                      { value: 'landscape', label: '横屏 (中长视频)' },
                    ]}
                  />
                </div>

                <div className="flex flex-wrap items-center gap-4">
                  <div>
                    <div className="mb-1.5 text-xs font-semibold text-slate-600">画面比例</div>
                    <SegGroup
                      options={['9:16', '3:4', '16:9', '4:3']}
                      value={localProj.aspect_ratio || '9:16'}
                      onChange={handleRatioChange}
                      size="xs"
                    />
                  </div>
                  <div>
                    <div className="mb-1.5 text-xs font-semibold text-slate-600">清晰度</div>
                    <SegGroup
                      options={['1K', '2K']}
                      value={localProj.resolution || '2K'}
                      onChange={(v) => updateField({ resolution: v })}
                      size="xs"
                    />
                  </div>
                </div>

                <VisualStylePicker
                  styles={artStyles}
                  value={localProj.style_id || localProj.art_style || artStyles[0]?.id || 'realistic'}
                  onChange={(val) => updateField({ style_id: val })}
                />

                <fieldset className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <legend className="mb-1 text-xs font-bold text-slate-700">项目文本模型</legend>
                  {[['copy', '文案模型'], ['storyboard', '分镜模型'], ['calibration', '校准模型']].map(([role, label]) => {
                    const selected = localProj.llm_models?.[role];
                    const usesLegacy = selected === undefined && Boolean(localProj.llm_profile_id);
                    return (
                      <label key={role} className="space-y-1 text-xs font-semibold text-slate-600">
                        <span>{label}</span>
                        <select
                          value={usesLegacy ? 'legacy' : selected || ''}
                          onChange={(event) => updateField({
                            llm_models: { ...localProj.llm_models, [role]: event.target.value },
                          })}
                          className="wb-select w-full text-xs"
                        >
                          {usesLegacy ? <option value="legacy" disabled>沿用原项目备用设置</option> : null}
                          <option value="">跟随系统设置</option>
                          {llmModels.map((model) => <option key={model.value} value={model.value}>{model.label}</option>)}
                        </select>
                      </label>
                    );
                  })}
                </fieldset>

                <div className="space-y-1">
                  <label htmlFor="project-archive-root" className="block text-xs font-semibold text-slate-600">素材归档目录</label>
                  <input id="project-archive-root" value={localProj.archive_root || ''}
                    onChange={(event) => updateField({ archive_root: event.target.value })}
                    placeholder="留空使用全局默认目录" className="wb-input w-full text-xs" />
                  {localProj.archive_path ? (
                    <div className="flex items-center justify-between gap-2">
                      <p className="min-w-0 break-all text-xs text-slate-600">最近归档 {localProj.archive_path}</p>
                      {copyButton(localProj.archive_path, '素材归档路径')}
                    </div>
                  ) : null}
                </div>


                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">生图模型</label>
                    <select
                      value={localProj.image_profile_id ?? localProj.image_model ?? ''}
                      onChange={(e) => updateField({ image_profile_id: e.target.value })}
                      className="wb-select w-full text-xs"
                    >
                      <option value="">跟随系统默认</option>
                      {imageModels.map((m) => (
                        <option key={m.value} value={m.value}>
                          {m.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">配音模型</label>
                    <select
                      value={localProj.tts_profile_id ?? localProj.audio_model ?? ''}
                      onChange={(e) => updateField({ tts_profile_id: e.target.value })}
                      className="wb-select w-full text-xs"
                    >
                      <option value="">跟随系统默认</option>
                      {audioModels.map((m) => (
                        <option key={m.value} value={m.value}>
                          {m.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">配音音色（原项目内置）</label>
                    <select
                      value={localProj.voice_id || localProj.voice || (settings?.voice_options?.[0]?.value || 'male-qn-qingse')}
                      onChange={(e) => updateField({ voice_id: e.target.value })}
                      className="wb-select w-full text-xs"
                    >
                      {(settings?.voice_options?.length
                        ? settings.voice_options
                        : [
                            { label: '立群（原项目推荐）', value: 'moss_audio_6b1797c8-2329-11f1-8c29-36c83b29da67' },
                            { label: 'guoli（原项目推荐）', value: 'voice_1a8a7fb6-e110-4130-9688-96827a7c13e0' },
                            { label: '青涩男声（MiniMax 默认）', value: 'male-qn-qingse' },
                            { label: '精英男声（MiniMax）', value: 'male-qn-jingying' },
                            { label: '成熟女声（MiniMax）', value: 'female-yujie' },
                            { label: '甜美女声（MiniMax）', value: 'female-shaonv' },
                          ]
                      ).map((v) => (
                        <option key={v.value} value={v.value}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">
                      语速 ({speechSpeed.toFixed(2)}x)
                    </label>
                    <input
                      type="range"
                      min="0.6"
                      max="1.5"
                      step="0.05"
                      value={speechSpeed}
                      onChange={(e) => updateField({ speed: Number(e.target.value) })}
                      className="mt-2.5 w-full accent-[#0D9488]"
                    />
                  </div>
                </div>
              </div>

              <div className="pt-4 border-t border-[#E5E9F2] flex justify-end">
                <button
                  type="button"
                  onClick={async () => {
                    await saveProject(null, true);
                    setStep(2);
                  }}
                  className="wb-btn-next"
                >
                  下一步：文案
                  <ArrowRight className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* ================================================================= */}
      {/* STEP 2: 文案 (1:1 等宽左右双栏)                                    */}
      {/* ================================================================= */}
      {step === 2 ? (
        <div className="space-y-4">
          <ProjectCopyPanel project={localProj} savedProject={savedProject} saveProject={saveProject}
            onSend={onSendCopy} onOpenLibrary={onOpenCopyLibrary} notify={notify}
            returnedCopy={returnedCopy} onDismissReturnedCopy={onDismissReturnedCopy}
            onAdopted={(fresh) => {
              receiveProject(fresh);
              onProjectUpdated?.(fresh);
              if (fresh?.rewrite_report?.mode === 'book_recreation') setSplitMode('natural');
            }} />
          <section aria-label="工作稿与工具" className="wb-card p-4 space-y-3">
            <h2 className="text-sm font-bold text-slate-800">工作稿与工具</h2>
            <div className="flex flex-wrap items-end gap-2">
              <label className="block flex-1 min-w-36 text-xs font-semibold text-slate-700">
                文案名称
                <input className="wb-input mt-1 w-full py-1.5 text-xs" maxLength={80}
                  value={localProj.title || ''} onChange={(event) => updateField({ title: event.target.value })} />
              </label>
              <label className="block flex-1 min-w-28 text-xs font-semibold text-slate-700">
                书名
                <input className="wb-input mt-1 w-full py-1.5 text-xs" value={localProj.book_name || ''}
                  onChange={(event) => updateField({ book_name: event.target.value })} />
              </label>
              <label className="block text-xs font-semibold text-slate-700">
                文案模型
                <select className="wb-select mt-1 block py-1.5 text-xs" value={localProj.llm_models?.copy || ''}
                  onChange={(event) => updateField({ llm_models: { ...localProj.llm_models, copy: event.target.value } })}>
                  <option value="">跟随工作台默认</option>
                  {llmModels.map((model) => <option key={model.value} value={model.value}>{model.label}</option>)}
                </select>
              </label>
              <button type="button" disabled={saving} onClick={() => saveProject()} className="wb-btn-secondary py-1.5 text-xs">保存工作稿</button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-slate-600">内容赛道：</span>
              <SegGroup
                options={TRACK_OPTIONS}
                value={localProj.category || 'general'}
                onChange={(v) => updateField({ category: v, track: v })}
                size="xs"
              />
              <span className="text-[11px] text-slate-400">（用于匹配分镜画面提示词与画风）</span>
            </div>

            {/* Pronunciation Map: TTS homophone vs Subtitle correct text */}
            <div className="rounded-xl border border-indigo-200/80 bg-indigo-50/40 px-3.5 py-2.5 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-bold text-indigo-950">配音易错字谐音表</span>
                  <span className="text-[11px] text-slate-600">配音自动按谐音读，画面与字幕保留正确汉字</span>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={!(localProj.draft_text || localProj.source_text || '').trim()}
                    onClick={async () => {
                      const txt = localProj.draft_text || localProj.source_text || '';
                      await navigator.clipboard?.writeText(txt);
                      notify?.('已复制「字幕正文」（保留正确汉字）', 'success');
                    }}
                    className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                  >
                    复制字幕正文（正确字）
                  </button>
                  <button
                    type="button"
                    disabled={!(localProj.draft_text || localProj.source_text || '').trim()}
                    onClick={async () => {
                      let txt = localProj.draft_text || localProj.source_text || '';
                      const pmap = localProj.pronunciation_map || {};
                      Object.keys(pmap)
                        .sort((a, b) => b.length - a.length)
                        .forEach((k) => {
                          if (k && pmap[k]) txt = txt.split(k).join(pmap[k]);
                        });
                      await navigator.clipboard?.writeText(txt);
                      notify?.('已复制「配音稿」（已替换谐音字）', 'success');
                    }}
                    className="wb-btn-primary py-1 px-2.5 text-[11px]"
                  >
                    复制配音稿（谐音代读）
                  </button>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {Object.entries(localProj.pronunciation_map || {}).map(([src, dst]) => (
                  <span
                    key={src}
                    className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-white px-2.5 py-0.5 text-[11px] text-slate-800"
                  >
                    <span className="font-semibold">{src}</span>
                    <span className="text-slate-400">→</span>
                    <span className="font-semibold text-indigo-700">{dst}</span>
                    <button
                      type="button"
                      aria-label={`移除 ${src}`}
                      onClick={() => {
                        const next = { ...(localProj.pronunciation_map || {}) };
                        delete next[src];
                        updateField({ pronunciation_map: next });
                      }}
                      className="ml-0.5 text-slate-400 hover:text-rose-600"
                    >
                      ×
                    </button>
                  </span>
                ))}
                <div className="inline-flex items-center gap-1">
                  <input
                    type="text"
                    placeholder="原词（如 土坯）"
                    value={newPronSrc}
                    onChange={(e) => setNewPronSrc(e.target.value)}
                    className="wb-input w-24 py-0.5 px-2 text-[11px]"
                  />
                  <span className="text-xs text-slate-400">→</span>
                  <input
                    type="text"
                    placeholder="谐音（如 土披）"
                    value={newPronDst}
                    onChange={(e) => setNewPronDst(e.target.value)}
                    className="wb-input w-24 py-0.5 px-2 text-[11px]"
                  />
                  <button
                    type="button"
                    disabled={!newPronSrc.trim() || !newPronDst.trim()}
                    onClick={() => {
                      const s = newPronSrc.trim();
                      const d = newPronDst.trim();
                      if (!s || !d) return;
                      updateField({ pronunciation_map: { ...(localProj.pronunciation_map || {}), [s]: d } });
                      setNewPronSrc('');
                      setNewPronDst('');
                    }}
                    className="wb-btn-secondary py-0.5 px-2 text-[11px]"
                  >
                    添加
                  </button>
                </div>
              </div>
            </div>

            <div className="border-t border-[#EEF1F7] pt-2">
              <button
                type="button"
                onClick={() => setShowLegacyCopyTools((v) => !v)}
                className="text-xs font-medium text-slate-500 hover:text-slate-800"
              >
                {showLegacyCopyTools
                  ? '▾ 收起旧版改写与文PP查重工具'
                  : '▸ 展开旧版改写与文PP查重工具（与「图书二创」重合，按需使用）'}
              </button>
            </div>

            {showLegacyCopyTools && (
            <div className="space-y-3 border-t border-[#EEF1F7] pt-3">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => updateField({ draft_text: localProj.source_text || '' })}
                  className="wb-btn-secondary py-1.5 text-xs"
                >
                  沿用原文到右侧
                </button>
                <button
                  type="button"
                  disabled={copyLoading}
                  onClick={handleCopyCheck}
                  className="wb-btn-secondary py-1.5 text-xs"
                >
                  {copyLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5 text-[#0D9488]" />}
                  AI 检查
                </button>
                <button
                  type="button"
                  disabled={copyLoading}
                  onClick={handleCopyPreflight}
                  className="wb-btn-secondary py-1.5 text-xs"
                >
                  {copyLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />}
                  合规预审
                </button>
                {rewriteTemplates.length ? (
                  <select aria-label="二创提示词" value={rewriteTemplate} onChange={(event) => setRewriteTemplate(event.target.value)}
                    className="wb-select w-auto py-1 text-xs">
                    <option value="">按赛道使用默认提示词</option>
                    {rewriteTemplates.map((prompt) => <option key={prompt.id} value={prompt.id}>{prompt.name}</option>)}
                  </select>
                ) : null}
                <select
                  aria-label="改写模式"
                  value={rewriteMode}
                  onChange={(e) => setRewriteMode(e.target.value)}
                  className="wb-select w-auto py-1 text-xs"
                >
                  <option value="multi_round">多轮跨模型改写</option>
                  <option value="fast_single">单轮快速改写</option>
                </select>
                {rewriteMode === 'multi_round' ? (
                  <select
                    aria-label="改写轮数"
                    value={rewriteRounds}
                    onChange={(e) => setRewriteRounds(Number(e.target.value) === 4 ? 4 : 3)}
                    className="wb-select w-auto py-1 text-xs"
                  >
                    <option value={3}>3 轮接力</option>
                    <option value={4}>4 轮接力</option>
                  </select>
                ) : null}
                <label className="inline-flex items-center gap-1 rounded-md border border-[#DCE2EE] bg-[#F8FAFC] px-2 py-1 text-[11px] font-medium text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={openingLikeCta}
                    onChange={(e) => setOpeningLikeCta(e.target.checked)}
                    className="rounded border-slate-300 text-[#0D9488]"
                  />
                  <span>首段点赞</span>
                </label>
                <label className="inline-flex items-center gap-1 rounded-md border border-[#DCE2EE] bg-[#F8FAFC] px-2 py-1 text-[11px] font-medium text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={embedBook}
                    onChange={(e) => setEmbedBook(e.target.checked)}
                    className="rounded border-slate-300 text-[#0D9488]"
                  />
                  <span>植入图书</span>
                </label>
                <button
                  type="button"
                  disabled={copyLoading}
                  onClick={() => handleCopyRewrite(localProj.draft_text?.trim() ? 'working' : 'original')}
                  className="wb-btn-primary py-1.5 text-xs"
                >
                  {copyLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
                  {localProj.draft_text?.trim() ? '再次改写' : 'AI 改写'}
                </button>
                {localProj.draft_text?.trim() && localProj.source_text?.trim() ? (
                  <button type="button" disabled={copyLoading} onClick={() => handleCopyRewrite('original')}
                    className="wb-btn-secondary py-1.5 text-xs">从原稿改写</button>
                ) : null}
                <button
                  type="button"
                  disabled={copyLoading || !(localProj.draft_text?.trim() || localProj.source_text?.trim())}
                  onClick={() => setDraftReviewOpen(true)}
                  className="wb-btn-secondary py-1.5 text-xs border-[#0D9488]/40 text-[#0F766E] hover:bg-teal-50"
                >
                  <Scissors className="h-3.5 w-3.5" />
                  审稿
                </button>
              </div>

            {copyCheckReport && <p role="status" className="text-xs text-slate-600">{copyCheckReport}</p>}
            {copyCandidate ? (
              <section
                className="rounded-xl border border-indigo-200 bg-[#F8FAFF] p-3.5 space-y-3 text-xs"
                aria-label="候选文案"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-bold text-[#3730A3]">
                    AI 候选稿核对（确认后才会覆盖工作稿）
                    {copyCandidate.preflight_report?.summary ? ` · ${copyCandidate.preflight_report.summary}` : ''}
                  </span>
                  <div className="flex items-center gap-2">
                    <button type="button" className="wb-btn-secondary py-1 px-2.5 text-xs" onClick={() => setCopyCandidate(null)}>
                      关闭对照
                    </button>
                    <button
                      type="button"
                      className={`${copyCandidate.requires_ack ? 'rounded-lg bg-amber-600 hover:bg-amber-700 text-white font-semibold' : 'wb-btn-primary'} py-1 px-2.5 text-xs`}
                      onClick={applyCopyCandidate}
                    >
                      {copyCandidate.requires_ack ? '我已核对差异，应用到工作稿' : '应用到工作稿'}
                    </button>
                  </div>
                </div>
                {copyCandidate.flags?.length ? (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 space-y-1 text-amber-900">
                    <div className="inline-flex items-center gap-1 font-semibold text-amber-800">
                      <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                      <span>文案变化提醒（请人工核对数字、书名与专名）</span>
                    </div>
                    <ul className="list-disc pl-4 space-y-0.5 text-[11px]">
                      {copyCandidate.flags.map((flag) => (
                        <li key={flag}>{flag}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                <CopyOverlapPreview
                  candidate={copyCandidate}
                  onTargetedRevise={handleTargetedRevise}
                  revising={copyLoading}
                  copyButton={copyButton}
                />
              </section>
            ) : null}

            <div className="space-y-2 rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] px-3 py-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="font-semibold text-slate-700">文PP查重</span>
                  <button
                    type="button"
                    onClick={() => setShowFlaggedInput((v) => !v)}
                    className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    {showFlaggedInput ? '收起标红降重' : '粘贴文PP标红句定向降重'}
                  </button>
                  <button
                    type="button"
                    disabled={wenppLoading || !(localProj.source_text || '').trim() || !(localProj.draft_text || localProj.source_text || '').trim()}
                    onClick={handleWenppCheck}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-500 hover:bg-slate-50 disabled:opacity-40"
                    title="可选：通过 Ego Lite 自动打开文PP检测"
                  >
                    {wenppLoading ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
                    文PP自动检测
                  </button>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {(() => {
                    if (!activeWenpp || !activeWenpp.status) return null;
                    if (activeWenpp.status === 'completed') {
                      return (
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                            wenppStale
                              ? 'border-amber-200 bg-amber-50 text-amber-800'
                              : activeWenpp.passed
                                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                                : 'border-rose-200 bg-rose-50 text-rose-700'
                          }`}
                        >
                          {wenppStale
                            ? '文PP结果已过期（稿件已改）'
                            : activeWenpp.passed
                              ? `文PP通过 · ${activeWenpp.similarity}%`
                              : `文PP未达标 · ${activeWenpp.similarity}% (需<10%)`}
                        </span>
                      );
                    }
                    return (
                      <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-800">
                        文PP：{activeWenpp.message || activeWenpp.status}
                      </span>
                    );
                  })()}
                </div>
              </div>

              {(showFlaggedInput || activeWenpp?.evidence_url || manualFlaggedText) ? (
                <div className="flex flex-col gap-2 rounded-lg border border-[#E5E9F2] bg-white p-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] font-semibold text-slate-600">
                      文PP标红重复句 / 定向降重区（可粘贴外部标红句，每行一条）
                    </span>
                    <div className="flex items-center gap-2">
                      {activeWenpp?.evidence_url ? (
                        <button
                          type="button"
                          onClick={() => setShowWenppEvidence((v) => !v)}
                          className="text-[11px] font-semibold text-indigo-600 hover:underline"
                        >
                          {showWenppEvidence ? '收起检测截图' : '查看文PP检测截图'}
                        </button>
                      ) : null}
                      <button
                        type="button"
                        disabled={copyLoading}
                        onClick={() => handleTargetedRevise(manualFlaggedText)}
                        className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                      >
                        <Sparkles className="h-3 w-3" />
                        按标红句定向降重
                      </button>
                    </div>
                  </div>
                  <textarea
                    rows={2}
                    value={manualFlaggedText}
                    onChange={(e) => setManualFlaggedText(e.target.value)}
                    placeholder="自动提取或手动粘贴文PP标红的重复句子（每行一条），点击右侧「按标红句定向降重」只重写受影响段落..."
                    className="wb-input w-full text-[11px] leading-relaxed"
                  />
                  {showWenppEvidence && activeWenpp?.evidence_url ? (
                    <img
                      src={mediaUrl(activeWenpp.evidence_url)}
                      alt="文PP检测结果截图"
                      className="max-h-72 w-auto rounded-lg border border-slate-200 object-contain"
                    />
                  ) : null}
                </div>
              ) : null}
            </div>
            </div>
            )}
          </section>
            <div className="wb-card flex flex-wrap items-center gap-3 p-3 text-xs">
              <label className="flex items-center gap-1 text-slate-600">
                相似度（%）
                <input type="number" min="0" max="100" step="0.01" className="wb-input w-20 py-1 text-xs"
                  value={similarity} onChange={(e) => setSimilarity(e.target.value)} />
              </label>
              <button type="button" className="wb-btn-secondary py-1.5 text-xs" onClick={confirmCopy}>
                <CheckCircle2 className="h-3.5 w-3.5 text-[#0D9488]" />确认当前口播稿
              </button>
              <span className="text-slate-600">{localProj.copy_review?.confirmed && localProj.draft_text === savedProject?.draft_text
                ? '口播稿已确认' : '待确认口播稿'}</span>
              {activeWenpp?.status === 'completed' && <span className="text-slate-600">{wenppStale
                ? '文PP结果已过期' : '文PP相似度 ' + activeWenpp.similarity + '%'}</span>}
              <button type="button" className="wb-btn-next ml-auto py-1.5 text-xs" onClick={async () => {
                if (await saveProject(null, true)) setStep(3);
              }}>下一步：分镜</button>
            </div>

          {/* 1:1 Equal Width Dual Columns (Maximized viewport height) */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="wb-card flex flex-col p-4 h-[calc(100vh-275px)] min-h-[460px]">
              <div className="mb-2 flex items-center justify-between gap-2">
                <span className="text-xs font-bold text-slate-700">原始文案（参考基准）</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={copyLoading || !(localProj.source_text || '').trim()}
                    onClick={handleCopyClean}
                    className="inline-flex items-center gap-1 rounded-md border border-[#DCE2EE] bg-[#F8FAFC] px-2 py-0.5 text-[11px] font-semibold text-teal-700 hover:bg-teal-50 disabled:opacity-40"
                    title="按主题逻辑分段、修正错别字和语序、清理引流残句"
                  >
                    <Wand2 className="h-3 w-3" />
                    整理对标稿
                  </button>
                  <button
                    type="button"
                    disabled={formattingParagraphs || !(localProj.source_text || '').trim()}
                    onClick={handleFormatSourceParagraphs}
                    className="inline-flex items-center gap-1 rounded-md border border-[#DCE2EE] bg-[#F8FAFC] px-2 py-0.5 text-[11px] font-semibold text-[#4338CA] hover:bg-[#EEF2FF] disabled:opacity-40"
                    title="不改写原文，使用 AI 按口播语义自动分成自然段"
                  >
                    {formattingParagraphs ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />}
                    AI 智能分段
                  </button>
                  {copyButton(localProj.source_text, '原始文案')}
                  <span className="text-[11px] text-slate-400">{(localProj.source_text || '').length} 字</span>
                </div>
              </div>
              <textarea
                value={localProj.source_text || ''}
                onChange={(e) => updateField({ source_text: e.target.value })}
                placeholder="抓取识别的原文案会显示在这里，也可以直接手动粘贴原始口播稿..."
                className="wb-input flex-1 h-full resize-none leading-relaxed"
              />
            </div>

            <div className="wb-card flex flex-col p-4 h-[calc(100vh-275px)] min-h-[460px]">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-bold text-[#0D9488]">二创工作稿（用于分镜与配音）</span>
                <div className="flex items-center gap-2">
                  {copyButton(localProj.draft_text, '二创工作稿')}
                  <span className="text-[11px] text-slate-400">{(localProj.draft_text || '').length} 字</span>
                </div>
              </div>
              <textarea
                value={localProj.draft_text || ''}
                onChange={(e) => updateField({ draft_text: e.target.value })}
                placeholder="从文案库选稿，或在这里精修项目稿…"
                className="wb-input flex-1 h-full resize-none leading-relaxed"
              />
            </div>
          </div>
        </div>
      ) : null}

      {/* ================================================================= */}
      {/* 分镜 */}
      {step === 3 ? (
        <section className="storyboard-container flex min-h-0 flex-1 flex-col gap-3 !shrink">
          <input ref={fullAudioInputRef} type="file" accept="audio/*,video/*" className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) {
                setPendingAudioFile(file);
                setAlignCalibrateModal(true);
              }
              event.target.value = '';
            }}
          />
          <input ref={singleAudioInputRef} type="file" accept="audio/*,video/mp4,.mp4,.mov,.mkv,.webm" className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) handleUploadSingleAudio(file);
              event.target.value = '';
            }}
          />
          <input ref={replaceImgRef} type="file" accept="image/*" className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) handleUploadReplaceImage(file);
              event.target.value = '';
            }}
          />
          <div className="wb-card flex shrink-0 flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" disabled={shotBusy.split || Boolean(activeTaskStatus('split', ''))} onClick={handleSplitShots} className="wb-btn-secondary py-1.5 text-xs">
                {shotBusy.split ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Scissors className="h-3.5 w-3.5" />}
                {taskButtonText(activeTaskStatus('split', '') || (shotBusy.split ? 'running' : ''),
                  shots.length ? '重新生成分镜' : '拆分分镜', shots.length ? '正在重新生成' : '正在拆分')}
              </button>
              <fieldset aria-label="拆分设置" className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
                <SegGroup size="xs" value={splitMode} onChange={setSplitMode}
                  options={[{ value: 'ai', label: 'AI 自动' }, { value: 'paragraph', label: '按段落省图' },
                    { value: 'natural', label: '按自然段' }]} />
                {splitMode === 'ai' ? [
                  ['最少镜数', minShots, setMinShots], ['最多镜数', maxShots, setMaxShots],
                ].map(([label, value, setValue]) => (
                  <label key={label} className="flex items-center gap-1">
                    {label}
                    <input type="number" min={1} max={100} value={value} placeholder="自动"
                      onChange={(event) => setValue(event.target.value)} className="wb-input w-16 py-1 text-xs" />
                  </label>
                )) : null}
              </fieldset>
              <button type="button" disabled={!shots.length || (Boolean(batchImageStatus) && batchImageStatus !== 'queued')}
                onClick={() => handleGenerateImages('batch')} className="wb-btn-primary py-1.5 text-xs">
                <Layers className="h-3.5 w-3.5" />
                {taskButtonText(batchImageStatus, BATCH_IMAGE_TITLE, '批量生图中')}
              </button>
              <button type="button" disabled={isActiveTaskStatus(audioTask?.status) || audioTask?.status === 'waiting_confirmation' || applyingAlign || alignConfirmOpen}
                onClick={() => fullAudioInputRef.current?.click()} className="wb-btn-secondary py-1.5 text-xs">
                <FileAudio className="h-3.5 w-3.5" />
                {taskButtonText(audioTask?.status, '上传配音', '录音处理中')}
              </button>
              <button type="button" disabled={!shots.length || ((isActiveTaskStatus(batchAudioTask?.status) || Boolean(activeTaskStatus('tts', 'batch'))) && (activeTaskStatus('tts', 'batch') || batchAudioTask?.status) !== 'queued')}
                onClick={handleBatchTts} className="wb-btn-secondary py-1.5 text-xs">
                <Mic className="h-3.5 w-3.5" />
                {taskButtonText(activeTaskStatus('tts', 'batch') || batchAudioTask?.status, BATCH_AUDIO_TITLE, '批量配音中')}
              </button>
              <button type="button"
                disabled={aligningShotSubtitles || resegmentingSubtitles || Boolean(subtitleBusyShotId) || !audioCount}
                onClick={() => handleAlignShotSubtitles()} className="wb-btn-secondary py-1.5 text-xs">
                {aligningShotSubtitles ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                {aligningShotSubtitles ? '正在校准字幕…' : '批量校准字幕'}
              </button>
              <button type="button" onClick={() => setCoverOpen(true)} className="wb-btn-secondary py-1.5 text-xs">
                <Wand2 className="h-3.5 w-3.5" />
                生成封面
              </button>
              <button
                type="button"
                disabled={unadoptedLoading}
                onClick={() => (unadoptedOpen ? setUnadoptedOpen(false) : loadUnadoptedMedia())}
                className={`wb-btn-secondary py-1.5 text-xs ${unadoptedOpen ? 'border-indigo-300 bg-indigo-50 text-indigo-700' : ''}`}
              >
                {unadoptedLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <History className="h-3.5 w-3.5" />}
                未采纳素材
                {unadoptedMedia?.length ? (
                  <span className="rounded-full bg-indigo-100 px-1.5 py-0 text-[10px] font-bold text-indigo-700">
                    {unadoptedMedia.length}
                  </span>
                ) : null}
              </button>
              <details className="relative">
                <summary className="wb-btn-secondary cursor-pointer list-none py-1.5 text-xs">
                  更多 <ChevronDown className="h-3.5 w-3.5" />
                </summary>
                <div className="absolute left-0 z-20 mt-1 w-56 space-y-3 rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-lg">
                  <div className="flex flex-wrap gap-2">
                    <button type="button" disabled={!shots.length || (Boolean(firstImageStatus) && firstImageStatus !== 'queued')} onClick={() => handleGenerateImages('first')} className="wb-btn-secondary py-1 text-xs">
                      {taskButtonText(firstImageStatus, '生首镜图', '首镜图处理中')}
                    </button>
                    <button type="button" disabled={!shots.length || Boolean(activeTaskStatus('prompts', ''))} onClick={handleBatchPrompts} className="wb-btn-secondary py-1 text-xs">
                      批量补提示词
                    </button>
                  </div>
                </div>
              </details>
            </div>
            <button type="button" onClick={() => setStep(4)} className="wb-btn-next py-1.5 text-xs">下一步：剪辑 →</button>
          </div>

          {pendingSplit ? (
            <div className="wb-card border-amber-200 bg-amber-50/75 p-4 text-xs space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-amber-900">
                  <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                  <span className="font-bold">
                    {pendingSplit.warning || `新分镜候选共 ${pendingSplit.count} 镜，当前分镜已保留`}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setPendingSplit(null)}
                    className="wb-btn-secondary py-1 px-2.5 text-xs"
                  >
                    忽略
                  </button>
                  <button type="button" onClick={handleApplySplit} className="wb-btn-primary py-1 px-2.5 text-xs">
                    应用新分镜 ({pendingSplit.count} 镜)
                  </button>
                </div>
              </div>
              {pendingSplit.shots?.length ? (
                <details className="rounded-lg border border-amber-200 bg-white px-3 py-2">
                  <summary className="cursor-pointer font-semibold text-slate-700 select-none">
                    展开预览逐镜文案 ({pendingSplit.shots.length} 镜)
                  </summary>
                  <ol className="mt-2 max-h-48 overflow-y-auto space-y-1.5 pl-4 list-decimal text-slate-600">
                    {pendingSplit.shots.map((shot, i) => (
                      <li key={shot.id || i} className="leading-relaxed">
                        {shot.text || shot.narration || '（空文案）'}
                        {copyButton(shot.text || shot.narration, '候选分镜文案')}
                      </li>
                    ))}
                  </ol>
                </details>
              ) : null}
            </div>
          ) : null}
          {shotTask && isActiveTaskStatus(shotTask.status) && !remoteTasks.some((task) => ['split', 'prompts'].includes(task.type)) ? (
            <p className="shrink-0 rounded bg-slate-50 px-3 py-2 text-xs text-slate-700">{shotTask.message}</p>
          ) : null}

          {(() => {
            const activeStep3Cards = [
              ...(pendingShotCard ? [['storyboard-task', shotTask]] : []),
              ...runningCards,
              ...activeCards.map((task) => [task.id, task]),
            ];
            const completedStep3Cards = finishedCards;
            if (!activeStep3Cards.length && !completedStep3Cards.length) return null;
            return (
              <div className="shrink-0 space-y-1.5">
                {activeStep3Cards.length ? (
                  <section aria-label="任务进度"
                    className="grid max-h-[min(10rem,26dvh)] grid-cols-[repeat(auto-fit,minmax(min(100%,18rem),1fr))] items-start gap-2 overflow-y-auto [overflow-wrap:anywhere]">
                    {activeStep3Cards.map(([key, task]) => (
                      <TaskProgressCard key={key} task={task} shots={shots} compact
                        action={key === 'recording' && task.status === 'waiting_confirmation' && !alignConfirmOpen ? (
                          <button type="button" onClick={() => setAlignConfirmOpen(true)} className="wb-btn-secondary mt-1 py-1 text-xs">确认分镜对齐</button>
                        ) : null} />
                    ))}
                  </section>
                ) : null}
                {completedStep3Cards.length ? (
                  <div className="space-y-1.5">
                    <button
                      type="button"
                      onClick={() => setShowFinishedTasks((v) => !v)}
                      className="inline-flex items-center gap-1 rounded-lg border border-[#DCE2EE] bg-white px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
                    >
                      <span>近期已完成任务（{completedStep3Cards.length}）</span>
                      {showFinishedTasks ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                    </button>
                    {showFinishedTasks ? (
                      <section aria-label="已完成任务"
                        className="grid max-h-[min(10rem,26dvh)] grid-cols-[repeat(auto-fit,minmax(min(100%,16rem),1fr))] items-start gap-2 overflow-y-auto [overflow-wrap:anywhere]">
                        {completedStep3Cards.map(([key, task]) => (
                          <TaskProgressCard key={key} task={task} shots={shots} compact />
                        ))}
                      </section>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })()}

          {!activeShot ? (
            <div className="wb-card py-16 text-center text-sm text-slate-500">
              先拆分文案，或上传整段配音来建立分镜。
            </div>
          ) : (
            <div className="storyboard-workspace">
              <section aria-label="镜头列表" className="wb-card flex min-w-0 flex-col overflow-hidden">
                <div className="grid shrink-0 grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-600">
                  <h2 className="text-sm font-bold text-slate-800">镜头列表</h2>
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <span>{shots.length} 镜</span>
                    {shots.some((s) => Array.isArray(s.subtitles) && s.subtitles.length > 0) ? (
                      <button
                        type="button"
                        onClick={toggleAllShotSubtitles}
                        className="inline-flex items-center gap-1 rounded-full border border-[#DCE2EE] bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:border-[#0D9488] hover:text-[#0D9488]"
                      >
                        {shots.filter((s) => Array.isArray(s.subtitles) && s.subtitles.length > 0).every((s) => expandedSubtitleShots[s.id])
                          ? '收起字幕列表'
                          : '查看字幕列表'}
                      </button>
                    ) : null}
                    {localProj?.long_shot_warnings?.length ? (
                      <button
                        type="button"
                        onClick={() => setLongShotExpanded((v) => !v)}
                        title={`长镜头提醒：第 ${localProj.long_shot_warnings.map((w) => `${w.shot_index}（${w.char_count}字/${w.duration_seconds}s）`).join('、')} 镜建议适当拆分或留意画面停留过长`}
                        className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 hover:bg-amber-100"
                      >
                        <AlertTriangle className="h-3 w-3 text-amber-600" />
                        {localProj.long_shot_warnings.length} 镜偏长
                      </button>
                    ) : null}
                  </div>
                  <span className="pr-1">配音</span>
                </div>
                {longShotExpanded && localProj?.long_shot_warnings?.length ? (
                  <div className="shrink-0 border-b border-amber-200 bg-amber-50/80 px-3 py-2 text-[11px] text-amber-900">
                    第 {localProj.long_shot_warnings.map((w) => `${w.shot_index}（${w.char_count}字/${w.duration_seconds}s）`).join('、')} 镜建议适当拆分或留意画面停留过长。
                  </div>
                ) : null}
                <div aria-label="镜头内容" className="storyboard-shot-scroll divide-y divide-slate-100 overflow-y-auto">
                  {shots.map((shot, index) => {
                    const selected = shot.id === activeShot.id;
                    const image = shot.image_url || shot.image_path;
                    const task = imageStatus(shot.id);
                    const stale = localProj.stale_materials?.[shot.id] || [];
                    const shotCues = Array.isArray(shot.subtitles) ? shot.subtitles : [];
                    const subsOpen = Boolean(expandedSubtitleShots[shot.id]);
                    return (
                      <div key={shot.id} className={`px-2 py-2.5 sm:px-3 ${selected ? 'bg-indigo-50' : 'hover:bg-slate-50'}`}>
                        <div className="flex gap-2 sm:gap-3">
                          <button type="button" aria-pressed={selected} aria-label={`选择第 ${index + 1} 镜`}
                            aria-keyshortcuts="ArrowUp ArrowDown"
                            ref={(button) => {
                              if (button) shotButtonsRef.current.set(shot.id, button);
                              else shotButtonsRef.current.delete(shot.id);
                            }}
                            onClick={() => {
                              setActiveShotIdx(index);
                              shotEditorRef.current?.scrollTo({ top: 0 });
                            }}
                            onKeyDown={(event) => {
                              if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
                              if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
                              event.preventDefault();
                              const nextIndex = index + (event.key === 'ArrowUp' ? -1 : 1);
                              const nextShot = shots[nextIndex];
                              if (!nextShot) return;
                              setActiveShotIdx(nextIndex);
                              shotEditorRef.current?.scrollTo({ top: 0 });
                              shotButtonsRef.current.get(nextShot.id)?.focus();
                            }}
                            className="flex min-w-0 flex-1 items-start gap-2 rounded text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-600 sm:gap-3">
                            <div className="grid h-12 w-10 shrink-0 place-items-center overflow-hidden rounded border border-slate-200 bg-slate-100 text-slate-400 sm:w-14">
                              {image ? <img src={mediaUrl(image)} alt="" loading="lazy" className="h-full w-full object-cover" /> : <ImageIcon className="h-4 w-4" />}
                            </div>
                            <div className="min-w-0 flex-1">
                              <div className="mb-1 flex flex-wrap items-center gap-x-2 text-xs">
                                <span className="font-bold text-slate-800">第 {index + 1} 镜</span>
                                {task ? <span className="text-indigo-700">{taskButtonText(task, '正在提交…', '生图中')}</span>
                                  : stale.includes('image') ? <span className="text-amber-700">图片待确认</span> : null}
                              </div>
                              <p className="line-clamp-3 break-words text-sm leading-5 text-slate-700">{shot.narration || '暂无旁白'}</p>
                            </div>
                          </button>
                          <div className="flex min-w-[4.5rem] shrink-0 flex-col items-end gap-1 sm:min-w-[6rem]">
                            <span className={`text-xs ${stale.includes('audio') ? 'text-amber-700' : 'text-slate-600'}`}>
                              {audioMatchLabel(shot, stale.includes('audio'))}
                            </span>
                            <div className="flex flex-wrap justify-end gap-1">
                              <button type="button" disabled={!shot.audio_path && !shot.audio_url} onClick={() => handleTogglePlayShot(shot)}
                                aria-label={`${playingShotId === shot.id && isAudioPlaying ? '暂停' : '试听'}第 ${index + 1} 镜`}
                                className="wb-btn-secondary gap-1 px-2 py-1 text-xs">
                                {playingShotId === shot.id && isAudioPlaying ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
                                {playingShotId === shot.id && isAudioPlaying ? '暂停' : '试听'}
                              </button>
                              <button
                                type="button"
                                onClick={() => toggleShotSubtitles(shot.id)}
                                aria-expanded={subsOpen}
                                className={`wb-btn-secondary px-2 py-1 text-xs ${subsOpen ? 'border-[#0D9488] bg-teal-50 text-[#0F766E]' : ''}`}
                              >
                                字幕 ({shotCues.length})
                              </button>
                            </div>
                          </div>
                        </div>
                        {subsOpen ? (
                          <div className="mt-2">
                            <ShotSubtitlePanel
                              compact
                              shot={shot}
                              shotIndex={index}
                              maxChars={Number(localProj.subtitle_max_chars || 9)}
                              busy={subtitleBusyShotId === shot.id || aligningShotSubtitles}
                              aligning={aligningShotSubtitles}
                              onAlignShot={handleAlignShotSubtitles}
                              onDirtyChange={handleSubtitleDirtyChange}
                              onSaveSubtitles={handleSaveShotSubtitles}
                              onResegmentShot={handleResegmentSingleShot}
                              onOptimizeShot={handleOptimizeShotSubtitles}
                            />
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </section>

              <section className="wb-card flex min-w-0 flex-col overflow-hidden" aria-label="当前镜头">
                <header className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-100 px-3 py-2">
                  <h2 className="text-sm font-bold text-slate-800">第 {activeShotIdx + 1} 镜</h2>
                  <button type="button" disabled={shotBusy.saveOne} onClick={handleSaveSingleShot} className="wb-btn-secondary py-1 text-xs">
                    <Save className="h-3.5 w-3.5" /> 保存本镜
                  </button>
                </header>
                <div className="shrink-0 space-y-2 border-b border-slate-200 bg-slate-50 px-3 py-2.5">
                  <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs">
                    <h3 className="font-bold text-slate-800">本镜配音</h3>
                    <span className={activeStale.includes('audio') ? 'text-amber-700' : 'text-slate-600'}>{audioMatchLabel(activeShot, activeStale.includes('audio'))}</span>
                    {activeShot.audio_path && activeShot.duration ? <span className="text-slate-600">{Number(activeShot.duration).toFixed(1)} 秒</span> : null}
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button type="button" disabled={!activeShot.audio_path && !activeShot.audio_url} onClick={() => handleTogglePlayShot(activeShot)} className="wb-btn-secondary py-1 text-xs">
                      {playingShotId === activeShot.id && isAudioPlaying ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                      {playingShotId === activeShot.id && isAudioPlaying ? '暂停' : '试听'}
                    </button>
                    <button type="button" disabled={Boolean((audioBusyByShot[activeShot.id] || activeTaskStatus('tts', activeShot.id) || activeTaskStatus('audio_import', activeShot.id)) && activeTaskStatus('tts', activeShot.id) !== 'queued')}
                      onClick={() => handleSingleShotTts(activeShot)} className="wb-btn-secondary py-1 text-xs">
                      <Volume2 className="h-3.5 w-3.5" /> {taskButtonText(activeTaskStatus('tts', activeShot.id) || trackedTasks[`tts:${activeShot.id}`]?.status, 'AI 配音', '正在配音')}
                    </button>
                    <button type="button" disabled={Boolean(audioBusyByShot[activeShot.id] || activeTaskStatus('tts', activeShot.id) || activeTaskStatus('audio_import', activeShot.id))}
                      onClick={() => openShotAudio(activeShot)} className="wb-btn-secondary py-1 text-xs">
                      <Upload className="h-3.5 w-3.5" /> {taskButtonText(activeTaskStatus('audio_import', activeShot.id) || trackedTasks[`import:${activeShot.id}`]?.status, '导入音频', '正在导入')}
                    </button>
                    {activeStale.includes('audio') ? (
                      <button type="button" onClick={() => acceptMaterial(activeShot.id, 'audio')} className="wb-btn-secondary py-1 text-xs text-amber-800">沿用配音</button>
                    ) : null}
                  </div>
                  <audio ref={audioPlayerRef} hidden={playingShotIndex < 0} controls preload="none"
                    aria-label={`第 ${playingShotIndex + 1} 镜音频播放器`}
                    onTimeUpdate={(event) => setShotAudioTimeUs(Math.round(event.currentTarget.currentTime * 1e6))}
                    onPlay={() => setIsAudioPlaying(true)} onPause={() => setIsAudioPlaying(false)}
                    onEnded={() => setIsAudioPlaying(false)} onError={() => setIsAudioPlaying(false)}
                    className="h-8 w-full" />
                  {playingShotIndex >= 0 ? (
                    <div role="region" aria-label={`第 ${playingShotIndex + 1} 镜字幕预览`}
                      className="min-h-5 break-words text-center text-xs leading-5 text-slate-800">
                      {playingSubtitle?.text}
                    </div>
                  ) : null}
                </div>
                <div ref={shotEditorRef} className="storyboard-editor-scroll space-y-3 px-3 py-3">
                  <div>
                    <div className="mb-1.5 flex items-baseline justify-between text-xs">
                      <h3 className="font-semibold text-slate-700">画面预览</h3>
                      <span className="text-slate-500">{localProj.aspect_ratio || '9:16'}</span>
                    </div>
                    <div className="grid min-h-36 place-items-center overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
                      {activeShot.image_url || activeShot.image_path ? (
                        <img src={mediaUrl(activeShot.image_url || activeShot.image_path)}
                          alt="分镜预览" className="block max-h-[clamp(9rem,calc(100dvh-39rem),30rem)] max-w-full object-contain" />
                      ) : (
                        <span className="flex items-center gap-2 px-2 text-xs text-slate-500">
                          <ImageIcon className="h-4 w-4" /> 暂无画面
                        </span>
                      )}
                    </div>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      <button type="button" disabled={Boolean(activeShotImageStatus) && activeShotImageStatus !== 'queued'}
                        onClick={() => handleGenerateImages('single')} className="wb-btn-primary py-1 text-xs">
                        {activeShotImageStatus ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
                        {taskButtonText(activeShotImageStatus, '生成本镜图', '生成中')}
                      </button>
                      <button type="button" disabled={shotBusy.uploadImg} onClick={() => replaceImgRef.current?.click()} className="wb-btn-secondary py-1 text-xs">替换图</button>
                      <button type="button" onClick={() => setHistoryOpen(true)} className="wb-btn-secondary py-1 text-xs">历史图片</button>
                      {activeStale.includes('image') ? (
                        <button type="button" onClick={() => acceptMaterial(activeShot.id, 'image')} className="wb-btn-secondary py-1 text-xs text-amber-800">沿用图片</button>
                      ) : null}
                    </div>
                  </div>
                  <div>
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <label htmlFor="shot-narration" className="text-xs font-semibold text-slate-700">旁白口播</label>
                      {copyButton(activeShot.narration, '本镜旁白')}
                    </div>
                    <textarea id="shot-narration" ref={narrationRef} rows={6} value={activeShot.narration || ''}
                      onChange={(event) => updateActiveShot({ narration: event.target.value })}
                      className="wb-input min-h-[140px] resize-y text-sm leading-relaxed" />
                  </div>
                  <details key={activeShot.id} open className="rounded-lg border border-slate-200 px-2.5 py-2">
                    <summary className="cursor-pointer text-xs font-semibold text-slate-700">绘图提示词</summary>
                    <textarea aria-label="绘图提示词" rows={4} value={activeShot.image_prompt ?? activeShot.prompt ?? ''}
                      onChange={(event) => updateActiveShot({ image_prompt: event.target.value, prompt: event.target.value })}
                      className="wb-input mt-2 resize-y text-xs leading-relaxed" />
                    <button type="button" disabled={shotBusy.onePrompt} onClick={handleSingleShotPrompt} className="wb-btn-secondary mt-1.5 py-1 text-xs">
                      {shotBusy.onePrompt ? '正在生成…' : '生成提示词'}
                    </button>
                    <span className="ml-2">{copyButton(activeShot.image_prompt ?? activeShot.prompt, '绘图提示词')}</span>
                  </details>
                </div>
              </section>
            </div>
          )}
        </section>
      ) : null}

      {/* STEP 5: 剪辑 (左侧分类小卡片平铺 + 右侧超大实时预览 · 100%沿用原版配置) */}
      {/* ================================================================= */}
      {step === 4 ? (() => {
        const jyPresets = settings?.jianying_presets || [];
        const { subtitleFonts, animationOptions: animOptions, motionOptions, textIntros, textOutros, textLoops } = jianyingOptions(settings);
        const curDyn = localProj.dynamics_template || { animation: ['缩放'], motion: [], strength: 1.0 };
        const curAnims = Array.isArray(curDyn.animation) ? curDyn.animation : [];
        const curMotions = Array.isArray(curDyn.motion) ? curDyn.motion : [];
        const dynMode = curMotions.length ? 'motion' : curAnims.length ? 'animation' : 'none';
        const dynStrength = Number(curDyn.strength ?? 1.0);
        return (
        <div className="space-y-3">
          {/* 剪映完整方案管理条（含运镜、特效/滤镜/转场、动画、字幕、配乐等全部配置） */}
          <div className="wb-card px-3.5 py-2.5 space-y-2 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-bold text-slate-800 mr-1">剪辑预设方案：</span>
                {jyPresets.map((preset) => {
                  const isSelected = activePresetId === preset.id;
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => applyJianyingPreset(preset)}
                      className={`rounded-lg border px-2.5 py-1 text-[11px] transition ${
                        isSelected
                          ? 'border-[#6366F1] bg-[#EEF2FF] font-semibold text-[#4338CA]'
                          : 'border-[#CBD5E1] bg-[#EEF2F7] font-medium text-slate-800 hover:border-[#94A3B8] hover:bg-[#E2E8F0]'
                      }`}
                    >
                      {preset.name}
                    </button>
                  );
                })}
              </div>
              <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                {activePresetId ? (
                  <>
                    <button
                      type="button"
                      disabled={savingPreset}
                      onClick={() => {
                        const cur = jyPresets.find((p) => p.id === activePresetId);
                        setPresetNameInput(cur?.name || '');
                        setPresetEditorMode((m) => (m === 'update' ? '' : 'update'));
                      }}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      更新当前方案
                    </button>
                    <button
                      type="button"
                      disabled={savingPreset}
                      onClick={handleDeleteJianyingPreset}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px] border-rose-200 text-rose-600 hover:bg-rose-50"
                    >
                      <Trash2 className="h-3 w-3" />
                      删除当前方案
                    </button>
                  </>
                ) : null}
                <button
                  type="button"
                  disabled={savingPreset}
                  onClick={() => {
                    setPresetNameInput('');
                    setPresetEditorMode((m) => (m === 'new' ? '' : 'new'));
                  }}
                  className="wb-btn-secondary py-1 px-2.5 text-[11px] border-[#0D9488]/40 text-[#0F766E]"
                >
                  + 保存为新方案
                </button>
              </div>
            </div>
            {presetEditorMode ? (
              <div className="flex flex-wrap items-center gap-2 border-t border-[#EEF1F7] pt-2">
                <span className="text-[11px] font-medium text-slate-600">
                  {presetEditorMode === 'update' ? '方案名称（可直接改名并覆盖当前配置）：' : '新方案名称（将保存当前运镜、特效/滤镜/转场、字幕、配乐等全套设置）：'}
                </span>
                <input
                  type="text"
                  value={presetNameInput}
                  onChange={(e) => setPresetNameInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') handleSaveJianyingPreset(presetEditorMode);
                    if (e.key === 'Escape') setPresetEditorMode('');
                  }}
                  placeholder="例如：人物故事-俪金黑+云雾"
                  className="wb-input w-64 py-1 px-2.5 text-xs"
                  autoFocus
                />
                <button
                  type="button"
                  disabled={savingPreset}
                  onClick={() => handleSaveJianyingPreset(presetEditorMode)}
                  className="wb-btn-primary py-1 px-3 text-xs"
                >
                  {savingPreset ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                  {presetEditorMode === 'update' ? '确认更新' : '确认保存'}
                </button>
                <button
                  type="button"
                  onClick={() => setPresetEditorMode('')}
                  className="wb-btn-secondary py-1 px-2.5 text-xs"
                >
                  取消
                </button>
              </div>
            ) : null}
          </div>

        <div className={!isLandscape ? 'grid grid-cols-1 gap-4 lg:grid-cols-12 items-start' : 'space-y-4'}>
          {/* Left: Stacked Compact Cards (No Tab Switching Required) */}
          <div className={`space-y-3 ${!isLandscape ? 'lg:col-span-5' : 'grid grid-cols-1 gap-3 md:grid-cols-2'}`}>
            {/* Card 1: 画面动态（默认 1 行，点击展开） */}
            <div className="wb-card p-3 space-y-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 font-bold text-slate-800">
                  <Film className="h-3.5 w-3.5 text-[#0D9488]" />
                  <span>画面动态</span>
                  <span className="font-normal text-[11px] text-slate-500">
                    ({dynMode === 'none'
                      ? '静止'
                      : dynMode === 'motion'
                      ? `${curMotions.map((m) => motionOptions.find((o) => o.value === m)?.label || m).join(' / ') || '未选'} · ${dynStrength.toFixed(1)}×`
                      : curAnims.join(' / ') || '缩放'})
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <SegGroup
                    size="xs"
                    value={dynMode}
                    onChange={(mode) => {
                      if (mode === 'none') {
                        updateField({ dynamics_template: { animation: [], motion: [], strength: dynStrength } });
                      } else if (mode === 'motion') {
                        updateField({
                          dynamics_template: {
                            animation: [],
                            motion: curMotions.length ? curMotions : ['zoom_in'],
                            strength: dynStrength,
                          },
                        });
                      } else {
                        updateField({
                          dynamics_template: {
                            animation: curAnims.length ? curAnims : ['缩放'],
                            motion: [],
                            strength: dynStrength,
                          },
                        });
                      }
                    }}
                    options={[
                      { value: 'animation', label: '剪映动画' },
                      { value: 'motion', label: '关键帧运镜' },
                      { value: 'none', label: '静止' },
                    ]}
                  />
                  <button
                    type="button"
                    onClick={() => setDynamicsExpanded((v) => !v)}
                    className="wb-btn-secondary py-1 px-2 text-[11px]"
                  >
                    {dynamicsExpanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                    {dynamicsExpanded ? '收起' : '展开'}
                  </button>
                </div>
              </div>
              {dynamicsExpanded ? (
                <div className="border-t border-[#EEF1F7] pt-2 space-y-2">
                  {dynMode === 'animation' ? (
                    <div className="flex flex-wrap gap-1.5">
                      {animOptions.map((opt) => {
                        const active = curAnims.includes(opt.value);
                        return (
                          <button
                            key={opt.value}
                            type="button"
                            onClick={() => {
                              const next = active
                                ? curAnims.filter((a) => a !== opt.value)
                                : [...curAnims, opt.value];
                              updateField({
                                dynamics_template: {
                                  animation: next.length ? next : [opt.value],
                                  motion: [],
                                  strength: dynStrength,
                                },
                              });
                            }}
                            className={`rounded-lg border px-2 py-1 text-[11px] transition ${
                              active
                                ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold'
                                : 'bg-white border-[#DCE2EE] text-slate-600 hover:bg-slate-50'
                            }`}
                          >
                            {opt.label}
                          </button>
                        );
                      })}
                    </div>
                  ) : null}
                  {dynMode === 'motion' ? (
                    <div className="space-y-2">
                      <div className="flex flex-wrap gap-1.5">
                        {motionOptions.map((opt) => {
                          const active = curMotions.includes(opt.value);
                          return (
                            <button
                              key={opt.value}
                              type="button"
                              onClick={() => {
                                const next = active
                                  ? curMotions.filter((m) => m !== opt.value)
                                  : [...curMotions, opt.value];
                                updateField({
                                  dynamics_template: {
                                    animation: [],
                                    motion: next.length ? next : [opt.value],
                                    strength: dynStrength,
                                  },
                                });
                              }}
                              className={`rounded-lg border px-2.5 py-1 text-[11px] transition ${
                                active
                                  ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold'
                                  : 'bg-white border-[#DCE2EE] text-slate-600 hover:bg-slate-50'
                              }`}
                            >
                              {opt.label}
                            </button>
                          );
                        })}
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-slate-600 shrink-0">运镜强度 ({dynStrength.toFixed(1)}×)</span>
                        <input
                          type="range"
                          min={0.5}
                          max={2.0}
                          step={0.1}
                          value={dynStrength}
                          onChange={(e) =>
                            updateField({
                              dynamics_template: {
                                animation: [],
                                motion: curMotions,
                                strength: parseFloat(e.target.value) || 1.0,
                              },
                            })
                          }
                          className="w-full accent-[#0D9488]"
                        />
                      </div>
                    </div>
                  ) : null}
                  {dynMode === 'none' ? (
                    <p className="text-[11px] text-slate-400">当前为静止画面，导出草稿不添加镜头动态。</p>
                  ) : null}
                </div>
              ) : null}
            </div>

            {/* 画面特效、滤镜、转场与组合动画 */}
            {(settings?.jianying_assets?.effect?.length ||
              settings?.jianying_assets?.filter?.length ||
              settings?.jianying_assets?.transition?.length ||
              settings?.jianying_assets?.animation?.length) ? (
              <div className="wb-card p-3 space-y-1.5 text-xs">
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {[
                    ['effect', '画面特效（可叠加）'],
                    ['filter', '画面滤镜'],
                    ['transition', '镜头转场'],
                    ['animation', '组合动画（会覆盖基础动态）'],
                  ]
                    .filter(([key]) => (settings.jianying_assets[key] || []).length > 0)
                    .map(([key, label]) => (
                      <label key={key} className="grid gap-1 text-[11px] font-semibold text-slate-600">
                        {label}
                        <select className="wb-select py-1.5 text-xs font-normal" value={localProj.visual_assets?.[key] || ''}
                          onChange={(event) => updateField({ visual_assets: { ...localProj.visual_assets, [key]: event.target.value } })}>
                          <option value="">不添加</option>
                          {(settings.jianying_assets[key] || []).map((asset) => <option key={asset.value} value={asset.value}>{asset.label}</option>)}
                        </select>
                      </label>
                    ))}
                </div>
              </div>
            ) : null}

            {/* Card 3: 标题候选、人物名称与顶部标题/免责声明 */}
            <div className="wb-card p-3 space-y-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <button type="button" className="wb-btn-secondary py-1 px-2.5 text-xs"
                    disabled={titleLoading || !videoTitleText} onClick={generateVideoTitles}>
                    {titleLoading ? '正在处理…' : '生成视频标题候选'}
                  </button>
                  {videoTitlesStale ? (
                    <button type="button" className="wb-btn-secondary py-1 px-2 text-xs"
                      disabled={titleLoading || !videoTitleText} onClick={() => applyVideoTitles(true)}>
                      确认沿用
                    </button>
                  ) : null}
                </div>
                <div className="flex items-center gap-1.5">
                  <label className="inline-flex items-center gap-1 font-semibold text-slate-700 cursor-pointer shrink-0">
                    <input
                      type="checkbox"
                      checked={Boolean(localProj.person_name_enabled ?? localProj.show_person_name ?? true)}
                      onChange={(e) =>
                        updateField({ person_name_enabled: e.target.checked, show_person_name: e.target.checked })
                      }
                      className="rounded border-slate-300 text-[#0D9488]"
                    />
                    <span className="text-[11px]">人物名</span>
                  </label>
                  <input
                    type="text"
                    value={localProj.person_name || ''}
                    onChange={(e) => updateField({ person_name: e.target.value })}
                    placeholder="如：余华"
                    className="wb-input w-28 py-1 px-2 text-xs"
                  />
                  {copyButton(localProj.person_name, '画面人物名称')}
                </div>
              </div>
              {videoTitlesStale ? (
                <p role="status" className="rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900">
                  当前标题尚未按这版口播稿确认，请生成候选或确认沿用。
                </p>
              ) : null}
              {titleCandidate?.projectId === localProj.id ? (
                <div className="grid grid-cols-1 gap-2 rounded-lg border border-teal-200 bg-teal-50 p-2.5 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-start justify-between gap-2">
                      <p className="whitespace-pre-wrap break-words font-medium text-slate-800">{titleCandidate.hook_title}</p>
                      {copyButton(titleCandidate.hook_title, '视频标题候选')}
                    </div>
                    <div className="flex items-center gap-2 text-[11px] text-slate-600">
                      <span>人物：{titleCandidate.person_name || '留空'}</span>
                      {copyButton(titleCandidate.person_name, '人物名称候选')}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5 shrink-0">
                    <button type="button" className="wb-btn-primary py-1 px-2.5 text-xs"
                      disabled={titleLoading} onClick={() => applyVideoTitles(false)}>采用</button>
                    <button type="button" className="wb-btn-secondary py-1 px-2 text-xs"
                      disabled={titleLoading} onClick={() => setTitleCandidate(null)}>关闭</button>
                  </div>
                </div>
              ) : null}

              <div className="grid grid-cols-1 gap-2.5 border-t border-[#EEF1F7] pt-2.5 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <label className="inline-flex items-center gap-1.5 font-semibold text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(localProj.hook_title_enabled ?? true)}
                        onChange={(e) => updateField({ hook_title_enabled: e.target.checked })}
                        className="rounded border-slate-300 text-[#0D9488]"
                      />
                      <span>顶部标题</span>
                    </label>
                    {copyButton(localProj.hook_title, '顶部标题')}
                  </div>
                  <textarea
                    rows={3}
                    value={localProj.hook_title || ''}
                    onChange={(e) => updateField({ hook_title: e.target.value })}
                    placeholder="输入顶部大标题（支持回车换行）..."
                    className="wb-input py-1.5 text-xs resize-none"
                  />
                </div>
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <label className="inline-flex items-center gap-1.5 font-semibold text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(localProj.disclaimer_enabled ?? localProj.show_disclaimer ?? true)}
                        onChange={(e) =>
                          updateField({ disclaimer_enabled: e.target.checked, show_disclaimer: e.target.checked })
                        }
                        className="rounded border-slate-300 text-[#0D9488]"
                      />
                      <span>免责声明</span>
                    </label>
                    {copyButton(localProj.disclaimer_text || '图片由AI生成与网络下载\n科普视频，无不良引导', '免责声明')}
                  </div>
                  <textarea
                    rows={2}
                    value={localProj.disclaimer_text || '图片由AI生成与网络下载\n科普视频，无不良引导'}
                    onChange={(e) => updateField({ disclaimer_text: e.target.value })}
                    placeholder="输入底部免责声明（支持换行）..."
                    className="wb-input py-1.5 text-xs resize-none"
                  />
                  <label className="flex items-center gap-2 text-[11px] font-medium text-slate-600">
                    <span className="shrink-0">不透明度 {Math.round((localProj.disclaimer_opacity ?? 0.26) * 100)}%</span>
                    <input type="range" min="0" max="100" step="1" aria-label="免责声明不透明度"
                      className="w-full accent-indigo-600" value={Math.round((localProj.disclaimer_opacity ?? 0.26) * 100)}
                      disabled={!localProj.disclaimer_enabled}
                      onChange={(event) => updateField({ disclaimer_opacity: Number(event.target.value) / 100 })} />
                  </label>
                </div>
              </div>
            </div>

            {/* Card 4: 背景音乐（沿用原版 bgm_mode） */}
            <div className="wb-card p-3.5 space-y-2.5 text-xs">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 font-bold text-slate-800">
                  <Music className="h-3.5 w-3.5 text-[#0D9488]" />
                  <span>背景音乐（原版配置）</span>
                </div>
                <span className="text-[11px] text-slate-400">
                  {localProj.bgm_mode === 'none'
                    ? '当前不输出配乐'
                    : localProj.bgm_mode === 'custom'
                    ? '自定义配乐'
                    : '内置参考配乐'}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2.5">
                <div className="col-span-3 space-y-2">
                  <SegGroup
                    size="xs"
                    value={localProj.bgm_mode || 'auto_reference'}
                    onChange={(v) => updateField({ bgm_mode: v })}
                    options={[
                      { value: 'auto_reference', label: '自动参考配乐（默认）' },
                      ...(localProj.bgm ? [{ value: 'custom', label: '项目已有配乐' }] : []),
                      { value: 'none', label: '不加背景音乐' },
                    ]}
                  />
                  {localProj.bgm_mode === 'none' ? (
                    <div className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px] text-slate-500">
                      已停用背景音乐，导出草稿将不包含 BGM 轨。{localProj.bgm ? '原自定义配乐路径已保留，切回即可继续使用。' : ''}
                    </div>
                  ) : null}
                  {localProj.bgm_mode === 'custom' && localProj.bgm ? (
                    <ol className="space-y-2">
                      {(localProj.bgm_playlist?.length ? localProj.bgm_playlist : [localProj.bgm]).map((path, index, tracks) => (
                        <li key={path} className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 p-2">
                          <span className="min-w-0 flex-1 truncate" title={path}>{index + 1}. {sharedTracks.find((track) => track.path === path)?.name || path.split(/[\\/]/).pop()}</span>
                          <audio aria-label={'试听配乐 ' + (index + 1)} controls preload="none" src={mediaUrl(path)} className="h-8 w-40" />
                          {sharedTracks.find((track) => track.path === path) ? (
                            <button type="button" className="wb-btn-secondary py-1 text-xs"
                              onClick={() => renameCachedTrack(sharedTracks.find((track) => track.path === path))}>改名</button>
                          ) : null}
                          {tracks.length > 1 ? (
                            <button type="button" className="wb-btn-secondary py-1 text-xs"
                              onClick={() => selectBgm(tracks.filter((_, i) => i !== index))}>移除</button>
                          ) : null}
                        </li>
                      ))}
                    </ol>
                  ) : null}
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <label className="flex cursor-pointer items-center justify-center gap-1.5 rounded-lg border border-dashed border-[#CBD5E1] bg-white px-2.5 py-2 text-xs font-medium text-slate-600 transition hover:border-[#0D9488] hover:text-[#0D9488]">
                      {uploadingBgm ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                      <span>{uploadingBgm ? '上传校验中...' : '上传自定义配乐'}</span>
                      <input
                        className="hidden"
                        type="file"
                        accept="audio/*,.m4a,.flac"
                        disabled={uploadingBgm}
                        onChange={handleBgmUpload}
                      />
                    </label>
                    {localProj.bgm_options?.length || sharedTracks.length ? (
                      <div className="space-y-1">
                        {sharedTracks.length ? (
                          <input aria-label="搜索配乐" className="wb-input py-1 text-xs" placeholder="搜索素材库配乐"
                            value={musicSearch} onChange={(event) => setMusicSearch(event.target.value)} />
                        ) : null}
                        <select aria-label="添加配乐" className="wb-select py-1.5 text-xs" value=""
                          onChange={(event) => {
                            const path = event.target.value;
                            const current = localProj.bgm_mode === 'custom' && localProj.bgm
                              ? (localProj.bgm_playlist?.length ? localProj.bgm_playlist : [localProj.bgm]) : [];
                            if (path && !current.includes(path)) selectBgm([...current, path]);
                          }}>
                          <option value="">添加配乐（按添加顺序播放）</option>
                          {[...(localProj.bgm_options || []), ...sharedTracks]
                            .filter((track) => track.name.toLowerCase().includes(musicSearch.trim().toLowerCase()))
                            .map((track) => <option key={track.path} value={track.path}>{track.name}</option>)}
                        </select>
                      </div>
                    ) : null}
                  </div>
                </div>
                <div className={`col-span-2 ${localProj.bgm_mode === 'none' ? 'opacity-45 pointer-events-none' : ''}`}>
                  <label className="mb-1 block text-slate-600">配乐增益 ({localProj.bgm_volume ?? 3}×)</label>
                  <input
                    type="range"
                    min={0.5}
                    max={30}
                    step={0.5}
                    disabled={localProj.bgm_mode === 'none'}
                    value={Number(localProj.bgm_volume ?? 3)}
                    onChange={(e) => updateField({ bgm_volume: parseFloat(e.target.value) })}
                    className="w-full accent-[#0D9488]"
                  />
                </div>
                <div className={localProj.bgm_mode === 'none' ? 'opacity-45 pointer-events-none' : ''}>
                  <label className="mb-1 block text-slate-600">结尾淡出（秒）</label>
                  <input
                    type="number"
                    step={0.5}
                    min={0}
                    max={10}
                    disabled={localProj.bgm_mode === 'none'}
                    value={localProj.bgm_fade ?? 2}
                    onChange={(e) => updateField({ bgm_fade: parseFloat(e.target.value) || 0 })}
                    className="wb-input py-1 text-xs"
                  />
                </div>
              </div>
            </div>

            {/* Card 5: 导出剪映草稿（紧凑横向卡片） */}
            <div className="wb-card p-3 space-y-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-bold text-slate-800">导出剪映草稿</span>
                  <span className="text-[11px] text-slate-500">{shots.length} 镜 · {localProj.aspect_ratio || '9:16'}</span>
                </div>
                <div className="flex min-w-0 flex-1 items-center gap-1.5 sm:max-w-sm">
                  <input
                    aria-label="本次草稿目录"
                    className="wb-input min-w-0 flex-1 py-1 px-2 font-mono text-[11px]"
                    value={exportFolder}
                    onChange={(e) => setExportFolder(e.target.value)}
                    placeholder="留空写入系统默认剪映草稿目录"
                  />
                  <button
                    type="button"
                    disabled={pickingExportFolder}
                    onClick={handlePickExportFolder}
                    className="wb-btn-secondary shrink-0 py-1 px-2 text-[11px]"
                    title="选择本地目标文件夹"
                  >
                    {pickingExportFolder ? <Loader2 className="h-3 w-3 animate-spin" /> : <FolderOpen className="h-3 w-3 text-[#0D9488]" />}
                    选择目录
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <label className="flex items-start gap-2 rounded-lg border border-[#E5E9F2] bg-[#F8FAFC] px-2.5 py-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={overwriteExisting}
                    onChange={(e) => setOverwriteExisting(e.target.checked)}
                    className="mt-0.5 rounded border-slate-300 text-[#0D9488] focus:ring-[#0D9488]"
                  />
                  <span className="leading-snug text-slate-700">
                    <span className="font-semibold">覆盖上次草稿（推荐）</span>
                    <span className="block text-[11px] text-slate-500">
                      {overwriteExisting ? '直接替换上次同目录草稿' : '每次新建带时间戳目录'}
                    </span>
                  </span>
                </label>
                {localProj.cover_image ? (
                  <label className="flex items-start gap-2 rounded-lg border border-[#E5E9F2] bg-[#F8FAFC] px-2.5 py-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={!!localProj.cover_first_frame}
                      onChange={(event) => selectCover({ first_frame: event.target.checked })}
                      className="mt-0.5 rounded border-slate-300 text-[#0D9488] focus:ring-[#0D9488]"
                    />
                    <span className="leading-snug text-slate-700">
                      <span className="font-semibold">已选封面作草稿首帧</span>
                      <span className="block text-[11px] text-slate-500">仅替换开头一帧，不影响音频</span>
                    </span>
                  </label>
                ) : null}
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-[auto_minmax(0,1fr)] items-stretch">
                <button
                  type="button"
                  disabled={exporting}
                  onClick={handleExportJianying}
                  className="wb-btn-primary px-4 py-2"
                >
                  {exporting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
                  一键生成剪映草稿
                </button>
                {latestExport || fallbackExportPath ? (
                  <div
                    className={`min-w-0 rounded-lg border px-2.5 py-1.5 text-[11px] flex flex-col justify-center ${
                      latestExport?.exists === false
                        ? 'border-rose-200 bg-rose-50 text-rose-800'
                        : latestExport?.stale
                        ? 'border-amber-200 bg-amber-50 text-amber-900'
                        : 'border-teal-200 bg-teal-50 text-teal-800'
                    }`}
                  >
                    <span className="font-bold">
                      {latestExport?.exists === false
                        ? '上次草稿目录已不存在'
                        : latestExport?.stale
                        ? '最近草稿（已有新改动）'
                        : '最近一次剪映草稿'}
                    </span>
                    <span className="font-mono truncate" title={latestExport?.path || fallbackExportPath}>
                      {latestExport?.path || fallbackExportPath}
                    </span>
                  </div>
                ) : (
                  <div className="rounded-lg border border-dashed border-slate-200 px-2.5 py-1.5 text-[11px] text-slate-400 flex items-center">
                    尚未导出过草稿，点击左侧按钮生成
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Right / Bottom: Live Preview + Subtitle Style Card */}
          <div className={`space-y-3 ${!isLandscape ? 'lg:col-span-7 sticky top-0' : ''}`}>
            <div className="wb-card p-4 flex flex-col">
            <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-bold text-slate-800">实时画面与字幕预览</div>
                <p className="text-[11px] text-slate-400">
                  复用内核字幕布局、顶部标题、人物名与免责声明配置；本机字体栅格与剪映最终渲染可能略有差异
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <button
                  type="button"
                  disabled={activeShotIdx <= 0}
                  onClick={() => setActiveShotIdx((idx) => Math.max(0, idx - 1))}
                  className="wb-btn-secondary py-1 px-2 text-xs"
                  title="上一镜"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  上一个
                </button>
                <select
                  aria-label="预览镜头"
                  value={activeShotIdx}
                  onChange={(e) => {
                    const idx = Number(e.target.value);
                    setActiveShotIdx(idx);
                  }}
                  className="wb-select py-1 text-xs"
                >
                  {shots.map((_, i) => (
                    <option key={i} value={i}>
                      镜 #{i + 1}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={activeShotIdx >= shots.length - 1}
                  onClick={() => setActiveShotIdx((idx) => Math.min(shots.length - 1, idx + 1))}
                  className="wb-btn-secondary py-1 px-2 text-xs"
                  title="下一镜"
                >
                  下一个
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setPreviewSubtitlesOpen((v) => !v)}
                  className={`wb-btn-secondary py-1 px-2.5 text-xs ${previewSubtitlesOpen ? 'border-[#0D9488] bg-teal-50 text-[#0F766E]' : ''}`}
                >
                  <Type className="h-3.5 w-3.5" />
                  {previewSubtitlesOpen ? '收起字幕' : '查看字幕'}
                </button>
                <button
                  type="button"
                  disabled={previewLoading}
                  onClick={() => renderLivePreview()}
                  className="wb-btn-primary py-1 text-xs"
                >
                  {previewLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                  渲染当前帧
                </button>
              </div>
            </div>

            <div
              className={
                previewSubtitlesOpen && !isLandscape
                  ? 'grid grid-cols-1 gap-4 xl:grid-cols-[280px_minmax(0,1fr)] items-start'
                  : 'space-y-3'
              }
            >
              <div
                className={`flex items-center justify-center rounded-xl border border-dashed border-[#CBD5E1] bg-slate-900/95 p-3 ${
                  !isLandscape
                    ? previewSubtitlesOpen
                      ? 'mx-auto w-full max-w-[280px] min-h-[460px]'
                      : 'mx-auto w-full max-w-[340px] min-h-[520px]'
                    : 'mx-auto w-full max-w-2xl min-h-[340px]'
                }`}
              >
                {previewImgUrl ? (
                  <img
                    src={previewImgUrl}
                    alt="剪辑实时预览"
                    className={`${!isLandscape ? 'max-h-[480px]' : 'max-h-[380px]'} w-auto rounded-lg object-contain shadow-2xl`}
                  />
                ) : (
                  <div className="text-center text-slate-400">
                    <Film className="mx-auto mb-2 h-10 w-10 opacity-40" />
                    <p className="text-xs">点击「渲染当前帧」调用后端实时合成字幕预览图</p>
                  </div>
                )}
              </div>

              {previewSubtitlesOpen && activeShot ? (
                <ShotSubtitlePanel
                  shot={activeShot}
                  shotIndex={activeShotIdx}
                  maxChars={Number(localProj.subtitle_max_chars || 9)}
                  busy={subtitleBusyShotId === activeShot.id || aligningShotSubtitles}
                  aligning={aligningShotSubtitles}
                  onAlignShot={handleAlignShotSubtitles}
                  onDirtyChange={handleSubtitleDirtyChange}
                  onSaveSubtitles={handleSaveShotSubtitles}
                  onResegmentShot={handleResegmentSingleShot}
                  onOptimizeShot={handleOptimizeShotSubtitles}
                />
              ) : null}
            </div>
            </div>

            {/* 字幕样式独立卡片（移至右侧预览下方） */}
            <div className="wb-card p-3.5 space-y-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 font-bold text-slate-800">
                  <Type className="h-3.5 w-3.5 text-[#0D9488]" />
                  <span>字幕样式（原版配置）</span>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <SegGroup
                    size="xs"
                    value={localProj.subtitle_preset || 'reference'}
                    onChange={(v) => {
                      const patch =
                        v === 'legacy'
                          ? {
                              subtitle_preset: 'legacy',
                              subtitle_size: 7,
                              subtitle_y: -0.78,
                              subtitle_color: '#FFFFFF',
                              subtitle_border_width: 18,
                              subtitle_background: false,
                              subtitle_single_line: false,
                            }
                          : {
                              subtitle_preset: 'reference',
                              subtitle_size: 12,
                              subtitle_y: -0.215,
                              subtitle_color: '#FFDE00',
                              subtitle_border_width: 0,
                              subtitle_background: true,
                              subtitle_single_line: true,
                            };
                      const nextP = { ...localProj, ...patch };
                      setLocalProj(nextP);
                      renderLivePreview(nextP);
                    }}
                    options={[
                      { value: 'reference', label: '原版推荐' },
                      { value: 'legacy', label: '原版经典' },
                    ]}
                  />
                  <button
                    type="button"
                    disabled={resegmentingSubtitles || aligningShotSubtitles || !shots.length}
                    onClick={handleResegmentSubtitles}
                    title="保留现有音频与时间轴，按不断词、不拆短句规则重排全片已有字幕"
                    className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                  >
                    {resegmentingSubtitles ? <Loader2 className="h-3 w-3 animate-spin" /> : <Wand2 className="h-3 w-3 text-[#0D9488]" />}
                    重排全片字幕
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div>
                  <label className="mb-1 block font-semibold text-slate-600">原版字体</label>
                  <select
                    value={localProj.subtitle_font || 'default'}
                    onChange={(e) => updateField({ subtitle_font: e.target.value })}
                    className="wb-select w-full py-1.5 text-xs"
                  >
                    {subtitleFonts.map((f) => (
                      <option key={f.value} value={f.value}>
                        {f.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-600">剪映字号 (7~16)</label>
                  <input
                    type="number"
                    step="0.5"
                    min={5}
                    max={24}
                    value={localProj.subtitle_size ?? 12}
                    onChange={(e) => updateField({ subtitle_size: parseFloat(e.target.value) || 12 })}
                    className="wb-input py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-600">字体颜色</label>
                  <input
                    type="color"
                    value={localProj.subtitle_color || '#FFDE00'}
                    onChange={(e) => updateField({ subtitle_color: e.target.value })}
                    className="h-8 w-full cursor-pointer rounded-lg border border-[#DCE2EE] bg-white p-1"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-600">单行最大字数</label>
                  <input
                    type="number"
                    min={5}
                    max={20}
                    value={localProj.subtitle_max_chars ?? 9}
                    onChange={(e) => updateField({ subtitle_max_chars: Number(e.target.value) || 9 })}
                    className="wb-input py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-600">描边宽度</label>
                  <input
                    type="number"
                    min={0}
                    max={30}
                    value={localProj.subtitle_border_width ?? 0}
                    onChange={(e) => updateField({ subtitle_border_width: parseFloat(e.target.value) || 0 })}
                    className="wb-input py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-slate-600">
                    纵向位置 ({Number(localProj.subtitle_y ?? -0.215).toFixed(2)})
                  </label>
                  <input
                    type="range"
                    min={-0.9}
                    max={0.8}
                    step={0.02}
                    value={Number(localProj.subtitle_y ?? -0.215)}
                    onChange={(e) => updateField({ subtitle_y: parseFloat(e.target.value) })}
                    className="mt-2 w-full accent-[#0D9488]"
                  />
                </div>
                <div className={localProj.subtitle_background === false ? 'opacity-45 pointer-events-none' : ''}>
                  <label className="mb-1 block font-semibold text-slate-600">
                    底框透明度 ({Math.round(Number(localProj.subtitle_background_alpha ?? 0.5) * 100)}%)
                  </label>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    disabled={localProj.subtitle_background === false}
                    value={Number(localProj.subtitle_background_alpha ?? 0.5)}
                    onChange={(e) => updateField({ subtitle_background_alpha: parseFloat(e.target.value) })}
                    className="mt-2 w-full accent-[#0D9488]"
                  />
                </div>
                <div className="flex flex-col justify-center gap-1">
                  <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(localProj.subtitle_background ?? true)}
                      onChange={(e) => updateField({ subtitle_background: e.target.checked })}
                      className="rounded border-slate-300 text-[#0D9488]"
                    />
                    <span>黑底底框</span>
                  </label>
                  <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(localProj.subtitle_single_line ?? true)}
                      onChange={(e) => updateField({ subtitle_single_line: e.target.checked })}
                      className="rounded border-slate-300 text-[#0D9488]"
                    />
                    <span>严格单行</span>
                  </label>
                  <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(localProj.subtitle_bold ?? false)}
                      onChange={(e) => updateField({ subtitle_bold: e.target.checked })}
                      className="rounded border-slate-300 text-[#0D9488]"
                    />
                    <span>字幕加粗</span>
                  </label>
                </div>
              </div>
              {(textIntros.length || textOutros.length || textLoops.length) ? (
                <div className="grid grid-cols-1 gap-2.5 border-t border-[#EEF1F7] pt-2.5 sm:grid-cols-3">
                  {textIntros.length ? (
                    <div>
                      <label className="mb-1 block font-semibold text-slate-600">文字入场动画</label>
                      <select
                        value={localProj.subtitle_intro || ''}
                        onChange={(e) => updateField({ subtitle_intro: e.target.value })}
                        className="wb-select w-full py-1.5 text-xs"
                      >
                        <option value="">不添加</option>
                        {textIntros.map((item) => (
                          <option key={item.value} value={item.value}>{item.label}</option>
                        ))}
                      </select>
                    </div>
                  ) : null}
                  {textOutros.length ? (
                    <div>
                      <label className="mb-1 block font-semibold text-slate-600">文字出场动画</label>
                      <select
                        value={localProj.subtitle_outro || ''}
                        onChange={(e) => updateField({ subtitle_outro: e.target.value })}
                        className="wb-select w-full py-1.5 text-xs"
                      >
                        <option value="">不添加</option>
                        {textOutros.map((item) => (
                          <option key={item.value} value={item.value}>{item.label}</option>
                        ))}
                      </select>
                    </div>
                  ) : null}
                  {textLoops.length ? (
                    <div>
                      <label className="mb-1 block font-semibold text-slate-600">文字循环动画</label>
                      <select
                        value={localProj.subtitle_loop || ''}
                        onChange={(e) => updateField({ subtitle_loop: e.target.value })}
                        className="wb-select w-full py-1.5 text-xs"
                      >
                        <option value="">不添加</option>
                        {textLoops.map((item) => (
                          <option key={item.value} value={item.value}>{item.label}</option>
                        ))}
                      </select>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>
        </div>
        </div>
        );
      })() : null}

      {/* Modals */}
      <DraftReviewModal
        open={draftReviewOpen}
        initialText={localProj.draft_text?.trim() ? localProj.draft_text : (localProj.source_text || '')}
        onClose={() => setDraftReviewOpen(false)}
        onApply={async (nextText) => {
          updateField({ draft_text: nextText });
          setDraftReviewOpen(false);
          await saveProject({ ...localProj, draft_text: nextText }, true);
          notify?.('审稿修改已应用到工作稿', 'success');
        }}
      />
      <CoverModal
        key={localProj.id}
        open={coverOpen}
        notify={notify}
        onCopy={copyText}
        onSaveDraft={saveCoverDraft}
        onClose={() => setCoverOpen(false)}
        project={localProj}
        suggesting={coverSuggesting || Boolean(activeTaskStatus('cover_extract', ''))}
        generating={coverGenerating || Boolean(activeTaskStatus('cover_generate', 'cover'))}
        taskProgress={[
          trackedTasks['cover-suggest'] || remoteTasks.find((task) => task.type === 'cover_extract'),
          trackedTasks.cover || remoteTasks.find((task) => task.type === 'cover_generate'),
        ].filter(Boolean)}
        onRestore={(cover_id) => selectCover({ cover_id })}
        onPreview={async (payload) => {
          const saved = await saveProject(null, true);
          if (!saved) return null;
          try {
            return await api.post(`/api/projects/${saved.id}/cover/prompt-preview`, payload);
          } catch (err) {
            notify?.(err.message || '获取生图提示词失败', 'error');
            return null;
          }
        }}
        onSuggest={async (payload) => {
          beginTask('cover-suggest', '提取副标题和画面内容');
          setCoverSuggesting(true);
          try {
            if (!(await saveProject(null, true))) throw new Error('请先保存项目');
            const res = await api.post(`/api/projects/${localProj.id}/cover/suggest`, payload);
            let plan = res;
            if (res?.task_id) {
              const done = await followTask('cover-suggest', res);
              plan = done?.result || done;
            }
            notify?.('已提取副标题和画面内容', 'success');
            return plan;
          } catch (err) {
            failTask('cover-suggest', err);
            notify?.(err.message || '提取封面方案失败', 'error');
            return null;
          } finally {
            setCoverSuggesting(false);
          }
        }}
        onGenerate={async (payload) => {
          const duplicate_policy = await chooseDuplicatePolicy('cover_generate', 'cover', '封面生成');
          if (!duplicate_policy) return null;
          beginTask('cover', '封面生成');
          setCoverGenerating(true);
          try {
            if (!(await saveCoverDraft(payload))) return null;
            if (!(await saveProject(null, true))) throw new Error('请先保存项目');
            const res = await api.post(`/api/projects/${localProj.id}/cover/generate`, { ...payload, duplicate_policy });
            if (res?.status === 'queued') notify?.('封面生图已排队', 'info');
            let out = res;
            if (res?.task_id) {
              const done = await followTask('cover', res);
              out = done?.result || done;
            }
            await refreshProject();
            notify?.('封面图生成成功', 'success');
            return out;
          } catch (err) {
            if (isReplacedCancel(err)) return null;
            notify?.(err.message || '封面图生成失败', 'error');
            return null;
          } finally {
            setCoverGenerating(false);
          }
        }}
      />

      {intakeCoverPreview?.src ? (
        <div role="dialog" aria-modal="true" aria-label={intakeCoverPreview.title || '封面大图'}
          onClick={(event) => { if (event.target === event.currentTarget) setIntakeCoverPreview(null); }}
          onKeyDown={(event) => { if (event.key === 'Escape') setIntakeCoverPreview(null); }}
          className="fixed inset-0 z-[80] flex items-center justify-center bg-slate-950/75 p-5">
          <div className="absolute right-5 top-5 flex items-center gap-2">
            <CoverDownloadButton
              source={intakeCoverPreview.src}
              filename={intakeCoverPreview.filename || (localProj.name || '项目') + '-封面'}
              notify={notify}
            />
            <button type="button" autoFocus aria-label="关闭封面大图" onClick={() => setIntakeCoverPreview(null)}
              className="rounded-lg bg-white px-3 py-2 text-xs font-medium text-slate-800">关闭</button>
          </div>
          <img src={mediaUrl(intakeCoverPreview.src)} alt={intakeCoverPreview.title || '封面大图'}
            className="max-h-[85dvh] max-w-full rounded-lg object-contain" />
        </div>
      ) : null}

      <HistoryGalleryModal
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
        images={activeShot?.image_history || []}
        currentImage={activeShot?.image_url || activeShot?.image_path}
        onSelect={handleSelectHistoryImage}
      />

      {/* Full-Audio Calibration Mode Selection Modal */}
      {alignCalibrateModal ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]">
          <div className="w-full max-w-md rounded-2xl border border-[#E5E9F2] bg-white p-5 shadow-2xl space-y-4">
            <div>
              <h3 className="text-base font-bold text-slate-800">选择字幕校准方式</h3>
              <p className="mt-1 text-xs text-slate-500">
                已选择录音：<span className="font-semibold text-slate-700">{pendingAudioFile?.name}</span>
              </p>
            </div>

            <div className="space-y-2">
              <div className="text-xs font-semibold text-slate-600">校准方式</div>
              <SegGroup
                value={alignCalibrateMode}
                onChange={setAlignCalibrateMode}
                options={[
                  { value: 'local', label: '本地校准' },
                  { value: 'llm', label: 'AI 大模型校准' },
                  { value: 'none', label: '不校准' },
                ]}
              />
            </div>

            {alignCalibrateMode === 'llm' ? (
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">选择校准用 LLM 模型</label>
                <select
                  value={alignLlmModel}
                  onChange={(e) => setAlignLlmModel(e.target.value)}
                  className="wb-select w-full text-xs"
                >
                  <option value="">跟随校准模型设置</option>
                  {llmModels.map((model) => (
                    <option key={model.value} value={model.value}>{model.label}</option>
                  ))}
                </select>
              </div>
            ) : null}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => {
                  setAlignCalibrateModal(false);
                  setPendingAudioFile(null);
                }}
                className="wb-btn-secondary"
              >
                取消
              </button>
              <button type="button" onClick={handleStartFullAudioAlign} className="wb-btn-primary">
                开始识别并对齐分镜
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {duplicateTaskPrompt ? (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]">
          <div className="w-full max-w-md rounded-2xl border border-[#E5E9F2] bg-white p-5 shadow-2xl space-y-4">
            <div className="flex items-start gap-2.5">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-500" />
              <div>
                <h3 className="text-base font-bold text-slate-800">该操作已有任务在排队</h3>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">
                  「<span className="font-semibold text-slate-800">{duplicateTaskPrompt.title}</span>」当前正在排队等待执行。
                  请选择要<span className="font-semibold text-[#0D9488]">覆盖上一个排队任务</span>（取消旧任务并按最新内容重新排队），还是<span className="font-semibold text-[#4338CA]">等待上一个任务</span>完成后再执行？
                </p>
              </div>
            </div>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => duplicateTaskPrompt.resolve(null)}
                className="wb-btn-secondary py-1.5 text-xs"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => duplicateTaskPrompt.resolve('wait')}
                className="wb-btn-secondary py-1.5 text-xs border-[#6366F1]/40 text-[#4338CA]"
              >
                等待上一个任务
              </button>
              <button
                type="button"
                onClick={() => duplicateTaskPrompt.resolve('replace')}
                className="wb-btn-primary py-1.5 text-xs"
              >
                覆盖上一个任务
              </button>
            </div>
          </div>
        </div>
      ) : null}

      <AlignConfirmModal
        open={alignConfirmOpen}
        onClose={() => setAlignConfirmOpen(false)}
        alignments={alignPreviewRows}
        sourceUrl={mediaUrl(alignSessionId)}
        onConfirm={handleApplyAlignment}
        applying={applyingAlign}
        progressTask={audioTask}
      />
    </div>
  );
}
