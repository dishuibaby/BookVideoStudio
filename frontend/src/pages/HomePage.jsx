import { useConfirm } from '../components/ConfirmDialog';
import React, { useRef, useState } from 'react';
import CopyProgressBadge from '../components/CopyProgressBadge';
import {
  AlertTriangle,
  CheckCircle2,
  FolderOpen,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Film,
  Image as ImageIcon,
  Mic,
  BookOpen,
  LayoutGrid,
  List,
} from 'lucide-react';

import { CostValue } from '../components/CostSummary';

const VIEW_KEY = 'bingvbox_projects_view';

function readProjectView() {
  try {
    return localStorage.getItem(VIEW_KEY) === 'cards' ? 'cards' : 'list';
  } catch {
    return 'list';
  }
}

function ProjectCover({ project, card = false }) {
  const [failedUrl, setFailedUrl] = useState('');
  const url = project.cover_thumbnail_url;
  const isLandscape = project.orientation === 'landscape' || project.width > project.height;
  const sizeClass = card
    ? (isLandscape ? 'h-[76px] w-[112px]' : 'h-[96px] w-[72px]')
    : (isLandscape ? 'h-12 w-16' : 'h-16 w-12');
  return (
    <div className={`relative grid shrink-0 place-items-center overflow-hidden rounded-lg border border-slate-200 bg-slate-100 ${sizeClass}`}>
      <ImageIcon className="h-4 w-4 text-slate-300" aria-hidden="true" />
      {url && url !== failedUrl ? (
        <img src={url} alt="封面" loading="lazy" decoding="async"
          className="absolute inset-0 h-full w-full object-cover"
          onError={() => setFailedUrl(url)} />
      ) : null}
    </div>
  );
}

