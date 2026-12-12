import { useConfirm } from './components/ConfirmDialog';
import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Home,
  Clapperboard,
  Image as ImageIcon,
  Layers,
  Loader2,
  Mic,
  Captions,
  RefreshCw,
  Sparkles,
  History,
  Settings,
  StopCircle,
  Plus,
  PanelLeftClose,
  PanelLeftOpen,
  Power,
  X,
  XCircle,
} from 'lucide-react';
import { api, pollTask, mediaUrl } from './api';
import { providerModelOptions } from './providerModels';
import { isCurrentProjectSnapshot } from './projectMerge';
import { Toast } from './components/UiKit';
import { formatQueueTaskTitle } from './taskLabels';
import { ProjectQueueList } from './components/ProjectQueue';
import { getTaskOutcome, isActiveTaskListStatus } from './taskStatus';
import HomePage from './pages/HomePage';

const StudioPage = lazy(() => import('./pages/StudioPage'));
const CopyLibraryPage = lazy(() => import('./pages/CopyLibraryPage'));
const SubtitleToolPage = lazy(() => import('./pages/SubtitleToolPage'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));
const ImageLabPage = lazy(() => import('./pages/ExtraPages').then((pages) => ({ default: pages.ImageLabPage })));
const AudioLabPage = lazy(() => import('./pages/ExtraPages').then((pages) => ({ default: pages.AudioLabPage })));
const PromptsPage = lazy(() => import('./pages/ExtraPages').then((pages) => ({ default: pages.PromptsPage })));
const RecordsPage = lazy(() => import('./pages/ExtraPages').then((pages) => ({ default: pages.RecordsPage })));

const NAV_ITEMS = [
  { id: 'home', label: '首页', icon: Home },
  { id: 'studio', label: '视频制作', icon: Clapperboard },
  { id: 'copy', label: '二创', icon: Sparkles },
  { id: 'image', label: '生图', icon: ImageIcon },
  { id: 'audio', label: '配音', icon: Mic },
  { id: 'subtitle', label: '转字幕', icon: Captions },
  { id: 'prompts', label: '提示词', icon: Sparkles },
  { id: 'records', label: '记录', icon: History },
  { id: 'settings', label: '设置', icon: Settings },
];

const THREE_DAYS_MS = 3 * 24 * 60 * 60 * 1000;

function formatQueueTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  return `${mm}-${dd} ${hh}:${mi}`;
}

const queueCategories = {
  text: ['rewrite', 'copy_preflight', 'book_recreation', 'book_cover_titles', 'split', 'video_titles', 'prompts', 'cover_extract', 'reference_image_analysis', 'whisper_calibrate'],
  image: ['images', 'cover_generate', 'lab_image'],
  audio: ['tts', 'lab_tts'],
  export: ['export'],
};

class AppErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidCatch(error, info) {
    console.error('UI Render Error:', error, info);
  }
  render() {
    if (this.state.error) {
      return (
        <div className="flex h-screen w-screen items-center justify-center bg-[#F5F7FB] p-6">
          <div className="max-w-lg rounded-2xl border border-rose-200 bg-white p-6 shadow-lg space-y-3">
            <h2 className="text-base font-bold text-rose-700">页面渲染发生异常</h2>
            <p className="rounded-lg bg-rose-50 p-3 font-mono text-xs text-rose-800 break-all">
              {String(this.state.error?.message || this.state.error)}
            </p>
            <button
              type="button"
              onClick={() => {
                this.setState({ error: null });
                window.location.reload();
              }}
              className="wb-btn-primary text-xs"
            >
              重载
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  const confirm = useConfirm();
  const [nav, setNav] = useState('home');
  const [collapsed, setCollapsed] = useState(false);

  const [projectQuery, setProjectQuery] = useState({ page: 1, pageSize: 25, keyword: '' });
  const [projectPage, setProjectPage] = useState({ projects: [], page: 1, total: 0, total_pages: 1 });
  const [projectRefresh, setProjectRefresh] = useState(0);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [projectLoadError, setProjectLoadError] = useState('');
  const [projectsChecking, setProjectsChecking] = useState(false);
  const [activeProject, setActiveProject] = useState(null);
  const [studioStartStep, setStudioStartStep] = useState(1);
  const [alignmentRequest, setAlignmentRequest] = useState(null);
  const [copyLocation, setCopyLocation] = useState({ documentId: '', returnProjectId: '' });
  const [returnedCopy, setReturnedCopy] = useState(null);
  const projectNavigation = useRef(0);
  const [projectDirty, setProjectDirty] = useState(false);
  const [pageRefreshKey, setPageRefreshKey] = useState(0);
  const [refreshingPage, setRefreshingPage] = useState(false);
  const [restartingWorkbench, setRestartingWorkbench] = useState(false);

  const [settings, setSettings] = useState(null);
  const [providers, setProviders] = useState([]);
  const [prompts, setPrompts] = useState([]);
  const [stylesList, setStylesList] = useState([]);
  const [commentTemplates, setCommentTemplates] = useState([]);
  const [configErrors, setConfigErrors] = useState({});
  const [queueTasks, setQueueTasks] = useState([]);
  const [projectTitleMap, setProjectTitleMap] = useState({});
  const [projectPlans, setProjectPlans] = useState([]);
  const [queueCategory, setQueueCategory] = useState('all');
  const [queueOpen, setQueueOpen] = useState(false);
  const [queueLoading, setQueueLoading] = useState(false);
  const [expandedQueueIds, setExpandedQueueIds] = useState({});

  const [toasts, setToasts] = useState([]);

  const notify = useCallback((message, type = 'success') => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setToasts((prev) => {
      if (type === 'error') {
        return prev.some((toast) => toast.type === type && toast.message === message)
          ? prev
          : [...prev, { id, message, type }];
      }
      // 普通提示仅保留最新 1 条，避免连续点击时堆叠遮挡页面
      return [...prev.filter((toast) => toast.type === 'error'), { id, message, type }];
    });
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, type === 'error' ? 6000 : 2000);
  }, []);

  const dismissToast = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const refreshProjects = () => setProjectRefresh((current) => current + 1);
  const activeIntakes = useRef(new Set());
  const activeRecreations = useRef(new Set());
  const completedProjectTasks = useRef(null);
  const [costRevision, setCostRevision] = useState(0);
  useEffect(() => {
    const next = new Set(queueTasks.filter((task) => task.type === 'intake' && isActiveTaskListStatus(task.status))
      .map((task) => task.id));
    const recreations = new Set(queueTasks.filter((task) => task.type === 'book_recreation' && isActiveTaskListStatus(task.status))
      .map((task) => task.id));
    const recreationChanged = recreations.size !== activeRecreations.current.size
      || [...recreations].some((id) => !activeRecreations.current.has(id));
    const completed = new Set(queueTasks.filter((task) => task.project_id && !isActiveTaskListStatus(task.status))
      .map((task) => `${task.id}:${task.status}`));
    const costsChanged = completedProjectTasks.current && [...completed].some((id) => !completedProjectTasks.current.has(id));
    if (costsChanged) setCostRevision((revision) => revision + 1);
    if (costsChanged || recreationChanged || queueTasks.some((task) => activeIntakes.current.has(task.id) && task.status === 'succeeded')) {
      setProjectRefresh((current) => current + 1);
    }
    activeIntakes.current = next;
    activeRecreations.current = recreations;
    completedProjectTasks.current = completed;
  }, [queueTasks]);

  useEffect(() => {
    if (nav !== 'home') return undefined;
    const controller = new AbortController();
    setProjectsLoading(true);
    setProjectLoadError('');
    setProjectsChecking(false);
    const { page, pageSize, keyword } = projectQuery;
    const params = new URLSearchParams({ page, page_size: pageSize, q: keyword.trim() });
    const getPage = (query, timeout) => api.get(`/api/projects/page?${query}`, {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(timeout)]),
    });
    const loadPage = async () => {
      let summary;
      try {
        summary = await getPage(`${params}&include_preflight=false`, 10_000);
        if (!controller.signal.aborted) setProjectPage(summary);
      } catch (err) {
        if (!controller.signal.aborted) {
          setProjectLoadError(err.name === 'TimeoutError' ? '项目列表加载超时，请刷新重试' : err.message || '加载项目列表失败');
        }
      } finally {
        if (!controller.signal.aborted) setProjectsLoading(false);
      }
      if (controller.signal.aborted || !summary?.projects?.length) return;
      setProjectsChecking(true);
      try {
        const detailed = await getPage(params, 20_000);
        if (!controller.signal.aborted) setProjectPage(detailed);
      } catch {
        // The rows remain usable and the unfinished check can be retried with Refresh.
      } finally {
        if (!controller.signal.aborted) setProjectsChecking(false);
      }
    };
    const timer = keyword.trim() ? setTimeout(loadPage, 180) : null;
    if (timer === null) void loadPage();
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [nav, projectQuery, projectRefresh]);

  const loadConfig = useCallback(async () => {
    const [settingsResult, promptsResult] = await Promise.allSettled([api.get('/api/settings'), api.get('/api/prompts')]);
    const sRes = settingsResult.value;
    const prRes = promptsResult.value;
    const errors = {
      settings: settingsResult.status === 'rejected' ? settingsResult.reason?.message || '系统设置读取失败' : '',
      prompts: promptsResult.status === 'rejected' ? promptsResult.reason?.message || '提示词与画风读取失败' : '',
    };
    setConfigErrors(errors);
    if (errors.settings) notify(errors.settings, 'error');
    if (errors.prompts) notify(errors.prompts, 'error');
    if (sRes) {
      setSettings(sRes);
      setProviders(Array.isArray(sRes.profiles) ? sRes.profiles : []);
      setCommentTemplates(Array.isArray(sRes.comment_templates) ? sRes.comment_templates : []);
    }
    if (prRes) {
      const rawPrompts = prRes.prompts;
      const pArr = Array.isArray(rawPrompts)
        ? rawPrompts
        : rawPrompts && typeof rawPrompts === 'object'
        ? Object.entries(rawPrompts).map(([id, item]) => ({ id, ...(item || {}) }))
        : [];
      setPrompts(pArr);
      setStylesList(Array.isArray(prRes.styles) ? prRes.styles : []);
    }
  }, [notify]);

  const loadQueueTasks = useCallback(async (manual = false) => {
    if (manual) setQueueLoading(true);
    try {
      const [res, projectRes] = await Promise.all([
        api.get('/api/tasks?include_project_titles=true&summary=true'),
        api.get('/api/project-queue'),
      ]);
      const list = Array.isArray(res) ? res : res?.tasks || res?.items || [];
      setQueueTasks(list);
      setProjectTitleMap(res?.project_titles || {});
      setProjectPlans(projectRes.plans || []);
    } catch (error) {
      if (manual) notify(error.message || '读取任务队列失败', 'error');
    } finally {
      if (manual) setQueueLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    loadConfig();
    loadQueueTasks();
  }, [loadConfig, loadQueueTasks]);

  const { activeQueueTasks, recentDoneQueueTasks, activeSingleCount } = useMemo(() => {
    const cutoff = Date.now() - THREE_DAYS_MS;
    const active = [];
    const done = [];
    let activeSingleCount = 0;
    const projectJobIds = new Set(projectPlans.flatMap((plan) =>
      [...Object.values(plan.jobs || {}), ...(plan.history || [])].map((job) => job.id)
    ));
    for (const t of queueTasks) {
      if (projectJobIds.has(t.id)) continue;
      const running = isActiveTaskListStatus(t.status);
      if (running) activeSingleCount += 1;
      if (queueCategory !== 'all' && !queueCategories[queueCategory].includes(t.type)) continue;
      if (running) {
        active.push(t);
      } else {
        const ts = new Date(t.updated || t.created || 0).getTime();
        if (['waiting_confirmation', 'review_required'].includes(t.status) || (Number.isFinite(ts) && ts >= cutoff)) {
          done.push(t);
        }
      }
    }
    return { activeQueueTasks: active, recentDoneQueueTasks: done, activeSingleCount };
  }, [queueTasks, queueCategory, projectPlans]);
  const activeProjectPlanCount = projectPlans.filter((plan) => ['queued', 'running'].includes(plan.status)).length;
  const activeQueueCount = activeProjectPlanCount + activeSingleCount;
  const hasActiveQueueTasks = activeProjectPlanCount > 0 || queueTasks.some((task) => isActiveTaskListStatus(task.status));
  useEffect(() => {
    const interval = hasActiveQueueTasks ? 2000 : 12000;
    const tick = () => {
      if (!document.hidden) loadQueueTasks(false);
    };
    const timer = setInterval(tick, interval);
    const onVisible = () => {
      if (!document.hidden) loadQueueTasks(false);
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [hasActiveQueueTasks, loadQueueTasks]);

  const handleCancelQueueTask = async (e, taskId) => {
    e.stopPropagation();
    try {
      await api.post(`/api/tasks/${taskId}/cancel`);
      notify('已发送取消指令', 'info');
      loadQueueTasks(false);
    } catch (err) {
      notify(err.message || '取消任务失败', 'error');
    }
  };

  const handleProjectQueueControl = async (plan, action) => {
    const unknown = plan.status === 'review_required' || plan.requires_provider_review;
    if (action === 'resume' && unknown && !await confirm('核对服务商结果后再继续。重新生成可能产生费用，确认继续吗？')) return;
    if (action === 'cancel' && !await confirm('确认取消这个项目的后续步骤？已生成的素材会保留。')) return;
    const regenerate = action === 'resume' && plan.status === 'waiting_confirmation'
      && await confirm('项目内容可能已变化。是否允许补做已过期的素材？');
    try {
      await api.post(`/api/project-queue/${plan.id}/${action}`, { confirm_unknown: unknown, regenerate_stale: regenerate });
      await loadQueueTasks(false);
    } catch (error) {
      notify(error.message || '操作失败', 'error');
    }
  };

  const retryQueueTask = async (task) => {
    const unknown = task.status === 'review_required';
    if (unknown && !await confirm('核对服务商结果后再重试。再次提交可能产生费用，确认重试吗？')) return;
    try {
      await api.post(`/api/tasks/${task.id}/retry`, { confirm_unknown: unknown });
      await loadQueueTasks(false);
    } catch (error) {
      notify(error.message || '重试失败', 'error');
    }
  };

  useEffect(() => {
    if (!projectDirty) return undefined;
    const warn = (event) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [projectDirty]);

  const mayLeaveStudio = async () => !projectDirty || await confirm('当前项目还有未保存的内容，仍要离开吗？');

  const handleRefreshCurrentPage = async () => {
    if (refreshingPage || restartingWorkbench) return;
    if (!await mayLeaveStudio()) return;
    setRefreshingPage(true);
    try {
      await Promise.allSettled([
        loadConfig(),
        loadQueueTasks(false),
        ...(nav === 'home' ? [Promise.resolve().then(() => refreshProjects())] : []),
        ...(nav === 'studio' && activeProject?.id
          ? [api.get(`/api/projects/${activeProject.id}`).then((res) => {
              if (res?.project) setActiveProject(res.project);
            })]
          : []),
      ]);
      setPageRefreshKey((k) => k + 1);
      notify('当前页面已刷新', 'success');
    } catch (err) {
      notify(err?.message || '刷新失败', 'error');
    } finally {
      setRefreshingPage(false);
    }
  };

  const isTauriApp = typeof window !== 'undefined' && typeof window.__TAURI_INTERNALS__?.invoke === 'function';

  const handleRestartWorkbench = async () => {
    if (restartingWorkbench) return;
    if (!await mayLeaveStudio()) return;
    const ok = await confirm(
      isTauriApp
        ? '确认关闭工作台应用程序并重新打开？如有正在运行的后台任务请先等待完成。'
        : '确认重启工作台后端服务并重载界面？如有正在运行的后台任务请先等待完成。',
    );
    if (!ok) return;
    setRestartingWorkbench(true);
    try {
      if (isTauriApp) {
        await api.post('/api/system/restart', { check_only: true });
        notify('正在关闭并重新打开工作台应用程序…', 'info');
        await new Promise((r) => setTimeout(r, 250));
        await window.__TAURI_INTERNALS__.invoke('restart_app');
        return;
      }
      await api.post('/api/system/restart');
      notify('正在重启工作台，请稍候…', 'info');
      await new Promise((r) => setTimeout(r, 800));
      for (let i = 0; i < 25; i += 1) {
        try {
          const health = await api.get('/api/health');
          if (health?.ok) {
            window.location.reload();
            return;
          }
        } catch {
          // Backend is restarting
        }
        await new Promise((r) => setTimeout(r, 600));
      }
      notify('后端重启超时，请手动刷新或重新打开工作台', 'error');
      setRestartingWorkbench(false);
    } catch (err) {
      notify(err?.message || '重启工作台失败', 'error');
      setRestartingWorkbench(false);
    }
  };

  // Derived model dropdown lists from enabled providers
  const buildModels = useCallback(
    (kind) => providerModelOptions(providers, kind),
    [providers]
  );

  const llmModels = useMemo(() => buildModels('llm'), [buildModels]);
  const imageModels = useMemo(() => buildModels('image'), [buildModels]);
  const audioModels = useMemo(() => buildModels('audio'), [buildModels]);
  const visionModels = useMemo(() => buildModels('vision'), [buildModels]);
  const artStyles = useMemo(() => stylesList, [stylesList]);
  const allPromptsAndStyles = useMemo(() => [...prompts, ...stylesList], [prompts, stylesList]);

  const showProject = (project, request, startStep = 1, returnedVersion = null, alignmentTaskId = '') => {
    if (request !== projectNavigation.current || !project?.id) return;
    setActiveProject((current) => {
      if (current?.id !== project.id) return project;
      return isCurrentProjectSnapshot(project, current) ? project : current;
    });
    setStudioStartStep(startStep);
    setReturnedCopy(returnedVersion);
    setAlignmentRequest(alignmentTaskId ? { taskId: alignmentTaskId } : null);
    setNav('studio');
  };

  const openCopyLibrary = (documentId, returnProjectId = '') => {
    projectNavigation.current += 1;
    setCopyLocation({ documentId, returnProjectId,
      returnProjectTitle: activeProject?.id === returnProjectId ? activeProject.title : '' });
    setNav('copy');
  };

  const handleOpenProject = async (projectId, startStep = 1, returnedVersion = null, alignmentTaskId = '') => {
    if (projectId?.startsWith('copy-')) {
      if (await mayLeaveStudio()) openCopyLibrary(projectId);
      return;
    }
    const request = ++projectNavigation.current;
    try {
      const res = await api.get(`/api/projects/${projectId}`);
      showProject(res?.project || res, request, startStep, returnedVersion, alignmentTaskId);
    } catch (err) {
      if (request === projectNavigation.current) notify(err.message || '打开项目失败', 'error');
    }
  };

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get('compare');
    const match = token?.match(/^([a-f0-9]{32})\.(copy-[a-f0-9]{32})\.([a-f0-9]{32})$/);
    if (match) handleOpenProject(match[1], 2, { documentId: match[2], versionId: match[3], title: '二创回稿' });
  }, []);

  function dismissReturnedCopy() {
    setReturnedCopy(null);
    const url = new URL(window.location.href);
    if (url.searchParams.has('compare')) {
      url.searchParams.delete('compare');
      window.history.replaceState(window.history.state, '', url);
    }
  }

  const handleCreateProject = async () => {
    if (!await mayLeaveStudio()) return;
    const request = ++projectNavigation.current;
    try {
      const res = await api.post('/api/projects', {
        title: `新图书项目 ${new Date().toLocaleDateString('zh-CN')}`,
        width: 1080,
        height: 1920,
        ratio: '9:16',
        resolution: '2K',
      });
      showProject(res?.project || res, request);
      if (res?.project?.mirror_sync_pending) notify('项目已创建，副本暂未同步', 'info');
      else notify('已创建新项目', 'success');
    } catch (err) {
      notify(err.message || '创建项目失败', 'error');
    }
  };

  const handleBatchIntake = async (links) => {
    const { rows } = await api.post('/api/projects/batch-intake', { links });
    const submitted = rows.filter((row) => row.task_id).length;
    if (rows.some((row) => row.project_id)) {
      refreshProjects();
      loadQueueTasks(false);
    }
    if (submitted) notify(`已提交 ${submitted} 个项目，抓取进度可在生成队列查看`, 'success');
    return rows;
  };

  const handleImportProjectCopy = async () => {
    const path = window.prompt('填写旧项目目录或其中的 project.json 路径。素材将复制到新版。');
    if (!path?.trim()) return;
    const request = ++projectNavigation.current;
    try {
      const result = await api.post('/api/projects/import-copy', { project_path: path.trim() });
      showProject(result.project, request);
      if (result.project?.mirror_sync_pending) notify('项目已导入，副本暂未同步', 'info');
      else notify('已导入项目副本', 'success');
    } catch (err) {
      notify(err.message || '导入项目副本失败', 'error');
    }
  };

  const handleDeleteProject = async (projectId) => {
    try {
      await api.del(`/api/projects/${projectId}`);
      if (activeProject?.id === projectId) {
        setActiveProject(null);
      }
      refreshProjects();
      notify('项目已删除', 'success');
    } catch (err) {
      notify(err.message || '删除项目失败', 'error');
    }
  };

  const handleMatchSubtitlesToProject = async (projectId, cues, file, { onTask, onUploadProgress } = {}) => {
    const request = ++projectNavigation.current;
    try {
      const form = new FormData();
      form.append('project_id', projectId);
      form.append('cues', JSON.stringify(cues));
      if (file) form.append('file', file);
      form.append('background', 'true');
      const response = await api.post('/api/tools/subtitle/match-project', form, { onUploadProgress: file ? onUploadProgress : undefined });
      if (response.task) onTask?.(response.task);
      if (response.task_id) await pollTask(response.task_id, onTask);
      if (request === projectNavigation.current) await handleOpenProject(projectId);
      notify('字幕已匹配到当前项目', 'success');
      return response;
    } catch (err) {
      notify(err.message || '匹配项目失败', 'error');
      throw err;
    }
  };

  const handleCreateProjectFromSubtitles = async (cues, name) => {
    const request = ++projectNavigation.current;
    try {
      const text = cues.map((c) => c.text).join('');
      const created = await api.post('/api/projects', {
        name: name.replace(/\.[^.]+$/, '') || '字幕新建项目',
        source_text: text,
        draft_text: text,
        orientation: 'portrait',
        aspect_ratio: '9:16',
        resolution: '2K',
      });
      let proj = created?.project || created;
      if (proj?.id && text.trim()) {
        try {
          const fmt = await api.post(`/api/projects/${proj.id}/copy/format-paragraphs`, {
            text,
            save: true,
            sync_working: true,
          });
          if (fmt?.project) proj = fmt.project;
        } catch {
          // Keep original text if paragraph formatting fails
        }
      }
      showProject(proj, request);
      notify('已根据字幕创建新项目并自动分段', 'success');
    } catch (err) {
      notify(err.message || '创建项目失败', 'error');
    }
  };

  return (
    <AppErrorBoundary>
    <div className="flex h-screen w-screen overflow-hidden bg-[#F5F7FB] text-slate-800">
      {/* Compact Left Sidebar (w-[116px] toggleable to w-[62px] icon-only) */}
      <aside
        className={`flex shrink-0 flex-col border-r border-[#E5E9F2] bg-white transition-all duration-200 ${
          collapsed ? 'w-[62px]' : 'w-[116px]'
        }`}
      >
        {/* Top + 项目 Button */}
        <div className="p-2.5">
          <button
            type="button"
            onClick={handleCreateProject}
            title="新建项目"
            className="flex w-full items-center justify-center gap-1 rounded-xl bg-gradient-to-r from-[#0D9488] to-[#0F766E] py-2.5 text-xs font-bold text-white shadow-sm transition hover:brightness-105"
          >
            <Plus className="h-4 w-4 shrink-0" />
            {!collapsed ? <span>项目</span> : null}
          </button>
        </div>

        {/* Navigation Items */}
        <nav className="flex-1 space-y-1 overflow-y-auto px-2 py-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = nav === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={async () => {
                  if (item.id === nav || !await mayLeaveStudio()) return;
                  projectNavigation.current += 1;
                  if (item.id === 'copy') {
                    setCopyLocation((prev) => ({ documentId: prev.documentId, returnProjectId: '' }));
                  }
                  setNav(item.id);
                }}
                title={item.label}
                className={`flex w-full items-center rounded-xl border transition ${
                  collapsed ? 'justify-center px-2 py-2.5' : 'gap-2 px-2.5 py-2.5'
                } ${
                  active
                    ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold'
                    : 'border-transparent text-slate-600 hover:bg-slate-50 hover:text-slate-900 font-medium'
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {!collapsed ? <span className="text-xs truncate">{item.label}</span> : null}
              </button>
            );
          })}
        </nav>

        {/* Left Sidebar Generation Queue Trigger */}
        <div className="border-t border-[#E5E9F2] px-2 py-2">
          <button
            type="button"
            onClick={() => {
              setQueueOpen((open) => !open);
              loadQueueTasks(true);
            }}
            title={
              activeQueueCount
                ? `生成队列：${activeQueueCount} 项进行中`
                : `生成队列（近 3 天 ${recentDoneQueueTasks.length} 条）`
            }
            className={`relative flex w-full items-center rounded-xl border transition ${
              collapsed ? 'justify-center px-2 py-2.5' : 'justify-between gap-1.5 px-2.5 py-2'
            } ${
              queueOpen
                ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold'
                : activeQueueCount
                ? 'bg-teal-50/90 border-teal-200 text-teal-800 font-semibold hover:bg-teal-50'
                : 'border-transparent text-slate-600 hover:bg-slate-50 hover:text-slate-900 font-medium'
            }`}
          >
            <span className="inline-flex items-center gap-1.5 min-w-0">
              {activeQueueCount > 0 ? (
                <Loader2 className="h-4 w-4 shrink-0 animate-spin text-[#0D9488]" />
              ) : (
                <Layers className="h-4 w-4 shrink-0 text-slate-500" />
              )}
              {!collapsed ? <span className="text-xs truncate">队列</span> : null}
            </span>
            {activeQueueCount > 0 ? (
              <span
                className={`inline-flex items-center justify-center rounded-full bg-[#0D9488] text-[10px] font-bold text-white ${
                  collapsed ? 'absolute -right-0.5 -top-0.5 h-4 min-w-[16px] px-1' : 'h-4 min-w-[18px] px-1.5'
                }`}
              >
                {activeQueueCount}
              </span>
            ) : !collapsed && recentDoneQueueTasks.length > 0 ? (
              <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-500">
                {recentDoneQueueTasks.length}
              </span>
            ) : null}
          </button>
        </div>

        {/* Bottom Refresh, Restart & Collapse Controls */}
        <div className="border-t border-[#E5E9F2] p-2 space-y-1">
          <button
            type="button"
            disabled={refreshingPage || restartingWorkbench}
            onClick={handleRefreshCurrentPage}
            title="刷新当前页面数据（保留当前所在栏目）"
            className="flex w-full items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs text-slate-500 hover:bg-slate-50 hover:text-[#0D9488] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 shrink-0 ${refreshingPage ? 'animate-spin' : ''}`} />
            {!collapsed ? <span>刷新</span> : null}
          </button>
          <button
            type="button"
            disabled={restartingWorkbench}
            onClick={handleRestartWorkbench}
            title={isTauriApp ? '关闭并重新打开工作台应用程序' : '重启工作台后端服务并重载界面'}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs text-slate-500 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-50"
          >
            {restartingWorkbench ? (
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
            ) : (
              <Power className="h-3.5 w-3.5 shrink-0" />
            )}
            {!collapsed ? <span>{restartingWorkbench ? '重启中' : '重启'}</span> : null}
          </button>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            title={collapsed ? '展开侧边栏' : '收起侧边栏'}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs text-slate-400 hover:bg-slate-50 hover:text-slate-600"
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
            {!collapsed ? <span>收起</span> : null}
          </button>
        </div>
      </aside>

      {/* Floating Overlay Generation Queue Drawer (does NOT squeeze main workspace) */}
      {queueOpen ? (
        <>
          <div
            className="fixed inset-0 z-30 bg-slate-900/10"
            onClick={() => setQueueOpen(false)}
          />
          <aside
            aria-label="生成队列列表"
            className={`fixed top-0 bottom-0 z-40 flex w-[380px] max-w-[85vw] flex-col border-r border-[#E5E9F2] bg-white shadow-2xl transition-all duration-200 ${
              collapsed ? 'left-[62px]' : 'left-[116px]'
            }`}
          >
          <div className="flex items-center justify-between gap-2 border-b border-[#E5E9F2] px-3.5 py-3">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                {activeQueueCount > 0 ? (
                  <Loader2 className="h-4 w-4 shrink-0 animate-spin text-[#0D9488]" />
                ) : (
                  <Layers className="h-4 w-4 shrink-0 text-[#6366F1]" />
                )}
                <span className="text-sm font-bold text-slate-800">生成队列</span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                    activeQueueCount > 0
                      ? 'bg-teal-50 text-teal-700 border border-teal-200'
                      : 'bg-slate-100 text-slate-500'
                  }`}
                >
                  {activeQueueCount > 0 ? `${activeQueueCount} 进行中` : '空闲'}
                </span>
              </div>
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => loadQueueTasks(true)}
                disabled={queueLoading}
                title="刷新队列"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${queueLoading ? 'animate-spin' : ''}`} />
              </button>
              <button
                type="button"
                onClick={() => setQueueOpen(false)}
                title="收起队列"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3">
            <section aria-label="项目队列" className="space-y-2">
              <h2 className="text-sm font-semibold text-slate-800">项目队列</h2>
              <div className="max-h-[min(46dvh,33.75rem)] overflow-y-auto overscroll-contain" tabIndex={0} aria-label="项目队列列表">
              <ProjectQueueList plans={projectPlans} onControl={handleProjectQueueControl} onOpen={async (id) => {
                if (await mayLeaveStudio()) {
                  setQueueOpen(false);
                  handleOpenProject(id);
                }
              }} />
              </div>
            </section>
            <section aria-label="单项任务" className="space-y-3 border-t border-slate-200 pt-3">
            <h2 className="text-sm font-semibold text-slate-800">单项任务</h2>
            <label className="flex items-center gap-2 text-xs text-slate-700">
              任务类型
              <select className="wb-select text-xs" value={queueCategory} onChange={(event) => setQueueCategory(event.target.value)}>
                <option value="all">全部</option>
                <option value="text">文本</option>
                <option value="image">生图</option>
                <option value="audio">配音</option>
                <option value="export">导出</option>
              </select>
            </label>
            {/* Active / Queued tasks */}
            <div className="space-y-2">
              <div className="flex items-center justify-between text-[11px] font-bold text-slate-500">
                <span>进行中与排队 ({activeQueueTasks.length})</span>
              </div>
              {!activeQueueTasks.length ? (
                <div className="rounded-xl border border-dashed border-slate-200 bg-[#F8FAFC] py-5 text-center text-xs text-slate-400">
                  当前没有运行或排队中的任务
                </div>
              ) : (
                activeQueueTasks.map((t) => {
                  const st = String(t.status || '').toLowerCase();
                  const pct = Math.min(100, Math.max(0, Math.round(Number(t.progress ?? t.percent ?? 0))));
                  const projName = t.project_id ? projectTitleMap[t.project_id] : '';
                  return (
                    <div
                      key={t.id}
                      onClick={async () => {
                        if (t.project_id && await mayLeaveStudio()) handleOpenProject(t.project_id);
                      }}
                      className={`rounded-xl border p-2.5 text-xs space-y-1.5 transition ${
                        st === 'queued'
                          ? 'border-amber-200 bg-amber-50/50'
                          : 'border-[#C7D2FE] bg-[#F8FAFF]'
                      } ${t.project_id ? 'cursor-pointer hover:border-[#6366F1]' : ''}`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            {st === 'queued' ? (
                              <Clock className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                            ) : (
                              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#0D9488]" />
                            )}
                            <span className="truncate font-semibold text-slate-800">
                              {formatQueueTaskTitle(t)}
                            </span>
                          </div>
                          {projName ? (
                            <div className="mt-0.5 truncate text-[11px] text-slate-500">{projName}</div>
                          ) : null}
                        </div>
                        <span
                          className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            st === 'queued'
                              ? 'bg-amber-100 text-amber-800'
                              : st === 'cancelling'
                              ? 'bg-rose-100 text-rose-700'
                              : 'bg-[#EEF2FF] text-[#4338CA]'
                          }`}
                        >
                          {st === 'queued' ? '排队中' : st === 'cancelling' ? '停止中' : t.waiting_resources ? '有请求等待名额' : `${pct}%`}
                        </span>
                      </div>
                      <p className="line-clamp-2 text-[11px] text-slate-600">{t.message || '处理中…'}</p>
                      {st !== 'queued' ? (
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80">
                          <div
                            className="h-full rounded-full bg-[#0D9488] transition-all"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      ) : null}
                      <div className="flex items-center justify-between pt-0.5">
                        <span className="font-mono text-[10px] text-slate-400">
                          {formatQueueTime(t.created)}
                        </span>
                        <button
                          type="button"
                          onClick={(e) => handleCancelQueueTask(e, t.id)}
                          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-rose-600 hover:bg-rose-50"
                        >
                          <StopCircle className="h-3 w-3" />
                          取消
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            {/* Completed within 3 days */}
            <div className="space-y-2">
              <div className="flex items-center justify-between text-[11px] font-bold text-slate-500">
                <span>最近结果 ({recentDoneQueueTasks.length})</span>
              </div>
              {!recentDoneQueueTasks.length ? (
                <div className="rounded-xl border border-dashed border-slate-200 bg-[#F8FAFC] py-4 text-center text-xs text-slate-400">
                  近 3 天暂无已完成任务
                </div>
              ) : (
                <div className="space-y-1.5">
                  {recentDoneQueueTasks.map((t) => {
                    const outcome = getTaskOutcome(t.status);
                    const ok = outcome === 'succeeded';
                    const cancelled = outcome === 'cancelled';
                    const projName = t.project_id ? projectTitleMap[t.project_id] : '';
                    const preview = ok ? t.preview : null;
                    const hasAlignment = t.alignment_pending === true;
                    const isExpanded = Boolean(expandedQueueIds[t.id]);
                    const toggleExpand = (e) => {
                      e.stopPropagation();
                      setExpandedQueueIds((prev) => ({ ...prev, [t.id]: !prev[t.id] }));
                    };
                    return (
                      <div
                        key={t.id}
                        className="rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-3 text-xs space-y-2 transition hover:border-[#CBD5E1] hover:bg-white"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5 min-w-0">
                            {ok ? (
                              <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-teal-600" />
                            ) : cancelled ? (
                              <XCircle className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                            ) : (
                              <AlertCircle className="h-3.5 w-3.5 shrink-0 text-rose-500" />
                            )}
                            <span className="truncate font-semibold text-slate-800">
                              {formatQueueTaskTitle(t)}
                            </span>
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            <span className="font-mono text-[10px] text-slate-400">
                              {formatQueueTime(t.updated || t.created)}
                            </span>
                            {t.project_id ? (
                              <button
                                type="button"
                                onClick={async (e) => {
                                  e.stopPropagation();
                                  if (await mayLeaveStudio()) {
                                    setQueueOpen(false);
                                    handleOpenProject(t.project_id, hasAlignment ? 3 : 1, null, hasAlignment ? t.id : '');
                                  }
                                }}
                                className="rounded bg-[#EEF2FF] px-1.5 py-0.5 text-[10px] font-semibold text-[#4338CA] hover:bg-[#E0E7FF]"
                              >
                                {hasAlignment ? '查看对齐方案' : '打开项目'}
                              </button>
                            ) : null}
                          </div>
                        </div>
                        {projName ? (
                          <div className="truncate text-[11px] text-slate-500">{projName}</div>
                        ) : null}
                        {t.durable && (['failed', 'waiting_confirmation', 'review_required'].includes(t.status) || t.result?.errors?.length) ? (
                          <button type="button" className="wb-btn-secondary py-1 text-xs" onClick={() => retryQueueTask(t)}>
                            {t.status === 'review_required' ? '核对后重试' : t.result?.errors?.length ? '重试失败项' : '重试'}
                          </button>
                        ) : null}
                        {preview?.kind === 'images' ? (
                          <div className="space-y-1.5 pt-0.5">
                            <div
                              onClick={toggleExpand}
                              title={isExpanded ? '点击收起缩略图' : '点击展开大图'}
                              className={`cursor-pointer ${
                                isExpanded ? 'space-y-2' : 'flex flex-wrap items-center gap-2'
                              }`}
                            >
                              {preview.urls.map((u, idx) => (
                                <img
                                  key={idx}
                                  src={mediaUrl(u)}
                                  alt="生成预览"
                                  loading="lazy"
                                  className={
                                    isExpanded
                                      ? 'w-full max-h-80 rounded-lg border border-[#E5E9F2] bg-slate-100 object-contain'
                                      : 'h-16 w-16 rounded-lg border border-[#E5E9F2] bg-slate-100 object-cover transition hover:border-[#6366F1]'
                                  }
                                />
                              ))}
                            </div>
                            <button
                              type="button"
                              onClick={toggleExpand}
                              className="text-[11px] font-medium text-[#4338CA] hover:underline"
                            >
                              {isExpanded ? '收起图片' : '查看大图'}
                            </button>
                          </div>
                        ) : preview?.kind === 'text' ? (
                          <div className="space-y-1">
                            <div
                              onClick={toggleExpand}
                              title={isExpanded ? '点击收起文字' : '点击展开全部文字'}
                              className={`cursor-pointer rounded-lg border border-[#E5E9F2] bg-white px-2.5 py-2 text-xs leading-relaxed text-slate-700 whitespace-pre-wrap break-words transition hover:border-[#6366F1]/50 ${
                                isExpanded ? 'max-h-80 overflow-y-auto' : 'line-clamp-5'
                              }`}
                            >
                              {preview.text}
                            </div>
                            <button
                              type="button"
                              onClick={toggleExpand}
                              className="text-[11px] font-medium text-[#4338CA] hover:underline"
                            >
                              {isExpanded ? '收起文字' : '展开'}
                            </button>
                          </div>
                        ) : t.message || t.error ? (
                          <p className={`text-xs leading-relaxed break-words ${ok ? 'text-slate-600' : cancelled ? 'text-slate-400' : 'text-rose-600'}`}>
                            {t.error || t.message}
                          </p>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
            </section>
          </div>
          </aside>
        </>
      ) : null}

      {/* Main Content Area */}
      <main className="min-w-0 w-full flex-1 overflow-y-auto p-4 md:p-5">
        {!['home', 'studio', 'copy'].includes(nav) && (
          <div className="mb-2 flex justify-end">
            <button
              type="button"
              disabled={refreshingPage || restartingWorkbench}
              onClick={handleRefreshCurrentPage}
              title="刷新当前页面数据"
              className="inline-flex items-center justify-center rounded-lg border border-[#E2E8F0] bg-white p-1.5 text-slate-600 shadow-[0_1px_1px_rgba(15,23,42,0.03)] transition hover:border-[#0D9488]/40 hover:text-[#0D9488] disabled:opacity-50"
              aria-label="刷新当前页面"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshingPage ? 'animate-spin' : ''}`} />
            </button>
          </div>
        )}
        <Suspense fallback={<p className="py-12 text-center text-sm text-slate-500" role="status">正在加载页面…</p>}>
        {nav === 'home' ? (
          <HomePage
            key={`home:${pageRefreshKey}`}
            projects={projectPage.projects}
            pagination={projectPage}
            pageSize={projectQuery.pageSize}
            keyword={projectQuery.keyword}
            loading={projectsLoading}
            loadError={projectLoadError}
            checking={projectsChecking}
            onRefresh={refreshProjects}
            onSearch={(keyword) => setProjectQuery((current) => ({ ...current, keyword, page: 1 }))}
            onPageChange={(page) => setProjectQuery((current) => ({ ...current, page }))}
            onPageSizeChange={(pageSize) => setProjectQuery((current) => ({ ...current, pageSize, page: 1 }))}
            onCreateProject={handleCreateProject}
            onBatchIntake={handleBatchIntake}
            onImportProjectCopy={handleImportProjectCopy}
            onOpenProject={handleOpenProject}
            onDeleteProject={handleDeleteProject}
          />
        ) : null}

        {nav === 'studio' ? (
          <StudioPage
            key={(activeProject?.id || 'empty') + ':' + studioStartStep + ':' + pageRefreshKey}
            project={activeProject}
            initialStep={studioStartStep}
            alignmentRequest={alignmentRequest}
            returnedCopy={returnedCopy}
            onDismissReturnedCopy={dismissReturnedCopy}
            onSendCopy={(documentId, updated) => {
              if (updated) setActiveProject(updated);
              openCopyLibrary(documentId, activeProject?.id);
            }}
            onOpenCopyLibrary={async (documentId) => {
              if (await mayLeaveStudio()) openCopyLibrary(documentId, activeProject?.id);
            }}
            onProjectQueued={() => {
              setQueueOpen(true);
              loadQueueTasks(true);
            }}
            onDirtyChange={setProjectDirty}
            onProjectUpdated={(updated) => {
              setActiveProject((current) => isCurrentProjectSnapshot(updated, current) ? updated : current);
            }}
            settings={settings}
            costRevision={costRevision}
            onOpenModelSettings={() => setNav('settings')}
            onOpenRelatedProject={handleOpenProject}
            commentTemplates={commentTemplates}
            artStyles={artStyles}
            rewriteTemplates={prompts.filter((prompt) => prompt.studio_rewrite_template)}
            llmModels={llmModels}
            imageModels={imageModels}
            audioModels={audioModels}
            onReloadConfig={loadConfig}
            onRefreshPage={handleRefreshCurrentPage}
            refreshingPage={refreshingPage}
            notify={notify}
          />
        ) : null}

        {nav === 'copy' ? (
          <CopyLibraryPage key={`copy:${pageRefreshKey}`} location={copyLocation} canLeave={mayLeaveStudio} onDirtyChange={setProjectDirty}
            costRevision={costRevision}
            onOpenProject={(projectId, returnedVersion) => handleOpenProject(projectId, 2, returnedVersion)}
            onProjectSynced={(updatedProj) => {
              if (!updatedProj?.id) return;
              setActiveProject((current) => (current?.id === updatedProj.id ? updatedProj : current));
            }}
            onRefreshPage={handleRefreshCurrentPage}
            refreshingPage={refreshingPage}
            notify={notify}
            queueTasks={queueTasks} onTaskSubmitted={() => loadQueueTasks(false)}
            onShowQueue={() => { setQueueOpen(true); loadQueueTasks(false); }}
            settings={settings} llmModels={llmModels} />
        ) : null}

        {nav === 'image' ? (
          <ImageLabPage key={`image:${pageRefreshKey}`} imageModels={imageModels} artStyles={artStyles} notify={notify} />
        ) : null}

        {nav === 'audio' ? <AudioLabPage key={`audio:${pageRefreshKey}`} audioModels={audioModels} voiceOptions={settings?.voice_options || []} notify={notify} /> : null}

        {nav === 'subtitle' ? (
          <SubtitleToolPage
            key={`subtitle:${pageRefreshKey}`}
            activeProject={activeProject}
            settings={settings}
            llmModels={llmModels}
            onMatchProject={handleMatchSubtitlesToProject}
            onCreateProjectFromSubtitles={handleCreateProjectFromSubtitles}
            notify={notify}
          />
        ) : null}

        {configErrors[nav] ? (
          <section
            className="wb-card mx-auto max-w-3xl border-rose-200 bg-rose-50/75 p-6 space-y-3"
            role="alert"
          >
            <div className="flex items-start gap-3">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
              <div className="space-y-1">
                <h2 className="text-sm font-bold text-rose-900">
                  {nav === 'settings' ? '系统设置' : '提示词与画风库'}读取失败，已暂禁保存
                </h2>
                <p className="text-xs text-rose-800 leading-relaxed">
                  为避免空配置覆盖已有数据，当前页面暂不允许编辑保存。其他已加载的流程不受影响。
                </p>
                <p className="rounded-lg border border-rose-200 bg-white px-3 py-2 font-mono text-xs text-rose-700 break-all">
                  {configErrors[nav]}
                </p>
              </div>
            </div>
            <div className="flex justify-end">
              <button type="button" className="wb-btn-secondary text-xs" onClick={loadConfig}>
                <RefreshCw className="h-3.5 w-3.5" />
                重新读取配置
              </button>
            </div>
          </section>
        ) : null}
        {nav === 'prompts' && !configErrors.prompts ? (
          <PromptsPage key={`prompts:${pageRefreshKey}`} visionModels={visionModels} prompts={allPromptsAndStyles} onReload={loadConfig} notify={notify} />
        ) : null}

        {nav === 'records' ? <RecordsPage key={`records:${pageRefreshKey}`} notify={notify} onOpenProject={handleOpenProject} /> : null}

        {nav === 'settings' && !configErrors.settings ? (
          <SettingsPage
            key={`settings:${pageRefreshKey}`}
            settings={settings}
            providers={providers}
            commentTemplates={commentTemplates}
            artStyles={artStyles}
            onReloadAll={loadConfig}
            notify={notify}
          />
        ) : null}
        </Suspense>
      </main>

      <Toast toasts={toasts} onDismiss={dismissToast} />
    </div>
    </AppErrorBoundary>
  );
}
