import { useConfirm } from '../components/ConfirmDialog';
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
  MessageSquareText,
  FileAudio,
  Sliders,
  Download,
} from 'lucide-react';
import { api, pollTask, mediaUrl } from '../api';
import { useAutoSavePreference } from '../autoSave';
import { getProjectPathValue, rebaseProjectEdit, resolveProjectEdit, saveProjectOnce, updateProjectLocal } from '../projectMerge';
import { jianyingOptions } from '../jianyingOptions';
import {
  buildAsrSelectOptions,
  describeEffectiveAsr,
  isBailianModelAsync,
  parseAsrSelection,
  resolveEffectiveAsr,
} from '../asrModels';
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
import CopyAssociation from '../components/CopyAssociation';
import ProjectCopyPanel from '../components/ProjectCopyPanel';
import DraftReviewModal from '../components/DraftReviewModal';
import { ProjectCosts, RecreationCosts } from '../components/CostSummary';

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
  { id: 1, label: '1 信息' },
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

function TimelineSpeedControl({ label, value = 1, onChange }) {
  const units = Math.round(value * 20);
  return (
    <div role="group" aria-label={label} className="inline-flex items-center gap-1.5 text-xs">
      <span className="font-medium text-slate-700">{label}</span>
      <button type="button" aria-label={`降低${label}`} disabled={units <= 10}
        className="wb-btn-secondary min-w-7 justify-center px-1.5 py-1" onClick={() => onChange((units - 1) / 20)}>−</button>
      <output className="min-w-10 text-center font-semibold tabular-nums text-slate-800">{(units / 20).toFixed(2)}×</output>
      <button type="button" aria-label={`提高${label}`} disabled={units >= 40}
        className="wb-btn-secondary min-w-7 justify-center px-1.5 py-1" onClick={() => onChange((units + 1) / 20)}>+</button>
    </div>
  );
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
  parent_project_id: '关联项目',
  track: '内容赛道',
  source_text: '原始文案',
  original_text: '原始文案',
  draft_text: '二创工作稿',
  working_text: '二创工作稿',
  video_description: '视频简介',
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
  timeline_speed: '剪辑速度',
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
  intake_info: '抓取信息',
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
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return `共 ${value.length} 项`;
  try {
    const json = JSON.stringify(value);
    return json.length > 160 ? `${json.slice(0, 160)}…` : json;
  } catch {
    return String(value);
  }
}