function ProjectIdentity({ project }) {
  const title = project.title || project.name || '未命名项目';
  const documents = project.book_recreation || [];
  return (
    <div className="min-w-0 flex-1 space-y-1">
      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
        <span title={title} className="truncate font-semibold text-slate-800">{title}</span>
        {project.archived && (
          <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700">已归档</span>
        )}
        {project.book_name ? (
          <span title={project.book_name} className="inline-flex min-w-0 items-center gap-1 text-xs text-teal-700 font-medium">
            <BookOpen className="h-3 w-3 shrink-0" />
            <span className="truncate">《{project.book_name}》</span>
          </span>
        ) : null}
        {project.category ? (
          <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-indigo-700">{project.category}</span>
        ) : null}
      </div>
      {project.source_description_preview ? (
        <p className="truncate text-xs text-slate-500" title={project.source_description_preview}>
          {project.source_description_preview}
        </p>
      ) : null}
      {documents.length ? (
        <div className="flex flex-wrap gap-1" aria-label="图书二创状态">
          {documents.map((document) => (
            <CopyProgressBadge key={document.id} progress={document.progress} title={document.title}
              label={documents.length === 1 ? '图书二创' : document.title} adopted={document.adopted} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function MaterialProgress({ Icon, label, done, total, color }) {
  return (
    <div title={label} className="min-w-0" aria-label={`${label} ${done}/${total}`}>
      <span className="inline-flex items-center gap-1 text-xs tabular-nums text-slate-600">
        <Icon className={`h-3 w-3 ${color === 'teal' ? 'text-teal-600' : 'text-indigo-600'}`} />
        {done}/{total}
      </span>
      <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
        <div className={`h-full rounded-full ${color === 'teal' ? 'bg-teal-600' : 'bg-indigo-500'}`}
          style={{ width: `${total ? (done / total) * 100 : 0}%` }} />
      </div>
    </div>
  );
}

function ExportPreflight({ blockers, checking }) {
  if (!Array.isArray(blockers)) {
    return <span className="text-xs text-slate-500">{checking ? '预检中…' : '预检未完成'}</span>;
  }
  if (!blockers.length) {
    return <span className="inline-flex items-center gap-1 rounded-full bg-teal-50 px-2 py-0.5 text-[11px] font-semibold text-teal-700">
      <CheckCircle2 className="h-3 w-3" />通过导出预检
    </span>;
  }
  return (
    <details onDoubleClick={(event) => event.stopPropagation()}>
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800 hover:bg-amber-100">
        <AlertTriangle className="h-3 w-3 shrink-0" />暂不可导出 ({blockers.length})
      </summary>
      <ul className="mt-1.5 list-disc space-y-0.5 rounded-lg border border-amber-200 bg-amber-50/80 py-2 pl-5 pr-2 text-[11px] text-amber-900">
        {blockers.map((reason, index) => <li key={index}>{reason}</li>)}
      </ul>
    </details>
  );
}

export default function HomePage({
  projects = [],
  pagination,
  pageSize,
  keyword,
  loading = false,
  loadError = '',
  checking = false,
  onRefresh,
  onSearch,
  onPageChange,
  onPageSizeChange,
  onCreateProject,
  onBatchIntake,
  onImportProjectCopy,
  onOpenProject,
  onDeleteProject,
}) {
  const confirm = useConfirm();
  const [deletingId, setDeletingId] = useState(null);
  const [view, setView] = useState(readProjectView);
  const batchDialog = useRef(null);
  const [batchLinks, setBatchLinks] = useState('');
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchErrors, setBatchErrors] = useState([]);
  const { page, total, total_pages: totalPages } = pagination;
  const changeView = (mode) => {
    setView(mode);
    try { localStorage.setItem(VIEW_KEY, mode); } catch { /* Keep the current view for this visit. */ }
  };

  const submitBatch = async (event) => {
    event.preventDefault();
    if (batchBusy || !batchLinks.trim()) return;
    setBatchBusy(true);
    setBatchErrors([]);
    try {
      const rows = await onBatchIntake(batchLinks);
      const errors = rows.filter((row) => row.error);
      setBatchErrors(errors);
      const lines = batchLinks.split(/\r\n|[\n\r\u2028\u2029]/);
      setBatchLinks(errors.filter((row) => !row.project_id).map((row) => lines[row.line - 1]).join('\n'));
      if (!errors.length) batchDialog.current?.close();
    } catch (error) {
      setBatchErrors([{ error: error.message || '批量添加失败' }]);
    } finally {
      setBatchBusy(false);
    }
  };

  const handleDelete = async (e, project) => {
    e.stopPropagation();
    if (!await confirm(`确定删除项目「${project.title || project.name || project.id}」吗？此操作不可恢复。`)) return;
    setDeletingId(project.id);
    try {
      await onDeleteProject?.(project.id);
    } finally {
      setDeletingId(null);
    }
  };

  const getCounts = (p) => {
    const shots = Array.isArray(p.shots) ? p.shots : [];
    const totalShots = p.shot_count ?? shots.length ?? 0;
    const doneImages = p.img_done ?? p.image_count ?? shots.filter((s) => s.image || s.image_url || s.image_path).length ?? 0;
    const doneAudios = p.audio_done ?? p.audio_count ?? shots.filter((s) => s.audio || s.audio_url || s.audio_path).length ?? 0;
    return { totalShots, doneImages, doneAudios };
  };

  const renderProject = (project) => {
    const { totalShots, doneImages, doneAudios } = getCounts(project);
    const isLandscape = project.orientation === 'landscape' || project.width > project.height;
    const ratio = project.ratio || project.aspect_ratio || (isLandscape ? '16:9' : '9:16');
    const updated = project.updated_at ? String(project.updated_at).replace('T', ' ').slice(0, 16) : '—';
    const shots = <span className="inline-flex items-center gap-1 text-xs text-slate-700">
      <Film className="h-3.5 w-3.5 text-slate-400" />{totalShots} 镜
    </span>;
    const images = <MaterialProgress Icon={ImageIcon} label="图片素材" done={doneImages} total={totalShots} color="teal" />;
    const audios = <MaterialProgress Icon={Mic} label="配音素材" done={doneAudios} total={totalShots} color="indigo" />;
    const preflight = <ExportPreflight blockers={project.export_blockers} checking={checking} />;
    const open = () => onOpenProject?.(project.id);
    const actions = (
      <div className="inline-flex shrink-0 items-center gap-1.5" onDoubleClick={(event) => event.stopPropagation()}>
        <button type="button" onClick={open}
          className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100">
          <FolderOpen className="h-3.5 w-3.5" />打开
        </button>
        <button type="button" aria-label="删除项目" title="删除项目" disabled={deletingId === project.id}
          onClick={(event) => handleDelete(event, project)} className="wb-btn-danger px-2 py-1">
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      </div>
    );

    if (view === 'cards') {
      return (
        <article key={project.id} className="wb-card flex min-w-0 flex-col gap-3 p-3.5 transition hover:border-indigo-200"
          onDoubleClick={open}>
          <div className="flex min-w-0 items-center gap-3">
            <ProjectCover project={project} card />
            <div className="min-w-0 flex-1 space-y-2">
              <ProjectIdentity project={project} />
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs tabular-nums text-slate-500">{ratio}</span>{shots}
              </div>
              <div className="grid grid-cols-2 gap-3">{images}{audios}</div>
              <div className="text-xs text-slate-600">项目成本 <CostValue cost={project.cost} /></div>
            </div>
          </div>
          <div className="mt-auto border-t border-slate-100 pt-2.5">
            {preflight}
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <time className="text-[11px] tabular-nums text-slate-500">{updated}</time>{actions}
            </div>
          </div>
        </article>
      );
    }

    return (
      <tr key={project.id} onDoubleClick={open} className="cursor-pointer transition hover:bg-slate-50">
        <td className="overflow-hidden px-4 py-2">
          <div className="flex min-w-0 items-center gap-3">
            <ProjectCover project={project} />
            <ProjectIdentity project={project} />
          </div>
        </td>
        <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-600">
          <div>{isLandscape ? '横屏' : '竖屏'} · {ratio}</div>
          <div className="mt-0.5">{shots}</div>
        </td>
        <td className="px-3 py-2">{images}</td>
        <td className="px-3 py-2">{audios}</td>
        <td className="px-3 py-2 text-xs text-slate-600"><CostValue cost={project.cost} /></td>
        <td className="px-3 py-2">{preflight}</td>
        <td className="whitespace-nowrap px-3 py-2 text-xs tabular-nums text-slate-500">{updated}</td>
        <td className="whitespace-nowrap px-3 py-2 text-right">{actions}</td>
      </tr>
    );
  };

  return (
    <div className="w-full space-y-4">
      {/* Header */}
      <div className="wb-card flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
        <div>
          <h1 className="text-lg font-bold text-slate-800">项目总览</h1>
          <p className="text-xs text-slate-500">
            {keyword.trim() ? '找到' : '共'} {total} 个项目
          </p>
          {pagination.cost && (
            <p className="mt-1 text-xs font-medium text-slate-700">工作台总成本 <CostValue cost={pagination.cost} /></p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={keyword}
              onChange={(e) => onSearch(e.target.value)}
              placeholder="搜索项目名 / 书名 / 赛道"
              aria-label="搜索项目名、书名或赛道"
              maxLength={200}
              className="wb-input w-56 pl-8 py-1.5 text-xs"
            />
          </div>
          <div role="group" aria-label="项目视图" className="inline-flex gap-0.5 rounded-lg border border-slate-200 bg-slate-50 p-0.5">
            {[{ mode: 'list', name: '列表', Icon: List }, { mode: 'cards', name: '卡片', Icon: LayoutGrid }].map(({ mode, name, Icon }) => (
              <button key={mode} type="button" aria-pressed={view === mode} onClick={() => changeView(mode)}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-500 ${view === mode ? 'bg-white text-indigo-700 shadow-sm' : 'text-slate-600 hover:bg-slate-100'}`}>
                <Icon className="h-3.5 w-3.5" />{name}
              </button>
            ))}
          </div>
          <button type="button" onClick={onImportProjectCopy} className="wb-btn-secondary py-1.5 text-xs" title="导入项目副本">
            导入副本
          </button>
          <button type="button" onClick={() => batchDialog.current?.showModal()} className="wb-btn-secondary py-1.5 text-xs" title="批量添加项目">
            批量添加
          </button>
          <button type="button" onClick={onCreateProject} className="wb-btn-primary py-1.5 text-xs" title="新建项目">
            <Plus className="h-4 w-4" />
            新建
          </button>
          <button type="button" onClick={onRefresh} title="刷新项目列表" aria-label="刷新项目列表" className="wb-btn-secondary py-1.5 px-2 text-xs">
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      <dialog ref={batchDialog} aria-labelledby="batch-intake-title"
        onCancel={(event) => { if (batchBusy) event.preventDefault(); }}
        className="m-auto w-[min(38rem,calc(100%-2rem))] max-h-[90dvh] overflow-auto rounded-xl border border-slate-200 bg-white p-5 text-slate-800 shadow-xl backdrop:bg-slate-900/45">
        <form onSubmit={submitBatch} className="space-y-3">
          <h2 id="batch-intake-title" className="text-base font-bold">批量添加项目</h2>
          <label htmlFor="batch-video-links" className="block text-sm">
            每行粘贴一个视频链接或带链接的分享文案，一次最多 30 行。
          </label>
          <textarea id="batch-video-links" value={batchLinks} onChange={(event) => setBatchLinks(event.target.value)}
            disabled={batchBusy} rows={7} maxLength={100000} className="wb-input w-full resize-y text-sm" />
          {batchErrors.length ? (
            <ul role="alert" className="max-h-36 space-y-1 overflow-y-auto rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800">
              {batchErrors.map((row) => <li key={row.line ?? 'request'}>
                {row.line ? `原第 ${row.line} 行 · ` : ''}{row.error}
              </li>)}
            </ul>
          ) : null}
          <div className="flex justify-end gap-2">
            <button type="button" className="wb-btn-secondary" disabled={batchBusy}
              onClick={() => batchDialog.current?.close()}>{batchErrors.length ? '关闭' : '取消'}</button>
            <button type="submit" className="wb-btn-primary" disabled={batchBusy || !batchLinks.trim()}>
              {batchBusy ? '正在提交…' : '创建并抓取信息'}
            </button>
          </div>
        </form>
      </dialog>

      {loadError && (
        <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900">
          {loadError}
        </p>
      )}
      <div className={view === 'list' ? 'wb-card overflow-hidden' : 'space-y-3'}>
        {!projects.length ? (
          <div aria-busy={loading} className="px-4 py-16 text-center text-sm text-slate-500">
            {loading ? '正在加载项目列表…' : loadError ? '点击「刷新」重新加载'
              : keyword.trim() ? '没有找到匹配的项目' : '暂无项目，点击「新建项目」开始制作'}
          </div>
        ) : view === 'cards' ? (
          <section aria-label="项目卡片" aria-busy={loading}
            className="grid items-stretch gap-3 [grid-template-columns:repeat(auto-fill,minmax(min(100%,19rem),1fr))]">
            {projects.map(renderProject)}
          </section>
        ) : (
          <div className="overflow-x-auto" aria-busy={loading}>
            <table aria-label="项目列表" className="w-full min-w-[1100px] table-fixed border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600">
                  <th scope="col" className="px-4 py-3">封面与项目</th>
                  <th scope="col" className="w-[120px] px-3 py-3">规格 / 分镜</th>
                  <th scope="col" className="w-[104px] px-3 py-3">图片素材</th>
                  <th scope="col" className="w-[104px] px-3 py-3">配音素材</th>
                  <th scope="col" className="w-[140px] px-3 py-3">项目成本</th>
                  <th scope="col" className="w-[148px] px-3 py-3">导出预检</th>
                  <th scope="col" className="w-[136px] px-3 py-3">更新时间</th>
                  <th scope="col" className="w-[132px] px-3 py-3 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">{projects.map(renderProject)}</tbody>
            </table>
          </div>
        )}
        <nav className="flex flex-wrap items-center justify-end gap-3 border-t border-[#EEF1F7] px-4 py-3 text-xs" aria-label="项目分页">
          <label className="flex items-center gap-2">
            每页
            <select className="wb-select text-xs" value={pageSize} onChange={(e) => onPageSizeChange(Number(e.target.value))}>
              {[25, 50, 100].map((size) => <option key={size} value={size}>{size} 条</option>)}
            </select>
          </label>
          <button type="button" className="wb-btn-secondary text-xs" disabled={loading || page <= 1} onClick={() => onPageChange(page - 1)}>上一页</button>
          <span aria-live="polite">第 {page} / {totalPages} 页</span>
          <button type="button" className="wb-btn-secondary text-xs" disabled={loading || page >= totalPages} onClick={() => onPageChange(page + 1)}>下一页</button>
        </nav>
      </div>
    </div>
  );
}
