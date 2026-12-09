import React, { useState } from 'react';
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
} from 'lucide-react';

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
  onImportProjectCopy,
  onOpenProject,
  onDeleteProject,
}) {
  const [deletingId, setDeletingId] = useState(null);
  const { page, total, total_pages: totalPages } = pagination;

  const handleDelete = async (e, project) => {
    e.stopPropagation();
    if (!window.confirm(`确定删除项目「${project.title || project.name || project.id}」吗？此操作不可恢复。`)) return;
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

  return (
    <div className="mx-auto max-w-[1600px] space-y-4">
      {/* Header */}
      <div className="wb-card flex flex-wrap items-center justify-between gap-3 px-5 py-4">
        <div>
          <h1 className="text-lg font-bold text-slate-800">项目总览</h1>
          <p className="text-xs text-slate-500">
            双击项目行或点击「打开」进入视频制作 · {keyword.trim() ? '找到' : '共'} {total} 个项目
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button type="button" onClick={onImportProjectCopy} className="wb-btn-secondary text-xs">
            导入项目副本
          </button>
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
          <button type="button" onClick={onRefresh} className="wb-btn-secondary py-1.5 text-xs">
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            刷新
          </button>
          <button type="button" onClick={onCreateProject} className="wb-btn-primary py-1.5 text-xs">
            <Plus className="h-4 w-4" />
            新建项目
          </button>
        </div>
      </div>

      {loadError && (
        <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900">
          {loadError}
        </p>
      )}
      {/* Project Table */}
      <div className="wb-card overflow-hidden">
        <div className="overflow-x-auto" aria-busy={loading}>
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F1F5F9]/80 text-xs font-semibold text-slate-600">
                <th className="px-4 py-3">项目名称 / 书籍</th>
                <th className="px-4 py-3 w-28">画布规格</th>
                <th className="px-4 py-3 w-24">分镜数</th>
                <th className="px-4 py-3 w-32">图片素材</th>
                <th className="px-4 py-3 w-32">配音素材</th>
                <th className="px-4 py-3 w-48">导出预检</th>
                <th className="px-4 py-3 w-32">更新时间</th>
                <th className="px-4 py-3 w-32 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EEF1F7]">
              {!projects.length ? (
                <tr>
                  <td colSpan={8} className="py-16 text-center text-sm text-slate-400">
                    {loading ? '正在加载项目列表...' : loadError ? '点击「刷新」重新加载'
                      : keyword.trim() ? '没有找到匹配的项目' : '暂无项目，点击右上角「新建项目」开始制作'}
                  </td>
                </tr>
              ) : (
                projects.map((p) => {
                  const { totalShots, doneImages, doneAudios } = getCounts(p);
                  const imgPct = totalShots ? Math.round((doneImages / totalShots) * 100) : 0;
                  const audPct = totalShots ? Math.round((doneAudios / totalShots) * 100) : 0;
                  const isLandscape =
                    p.orientation === 'landscape' ||
                    p.aspect_ratio === '16:9' ||
                    p.aspect_ratio === '4:3' ||
                    (p.width && p.height && p.width > p.height);
                  const blockers = Array.isArray(p.export_blockers) ? p.export_blockers : null;

                  return (
                    <tr
                      key={p.id}
                      onDoubleClick={() => onOpenProject?.(p.id)}
                      className="cursor-pointer transition hover:bg-[#F8FAFF]"
                    >
                      <td className="px-4 py-3">
                        <div className="font-semibold text-slate-800">{p.title || p.name || '未命名项目'}</div>
                        <div className="mt-0.5 flex items-center gap-2 text-xs text-slate-500">
                          {p.book_name ? (
                            <span className="inline-flex items-center gap-1">
                              <BookOpen className="h-3 w-3 text-[#0D9488]" />《{p.book_name}》
                            </span>
                          ) : (
                            <span>未填写书名</span>
                          )}
                          {p.category ? (
                            <span className="rounded bg-[#EEF2FF] px-1.5 py-0.5 text-[11px] font-medium text-[#4338CA]">
                              {p.category}
                            </span>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        <span className="rounded-md border border-[#E5E9F2] bg-slate-50 px-2 py-0.5 font-medium">
                          {isLandscape ? '横屏' : '竖屏'} · {p.ratio || p.aspect_ratio || (isLandscape ? '16:9' : '9:16')}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs font-medium text-slate-700">
                        <span className="inline-flex items-center gap-1">
                          <Film className="h-3.5 w-3.5 text-slate-400" />
                          {totalShots} 镜
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-between text-xs text-slate-600">
                          <span className="inline-flex items-center gap-1">
                            <ImageIcon className="h-3 w-3 text-[#0D9488]" />
                            {doneImages}/{totalShots}
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full bg-[#0D9488] transition-all"
                            style={{ width: `${imgPct}%` }}
                          />
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-between text-xs text-slate-600">
                          <span className="inline-flex items-center gap-1">
                            <Mic className="h-3 w-3 text-[#6366F1]" />
                            {doneAudios}/{totalShots}
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full bg-[#6366F1] transition-all"
                            style={{ width: `${audPct}%` }}
                          />
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs" onClick={(event) => event.stopPropagation()}>
                        {blockers === null ? (
                          <span className="text-slate-500">{checking ? '预检中…' : '预检未完成'}</span>
                        ) : blockers.length ? (
                          <details className="group">
                            <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800 hover:bg-amber-100">
                              <AlertTriangle className="h-3 w-3 shrink-0 text-amber-600" />
                              <span>暂不可导出 ({blockers.length})</span>
                            </summary>
                            <ul className="mt-1.5 space-y-0.5 rounded-lg border border-amber-200 bg-amber-50/80 p-2 text-[11px] text-amber-900 list-disc pl-5">
                              {blockers.map((reason, index) => (
                                <li key={index}>{reason}</li>
                              ))}
                            </ul>
                          </details>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2 py-0.5 text-[11px] font-semibold text-teal-700">
                            <CheckCircle2 className="h-3 w-3" />
                            通过导出预检
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-500">
                        {p.updated_at ? String(p.updated_at).replace('T', ' ').slice(0, 16) : '-'}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenProject?.(p.id);
                            }}
                            className="inline-flex items-center gap-1 rounded-lg bg-[#EEF2FF] border border-[#6366F1]/40 px-2.5 py-1 text-xs font-semibold text-[#4338CA] hover:bg-[#E0E7FF]"
                          >
                            <FolderOpen className="h-3.5 w-3.5" />
                            打开
                          </button>
                          <button
                            type="button"
                            disabled={deletingId === p.id}
                            onClick={(e) => handleDelete(e, p)}
                            className="wb-btn-danger py-1 px-2"
                            title="删除项目"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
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