function matchingPendingTranscript(project) {
  const intake = project?.intake || project?.intake_info;
  const link = (project?.video_url || project?.source_url || '').match(/https?:\/\/[^\s，。；）>、,;<>“”"]+/i)?.[0];
  return link && intake?.share_url === link ? intake.pending_transcript?.trim() || '' : '';
}

function needsIntakeConfirmation(project) {
  return Boolean(matchingPendingTranscript(project)
    && !(project.source_text || project.original_text || '').trim()
    && !(project.draft_text || project.working_text || '').trim()
    && !project.shots?.length);
}

export default function StudioPage({
  project,
  copyWorkspace = false,
  costRevision = 0,
  onReturnDraft,
  onOpenVersions,
  displayedVersion,
  onShowCandidate,
  returnedCopy,
  onDismissReturnedCopy,
  initialStep = 1,
  alignmentRequest,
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
  onOpenModelSettings,
  onOpenRelatedProject,
  onReloadConfig,
  onRefreshPage,
  refreshingPage = false,
  notify,
}) {
  const confirm = useConfirm();
  const [step, setStep] = useState(() => copyWorkspace ? 2 : needsIntakeConfirmation(project) ? 1 : initialStep);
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
  const [loadedCost, setLoadedCost] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    const id = savedProject.id;
    api.get(`/api/costs/projects/${id}`, { signal: controller.signal })
      .then((cost) => { if (!controller.signal.aborted) setLoadedCost({ id, cost }); })
      .catch(() => {});
    return () => controller.abort();
  }, [savedProject.id, savedProject.cost, costRevision]);
  const projectCost = loadedCost?.id === savedProject.id ? loadedCost.cost : savedProject.cost;
  const setLocalProj = (update) => setEditState((prev) => updateProjectLocal(
    prev, typeof update === 'function' ? update(prev.local) : update,
  ));
  const receiveProject = (fresh, sent = null) => setEditState((prev) => rebaseProjectEdit(prev, fresh, sent));
  const [saving, setSaving] = useState(false);
  const pendingProjectSaves = useRef(new Map());
  const conflictPanelRef = useRef(null);
  const [linkRevision, setLinkRevision] = useState(0);
  const [relatedProjects, setRelatedProjects] = useState([]);
  useEffect(() => {
    if (!project?.id || !onOpenRelatedProject || (step !== 1 && step !== 2)) return undefined;
    const controller = new AbortController();
    api.get('/api/project-links', { signal: controller.signal })
      .then(({ projects }) => { if (!controller.signal.aborted) setRelatedProjects(projects || []); })
      .catch((error) => { if (!controller.signal.aborted) notify?.(error.message || '读取关联项目失败', 'error'); });
    return () => controller.abort();
  }, [project?.id, savedProject?.updated, step, onOpenRelatedProject, notify]);

  // Step 1: Intake & Comment Guide
  const [intakeLoading, setIntakeLoading] = useState(false);
  const [intakeTask, setIntakeTask] = useState(null);
  const asrEngine = settings?.default_asr_engine || 'local_whisper';
  const [compactStep3More, setCompactStep3More] = useState(false);
  const step3ToolbarRef = useRef(null);
  useEffect(() => {
    if (step !== 3) return undefined;
    const el = step3ToolbarRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const update = () => setCompactStep3More(el.clientWidth > 0 && el.clientWidth < 1260);
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [step]);
  const [intakeCoverPreview, setIntakeCoverPreview] = useState(null);
  const commentGuideDialog = useRef(null);
  const [selectedTplId, setSelectedTplId] = useState(commentTemplates[0]?.id || '');
  const [renderingGuide, setRenderingGuide] = useState(false);
  const [guideCategory, setGuideCategory] = useState('attached_cart');
  const [guideRandomItems, setGuideRandomItems] = useState([]);
  const [guideAiPack, setGuideAiPack] = useState(null);
  const [guideGenerating, setGuideGenerating] = useState('');
  const [directSendingToCopy, setDirectSendingToCopy] = useState(false);
  const [extractingDesc, setExtractingDesc] = useState(false);

  const handleExtractVideoDescription = async () => {
    if (!localProj?.id || extractingDesc) return;
    setExtractingDesc(true);
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      const res = await api.post(`/api/projects/${localProj.id}/video-description/extract`, {
        working_text: localProj.draft_text || localProj.working_text || '',
      });
      if (res?.project) {
        setLocalProj((prev) => (prev ? { ...prev, ...res.project } : res.project));
      } else if (res?.video_description) {
        updateField({
          video_description: res.video_description,
          ...(Array.isArray(res.video_tags) ? { video_tags: res.video_tags } : {}),
        });
      }
      notify?.(
        res?.used_source_tags ? '已提取视频简介并同步对标标签' : '已提取视频简介',
        'success',
      );
    } catch (err) {
      notify?.(err.message || '提取视频简介失败', 'error');
    } finally {
      setExtractingDesc(false);
    }
  };

  const handleGenerateCommentGuides = async (mode = 'random', cat = guideCategory) => {
    if (!localProj?.id || guideGenerating) return;
    setGuideGenerating(mode);
    try {
      if (mode === 'ai' && !(await saveProject(null, true))) return;
      const res = await api.post(`/api/projects/${localProj.id}/comment-guide/generate`, {
        mode,
        category: cat,
        count: 4,
        exclude_ids: mode === 'random' && cat === guideCategory ? guideRandomItems.map((item) => item.id) : [],
        book_name: localProj.book_name || '',
        book_author: localProj.book_author || '',
        title: localProj.title || localProj.name || '',
        person_name: localProj.person_name || '',
      });
      if (mode === 'ai') {
        setGuideAiPack(res);
        notify?.('已生成 AI 评论包', 'success');
      } else {
        setGuideCategory(cat);
        setGuideRandomItems(Array.isArray(res?.items) ? res.items : []);
        if (!res?.items?.length) notify?.('该场景暂无可用模板', 'info');
      }
    } catch (err) {
      notify?.(err.message || '生成评论引导失败', 'error');
    } finally {
      setGuideGenerating('');
    }
  };

  const handleDirectGoToBookRecreation = async () => {
    if (!localProj?.id || directSendingToCopy) return;
    setDirectSendingToCopy(true);
    try {
      const saved = await saveForNextStep();
      if (!saved) return;
      let res = await api.post(`/api/projects/${saved.id}/copy-library/send`, {
        updated: saved.updated,
      });
      if (res?.source_diff) {
        const diff = res.source_diff;
        const choice = await confirm(
          `视频制作中的对标原文（${diff.project_chars} 字）与二创文档「${diff.document_title || '关联文案'}」当前原文（${diff.document_chars} 字）不一致。\n\n是否用最新识别/修改的原文替换二创页面中的原文？（已保存的二创历史版本与工作稿不会丢失）`,
          {
            title: '检测到对标原文已更新',
            confirmLabel: '替换为最新原文',
            alternateLabel: '保留二创旧原文',
          },
        );
        if (choice === false) return;
        if (choice === true) {
          res = await api.post(`/api/projects/${saved.id}/copy-library/send`, {
            updated: res.project?.updated || saved.updated,
            document_id: res.document_id,
            replace_source: true,
          });
          notify?.('已将最新对标原文同步到二创页面', 'success');
        }
      }
      if (res?.project) {
        receiveProject(res.project);
        onProjectUpdated?.(res.project);
      }
      if (res?.document_id) {
        onOpenCopyLibrary?.(res.document_id, { returnProjectId: saved.id });
      }
    } catch (err) {
      notify?.(err.message || '跳转图书二创失败', 'error');
    } finally {
      setDirectSendingToCopy(false);
    }
  };

  // Step 2: Copy
  const [copyLoading, setCopyLoading] = useState(false);
  const [shotFilter, setShotFilter] = useState('all'); // all | no_image | no_audio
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
  const [splitMode, setSplitMode] = useState('paragraph');
  const [shotLengthMode, setShotLengthMode] = useState(project?.storyboard_shot_min_chars ? 'custom' : 'auto');
  const [shotMinChars, setShotMinChars] = useState(String(project?.storyboard_shot_min_chars || 50));
  const [shotMaxChars, setShotMaxChars] = useState(String(project?.storyboard_shot_max_chars || 80));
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
  const [uploadTimelineSpeed, setUploadTimelineSpeed] = useState(1);
  const [alignCalibrateModal, setAlignCalibrateModal] = useState(false);
  const [alignCalibrateMode, setAlignCalibrateMode] = useState('local');
  const [alignLlmModel, setAlignLlmModel] = useState('');
  const [intakeAsrChoice, setIntakeAsrChoice] = useState('');
  const [alignAsrChoice, setAlignAsrChoice] = useState('');
  const [subtitleAlignAsrChoice, setSubtitleAlignAsrChoice] = useState('');
  const [pendingAlignment, setPendingAlignment] = useState(null);
  const [reviewingAlignment, setReviewingAlignment] = useState(null);
  const handledAlignmentRequest = useRef(null);
  const [applyingAlign, setApplyingAlign] = useState(false);
  const savedAlignmentProjectId = savedProject?.id;
  const savedAlignmentProjectUpdated = savedProject?.updated;
  useEffect(() => {
    if (copyWorkspace || !savedAlignmentProjectId) return;
    const controller = new AbortController();
    const route = `/api/projects/${savedAlignmentProjectId}/audio/pending-alignment`;
    const taskId = handledAlignmentRequest.current !== alignmentRequest ? alignmentRequest?.taskId : '';
    const options = { signal: controller.signal };
    const load = async () => {
      if (taskId) {
        const { alignment } = await api.get(`${route}?task_id=${encodeURIComponent(taskId)}`, options);
        if (controller.signal.aborted) return;
        handledAlignmentRequest.current = alignmentRequest;
        setStep(3);
        if (alignment) {
          setPendingAlignment(alignment);
          setReviewingAlignment(alignment);
          return;
        }
        notify?.('该对齐方案已应用或已失效', 'info');
      }
      const { alignment } = await api.get(route, options);
      if (!controller.signal.aborted) setPendingAlignment(alignment);
    };
    load().catch((error) => {
      if (!controller.signal.aborted) notify?.(error.message || '读取待确认的录音对齐方案失败', 'error');
    });
    return () => controller.abort();
  }, [copyWorkspace, savedAlignmentProjectId, savedAlignmentProjectUpdated, alignmentRequest, notify]);

  // Step 5: Edit & Live Preview
  const [editTab, setEditTab] = useState('motion');
  const [previewImgUrl, setPreviewImgUrl] = useState('');
  const [previewLoading, setPreviewLoading] = useState(false);
  const previewRequest = useRef(0);
  const previewAbortRef = useRef(null);
  const [exporting, setExporting] = useState(false);
  const [archivingAssets, setArchivingAssets] = useState(false);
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
  const [confirmingReminders, setConfirmingReminders] = useState(false);
  const [ignoredReminders, setIgnoredReminders] = useState({});
  const [duplicateTaskPrompt, setDuplicateTaskPrompt] = useState(null);

  useEffect(() => {
    const pid = localProj?.id;
    if (!pid) {
      setIgnoredReminders({});
      return;
    }
    try {
      const raw = window.localStorage?.getItem(`studio_ignored_reminders:${pid}`);
      const parsed = raw ? JSON.parse(raw) : {};
      setIgnoredReminders(parsed && typeof parsed === 'object' ? parsed : {});
    } catch {
      setIgnoredReminders({});
    }
  }, [localProj?.id]);

  useEffect(() => {
    if (project) receiveProject(project);
  }, [project]);

  const [autoSave, setAutoSave] = useAutoSavePreference();

  useEffect(() => {
    onDirtyChange?.(Boolean(localProj && localProj !== savedProject));
    return () => onDirtyChange?.(false);
  }, [localProj, savedProject, onDirtyChange]);

  useEffect(() => {
    if (!autoSave || !localProj || localProj === savedProject || saving || conflicts.length) return undefined;
    const timer = window.setTimeout(() => {
      saveProject(null, true);
    }, 1200);
    return () => window.clearTimeout(timer);
  }, [autoSave, localProj, savedProject, saving, conflicts.length]);

  useEffect(() => {
    if (!selectedTplId && commentTemplates.length) {
      setSelectedTplId(commentTemplates[0].id);
    }
  }, [commentTemplates, selectedTplId]);

  const shots = useMemo(() => (Array.isArray(localProj?.shots) ? localProj.shots : []), [localProj?.shots]);
  const timelineSpeed = localProj?.timeline_speed ?? 1;
  const activeShot = shots[activeShotIdx] || shots[0] || null;
  const playingShotIndex = shots.findIndex((shot) => shot.id === playingShotId);
  const playingSpeed = timelineSpeed * (shots[playingShotIndex]?.timeline_speed ?? 1);
  useEffect(() => {
    if (audioPlayerRef.current) audioPlayerRef.current.playbackRate = playingSpeed;
  }, [playingSpeed]);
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
  const remoteIntake = remoteTasks.find((task) => task.type === 'intake');
  const intakeBusy = intakeLoading || Boolean(remoteIntake);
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
    setLocalProj((prev) => {
      if (!prev) return prev;
      const nextPatch = { ...(typeof patch === 'function' ? patch(prev) : patch) };
      if ('draft_text' in nextPatch && !('working_text' in nextPatch)) {
        nextPatch.working_text = nextPatch.draft_text;
      } else if ('working_text' in nextPatch && !('draft_text' in nextPatch)) {
        nextPatch.draft_text = nextPatch.working_text;
      }
      const nextDraft = 'draft_text' in nextPatch ? nextPatch.draft_text : prev.draft_text;
      const nextWorking = 'working_text' in nextPatch ? nextPatch.working_text : prev.working_text;
      const textChanged = nextDraft !== prev.draft_text || nextWorking !== prev.working_text;
      if (textChanged && !('voice_script' in nextPatch)) {
        nextPatch.voice_script = '';
      }
      return { ...prev, ...nextPatch };
    });
  };

  const updateEditCfg = (patch) => {
    setLocalProj((prev) => ({
      ...prev,
      edit_config: { ...(prev.edit_config || editCfg), ...patch },
    }));
  };

  const revealProjectConflicts = () => {
    conflictPanelRef.current?.scrollIntoView({ block: 'start' });
    conflictPanelRef.current?.focus({ preventScroll: true });
  };

  const saveProject = async (overridePatch = null, silent = false) => {
    if (conflicts.length) {
      revealProjectConflicts();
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
  const TWO_BEFORE_MEASURE_RE = /(?<![0-9第.])2(?=(?:个|张|只|条|本|位|次|遍|趟|声|句|段|步|家|户|口|间|套|件|双|对|副|把|根|颗|粒|块|片|页|篇|章|节|分钟|小时|天|周|年|岁|元|角|分|斤|克|米|里|公里|吨|辆|架|艘|座|栋|层|箱|袋|瓶|碗|杯|盘|桌|床|扇|盏|台|部|支|枝|朵|棵|株|头|匹|群|批|排|行|列|组|份|封|通|场|回|顿|阵|番|轮|项|笔|款|种|类|样))/g;
  const applyPronunciationMap = (text) => {
    let result = String(text || '').replace(TWO_BEFORE_MEASURE_RE, '两');
    const pmap = localProj.pronunciation_map || {};
    Object.keys(pmap)
      .sort((a, b) => b.length - a.length)
      .forEach((k) => {
        if (k && pmap[k]) result = result.split(k).join(pmap[k]);
      });
    return result;
  };

  /* --------------------------- STEP 1 ACTIONS --------------------------- */
  const handleIntake = async (stepMode = 'all', forceFetch = false) => {
    if ((stepMode === 'all' || stepMode === 'fetch') && !localProj.video_url?.trim()) {
      notify?.('请先粘贴视频号或短视频链接', 'error');
      return;
    }
    setIntakeLoading(true);
    const startedAt = Date.now();
    const { asr_engine: pickedEngine, asr_model: pickedModel } = parseAsrSelection(intakeAsrChoice);
    const effIntake = resolveEffectiveAsr(settings, intakeAsrChoice, { mode: 'intake' });
    const engineLabelMap = {
      local_whisper: `本地 GPU Whisper (${effIntake.model})`,
      bailian: `阿里云百炼 (${effIntake.model})`,
      doubao: '豆包 V3 云端',
    };
    const effEngineLabel = engineLabelMap[effIntake.engine] || engineLabelMap.local_whisper;
    const titleMap = {
      all: `一键抓取并通过${effEngineLabel}识别文案`,
      fetch: forceFetch ? '强制重新抓取视频信息与封面标题' : '抓取视频信息与封面标题',
      asr: `${effEngineLabel}语音转文案`,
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
      const intakePayload = {
        video_url: (localProj.video_url || '').trim(),
        step: stepMode,
        force_fetch: forceFetch,
      };
      if (pickedEngine) intakePayload.asr_engine = pickedEngine;
      if (pickedModel) intakePayload.asr_model = pickedModel;
      const res = await api.post(`/api/projects/${localProj.id}/intake`, intakePayload);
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
    const pending = matchingPendingTranscript(localProj);
    if (!pending || !await confirm(needsIntakeConfirmation(localProj)
      ? '应用后，这份转写会作为项目原文，并可用于文案和图书二创。'
      : '新转写将更新左侧原文。右侧已有工作稿和分镜会保留。', {
      title: '确认应用转写', confirmLabel: '应用到左侧原文',
    })) return null;
    try {
      const saved = await saveProject(null, true);
      if (!saved) return null;
      if (matchingPendingTranscript(saved) !== pending) {
        notify?.('待确认的转写已更新，请重新核对', 'info');
        return null;
      }
      const { project: fresh } = await api.post(`/api/projects/${saved.id}/intake/apply`, { updated: saved.updated });
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
      notify?.('已更新原文', 'success');
      return fresh;
    } catch (err) {
      if (err.status === 409) await refreshProject().catch(() => {});
      notify?.(err.message || '应用转写失败', 'error');
      return null;
    }
  };

  const saveForNextStep = () => needsIntakeConfirmation(localProj) ? handleApplyIntake() : saveProject(null, true);

  const requestStep = async (target, save = false) => {
    if (target === step) return;
    if (target > 1 && needsIntakeConfirmation(localProj)) {
      setStep(1);
      if (!(await handleApplyIntake())) return;
    } else if (save && !(await saveProject(null, true))) {
      return;
    }
    setStep(target);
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

  const staleEntries = useMemo(
    () => shots.flatMap((shot, index) => (localProj?.stale_materials?.[shot.id] || []).map((kind) => ({
      shotId: shot.id,
      index,
      kind,
    }))),
    [shots, localProj?.stale_materials],
  );
  const staleImageCount = staleEntries.filter((item) => item.kind === 'image').length;
  const staleAudioCount = staleEntries.filter((item) => item.kind === 'audio').length;
  const materialsSig = staleEntries.map((item) => `${item.shotId}:${item.kind}`).join(',');
  const storyboardStale = Boolean(localProj?.storyboard_stale);
  const storyboardSig = storyboardStale
    ? `${localProj?.storyboard_text_hash || ''}:${(localProj?.draft_text || '').length}:${(localProj?.draft_text || '').slice(0, 40)}`
    : '';
  const titlesSig = videoTitlesStale
    ? `${localProj?.hook_title || ''}|${localProj?.person_name || ''}|${videoTitleText.length}:${videoTitleText.slice(0, 40)}`
    : '';
  const longShotsSig = (localProj?.long_shot_warnings || []).map((w) => `${w.shot_index}:${w.char_count}`).join(',');
  const alignmentSig = pendingAlignment
    ? `${pendingAlignment.task_id || ''}:${pendingAlignment.alignments?.length || 0}`
    : '';

  const materialsIgnored = Boolean(materialsSig && ignoredReminders.materials === materialsSig);
  const storyboardIgnored = Boolean(storyboardSig && ignoredReminders.storyboard === storyboardSig);
  const titlesIgnored = Boolean(titlesSig && ignoredReminders.titles === titlesSig);
  const longShotsIgnored = Boolean(longShotsSig && ignoredReminders.longShots === longShotsSig);
  const alignmentIgnored = Boolean(alignmentSig && ignoredReminders.alignment === alignmentSig);
  const ignoredCount = [
    materialsIgnored,
    storyboardIgnored,
    titlesIgnored,
    longShotsIgnored,
    alignmentIgnored,
  ].filter(Boolean).length;

  const saveIgnoredReminders = (nextMap) => {
    setIgnoredReminders(nextMap);
    const pid = localProj?.id;
    if (!pid) return;
    try {
      window.localStorage?.setItem(`studio_ignored_reminders:${pid}`, JSON.stringify(nextMap));
    } catch {
      // Ignore storage quota errors
    }
  };

  const ignoreReminderKeys = (keys) => {
    const sigMap = {
      materials: materialsSig,
      storyboard: storyboardSig,
      titles: titlesSig,
      longShots: longShotsSig,
      alignment: alignmentSig,
    };
    const next = { ...ignoredReminders };
    for (const key of keys) {
      if (sigMap[key]) next[key] = sigMap[key];
    }
    saveIgnoredReminders(next);
    notify?.('已忽略所选变更提醒（内容再次变化时会自动恢复提醒）', 'info');
  };

  const restoreIgnoredReminders = () => {
    saveIgnoredReminders({});
  };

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
    const customLength = splitMode === 'ai' && shotLengthMode === 'custom';
    const minimum = Number(shotMinChars);
    const maximum = Number(shotMaxChars);
    if (customLength && (!Number.isInteger(minimum) || !Number.isInteger(maximum) ||
      minimum < 15 || minimum > 180 || maximum < 20 || maximum > 200 || minimum > maximum)) {
      notify?.('每镜字数须为最少 15～180、最多 20～200，且最少不大于最多', 'error');
      return;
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
      const range = splitMode === 'ai' ? {
        storyboard_shot_min_chars: customLength ? minimum : 0,
        storyboard_shot_max_chars: customLength ? maximum : 0,
      } : null;
      const changedRange = range && Object.keys(range).some((key) => localProj[key] !== range[key]);
      if (!(await saveProject(changedRange ? range : null, true))) throw new Error('请先保存项目');
      const splitPayload = { mode: splitMode, text, regenerate };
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
    if (!pendingSplit || !await confirm(`将当前分镜替换为 ${pendingSplit.count} 个新分镜？`)) return;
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
    setLocalProj((prev) => {
      const nextShots = (prev.shots || []).map((s, idx) => (idx === activeShotIdx ? { ...s, ...patch } : s));
      let nextVoiceScript = prev.voice_script;
      if (patch.narration !== undefined && patch.narration !== activeShot.narration && prev.voice_script?.trim()) {
        const rawVs = prev.voice_script.trim();
        let sep = '\n\n';
        let paras = rawVs.split(/\r?\n\s*\r?\n/).map((p) => p.trim()).filter(Boolean);
        if (paras.length === 1 && rawVs.includes('\n')) {
          const lines = rawVs.split(/\r?\n/).map((ln) => ln.trim()).filter(Boolean);
          if (lines.length === nextShots.length) {
            paras = lines;
            sep = '\n';
          }
        }
        if (paras.length === nextShots.length && activeShotIdx >= 0 && activeShotIdx < paras.length) {
          paras[activeShotIdx] = String(patch.narration || '').trim().replace(TWO_BEFORE_MEASURE_RE, '两');
          nextVoiceScript = paras.join(sep);
        } else {
          nextVoiceScript = '';
        }
      }
      return {
        ...prev,
        shots: nextShots,
        voice_script: nextVoiceScript,
      };
    });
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
        timeline_speed: activeShot.timeline_speed ?? 1,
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
      const speedPatch = uploadTimelineSpeed === timelineSpeed ? null : { timeline_speed: uploadTimelineSpeed };
      if (!(await saveProject(speedPatch, true))) throw new Error('请先保存项目');
      const form = new FormData();
      form.append('file', pendingAudioFile);
      form.append('calibrate_mode', alignCalibrateMode);
      if (alignAsrChoice) {
        const parsedAlignAsr = parseAsrSelection(alignAsrChoice);
        if (parsedAlignAsr.asr_engine) form.append('asr_engine', parsedAlignAsr.asr_engine);
        if (parsedAlignAsr.asr_model) form.append('model', parsedAlignAsr.asr_model);
      }
      if (alignCalibrateMode === 'llm' && alignLlmModel) {
        form.append('llm_model', alignLlmModel);
      }

      const res = await api.post(`/api/projects/${localProj.id}/audio/align-upload`, form, uploadOptions('recording'));
      const taskId = res?.task_id || res?.id;
      const finalResult = taskId ? (await followTask('recording', res)).result : res;
      const alignment = { ...finalResult, task_id: taskId };
      setPendingAlignment(alignment);
      setReviewingAlignment(alignment);
    } catch (err) {
      failTask('recording', err);
      notify?.(err.message || '录音识别对齐失败', 'error');
    }
  };

  const handleApplyAlignment = async (rows) => {
    setApplyingAlign(true);
    beginTask('recording', '整段录音与分镜对齐', 'submit', '正在提交切分和写入', RECORDING_TRAIL);
    try {
      const res = await api.post(`/api/projects/${localProj.id}/audio/apply-alignment`, {
        session_id: reviewingAlignment.session_id || reviewingAlignment.audio_path,
        alignments: rows,
        full_text: reviewingAlignment.cues?.map((cue) => cue.text).join('\n') || reviewingAlignment.text,
        project_updated: reviewingAlignment.project_updated,
        preview_task_id: reviewingAlignment.task_id,
      });
      if (res?.status === 'queued') notify?.('录音对齐已排队', 'info');
      if (res?.task_id) await followTask('recording', res);
      else updateTask('recording', { status: 'succeeded', phase: 'write', message: '音频和字幕已写入分镜' });
      await refreshProject();
      setPendingAlignment(null);
      setReviewingAlignment(null);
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
    } else if (playingShotId !== shot.id) {
      player.currentTime = 0;
      setShotAudioTimeUs(0);
    } else if (!player.paused) {
      player.pause();
      return;
    }
    player.playbackRate = timelineSpeed * (shot.timeline_speed ?? 1);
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
      if ((shots.find((shot) => shot.id === shotId)?.timeline_speed ?? 1)
        !== (savedProject?.shots?.find((shot) => shot.id === shotId)?.timeline_speed ?? 1)
        && !(await saveProject(null, true))) throw new Error('请先保存本镜速度');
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
    if (!await confirm(`确定删除剪辑预设方案「${targetPreset.name}」吗？`)) return;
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
    if (!shots.length) {
      if (await confirm('当前项目尚未拆分分镜，请先前往「3. 分镜」拆分分镜并配音。', {
        title: '尚未拆分分镜',
        confirmLabel: '去分镜页',
        cancelLabel: '知道了',
      })) {
        setStep(3);
      }
      return;
    }
    if (audioCount === 0) {
      if (await confirm('当前项目尚未上传配音（也未生成 AI 配音），无法导出有声剪映草稿。\n\n请先前往「3. 分镜」上传配音后再生成草稿。', {
        title: '未检测到配音文件',
        confirmLabel: '去上传配音',
        cancelLabel: '知道了',
      })) {
        setStep(3);
      }
      return;
    }
    if (audioCount < shots.length) {
      if (await confirm(`当前仍有 ${shots.length - audioCount} 个分镜缺少配音，请先前往「3. 分镜」补齐配音后再生成草稿。`, {
        title: '部分分镜缺少配音',
        confirmLabel: '去补齐配音',
        cancelLabel: '知道了',
      })) {
        setStep(3);
      }
      return;
    }
    if (localProj?.storyboard_stale || Object.keys(localProj?.stale_materials || {}).length > 0) {
      const ok = await confirm(
        '当前仍有未确认的变更项（分镜或画风/配音素材），是否立即一键确认沿用并继续导出剪映草稿？',
        { title: '确认沿用并导出', confirmLabel: '一键确认并导出' },
      );
      if (!ok) return;
      const confirmedProj = await confirmAllReminders();
      if (!confirmedProj) return;
    }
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
      const alignBody = shot ? { shot_id: shot.id } : {};
      if (subtitleAlignAsrChoice) {
        const parsedSubAsr = parseAsrSelection(subtitleAlignAsrChoice);
        if (parsedSubAsr.asr_engine) alignBody.asr_engine = parsedSubAsr.asr_engine;
        if (parsedSubAsr.asr_model) alignBody.asr_model = parsedSubAsr.asr_model;
      }
      const response = await api.post(`/api/projects/${localProj.id}/subtitles/align`, alignBody);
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
        const { draft: savedDraft } = await api.put(`/api/projects/${localProj.id}/cover/draft`, draft);
        // Saving a cover draft doesn't advance the project's revision.
        setEditState((current) => {
          if (current.base.id !== localProj.id) return current;
          const base = { ...current.base, cover_draft: savedDraft };
          const local = current.local === current.base ? base : { ...current.local, cover_draft: savedDraft };
          return { ...current, base, local };
        });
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

  const acceptAllMaterials = async (kind = 'all') => {
    setConfirmingReminders(true);
    try {
      const saved = await saveProject(null, true);
      if (!saved) return null;
      const { project: fresh } = await api.post(`/api/projects/${saved.id}/shots/accept-materials`, { kind, updated: saved.updated });
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
      const label = kind === 'image' ? '已一键沿用全部图片' : kind === 'audio' ? '已一键沿用全部配音' : '已一键确认全部素材';
      notify?.(label, 'success');
      return fresh;
    } catch (error) {
      notify?.(error.message || '确认素材失败', 'error');
      return null;
    } finally {
      setConfirmingReminders(false);
    }
  };

  const confirmCurrentStoryboard = async () => {
    setConfirmingReminders(true);
    try {
      const saved = await saveProject(null, true);
      if (!saved) return null;
      const { project: fresh } = await api.post(`/api/projects/${saved.id}/storyboard/confirm`, { updated: saved.updated });
      receiveProject(fresh);
      onProjectUpdated?.(fresh);
      notify?.('已确认沿用当前分镜', 'success');
      return fresh;
    } catch (error) {
      notify?.(error.message || '确认分镜失败', 'error');
      return null;
    } finally {
      setConfirmingReminders(false);
    }
  };

  const confirmAllReminders = async () => {
    setConfirmingReminders(true);
    try {
      let currentProj = await saveProject(null, true);
      if (!currentProj) return null;
      if (currentProj.storyboard_stale && currentProj.shots?.length) {
        const res = await api.post(`/api/projects/${currentProj.id}/storyboard/confirm`, { updated: currentProj.updated });
        if (res?.project) currentProj = res.project;
      }
      if (Object.keys(currentProj.stale_materials || {}).length > 0) {
        const res = await api.post(`/api/projects/${currentProj.id}/shots/accept-materials`, { kind: 'all', updated: currentProj.updated });
        if (res?.project) currentProj = res.project;
      }
      if (videoTitlesStale && (currentProj.hook_title?.trim() || currentProj.person_name?.trim())) {
        const res = await api.post(`/api/projects/${currentProj.id}/video-titles/apply`, {
          updated: currentProj.updated,
          keep_current: true,
        });
        if (res?.project) currentProj = res.project;
      }
      receiveProject(currentProj);
      onProjectUpdated?.(currentProj);
      const nextIgnored = { ...ignoredReminders };
      delete nextIgnored.materials;
      delete nextIgnored.storyboard;
      delete nextIgnored.titles;
      saveIgnoredReminders(nextIgnored);
      notify?.('已一键确认沿用当前变更项', 'success');
      return currentProj;
    } catch (error) {
      notify?.(error.message || '一键确认失败', 'error');
      return null;
    } finally {
      setConfirmingReminders(false);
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
  const originalDescription = localProj.source_video?.description || [intake.description, intake.text, intake.title]
    .map((value) => String(value || '').trim()).find(Boolean) || '';
  const originalTags = localProj.source_video?.tags || [];
  const latestExport = localProj.latest_export;
  const resolveModelLabel = (list, providerId, modelId, fallback = '未配置') => {
    if (!providerId && !modelId) return fallback;
    const composite = providerId && modelId ? `${providerId}::${modelId}` : modelId;
    const hit = list.find((m) => m.value === composite || m.value === modelId);
    return hit?.label || modelId || fallback;
  };
  const handleOpenCoverModal = async () => {
    if (needsIntakeConfirmation(localProj)) {
      setStep(1);
      if (!(await handleApplyIntake())) return;
    }
    if (!localProj?.copy_review?.confirmed || !String(localProj?.draft_text || '').trim()) {
      if (!await confirm('当前还没有新的确认口播稿，继续生成封面将基于现有文案/信息。\n\n点击「确定」继续生成封面，点击「取消」先去确认文案。')) {
        return;
      }
    }
    setCoverOpen(true);
  };

  const defaultImageModelLabel = resolveModelLabel(imageModels, settings?.image_provider_id, settings?.image_model);
  const defaultAudioModelLabel = resolveModelLabel(audioModels, settings?.audio_provider_id, settings?.audio_model);
  const defaultLlmLabel = (role) => {
    const pKey = `${role}_llm_provider_id`;
    const mKey = `${role}_llm_model`;
    return resolveModelLabel(
      llmModels,
      settings?.[pKey] || settings?.llm_provider_id,
      settings?.[mKey] || settings?.llm_model,
    );
  };
  const effectiveImageLabel = resolveModelLabel(
    imageModels,
    '',
    localProj.image_profile_id || localProj.image_model,
    `默认(${defaultImageModelLabel})`,
  );
  const effectiveAudioLabel = resolveModelLabel(
    audioModels,
    '',
    localProj.tts_profile_id || localProj.audio_model,
    `默认(${defaultAudioModelLabel})`,
  );
  const intakeAsrOptions = useMemo(() => buildAsrSelectOptions(settings, { mode: 'intake' }), [settings]);
  const localSubtitleAsrOptions = useMemo(() => buildAsrSelectOptions(settings, { mode: 'local_subtitle' }), [settings]);
  const effectiveIntakeAsr = useMemo(
    () => resolveEffectiveAsr(settings, intakeAsrChoice, { mode: 'intake' }),
    [settings, intakeAsrChoice],
  );
  const effectiveAsrLabel = describeEffectiveAsr(settings, intakeAsrChoice, { mode: 'intake' });
  const projectParent = relatedProjects.find((item) => item.id === localProj.parent_project_id);
  const projectChildren = relatedProjects.filter((item) => item.parent_project_id === localProj.id);
  const invalidParents = new Set([localProj.id]);
  const descendants = [localProj.id];
  for (const parentId of descendants) {
    for (const project of relatedProjects) {
      if (project.parent_project_id === parentId && !invalidParents.has(project.id)) {
        invalidParents.add(project.id);
        descendants.push(project.id);
      }
    }
  }
  const openRelatedProject = async (id) => {
    if (await saveProject(null, true)) onOpenRelatedProject?.(id);
  };
  const effectiveStyleName = artStyles.find((s) => s.id === (localProj.style_id || localProj.art_style))?.name
    || artStyles[0]?.name
    || '默认';

  if (copyWorkspace) {
    return <BookRecreationPanel project={{ ...localProj, cost: projectCost }} updateProject={updateField} llmModels={llmModels}
      saveProject={saveProject} refreshProject={refreshProject} notify={notify} disabled={copyLoading}
      onAdopted={() => setCopyCandidate(null)} onReturnDraft={onReturnDraft} onOpenVersions={onOpenVersions}
      displayedVersion={displayedVersion} onShowCandidate={onShowCandidate} />;
  }

  return (
    <div className={`w-full space-y-3 ${step === 3 ? 'flex h-full flex-col [&>*]:shrink-0' : ''}`}>
      {/* Top Workflow Bar (with merged step progress + global cover entry + right-aligned actions) */}
      {!copyWorkspace && <div className="wb-card sticky top-0 z-30 flex flex-wrap items-center justify-between gap-2.5 bg-white px-3.5 py-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="truncate text-sm font-bold text-slate-800 max-w-[190px]">
            {localProj.name || '未命名项目'}
          </span>
          <span className="rounded-md bg-[#EEF2FF] px-2 py-0.5 text-[11px] font-semibold text-[#4338CA] shrink-0">
            {isLandscape ? '横屏' : '竖屏'} · {localProj.aspect_ratio || '9:16'}
          </span>
          <CopyAssociation key={localProj.id} anchor={localProj.id} revision={savedProject.updated + ':' + linkRevision}
            notify={notify} onChanged={() => { setLinkRevision((v) => v + 1); onDismissReturnedCopy?.(); }} />
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {WORKFLOW_STEPS.map((s) => {
            const active = step === s.id;
            const slotForStep = statusSlots.find((sl) => sl.targetStep === s.id);
            const hasRunning = statusSlots.some((sl) => sl.targetStep === s.id && sl.task);
            const hasErr = statusSlots.some((sl) => sl.targetStep === s.id && !sl.task && slotErrors[sl.key]);
            const badgeText = s.id === 3 && shots.length
              ? `${shots.length}镜`
              : s.id === 2 && (localProj.copy_review?.confirmed || localProj.draft_text?.trim())
                ? '✓'
                : s.id === 4 && (localProj.cover_url || localProj.cover_image)
                  ? '✓'
                  : '';
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => requestStep(s.id)}
                title={slotForStep?.summary || s.label}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition ${
                  active
                    ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold shadow-xs'
                    : 'bg-white border-[#DCE2EE] text-slate-600 hover:bg-slate-50 font-medium'
                }`}
              >
                <span>{s.label}</span>
                {hasRunning ? (
                  <Loader2 className="h-3 w-3 animate-spin text-indigo-600" />
                ) : hasErr ? (
                  <span className="h-2 w-2 rounded-full bg-rose-500" />
                ) : badgeText ? (
                  <span className={`rounded px-1 py-0 text-[10px] font-semibold ${
                    active ? 'bg-indigo-600 text-white' : 'bg-emerald-50 text-emerald-700'
                  }`}>
                    {badgeText}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>

        <div className="ml-auto flex flex-wrap items-center gap-2">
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
          <span className="text-[11px] text-slate-500 min-w-[40px] text-center">
            {saving ? '保存中…' : localProj !== savedProject ? '未保存' : '已保存'}
          </span>
          <button
            type="button"
            onClick={handleOpenCoverModal}
            className="wb-btn-secondary py-1 px-2.5 text-xs"
            title="随时生成或更换视频封面"
          >
            <span className={`inline-block h-2 w-2 rounded-full ${(localProj.cover_url || localProj.cover_image) ? 'bg-emerald-500' : 'bg-slate-300'}`} />
            封面
          </button>
          <button
            type="button"
            disabled={archivingAssets || !(latestExport || fallbackExportPath)}
            onClick={async () => {
              setArchivingAssets(true);
              try {
                const res = await api.post(`/api/projects/${localProj.id}/archive-assets`, {});
                if (res?.project) {
                  receiveProject(res.project);
                  onProjectUpdated?.(res.project);
                }
                notify?.(`相关素材已归档至：${res?.archive_dir || '项目归档目录'}`, 'success');
              } catch (err) {
                notify?.(err.message || '归档素材失败', 'error');
              } finally {
                setArchivingAssets(false);
              }
            }}
            className="wb-btn-secondary py-1 px-2.5 text-xs"
            title={(latestExport || fallbackExportPath) ? '分类保存封面、配音、文案及基本信息' : '请先导出剪映草稿后再归档素材'}
          >
            {archivingAssets ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FolderOpen className="h-3.5 w-3.5" />}
            归档素材
          </button>
          <button type="button" disabled={saving} onClick={() => saveProject()} title="保存项目" className="wb-btn-secondary py-1 px-2.5 text-xs">
            {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
            保存
          </button>
          <button type="button" aria-haspopup="dialog" title="评论区引导"
            onClick={() => commentGuideDialog.current?.showModal()} className="wb-btn-secondary py-1 px-2.5 text-xs">
            <MessageSquareText className="h-3.5 w-3.5" />
            评论引导
          </button>
          <ProjectQueueEntry projectId={localProj.id} save={saveForNextStep}
            notify={notify} onQueued={onProjectQueued} />
          {onRefreshPage && (
            <button
              type="button"
              disabled={refreshingPage}
              onClick={onRefreshPage}
              title="刷新当前页面"
              aria-label="刷新当前页面"
              className="wb-btn-secondary py-1 px-2 text-xs"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshingPage ? 'animate-spin' : ''}`} />
            </button>
          )}
        </div>
      </div>}

      <ProjectCosts cost={projectCost} />

      {needsIntakeConfirmation(localProj) ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-sm text-amber-950">
          <span className="flex items-center gap-2 font-semibold">
            <AlertTriangle className="h-4 w-4 shrink-0" />转写已完成，请先应用到左侧原文，再进入文案或图书二创
          </span>
          <button type="button" className="wb-btn-primary py-1.5 text-xs" onClick={handleApplyIntake}>
            确认转写
          </button>
        </div>
      ) : null}

      {pendingAlignment && !alignmentIgnored ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-sm text-amber-900">
          <span>外部配音已匹配 {pendingAlignment.alignments.length} 镜，等待确认</span>
          <div className="flex items-center gap-1.5">
            <button type="button" className="wb-btn-secondary py-1 px-2.5 text-xs"
              onClick={() => ignoreReminderKeys(['alignment'])}>
              忽略
            </button>
            <button type="button" className="wb-btn-primary py-1.5 text-xs" disabled={applyingAlign}
              onClick={() => { setStep(3); setReviewingAlignment(pendingAlignment); }}>
              确认对齐
            </button>
          </div>
        </div>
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
              onClick={async () =>
                await confirm('备份原项目清单并保留可读分镜后保存？') &&
                saveProject({ confirm_structure_repair: true })
              }
            >
              修复分镜结构
            </button>
          ) : null}
        </div>
      ) : null}

      {(() => {
        const showMaterials = staleEntries.length > 0 && !materialsIgnored;
        const showStoryboard = storyboardStale && !storyboardIgnored;
        const showTitles = videoTitlesStale && !titlesIgnored;
        if (!showMaterials && !showStoryboard && !showTitles) {
          if (!ignoredCount) return null;
          return (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50/90 px-3.5 py-2 text-xs text-slate-600">
              <span>已忽略 {ignoredCount} 项变更提醒（内容再次修改时会自动重新提醒）</span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={restoreIgnoredReminders}
                  className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                >
                  恢复提醒
                </button>
                {(staleEntries.length > 0 || storyboardStale || videoTitlesStale) && (
                  <button
                    type="button"
                    disabled={saving || confirmingReminders}
                    onClick={confirmAllReminders}
                    className="wb-btn-primary py-1 px-2.5 text-[11px]"
                  >
                    {confirmingReminders ? '确认中…' : '一键确认'}
                  </button>
                )}
              </div>
            </div>
          );
        }
        const summaryParts = [];
        if (showMaterials) summaryParts.push(`${staleEntries.length} 项素材（图片 ${staleImageCount} / 配音 ${staleAudioCount}）`);
        if (showStoryboard) summaryParts.push('分镜与当前口播稿');
        if (showTitles) summaryParts.push('视频标题');
        return (
          <section
            className="wb-card border-amber-200 bg-amber-50/75 px-4 py-3 text-xs text-amber-900 space-y-2.5"
            aria-label="需要确认的素材与变更"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div role="status" className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <div>
                  <span className="font-bold">有 {summaryParts.join('、')}与当前输入不再匹配</span>
                  <span className="ml-1.5 text-amber-800">
                    （受分镜文案、提示词、画风、画幅、模型或音色变更影响，可一键确认沿用或一键忽略）
                  </span>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={saving || confirmingReminders}
                  onClick={confirmAllReminders}
                  className="wb-btn-primary py-1 px-2.5 text-[11px]"
                >
                  {confirmingReminders ? '确认中…' : '一键确认'}
                </button>
                <button
                  type="button"
                  disabled={confirmingReminders}
                  onClick={() => ignoreReminderKeys(['materials', 'storyboard', 'titles'])}
                  className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                >
                  一键忽略
                </button>
                <button
                  type="button"
                  onClick={() => setStaleExpanded((v) => !v)}
                  className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-800 hover:bg-amber-50"
                >
                  {staleExpanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                  {staleExpanded ? '收起列表' : '展开详情'}
                </button>
              </div>
            </div>
            {staleExpanded ? (
              <div className="space-y-2 pt-0.5">
                {showStoryboard ? (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-white/80 px-3 py-2">
                    <span className="font-medium text-amber-950">口播稿已修改，当前分镜尚未同步更新</span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button type="button" onClick={handleSplitShots} className="wb-btn-secondary py-1 px-2 text-[11px]">
                        重新生成分镜
                      </button>
                      <button type="button" disabled={saving || confirmingReminders} onClick={confirmCurrentStoryboard} className="wb-btn-primary py-1 px-2 text-[11px]">
                        确认沿用当前分镜
                      </button>
                      <button type="button" onClick={() => ignoreReminderKeys(['storyboard'])} className="wb-btn-secondary py-1 px-2 text-[11px]">
                        忽略
                      </button>
                    </div>
                  </div>
                ) : null}
                {showTitles ? (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-white/80 px-3 py-2">
                    <span className="font-medium text-amber-950">视频标题尚未按最新口播稿确认</span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button type="button" disabled={titleLoading} onClick={() => applyVideoTitles(true)} className="wb-btn-primary py-1 px-2 text-[11px]">
                        确认沿用当前标题
                      </button>
                      <button type="button" onClick={() => ignoreReminderKeys(['titles'])} className="wb-btn-secondary py-1 px-2 text-[11px]">
                        忽略
                      </button>
                    </div>
                  </div>
                ) : null}
                {showMaterials ? (
                  <div className="flex flex-wrap gap-2">
                    {staleImageCount > 1 && (
                      <button
                        type="button"
                        disabled={saving || confirmingReminders}
                        onClick={() => acceptAllMaterials('image')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-teal-300 bg-teal-50 px-2.5 py-1.5 text-xs font-semibold text-teal-900 shadow-sm transition hover:bg-teal-100"
                      >
                        <ImageIcon className="h-3.5 w-3.5 text-[#0D9488]" />
                        全部沿用图片 ({staleImageCount})
                      </button>
                    )}
                    {staleAudioCount > 1 && (
                      <button
                        type="button"
                        disabled={saving || confirmingReminders}
                        onClick={() => acceptAllMaterials('audio')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-1.5 text-xs font-semibold text-indigo-900 shadow-sm transition hover:bg-indigo-100"
                      >
                        <Mic className="h-3.5 w-3.5 text-[#6366F1]" />
                        全部沿用配音 ({staleAudioCount})
                      </button>
                    )}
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
              </div>
            ) : null}
          </section>
        );
      })()}

      {conflicts.length > 0 ? (
        <section
          ref={conflictPanelRef}
          tabIndex={-1}
          className="wb-card border-indigo-200 bg-[#F8FAFF] px-4 py-3.5 text-xs space-y-3"
          aria-label="编辑冲突"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div role="status" className="flex items-start gap-2 text-slate-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#6366F1]" />
              <div>
                <div className="font-bold text-[#3730A3]">
                  {conflicts.length} 项修改需要确认
                </div>
                <p className="text-slate-600">
                  比较两个版本，选定保留的内容后可继续保存。
                </p>
              </div>
            </div>
            {conflicts.length > 1 && <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                onClick={() => setEditState((prev) => resolveProjectEdit(prev, false))}
              >
                保留我的修改
              </button>
              <button
                type="button"
                className="wb-btn-secondary py-1 px-2.5 text-[11px] border-[#6366F1]/40 text-[#4338CA]"
                onClick={() => setEditState((prev) => resolveProjectEdit(prev, true))}
              >
                采用后台版本
              </button>
            </div>}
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
                    <h3 className="font-bold text-slate-800">{formatConflictLabel(item.path, shots)}</h3>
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
                      <div className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words text-xs text-slate-700">
                        {formatConflictValue(localVal)}
                      </div>
                    </div>
                    <div className="rounded-lg border border-indigo-100 bg-[#EEF2FF]/50 p-2">
                      <div className="mb-0.5 text-[10px] font-semibold text-[#4338CA]">后台保存版本</div>
                      <div className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words text-xs text-slate-700">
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
                {unadoptedMedia === null ? '未采纳素材' : '刷新'}
              </button>
              {unadoptedOpen && unadoptedMedia?.length > 0 ? (
                <button
                  type="button"
                  disabled={unadoptedLoading || adoptingCandidates || !Object.values(selectedCandidates).some(Boolean)}
                  onClick={() => adoptCandidates(Object.values(selectedCandidates).filter(Boolean))}
                  className="wb-btn-primary py-1 px-2.5 text-[11px]"
                >
                  {adoptingCandidates ? '正在采纳…' : '批量采纳'}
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

      <dialog ref={commentGuideDialog} aria-labelledby="comment-guide-heading"
        className="m-auto max-h-[90dvh] w-[min(720px,calc(100%-24px))] overflow-y-auto rounded-xl border border-slate-200 bg-white p-0 shadow-xl backdrop:bg-slate-900/45">
      <div className="space-y-3 p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="comment-guide-heading" className="text-sm font-bold text-slate-800">评论区引导文案</h2>
          <button type="button" className="wb-btn-secondary py-1 text-xs"
            onClick={() => commentGuideDialog.current?.close()}>关闭</button>
        </div>
        {localProj.book_name && (
          <p className="text-xs text-slate-600">《{localProj.book_name}》
            {(localProj.book_author || localProj.book_recreation_brief?.author)
              ? ` · ${localProj.book_author || localProj.book_recreation_brief.author}` : ''}
          </p>
        )}
        <div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              disabled={guideGenerating}
              onClick={() => handleGenerateCommentGuides('random', guideCategory)}
              className="wb-btn-secondary py-1 px-2.5 text-xs"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${guideGenerating === 'random' ? 'animate-spin' : ''}`} />
              {guideGenerating === 'random' ? '生成中…' : guideRandomItems.length ? '换一批' : '随机生成 4 条'}
            </button>
            <button
              type="button"
              disabled={guideGenerating}
              onClick={() => handleGenerateCommentGuides('ai', guideCategory)}
              className="wb-btn-primary py-1 px-2.5 text-xs"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {guideGenerating === 'ai' ? 'AI 生成中…' : 'AI 定制评论包'}
            </button>
            <button
              type="button"
              disabled={!localProj.comment_guide?.trim()}
              onClick={() => copyText(localProj.comment_guide || '', '引导文案已复制')}
              className="wb-btn-secondary py-1 px-2.5 text-xs"
            >
              <Copy className="h-3.5 w-3.5" />
              复制主评
            </button>
            {originalDescription ? (
              <button
                type="button"
                onClick={() => {
                  updateField({ comment_guide: originalDescription });
                  notify?.('已将视频简介填入评论引导框', 'success');
                }}
                className="wb-btn-secondary py-1 px-2.5 text-xs text-indigo-700"
              >
                填入视频简介
              </button>
            ) : null}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {[
            ['attached_cart', '已挂商品指路'],
            ['showcase_no_cart', '未挂车进橱窗'],
            ['recommend_reason', '具体推荐理由'],
            ['faq_reply', '读者提问回复'],
            ['series_live', '看下集/直播'],
            ['pinned_followup', '置顶下补充'],
          ].map(([ck, cl]) => (
            <button
              key={ck}
              type="button"
              disabled={Boolean(guideGenerating)}
              aria-pressed={guideCategory === ck}
              onClick={() => handleGenerateCommentGuides('random', ck)}
              className={`rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
                guideCategory === ck
                  ? 'border-indigo-500 bg-indigo-50 text-indigo-800 font-semibold'
                  : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
              }`}
            >
              {cl}
            </button>
          ))}
        </div>

        {guideRandomItems.length > 0 && (
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {guideRandomItems.map((it) => (
              <div key={it.id} className="flex flex-col justify-between gap-1.5 rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold text-slate-700 truncate">{it.name}</span>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      onClick={() => {
                        updateField({ comment_guide: it.text });
                        notify?.('已填入置顶主评', 'success');
                      }}
                      className="rounded border border-indigo-200 bg-white px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700 hover:bg-indigo-50"
                    >
                      用作主评
                    </button>
                    <button
                      type="button"
                      onClick={() => copyText(it.text, '已复制评论引导')}
                      className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[10px] text-slate-700 hover:bg-slate-100"
                    >
                      复制
                    </button>
                  </div>
                </div>
                <p className="text-[11px] leading-relaxed text-slate-700 whitespace-pre-wrap">{it.text}</p>
              </div>
            ))}
          </div>
        )}

        {guideAiPack && (
          <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-3 space-y-2 text-xs">
            <div className="font-bold text-indigo-950">AI 定制评论包</div>
            {guideAiPack.pinned_comment && (
              <div className="flex items-start justify-between gap-2 rounded-lg border border-indigo-100 bg-white p-2">
                <div className="whitespace-pre-wrap text-[11px] text-slate-700"><span className="font-semibold text-indigo-800">置顶主评：</span>{guideAiPack.pinned_comment}</div>
                <button type="button" onClick={() => {
                  updateField({ comment_guide: guideAiPack.pinned_comment });
                  notify?.('已填入置顶主评', 'success');
                }} className="wb-btn-secondary shrink-0 px-2 py-0.5 text-[10px]">用作主评</button>
              </div>
            )}
            {guideAiPack.followup_comment && (
              <div className="flex items-start justify-between gap-2 rounded-lg bg-white p-2 border border-indigo-100">
                <div className="text-[11px] text-slate-700"><span className="font-semibold text-indigo-800">置顶下补充：</span>{guideAiPack.followup_comment}</div>
                <button type="button" onClick={() => copyText(guideAiPack.followup_comment, '已复制补充回复')} className="wb-btn-secondary py-0.5 px-2 text-[10px] shrink-0">复制</button>
              </div>
            )}
            {Array.isArray(guideAiPack.faq_replies) && guideAiPack.faq_replies.length > 0 && (
              <div className="space-y-1">
                {guideAiPack.faq_replies.map((qa, i) => (
                  <div key={i} className="flex items-start justify-between gap-2 rounded-lg bg-white px-2 py-1.5 border border-slate-200">
                    <div className="text-[11px] text-slate-700"><span className="font-semibold text-slate-900">问「{qa.q}」：</span>{qa.a}</div>
                    <button type="button" onClick={() => copyText(qa.a, '已复制回复')} className="wb-btn-secondary py-0.5 px-2 text-[10px] shrink-0">复制</button>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        <label htmlFor="project-comment-guide" className="block text-xs font-semibold text-slate-700">置顶主评</label>
        <textarea
          id="project-comment-guide"
          rows={3}
          value={localProj.comment_guide || ''}
          onChange={(e) => updateField({ comment_guide: e.target.value })}
          placeholder="从候选中选择，或直接填写"
          className="wb-input w-full text-left text-xs leading-relaxed"
        />
      </div>
      </dialog>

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
                  <label className="w-full text-xs font-semibold text-slate-600 sm:w-44">
                    作者
                    <input type="text" value={localProj.book_author || ''} maxLength={80}
                      onChange={(event) => updateField({ book_author: event.target.value })}
                      className="wb-input mt-1" />
                  </label>
                </div>

                <div className="space-y-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-slate-700">内容赛道</span>
                    <SegGroup options={TRACK_OPTIONS} value={localProj.category || 'general'}
                      onChange={(category) => updateField({ category, track: category })} size="xs" />
                  </div>
                  {onOpenRelatedProject && (
                    <div className="space-y-1.5 pb-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <label className="flex min-w-0 items-center gap-2 text-xs font-semibold text-slate-700">
                          关联项目
                          <select value={localProj.parent_project_id || ''} className="wb-select min-w-0 max-w-56 text-xs"
                            aria-describedby="series-relation-purpose" onChange={(event) => updateField({ parent_project_id: event.target.value })}>
                            <option value="">选择上集（可选）</option>
                            {localProj.parent_project_id && !projectParent && <option value={localProj.parent_project_id}>已关联的上集不可用</option>}
                            {relatedProjects.filter((item) => !invalidParents.has(item.id) || item.id === projectParent?.id).map((item) => (
                              <option key={item.id} value={item.id}>{item.title || '未命名项目'}</option>
                            ))}
                          </select>
                        </label>
                        {projectParent && (
                          <button type="button" onClick={() => openRelatedProject(projectParent.id)}
                            className="wb-btn-secondary px-2 py-1 text-xs">打开上集</button>
                        )}
                        {projectChildren.length > 0 && (
                          <details className="text-xs text-slate-700">
                            <summary className="cursor-pointer">后续项目（{projectChildren.length}）</summary>
                            <ul className="mt-1 space-y-1">
                              {projectChildren.map((child) => <li key={child.id}><button type="button"
                                className="text-left text-indigo-700 hover:underline"
                                onClick={() => openRelatedProject(child.id)}>{child.title || '未命名项目'}</button></li>)}
                            </ul>
                          </details>
                        )}
                      </div>
                      <p id="series-relation-purpose" className="text-xs text-slate-600">
                  关联上集后，可跳转到对应项目，默认沿用系列封面风格。
                      </p>
                    </div>
                  )}
                  <label className="block text-xs font-semibold text-slate-600">视频号 / 短视频参考链接</label>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      value={localProj.video_url || ''}
                      onChange={(e) => updateField({ video_url: e.target.value })}
                      placeholder="粘贴视频号分享链接或抖音/小红书链接..."
                      className="wb-input min-w-0 flex-1"
                    />
                    <button
                      type="button"
                      disabled={intakeBusy}
                      onClick={() => handleIntake('all', false)}
                      className="wb-btn-primary shrink-0"
                    >
                      {intakeLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Link2 className="h-4 w-4" />}
                      抓取并识别
                    </button>
                    {onOpenModelSettings && (
                      <button type="button" className="wb-btn-secondary shrink-0 text-xs" disabled={saving}
                        onClick={async () => { if (await saveProject(null, true)) onOpenModelSettings(); }}>
                        采集模型设置
                      </button>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <label className="flex min-w-0 items-center gap-1.5 text-slate-600">
                      <span className="shrink-0 font-semibold">语音识别模型</span>
                      <select
                        aria-label="视频抓取语音识别模型"
                        value={intakeAsrChoice}
                        disabled={intakeBusy}
                        onChange={(e) => setIntakeAsrChoice(e.target.value)}
                        className="wb-select min-w-0 max-w-xs py-1 text-xs"
                      >
                        <option value="">{intakeAsrOptions.defaultLabel}</option>
                        {intakeAsrOptions.groups.map((grp) => (
                          <optgroup key={grp.group} label={grp.group}>
                            {grp.options.map((opt) => (
                              <option key={opt.value} value={opt.value}>{opt.label}</option>
                            ))}
                          </optgroup>
                        ))}
                      </select>
                    </label>
                  </div>
                  <details open className="rounded-lg border border-[#E5E9F2] bg-[#F8FAFC] px-2.5 py-1.5 text-xs">
                    <summary className="cursor-pointer select-none text-[11px] font-semibold text-slate-500">
                      高级抓取选项 · {effectiveAsrLabel}
                    </summary>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        disabled={intakeBusy}
                        onClick={() => handleIntake('fetch', false)}
                        className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                      >
                        ① 仅抓取信息{intake.video_url || intake.asr_url ? '（复用缓存）' : ''}
                      </button>
                      {(intake.video_url || intake.asr_url) ? (
                        <button
                          type="button"
                          disabled={intakeBusy}
                          onClick={() => handleIntake('fetch', true)}
                          className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                        >
                          重新抓取
                        </button>
                      ) : null}
                      <button
                        type="button"
                        disabled={intakeBusy}
                        onClick={() => handleIntake('asr', false)}
                        className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                      >
                        ② 仅识别语音
                      </button>
                      <button
                        type="button"
                        disabled={intakeBusy}
                        onClick={() => handleIntake('calibrate', false)}
                        className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                      >
                        ③ 校准文案
                      </button>
                    </div>
                  </details>
                </div>

                {matchingPendingTranscript(localProj) ? (
                  <div className="rounded-xl border border-amber-200 bg-amber-50/75 p-3.5 space-y-2.5 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 font-bold text-amber-900">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                        {needsIntakeConfirmation(localProj) ? '转写文案待应用' : '新转写文案待确认（当前项目原文已保留）'}
                      </span>
                      {copyButton(intake.pending_transcript, '待确认转写稿')}
                      <button type="button" onClick={handleApplyIntake} className="wb-btn-primary py-1 px-2.5 text-xs">
                        应用到原文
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
                      effectiveIntakeAsr.engine === 'local_whisper'
                        ? ['哼哼猫解析', '下载音轨', '本地Whisper', 'AI校准文案', '写入项目']
                        : effectiveIntakeAsr.engine === 'bailian'
                          ? (isBailianModelAsync(settings, effectiveIntakeAsr.model)
                            ? ['哼哼猫解析', '提交百炼', '云端转写', 'AI校准文案', '写入项目']
                            : ['哼哼猫解析', '下载音轨', '百炼识别', 'AI校准文案', '写入项目'])
                          : ['哼哼猫解析', '提交豆包', '云端转写', 'AI校准文案', '写入项目']
                    }
                    currentStep={intakeTask.currentStep}
                    progress={intakeTask.progress}
                    message={intakeTask.message}
                    startedAt={intakeTask.startedAt}
                    status={intakeTask.status}
                  />
                ) : remoteIntake ? <TaskProgressCard task={remoteIntake} compact /> : null}

                {/* Scraped video info card */}
                {(intake.title || intake.author || intake.direct_url || intake.video_url || intake.description || intake.text) ? (() => {
                  const directUrl = intake.direct_url || intake.video_url || intake.asr_url || '';
                  const descText = originalDescription;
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
                    {intake.title && intake.title.trim() !== descText && (
                      <div className="text-sm font-semibold text-slate-800">{intake.title}</div>
                    )}
                    {(intake.cover_local_path || intake.cover_url || localProj.cover_url || localProj.cover_image || descText) ? (
                      <div className="grid grid-cols-1 gap-3 pt-1 md:grid-cols-12 items-stretch">
                        {/* Left: Original Cover & Generated Cover Side-by-Side */}
                        <div className="grid grid-cols-2 gap-2.5 md:col-span-7">
                          <div className="flex flex-col items-center justify-between gap-1.5 rounded-lg border border-[#E5E9F2] bg-white p-2">
                            {(intake.cover_local_path || intake.cover_url) ? (
                              <button type="button" aria-label="查看原视频封面" title="查看原视频封面"
                                onClick={() => setIntakeCoverPreview({
                                  src: intake.cover_local_path || intake.cover_url,
                                  title: '原视频封面大图',
                                  filename: (localProj.name || '项目') + '-原视频封面',
                                })}
                                className="w-full overflow-hidden rounded-md hover:opacity-90">
                                <img src={mediaUrl(intake.cover_local_path || intake.cover_url)} alt="原视频封面"
                                  className="aspect-[3/4] max-h-56 w-full object-contain" />
                              </button>
                            ) : (
                              <div className="flex aspect-[3/4] max-h-56 w-full items-center justify-center rounded-md border border-dashed border-slate-200 bg-slate-50 text-[11px] text-slate-400">
                                暂无原视频封面
                              </div>
                            )}
                            <span className="text-[11px] font-semibold text-slate-700">原视频封面</span>
                          </div>

                          <div className="flex flex-col items-center justify-between gap-1.5 rounded-lg border border-[#E5E9F2] bg-white p-2">
                            {(localProj.cover_url || localProj.cover_image) ? (
                              <>
                                <button type="button" aria-label="查看新生成封面" title="查看新生成封面"
                                  onClick={() => setIntakeCoverPreview({
                                    src: localProj.cover_url || localProj.cover_image,
                                    title: '新生成封面大图',
                                    filename: (localProj.name || '项目') + '-新生成封面',
                                  })}
                                  className="w-full overflow-hidden rounded-md hover:opacity-90">
                                  <img src={mediaUrl(localProj.cover_url || localProj.cover_image)} alt="新生成封面"
                                    className="aspect-[3/4] max-h-56 w-full object-contain" />
                                </button>
                                <div className="flex w-full items-center justify-between gap-1">
                                  <span className="text-[11px] font-semibold text-[#0D9488]">新生成封面</span>
                                  <button type="button" onClick={handleOpenCoverModal} className="text-[11px] font-medium text-indigo-600 hover:underline">
                                    重新生成
                                  </button>
                                </div>
                              </>
                            ) : (
                              <>
                                <div className="flex aspect-[3/4] max-h-56 w-full flex-col items-center justify-center gap-2 rounded-md border border-dashed border-slate-200 bg-slate-50/70 p-2 text-center">
                                  <span className="text-[11px] text-slate-400">尚未生成新封面</span>
                                  <button type="button" onClick={handleOpenCoverModal} className="wb-btn-primary py-1.5 px-3 text-xs">
                                    生成封面
                                  </button>
                                </div>
                                <span className="text-[11px] font-semibold text-slate-500">新生成封面</span>
                              </>
                            )}
                          </div>
                        </div>

                        {/* Right: Video Description Box */}
                        <div className="flex flex-col rounded-lg border border-[#E5E9F2] bg-white p-2.5 md:col-span-5 max-h-[268px]">
                          <div className="mb-1.5 flex items-center justify-between gap-2 shrink-0">
                            <span className="text-xs font-semibold text-slate-700">原视频简介</span>
                            {descText ? copyButton(descText, '原视频简介') : null}
                          </div>
                          <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1 text-xs leading-5 text-slate-700">
                            <p className="whitespace-pre-wrap break-words">{descText || '暂无简介'}</p>
                            {!!originalTags.length && (
                              <p className="break-words text-indigo-700">{originalTags.map((tag) => `#${tag}`).join(' ')}</p>
                            )}
                          </div>
                        </div>
                      </div>
                    ) : null}
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-slate-200/70">
                      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500">
                        {intake.author ? <span>作者：{intake.author}</span> : null}
                        {statsText ? <span>数据：{statsText}</span> : null}
                        {intake.likes != null ? <span>赞 {intake.likes}</span> : null}
                        {intake.comments != null ? <span>评 {intake.comments}</span> : null}
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          disabled={directSendingToCopy}
                          onClick={handleDirectGoToBookRecreation}
                          className="wb-btn-primary py-1.5 px-3 text-xs font-semibold"
                        >
                          {directSendingToCopy ? '正在跳转…' : '图书二创→'}
                        </button>
                        <button
                          type="button"
                          onClick={() => requestStep(2, true)}
                          className="wb-btn-secondary py-1.5 px-2.5 text-xs"
                        >
                          文案→
                        </button>
                      </div>
                    </div>
                  </div>
                  );
                })() : null}
              </div>

              <section className="wb-card space-y-2 p-4 text-left" aria-label="视频简介">
                <div className="flex flex-wrap items-center gap-2">
                  <label htmlFor="project-video-description" className="text-sm font-bold text-slate-800">视频简介</label>
                  <button
                    type="button"
                    className="wb-btn-primary py-1 px-2.5 text-xs"
                    disabled={extractingDesc || (!(localProj.draft_text || localProj.working_text || '').trim() && !originalDescription.trim())}
                    onClick={handleExtractVideoDescription}
                  >
                    <Sparkles className={`h-3.5 w-3.5 ${extractingDesc ? 'animate-pulse' : ''}`} />
                    {extractingDesc ? '提取中…' : '提取简介'}
                  </button>
                  <button type="button" className="wb-btn-secondary py-1 px-2.5 text-xs"
                    disabled={!originalDescription.trim() || originalDescription === localProj.video_description}
                    onClick={() => {
                      updateField({
                        video_description: originalDescription,
                        ...(originalTags.length ? { video_tags: originalTags } : {}),
                      });
                      notify?.(originalTags.length ? '已填入原视频简介和对标标签' : '已填入原视频简介', 'success');
                    }}>
                    填入原简介
                  </button>
                  {localProj.video_description?.trim() ? copyButton([
                    localProj.video_description,
                    (localProj.video_tags || []).map((tag) => `#${tag}`).join(' '),
                  ].filter(Boolean).join('\n\n'), '视频简介和话题') : null}
                </div>
                <textarea id="project-video-description" rows={3}
                  value={localProj.video_description || ''}
                  onChange={(event) => updateField({ video_description: event.target.value })}
                  placeholder="填写发布视频时使用的简介"
                  className="wb-input w-full text-left text-xs leading-relaxed" />
                {!!localProj.video_tags?.length && (
                  <p className="break-words text-xs text-indigo-700">{localProj.video_tags.map((tag) => `#${tag}`).join(' ')}</p>
                )}
              </section>
            </div>

            {/* Right: Project Progress Overview + Canvas, Visual & Audio Settings */}
            <div className="space-y-4 lg:col-span-5">
              {/* Project Progress & Active Engine Overview */}
              <div className="wb-card p-4 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-bold text-slate-800">项目进度与当前配置概览</span>
                  <span className="text-[11px] text-slate-500">
                    {localProj.updated ? `最近更新：${String(localProj.updated).slice(0, 16).replace('T', ' ')}` : '新建项目'}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <button
                    type="button"
                    onClick={() => requestStep(2)}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-2 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40"
                  >
                    <div className="text-[11px] font-semibold text-slate-500">口播文案</div>
                    <div className="mt-0.5 text-xs font-bold text-slate-900">
                      {draftChars ? `${draftChars} 字` : sourceChars ? `原文 ${sourceChars} 字` : '未填写'}
                    </div>
                    <div className={`mt-0.5 text-[11px] ${localProj.copy_review?.confirmed ? 'text-emerald-700' : 'text-amber-700'}`}>
                      {localProj.copy_review?.confirmed ? '已确认' : draftChars ? '待确认' : '去填写 →'}
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => requestStep(3)}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-2 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40"
                  >
                    <div className="text-[11px] font-semibold text-slate-500">分镜与素材</div>
                    <div className="mt-0.5 text-xs font-bold text-slate-900">
                      {shots.length ? `${shots.length} 镜` : '未拆镜'}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-600">
                      {shots.length ? `图 ${imageCount}/${shots.length} · 音 ${audioCount}/${shots.length}` : '去分镜 →'}
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={handleOpenCoverModal}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-2 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40"
                  >
                    <div className="text-[11px] font-semibold text-slate-500">封面</div>
                    <div className="mt-0.5 text-xs font-bold text-slate-900 truncate">
                      {hasCover ? '已生成封面' : '未生成封面'}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-600 truncate">
                      {localProj.intake_info?.cover_main_title || localProj.cover_config?.main_title || '点击配置 →'}
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => requestStep(4)}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-2 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40"
                  >
                    <div className="text-[11px] font-semibold text-slate-500">剪映导出</div>
                    <div className="mt-0.5 text-xs font-bold text-slate-900">
                      {latestExport?.draft_path ? '已生成草稿' : '待剪辑合成'}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-600">
                      {localProj.aspect_ratio || '9:16'} · {localProj.resolution || '2K'}
                    </div>
                  </button>
                </div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-slate-50 px-2.5 py-1.5 text-[11px] text-slate-600 border border-slate-100">
                  <span><strong className="text-slate-700">转写：</strong>{effectiveAsrLabel}</span>
                  <span><strong className="text-slate-700">生图：</strong>{effectiveImageLabel}</span>
                  <span><strong className="text-slate-700">配音：</strong>{effectiveAudioLabel}</span>
                  <span><strong className="text-slate-700">画风：</strong>{effectiveStyleName}</span>
                </div>
              </div>

              <div className="wb-card p-4 space-y-3 flex flex-col justify-between">
              <div className="space-y-3">
                <div className="text-sm font-bold text-slate-800">画面与配音设置</div>

                <div className="flex flex-wrap items-end gap-3">
                  <div>
                    <div className="mb-1 text-xs font-semibold text-slate-600">画布方向</div>
                    <SegGroup
                      size="xs"
                      value={isLandscape ? 'landscape' : 'portrait'}
                      onChange={handleOrientationChange}
                      options={[
                        { value: 'portrait', label: '竖屏' },
                        { value: 'landscape', label: '横屏' },
                      ]}
                    />
                  </div>
                  <div>
                    <div className="mb-1 text-xs font-semibold text-slate-600">比例</div>
                    <SegGroup
                      options={['9:16', '3:4', '16:9', '4:3']}
                      value={localProj.aspect_ratio || '9:16'}
                      onChange={handleRatioChange}
                      size="xs"
                    />
                  </div>
                  <div>
                    <div className="mb-1 text-xs font-semibold text-slate-600">清晰度</div>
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

                <details className="rounded-xl border border-slate-200 bg-slate-50/50 px-3 py-2">
                  <summary className="cursor-pointer select-none text-xs font-bold text-slate-700">
                    高级模型设置（文案 / 分镜 / 校准）
                  </summary>
                  <fieldset className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-3">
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
                            <option value="">跟随系统默认（{defaultLlmLabel(role)}）</option>
                            {llmModels.map((model) => <option key={model.value} value={model.value}>{model.label}</option>)}
                          </select>
                        </label>
                      );
                    })}
                  </fieldset>
                </details>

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
                      <option value="">跟随系统默认（{defaultImageModelLabel}）</option>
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
                      <option value="">跟随系统默认（{defaultAudioModelLabel}）</option>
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
                  onClick={() => requestStep(2, true)}
                  className="wb-btn-next"
                >
                  下一步：文案
                  <ArrowRight className="h-4 w-4" />
                </button>
              </div>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* ================================================================= */}
      {/* STEP 2: 文案 (1:1 等宽左右双栏)                                    */}
      {/* ================================================================= */}
      {step === 2 ? (
        <div className="space-y-2.5">
          <div className="wb-card px-3.5 py-2">
            <RecreationCosts cost={projectCost} />
          </div>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <section aria-label="制作稿与确认" className="wb-card min-w-0 space-y-2.5 p-3">
              <ProjectCopyPanel
                linkRevision={linkRevision}
                onUnlinked={() => setLinkRevision((v) => v + 1)}
                inline
                project={localProj}
                savedProject={savedProject}
                saveProject={(patch, silent) => needsIntakeConfirmation(localProj) ? handleApplyIntake() : saveProject(patch, silent)}
                onSend={onSendCopy}
                onOpenLibrary={onOpenCopyLibrary}
                notify={notify}
                returnedCopy={returnedCopy}
                onDismissReturnedCopy={onDismissReturnedCopy}
                onAdopted={(fresh) => {
                  receiveProject(fresh);
                  onProjectUpdated?.(fresh);
                }}
              />
              <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2">
                <label className="inline-flex items-center gap-1 text-[11px] text-slate-600">
                  相似度
                  <input type="number" min="0" max="100" step="0.01" className="wb-input w-14 py-0.5 px-1.5 text-[11px]"
                    value={similarity} onChange={(e) => setSimilarity(e.target.value)} />
                  %
                </label>
                <button type="button" className="wb-btn-secondary py-1 px-2 text-[11px]" disabled={saving} onClick={confirmCopy}>
                  <CheckCircle2 className="h-3 w-3 text-[#0D9488]" />确认口播稿
                </button>
                <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                  localProj.copy_review?.confirmed && localProj.draft_text === savedProject?.draft_text
                    ? 'bg-emerald-50 text-emerald-700'
                    : 'bg-amber-50 text-amber-800'
                }`}>
                  {localProj.copy_review?.confirmed && localProj.draft_text === savedProject?.draft_text ? '已确认' : '待确认'}
                </span>
                {activeWenpp?.status === 'completed' && (
                  <span className="text-[10px] text-slate-500">
                    {wenppStale ? '文PP已过期' : `文PP ${activeWenpp.similarity}%`}
                  </span>
                )}
              </div>
            </section>

            {/* 配音易错字谐音表 */}
            <section aria-label="配音易错字谐音表" className="wb-card flex min-w-0 flex-col gap-2 border-indigo-200/80 bg-indigo-50/30 p-3">
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <span className="text-xs font-bold text-indigo-950">
                    配音易错字谐音表
                    {localProj.voice_script?.trim() ? (
                      <span className="ml-2 rounded bg-teal-100 px-1.5 py-0.5 text-[10px] font-medium text-teal-800">
                        已同步配音文案
                      </span>
                    ) : null}
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowLegacyCopyTools((v) => !v)}
                    className="rounded px-1.5 py-0.5 text-[11px] font-medium text-slate-500 hover:bg-white hover:text-slate-800"
                  >
                    {showLegacyCopyTools ? '收起旧工具 ▴' : '旧工具 ▾'}
                  </button>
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
                      placeholder="原词"
                      value={newPronSrc}
                      onChange={(e) => setNewPronSrc(e.target.value)}
                      className="wb-input w-20 py-0.5 px-2 text-[11px]"
                    />
                    <span className="text-xs text-slate-400">→</span>
                    <input
                      type="text"
                      placeholder="谐音"
                      value={newPronDst}
                      onChange={(e) => setNewPronDst(e.target.value)}
                      className="wb-input w-20 py-0.5 px-2 text-[11px]"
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
                <div className="mt-auto flex flex-wrap items-center justify-end gap-1.5 border-t border-indigo-100 pt-2">
                  <button
                    type="button"
                    disabled={!(localProj.draft_text || localProj.source_text || '').trim()}
                    onClick={async () => {
                      const txt = localProj.draft_text || localProj.source_text || '';
                      await navigator.clipboard?.writeText(txt);
                      notify?.('已复制「字幕正文」（保留正确汉字）', 'success');
                    }}
                    className="wb-btn-secondary py-0.5 px-2 text-[11px]"
                  >
                    复制字幕
                  </button>
                  <button
                    type="button"
                    disabled={!(localProj.voice_script || localProj.draft_text || localProj.source_text || '').trim()}
                    onClick={() => {
                      const txt = localProj.voice_script?.trim()
                        ? applyPronunciationMap(localProj.voice_script)
                        : applyPronunciationMap(localProj.draft_text || localProj.source_text || '');
                      copyText(txt, localProj.voice_script?.trim() ? '已复制「配音文案」' : '已复制「配音稿」（已替换谐音字）');
                    }}
                    className="wb-btn-secondary py-0.5 px-2 text-[11px]"
                  >
                    复制配音
                  </button>
                  <button type="button" className="wb-btn-next shrink-0 py-1 px-2.5 text-[11px]" disabled={saving}
                    onClick={() => requestStep(3, true)}>
                    下一步：分镜 →
                  </button>
                </div>
              </section>
          </div>

          {showLegacyCopyTools && (
          <section aria-label="旧版改写与文PP查重工具" className="wb-card px-3.5 py-2.5 space-y-2.5">
            <div className="space-y-3 border-t border-[#EEF1F7] pt-3">
              <div className="flex flex-wrap items-center gap-2">
                <select aria-label="旧版改写文案模型" value={localProj.llm_models?.copy || ''}
                  onChange={(event) => updateField({ llm_models: { ...localProj.llm_models, copy: event.target.value } })}
                  className="wb-select w-auto py-1 text-xs">
                  <option value="">跟随默认</option>
                  {llmModels.map((model) => <option key={model.value} value={model.value}>{model.label}</option>)}
                </select>
                <button
                  type="button"
                  onClick={() => updateField({ draft_text: localProj.source_text || '' })}
                  className="wb-btn-secondary py-1.5 text-xs"
                >
                  沿用原文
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
                    <option value="">默认提示词</option>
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
                      {copyCandidate.requires_ack ? '核对并应用' : '应用'}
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
                    {showFlaggedInput ? '收起标红降重' : '标红句降重'}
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
                          {showWenppEvidence ? '收起检测截图' : '检测截图'}
                        </button>
                      ) : null}
                      <button
                        type="button"
                        disabled={copyLoading}
                        onClick={() => handleTargetedRevise(manualFlaggedText)}
                        className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                      >
                        <Sparkles className="h-3 w-3" />
                        定向降重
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
          </section>
          )}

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
                aria-label="二创工作稿"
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
                setUploadTimelineSpeed(timelineSpeed);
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
          <div ref={step3ToolbarRef} className="wb-card flex shrink-0 flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" disabled={shotBusy.split || Boolean(activeTaskStatus('split', ''))} onClick={handleSplitShots} className="wb-btn-secondary py-1.5 text-xs">
                {shotBusy.split ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Scissors className="h-3.5 w-3.5" />}
                {taskButtonText(activeTaskStatus('split', '') || (shotBusy.split ? 'running' : ''),
                  shots.length ? '重新生成分镜' : '拆分分镜', shots.length ? '正在重新生成' : '正在拆分')}
              </button>
              <select aria-label="分镜生成方式" className="wb-select w-auto py-1.5 text-xs"
                value={splitMode} disabled={shotBusy.split} onChange={(event) => setSplitMode(event.target.value)}>
                <option value="paragraph">段落醒图</option>
                <option value="natural">按自然段</option>
                <option value="ai">AI 自动</option>
              </select>
              {splitMode === 'ai' && (
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <select aria-label="每镜字数" value={shotLengthMode} disabled={shotBusy.split}
                    onChange={(event) => setShotLengthMode(event.target.value)} className="wb-select w-auto py-1 text-xs">
                    <option value="auto">每镜字数自动</option>
                    <option value="custom">自定义每镜字数</option>
                  </select>
                  {shotLengthMode === 'custom' && (
                    <>
                      <input aria-label="每镜最少字数" type="number" min={15} max={180} value={shotMinChars}
                        onChange={(event) => setShotMinChars(event.target.value)} className="wb-input w-16 py-1 text-xs" />
                      <span>～</span>
                      <input aria-label="每镜最多字数" type="number" min={20} max={200} value={shotMaxChars}
                        onChange={(event) => setShotMaxChars(event.target.value)} className="wb-input w-16 py-1 text-xs" />
                    </>
                  )}
                </div>
              )}
              <button type="button" className="wb-btn-secondary py-1.5 text-xs"
                disabled={!shots.length && !(localProj.voice_script || localProj.draft_text || localProj.source_text || '').trim()}
                title="复制配音文案（优先读取已同步的配音版）"
                onClick={() => {
                  const voiceoverText = localProj.voice_script?.trim()
                    || (!storyboardStale && shots.map((shot) => shot.narration || shot.text || '').filter(Boolean).join('\n\n'))
                    || localProj.draft_text
                    || localProj.source_text
                    || '';
                  copyText(
                    applyPronunciationMap(voiceoverText),
                    '配音文案已复制',
                  );
                }}>
                <Copy className="h-3.5 w-3.5" />复制配音
              </button>
              <button type="button" disabled={!shots.length || (Boolean(batchImageStatus) && batchImageStatus !== 'queued')}
                onClick={() => handleGenerateImages('batch')} className="wb-btn-primary py-1.5 text-xs">
                <Layers className="h-3.5 w-3.5" />
                {taskButtonText(batchImageStatus, BATCH_IMAGE_TITLE, '批量生图中')}
              </button>
              <button type="button" disabled={isActiveTaskStatus(audioTask?.status) || applyingAlign || Boolean(reviewingAlignment)}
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
              <select
                aria-label="字幕识别模型"
                value={subtitleAlignAsrChoice}
                disabled={aligningShotSubtitles || Boolean(subtitleBusyShotId)}
                onChange={(e) => setSubtitleAlignAsrChoice(e.target.value)}
                className="wb-select max-w-48 py-1 text-xs"
                title="选择批量/单镜字幕校准使用的语音识别模型"
              >
                <option value="">{localSubtitleAsrOptions.defaultLabel}</option>
                {localSubtitleAsrOptions.groups.map((grp) => (
                  <optgroup key={grp.group} label={grp.group}>
                    {grp.options.map((opt) => (
                      <option key={opt.value} value={opt.value}>{opt.label}</option>
                    ))}
                  </optgroup>
                ))}
              </select>
              {shots.length > 0 && (
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px]">
                  {[
                    ['all', `全部 (${shots.length})`],
                    ['no_image', `未生图 (${shots.filter((s) => !(s.image_url || s.image_path)).length})`],
                    ['no_audio', `未配音 (${shots.filter((s) => !(s.audio_url || s.audio_path)).length})`],
                  ].map(([fk, fl]) => (
                    <button
                      key={fk}
                      type="button"
                      onClick={() => setShotFilter(fk)}
                      className={`rounded-md px-2 py-0.5 font-medium transition ${
                        shotFilter === fk ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-white'
                      }`}
                    >
                      {fl}
                    </button>
                  ))}
                </div>
              )}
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
              {compactStep3More ? (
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
              ) : (
                <>
                  <button type="button" disabled={!shots.length || (Boolean(firstImageStatus) && firstImageStatus !== 'queued')} onClick={() => handleGenerateImages('first')} className="wb-btn-secondary py-1.5 text-xs">
                    {taskButtonText(firstImageStatus, '生首镜图', '首镜图处理中')}
                  </button>
                  <button type="button" disabled={!shots.length || Boolean(activeTaskStatus('prompts', ''))} onClick={handleBatchPrompts} className="wb-btn-secondary py-1.5 text-xs">
                    批量补提示词
                  </button>
                </>
              )}
            </div>
            <button type="button" onClick={() => requestStep(4)} className="wb-btn-next py-1.5 text-xs">下一步：剪辑 →</button>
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
                      <TaskProgressCard key={key} task={task} shots={shots} compact />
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
                    {localProj?.long_shot_warnings?.length && !longShotsIgnored ? (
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
                {longShotExpanded && localProj?.long_shot_warnings?.length && !longShotsIgnored ? (
                  <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-amber-200 bg-amber-50/80 px-3 py-2 text-[11px] text-amber-900">
                    <span>第 {localProj.long_shot_warnings.map((w) => `${w.shot_index}（${w.char_count}字/${w.duration_seconds}s）`).join('、')} 镜建议适当拆分或留意画面停留过长。</span>
                    <button type="button" onClick={() => ignoreReminderKeys(['longShots'])} className="rounded border border-amber-300 bg-white px-2 py-0.5 text-[11px] font-medium text-amber-800 hover:bg-amber-100">
                      忽略
                    </button>
                  </div>
                ) : null}
                <div aria-label="镜头内容" className="storyboard-shot-scroll divide-y divide-slate-100 overflow-y-auto">
                  {shots.map((shot, index) => {
                    if (shotFilter === 'no_image' && (shot.image_url || shot.image_path)) return null;
                    if (shotFilter === 'no_audio' && (shot.audio_url || shot.audio_path)) return null;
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
                    {activeShot.audio_path && activeShot.duration_us ? (
                      <span className="text-slate-600">
                        {(activeShot.duration_us / (1e6 * timelineSpeed * (activeShot.timeline_speed ?? 1))).toFixed(1)} 秒
                      </span>
                    ) : null}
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
                    <TimelineSpeedControl label="本镜速度" value={activeShot.timeline_speed}
                      onChange={(rate) => updateActiveShot({ timeline_speed: rate })} />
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
        const duration = shots.reduce((total, shot) =>
          total + Math.round((shot.duration_us || 0) / (timelineSpeed * (shot.timeline_speed ?? 1))), 0);
        return (
        <div className="space-y-3">
          <div className="wb-card flex flex-wrap items-center gap-x-4 gap-y-2 px-3.5 py-2.5">
            <TimelineSpeedControl label="整体速度" value={timelineSpeed}
              onChange={(rate) => updateField({ timeline_speed: rate })} />
            {duration > 0 ? <span className="text-xs tabular-nums text-slate-500">成片时长 {(duration / 1e6).toFixed(1)} 秒</span> : null}
          </div>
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
                    {titleLoading ? '正在处理…' : '生成标题'}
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
              {videoTitlesStale && !titlesIgnored ? (
                <div role="status" className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900">
                  <span>当前标题尚未按这版口播稿确认，请生成候选或确认沿用。</span>
                  <div className="flex items-center gap-1.5">
                    <button type="button" disabled={titleLoading} onClick={() => applyVideoTitles(true)} className="rounded bg-amber-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-amber-700 disabled:opacity-50">
                      一键确认
                    </button>
                    <button type="button" onClick={() => ignoreReminderKeys(['titles'])} className="rounded border border-amber-300 bg-white px-2 py-0.5 text-[11px] font-medium text-amber-800 hover:bg-amber-100">
                      忽略
                    </button>
                  </div>
                </div>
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
                          <option value="">添加配乐</option>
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
                  生成剪映草稿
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
        coverStyles={settings?.cover_styles}
        defaultCoverStyle={settings?.default_cover_style}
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
          const isVisualOnly = Boolean(payload?.visual_only);
          beginTask('cover-suggest', isVisualOnly ? '提取封面画面内容' : '提取副标题和画面内容');
          setCoverSuggesting(true);
          try {
            if (!(await saveProject(null, true))) throw new Error('请先保存项目');
            const res = await api.post(`/api/projects/${localProj.id}/cover/suggest`, payload);
            let plan = res;
            if (res?.task_id) {
              const done = await followTask('cover-suggest', res);
              plan = done?.result || done;
            }
            notify?.(isVisualOnly ? '已提取封面画面内容' : '已提取副标题和画面内容', 'success');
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
              <TimelineSpeedControl label="整体速度" value={uploadTimelineSpeed} onChange={setUploadTimelineSpeed} />
            </div>

            <div className="space-y-1.5">
              <label className="block text-xs font-semibold text-slate-600">语音识别模型</label>
              <select
                aria-label="录音对齐语音识别模型"
                value={alignAsrChoice}
                onChange={(e) => setAlignAsrChoice(e.target.value)}
                className="wb-select w-full text-xs"
              >
                <option value="">{localSubtitleAsrOptions.defaultLabel}</option>
                {localSubtitleAsrOptions.groups.map((grp) => (
                  <optgroup key={grp.group} label={grp.group}>
                    {grp.options.map((opt) => (
                      <option key={opt.value} value={opt.value}>{opt.label}</option>
                    ))}
                  </optgroup>
                ))}
              </select>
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
                识别并对齐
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

      {reviewingAlignment ? <AlignConfirmModal
        open
        onClose={() => setReviewingAlignment(null)}
        alignments={reviewingAlignment.alignments}
        sourceUrl={mediaUrl(reviewingAlignment.session_id || reviewingAlignment.audio_path)}
        playbackRate={timelineSpeed}
        shotRates={shots.map((shot) => shot.timeline_speed ?? 1)}
        onConfirm={handleApplyAlignment}
        applying={applyingAlign}
        progressTask={audioTask}
      /> : null}
    </div>
  );
}
