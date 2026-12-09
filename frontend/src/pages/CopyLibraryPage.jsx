import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { useAutoSavePreference } from '../autoSave';
import BookRecreationPanel from '../components/BookRecreationPanel';
import CopyVersionPicker, { versionLabel } from '../components/CopyVersionPicker';
import { copyWorkbenchText } from '../components/UiKit';
import { useCopyDocument } from '../hooks/useCopyDocument';
import { isCurrentProjectSnapshot } from '../projectMerge';

const STATUS_BADGES = {
  idle: { label: '待开始', cls: 'bg-slate-100 text-slate-600' },
  running: { label: '生成中…', cls: 'bg-indigo-100 text-indigo-700' },
  blocked: { label: '有风险待改', cls: 'bg-rose-100 text-rose-700' },
  ready: { label: '已完成', cls: 'bg-emerald-100 text-emerald-700' },
};

function getStatusBadge(progress) {
  const status = progress?.overall_status || 'idle';
  const preset = STATUS_BADGES[status] || STATUS_BADGES.idle;
  return { label: progress?.overall_label || preset.label, cls: preset.cls };
}

function readLastVersionPref(docId) {
  if (!docId || typeof window === 'undefined') return undefined;
  try {
    const val = window.localStorage.getItem(`bingvbox_copy_last_version:${docId}`);
    return val === null ? undefined : val;
  } catch {
    return undefined;
  }
}

function writeLastVersionPref(docId, versionId) {
  if (!docId || typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(`bingvbox_copy_last_version:${docId}`, String(versionId ?? ''));
  } catch {
    // ignore storage quota errors
  }
}

export default function CopyLibraryPage({
  location, canLeave, onDirtyChange, onOpenProject, notify, llmModels,
}) {
  const [documents, setDocuments] = useState([]);
  const [groups, setGroups] = useState(null);
  const [collapsedGroups, setCollapsedGroups] = useState({});
  const [selected, setSelected] = useState(location.documentId);
  const [detail, setDetail] = useState(null);
  const [versionName, setVersionName] = useState('');
  const [showSaveAsModal, setShowSaveAsModal] = useState(false);
  const [versionId, setVersionId] = useState(null);
  const [preview, setPreview] = useState(null);
  const [previewError, setPreviewError] = useState('');
  const [editingVersion, setEditingVersion] = useState(false);
  const [versionDraft, setVersionDraft] = useState(null);
  const [coverSelection, setCoverSelection] = useState({ cover_main_title: '', cover_sub_title: '' });
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);
  const [targets, setTargets] = useState([]);
  const [destination, setDestination] = useState(location.returnProjectId);
  const [targetAction, setTargetAction] = useState('');
  const [picker, setPicker] = useState(null);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState('');
  const [book, setBook] = useState('');
  const [error, setError] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [revision, refresh] = useState(0);
  const reload = useCallback(() => refresh((value) => value + 1), []);
  const visibleDocument = useRef(selected);
  const versionToolbar = useRef(null);
  const moreMenuRef = useRef(null);

  useEffect(() => {
    visibleDocument.current = selected;
    return () => { visibleDocument.current = null; };
  }, [selected]);

  useEffect(() => {
    if (!moreMenuOpen) return undefined;
    const onPointerDown = (event) => {
      if (moreMenuRef.current && !moreMenuRef.current.contains(event.target)) {
        setMoreMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [moreMenuOpen]);

  useEffect(() => {
    const request = new AbortController();
    api.get('/api/copy-library', { signal: request.signal })
      .then((res) => {
        if (request.signal.aborted) return;
        const rows = res.documents || [];
        setDocuments(rows);
        setGroups(res.groups || null);
        setSelected((current) => (rows.some((item) => item.id === current) ? current : rows[0]?.id || ''));
      })
      .catch((err) => { if (!request.signal.aborted) setError(err.message); });
    return () => request.abort();
  }, [revision]);

  useEffect(() => {
    if (!selected) return undefined;
    const request = new AbortController();
    api.get('/api/copy-library/' + selected, { signal: request.signal })
      .then((result) => {
        if (request.signal.aborted) return;
        setDetail((current) => (current?.project.id === selected && !isCurrentProjectSnapshot(result.project, current.project)
          ? { ...result, project: current.project } : result));
        setVersionId((current) => {
          if (current === '' || result.versions.some((item) => item.id === current)) return current;
          const remembered = readLastVersionPref(selected);
          if (remembered !== undefined && (remembered === '' || result.versions.some((item) => item.id === remembered))) {
            return remembered;
          }
          if (result.latest_report || (selected === location.documentId && location.returnProjectId)) {
            return '';
          }
          return result.versions[0]?.id || '';
        });
      })
      .catch((err) => { if (!request.signal.aborted) setError(err.message); });
    return () => request.abort();
  }, [selected, revision, location.documentId, location.returnProjectId]);

  useEffect(() => {
    if (!selected || !versionId) return undefined;
    const request = new AbortController();
    api.get('/api/copy-library/' + selected + '/versions/' + versionId, { signal: request.signal })
      .then((result) => { if (!request.signal.aborted) setPreview(result); })
      .catch((err) => { if (!request.signal.aborted) setPreviewError(err.message); });
    return () => request.abort();
  }, [selected, versionId]);

  const current = detail?.project.id === selected ? detail : null;
  const currentVersion = current?.versions.find((item) => item.id === versionId) || null;
  const versionPreview = currentVersion && preview?.id === versionId ? preview : null;

  const updatedProject = useCallback((project) => {
    setDetail((value) => (value?.project.id === project.id && isCurrentProjectSnapshot(project, value.project)
      ? { ...value, project } : value));
    setDocuments((rows) => rows.map((item) => (item.id === project.id
      ? { ...item, title: project.title, book_name: project.book_name } : item)));
  }, []);

  const {
    doc,
    dirty: docDirty,
    updateField,
    saveDocument,
    refreshDocument,
  } = useCopyDocument(current?.project || null, updatedProject, notify);

  const [autoSave, setAutoSave] = useAutoSavePreference();
  const [autoSaving, setAutoSaving] = useState(false);

  useEffect(() => {
    if (!autoSave || !docDirty || actionBusy || editingVersion || !doc?.id) return undefined;
    const timer = window.setTimeout(async () => {
      setAutoSaving(true);
      try {
        await saveDocument(null, true);
      } finally {
        setAutoSaving(false);
      }
    }, 1200);
    return () => window.clearTimeout(timer);
  }, [autoSave, docDirty, actionBusy, editingVersion, doc?.id, doc?.updated, saveDocument]);

  const versionEditingDirty = Boolean(
    editingVersion
    && versionPreview
    && versionDraft
    && (
      versionDraft.working_text !== (versionPreview.working_text || '')
      || (versionDraft.cover_main_title || '') !== (versionPreview.cover_main_title || '')
      || (versionDraft.cover_sub_title || '') !== (versionPreview.cover_sub_title || '')
    ),
  );

  useEffect(() => {
    onDirtyChange?.(docDirty || versionEditingDirty);
  }, [docDirty, versionEditingDirty, onDirtyChange]);

  const confirmDiscardVersionEdit = useCallback(() => {
    if (!versionEditingDirty) return true;
    return window.confirm('当前版本有未保存的修改，确定放弃并切换吗？');
  }, [versionEditingDirty]);

  const guardedCanLeave = useCallback(() => {
    if (!confirmDiscardVersionEdit()) return false;
    return canLeave ? canLeave() : true;
  }, [canLeave, confirmDiscardVersionEdit]);

  function selectVersion(id) {
    if (id === (versionId || '')) return;
    if (!confirmDiscardVersionEdit()) return;
    writeLastVersionPref(selected, id);
    setEditingVersion(false);
    setVersionDraft(null);
    setVersionId(id);
    setPreview(null);
    setPreviewError('');
    setTargetAction('');
    setMoreMenuOpen(false);
  }

  function choose(id) {
    if (!confirmDiscardVersionEdit()) return;
    setEditingVersion(false);
    setVersionDraft(null);
    setSelected(id);
    setDetail(null);
    setVersionName('');
    setShowSaveAsModal(false);
    setVersionId(null);
    setPreview(null);
    setPreviewError('');
    setTargetAction('');
    setMoreMenuOpen(false);
    setError('');
  }

  async function create(event) {
    event.preventDefault();
    if (!title.trim() || !guardedCanLeave()) return;
    setActionBusy(true);
    setError('');
    try {
      const result = await api.post('/api/copy-library', { title: title.trim(), book_name: book.trim() });
      choose(result.document_id);
      setCreating(false);
      setTitle('');
      setBook('');
      reload();
    } catch (err) {
      setError(err.message || '新建文案失败');
    } finally {
      setActionBusy(false);
    }
  }

  async function prepareTarget(action) {
    setMoreMenuOpen(false);
    setActionBusy(true);
    setError('');
    try {
      const response = await api.get('/api/copy-library/targets');
      setTargets(response.projects);
      setDestination((currentId) => (response.projects.some((item) => item.id === currentId)
        ? currentId : response.projects[0]?.id || ''));
      setTargetAction(action);
    } catch (err) {
      setError(err.message);
    } finally {
      setActionBusy(false);
    }
  }

  async function chooseTarget() {
    if (!destination || !current || !targetAction) return;
    if (targetAction === 'use' && (!currentVersion || !guardedCanLeave())) return;
    setActionBusy(true);
    setError('');
    try {
      const { project } = await api.get('/api/projects/' + destination);
      if (targetAction === 'link') {
        await api.post('/api/projects/' + destination + '/copy-library/link', {
          document_id: selected, updated: project.updated,
        });
        reload();
        notify?.('已关联项目', 'success');
      } else {
        setPicker({ project, documents: [{ id: selected, title: current.project.title }] });
      }
      setTargetAction('');
    } catch (err) {
      setError(err.message || '操作失败');
    } finally {
      setActionBusy(false);
    }
  }

  async function archive(project, name, reuseLatest = false) {
    const saved = await saveDocument(null, true);
    const targetProject = saved || project;
    const result = await api.post('/api/copy-library/' + targetProject.id + '/versions', {
      updated: targetProject.updated,
      name,
      reuse_latest: reuseLatest,
      cover_main_title: coverSelection.cover_main_title || targetProject.intake_info?.cover_main_title || targetProject.intake?.cover_main_title || '',
      cover_sub_title: coverSelection.cover_sub_title || targetProject.intake_info?.cover_sub_title || targetProject.intake?.cover_sub_title || '',
    });
    if (visibleDocument.current === targetProject.id) {
      updatedProject(result.project);
      writeLastVersionPref(targetProject.id, result.version.id);
      setVersionId(result.version.id);
      reload();
    }
    return result.version;
  }

  async function saveVersion(event) {
    event.preventDefault();
    if (!doc || !versionName.trim() || actionBusy || !guardedCanLeave()) return;
    setActionBusy(true);
    setError('');
    try {
      await archive(doc, versionName.trim());
      setVersionName('');
      setShowSaveAsModal(false);
      notify?.('文案新版本已保存', 'success');
    } catch (err) {
      setError(err.message || '保存版本失败');
    } finally {
      setActionBusy(false);
    }
  }

  function startEditVersion() {
    if (!versionPreview) return;
    setVersionDraft({
      working_text: versionPreview.working_text || '',
      cover_main_title: versionPreview.cover_main_title || '',
      cover_sub_title: versionPreview.cover_sub_title || '',
    });
    setEditingVersion(true);
    setMoreMenuOpen(false);
  }

  function cancelEditVersion() {
    if (!confirmDiscardVersionEdit()) return;
    setEditingVersion(false);
    setVersionDraft(null);
  }

  async function saveEditVersion() {
    if (!currentVersion || !versionPreview || !versionDraft?.working_text?.trim() || actionBusy) return;
    setActionBusy(true);
    setError('');
    try {
      const result = await api.put(`/api/copy-library/${selected}/versions/${currentVersion.id}`, {
        working_text: versionDraft.working_text,
        revision_hash: versionPreview.revision_hash,
        cover_main_title: versionDraft.cover_main_title || '',
        cover_sub_title: versionDraft.cover_sub_title || '',
      });
      setPreview(result.version);
      if (result.project) updatedProject(result.project);
      if (result.summary) {
        setDetail((prev) => (prev ? {
          ...prev,
          versions: prev.versions.map((item) => (item.id === currentVersion.id ? result.summary : item)),
        } : prev));
      }
      setEditingVersion(false);
      setVersionDraft(null);
      notify?.(`已覆盖保存 V${currentVersion.number}`, 'success');
    } catch (err) {
      if (err?.status === 409) {
        setError(err.message || '该版本已被其他窗口修改，请刷新后再保存');
      } else {
        setError(err.message || '覆盖保存失败');
      }
    } finally {
      setActionBusy(false);
    }
  }

  function returnVersion(project, version) {
    if (visibleDocument.current === project.id) {
      return onOpenProject(location.returnProjectId, {
        documentId: project.id, versionId: version.id, title: project.title,
      });
    }
  }

  async function adoptIntoLinkedProject(docProject, targetProjectId, existingVersion = null) {
    if (!docProject || !targetProjectId) return;
    setActionBusy(true);
    setError('');
    try {
      const version = existingVersion || await archive(docProject, '二创定稿', true);
      if (!version) throw new Error('未能保存二创版本，请重试');
      const { project: targetProj } = await api.get(`/api/projects/${targetProjectId}`);
      await api.post(`/api/projects/${targetProjectId}/copy-library/adopt`, {
        document_id: docProject.id,
        version_id: version.id,
        revision_hash: version.revision_hash,
        apply_cover_titles: true,
        updated: targetProj.updated,
      });
      notify?.('已采用定稿并同步到视频项目', 'success');
      onOpenProject(targetProjectId);
    } catch (err) {
      setError(err.message || '同步到视频项目失败');
    } finally {
      setActionBusy(false);
    }
  }

  async function returnDraft(project) {
    setActionBusy(true);
    try {
      const version = await archive(project, '二创回稿', true);
      await returnVersion(project, version);
    } finally {
      setActionBusy(false);
    }
  }

  const { projectGroups, standaloneDocs } = useMemo(() => {
    if (groups && (Array.isArray(groups.project_groups) || Array.isArray(groups.standalone))) {
      return {
        projectGroups: groups.project_groups || [],
        standaloneDocs: groups.standalone || [],
      };
    }
    return { projectGroups: [], standaloneDocs: documents };
  }, [groups, documents]);

  const linkedProjectId = location.returnProjectId || current?.projects?.[0]?.id || '';

  const activeCopyText = currentVersion
    ? (editingVersion ? versionDraft?.working_text : versionPreview?.working_text)
    : doc?.working_text;

  const renderDocRow = (item, opts = {}) => {
    const badge = getStatusBadge(item.progress);
    const isSelected = selected === item.id;
    const isUsedInVideo = Boolean(
      item.used_in_video
      || item.adopted
      || (current?.project.id === item.id && current.projects?.some((p) => p.active?.document_id === item.id)),
    );
    const displayTitle = opts.titleOverride || item.title;
    return (
      <li key={item.id}>
        <button
          type="button"
          aria-pressed={isSelected}
          disabled={actionBusy}
          className={`w-full px-3 py-2.5 text-left text-xs transition border-y border-transparent ${
            isSelected
              ? 'bg-teal-50/90 text-teal-950 border-teal-200/80 shadow-[inset_0_0_0_1px_rgba(13,148,136,0.12)]'
              : 'hover:bg-slate-50 text-slate-700'
          }`}
          onClick={() => { if (item.id !== selected && guardedCanLeave()) choose(item.id); }}
        >
          <div className="flex items-center gap-1.5">
            {opts.projectLabel && (
              <span className="shrink-0 rounded bg-slate-200/80 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600">
                项目
              </span>
            )}
            <span className="truncate font-semibold leading-snug">{displayTitle}</span>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${badge.cls}`}>{badge.label}</span>
            <span className="text-[11px] text-slate-500">{item.version_count} 版</span>
            {isUsedInVideo && (
              <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
                已用于视频
              </span>
            )}
          </div>
        </button>
      </li>
    );
  };

  const activeGroupDocs = useMemo(() => {
    const grp = projectGroups.find((g) => (g.documents || []).some((d) => d.id === selected));
    return grp?.documents || [];
  }, [projectGroups, selected]);

  return (
    <div className="mx-auto w-full max-w-[1920px] space-y-2.5">
      <header className="wb-card flex flex-wrap items-center justify-between gap-2 px-4 py-2">
        <div className="flex flex-wrap items-center gap-2.5 min-w-0">
          <h1 className="text-base font-bold text-slate-800">图书二创</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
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
          {doc && (
            <span className="text-[11px] text-slate-500">
              {autoSaving ? '保存中…' : docDirty ? '未保存' : '已保存'}
            </span>
          )}
          {doc && (!autoSave || docDirty) && (
            <button
              type="button"
              disabled={actionBusy || autoSaving}
              className="wb-btn-secondary py-1 px-2.5 text-xs"
              onClick={async () => {
                setAutoSaving(true);
                try {
                  if (await saveDocument(null, true)) notify?.('文案已保存', 'success');
                } finally {
                  setAutoSaving(false);
                }
              }}
            >
              保存文案
            </button>
          )}
          {location.returnProjectId && (
            <button
              type="button"
              disabled={actionBusy}
              className="wb-btn-secondary py-1 px-3 text-xs"
              onClick={() => { if (guardedCanLeave()) onOpenProject(location.returnProjectId); }}
            >
              返回项目文案
            </button>
          )}
          <button
            type="button"
            disabled={actionBusy}
            className="wb-btn-primary py-1 px-3 text-xs"
            onClick={() => setCreating((value) => !value)}
          >
            新建文案
          </button>
        </div>
      </header>

      {creating && (
        <form onSubmit={create} className="wb-card flex flex-wrap items-end gap-2 p-3">
          <label className="text-xs">
            文案名称
            <input
              className="wb-input mt-1 block py-1.5"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              maxLength={80}
              required
            />
          </label>
          <label className="text-xs">
            书名（选填）
            <input
              className="wb-input mt-1 block py-1.5"
              value={book}
              onChange={(event) => setBook(event.target.value)}
            />
          </label>
          <button type="submit" disabled={actionBusy} className="wb-btn-primary py-1.5 text-xs">创建文案</button>
        </form>
      )}

      {error && (
        <p role="alert" className="wb-card border-red-200 bg-red-50 p-3 text-xs text-red-800">
          {error}
        </p>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-[220px_minmax(0,1fr)]">
        <aside className="wb-card overflow-hidden" aria-label="文案库">
          <h2 className="border-b border-slate-200 px-3 py-2 text-sm font-bold text-slate-800">文案库</h2>
          <div className="max-h-[70vh] overflow-y-auto divide-y divide-slate-200">
            {projectGroups.length > 0 && (
              <div>
                <div className="bg-slate-100/80 px-3 py-1.5 text-[11px] font-bold tracking-wide text-slate-600">项目文案</div>
                <div className="divide-y divide-slate-100">
                  {projectGroups.map((group) => {
                    const docs = group.documents || [];
                    if (!docs.length) return null;
                    const primaryDoc = docs.find((d) => d.id === selected) || docs[0];
                    const totalVersions = docs.reduce((sum, d) => sum + (d.version_count || 0), 0);
                    return (
                      <ul key={group.project_id} className="divide-y divide-slate-100">
                        {renderDocRow(
                          { ...primaryDoc, version_count: totalVersions || primaryDoc.version_count },
                          { projectLabel: true, titleOverride: group.project_title || primaryDoc.title },
                        )}
                      </ul>
                    );
                  })}
                </div>
              </div>
            )}

            <div>
              {projectGroups.length > 0 && (
                <div className="bg-slate-100/80 px-3 py-1.5 text-[11px] font-bold tracking-wide text-slate-600">独立文案</div>
              )}
              <ul className="divide-y divide-slate-100">
                {standaloneDocs.map(renderDocRow)}
              </ul>
            </div>
          </div>
          {!documents.length && (
            <p className="p-3 text-xs text-slate-600">新建一篇，或从项目「2 文案」送稿过来。</p>
          )}
        </aside>

        <div className="min-w-0 space-y-3">
          {current && doc && (
            <>
              {/* Single compact top version & relation bar */}
              <section ref={versionToolbar} aria-label="稿件版本与项目关联" className="wb-card space-y-2 px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  {/* Left: Document title + Version selector + inline link badge */}
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <h2 className="truncate max-w-[220px] text-sm font-bold text-slate-800">{doc.title}</h2>
                    <select
                      id="copy-library-version"
                      aria-label="文案版本"
                      value={versionId || ''}
                      disabled={actionBusy}
                      onChange={(event) => selectVersion(event.target.value)}
                      className="wb-select min-h-[32px] w-48 py-1 text-xs"
                    >
                      <option value="">实时编辑稿（二创中）</option>
                      {current.versions.map((item) => (
                        <option key={item.id} value={item.id}>{versionLabel(item)}</option>
                      ))}
                    </select>
                    {activeGroupDocs.length > 1 && (
                      <select
                        aria-label="同项目历史文案"
                        value={selected}
                        disabled={actionBusy}
                        onChange={(event) => {
                          if (event.target.value !== selected && guardedCanLeave()) choose(event.target.value);
                        }}
                        className="wb-select min-h-[32px] w-36 py-1 text-xs"
                      >
                        {activeGroupDocs.map((item, idx) => (
                          <option key={item.id} value={item.id}>
                            历史稿 {idx + 1}（{item.version_count}版）
                          </option>
                        ))}
                      </select>
                    )}
                    {current.projects.map((item) => {
                      const adoptedText = item.active?.document_id === selected ? versionLabel(item.active) : '尚未采用';
                      const label = item.title === doc.title
                        ? `关联项目：${adoptedText}`
                        : `关联：${item.title} · ${adoptedText}`;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          title={`点击打开项目：${item.title}`}
                          className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-100"
                          onClick={() => { if (guardedCanLeave()) onOpenProject(item.id); }}
                        >
                          {label}
                        </button>
                      );
                    })}
                  </div>

                  {/* Right: Primary actions + [ 更多 ▾ ] */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    {currentVersion && !editingVersion && (
                      <button
                        type="button"
                        disabled={!versionPreview || actionBusy}
                        onClick={startEditVersion}
                        className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                      >
                        编辑正文
                      </button>
                    )}
                    {currentVersion && editingVersion && (
                      <>
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={cancelEditVersion}
                          className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                        >
                          取消
                        </button>
                        <button
                          type="button"
                          disabled={actionBusy || !versionDraft?.working_text?.trim()}
                          onClick={saveEditVersion}
                          className="wb-btn-primary min-h-[32px] py-1 px-2.5 text-xs"
                        >
                          {actionBusy ? '保存中…' : `覆盖保存 V${currentVersion.number}`}
                        </button>
                      </>
                    )}

                    {location.returnProjectId ? (
                      <button
                        type="button"
                        disabled={actionBusy || (!currentVersion && !doc.working_text?.trim())}
                        onClick={() => {
                          if (!guardedCanLeave()) return;
                          if (currentVersion) returnVersion(doc, currentVersion);
                          else adoptIntoLinkedProject(doc, location.returnProjectId);
                        }}
                        className="wb-btn-primary min-h-[32px] py-1 px-3 text-xs font-semibold"
                      >
                        带回项目
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled={actionBusy || (!currentVersion && !doc.working_text?.trim())}
                        onClick={() => {
                          if (!guardedCanLeave()) return;
                          if (linkedProjectId) {
                            adoptIntoLinkedProject(doc, linkedProjectId, currentVersion);
                          } else if (currentVersion) {
                            prepareTarget('use');
                          } else {
                            archive(doc, '二创定稿', true).then((ver) => {
                              if (ver) prepareTarget('use');
                            });
                          }
                        }}
                        title={!currentVersion && !doc.working_text?.trim() ? '请先生成或填写正文内容' : undefined}
                        className="wb-btn-primary min-h-[32px] py-1 px-3 text-xs font-semibold"
                      >
                        用这版去做视频 →
                      </button>
                    )}

                    {/* Secondary actions menu */}
                    <div ref={moreMenuRef} className="relative">
                      <button
                        type="button"
                        aria-expanded={moreMenuOpen}
                        disabled={actionBusy}
                        onClick={() => setMoreMenuOpen((v) => !v)}
                        className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                      >
                        更多 ▾
                      </button>
                      {moreMenuOpen && (
                        <div className="absolute right-0 top-full z-20 mt-1 w-40 rounded-xl border border-slate-200 bg-white py-1 shadow-lg">
                          <button
                            type="button"
                            disabled={actionBusy || !doc.working_text?.trim()}
                            onClick={() => {
                              setMoreMenuOpen(false);
                              setShowSaveAsModal((v) => !v);
                            }}
                            className="block w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                          >
                            另存为新版本
                          </button>
                          <button
                            type="button"
                            disabled={!activeCopyText?.trim()}
                            onClick={() => {
                              setMoreMenuOpen(false);
                              copyWorkbenchText(activeCopyText, notify);
                            }}
                            className="block w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                          >
                            复制正文
                          </button>
                          <button
                            type="button"
                            disabled={actionBusy}
                            onClick={() => prepareTarget('link')}
                            className="block w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                          >
                            关联其他项目
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {showSaveAsModal && (
                  <form onSubmit={saveVersion} className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-2.5">
                    <input
                      className="wb-input min-h-[36px] w-48 py-1"
                      aria-label="版本名称"
                      placeholder="输入新版本名称，如：口语精简版"
                      required
                      maxLength={40}
                      value={versionName}
                      onChange={(event) => setVersionName(event.target.value)}
                    />
                    <button type="submit" disabled={actionBusy || !versionName.trim()} className="wb-btn-primary min-h-[36px] py-1">
                      确认保存
                    </button>
                    <button type="button" onClick={() => setShowSaveAsModal(false)} className="wb-btn-secondary min-h-[36px] py-1">
                      取消
                    </button>
                  </form>
                )}

                {targetAction && (
                  <div className="flex flex-wrap items-center gap-2 rounded-lg bg-indigo-50/50 p-2">
                    <label className="flex items-center gap-2">
                      目标项目
                      <select className="wb-select py-1" value={destination} onChange={(event) => setDestination(event.target.value)}>
                        {!targets.length && <option value="">请先新建制作项目</option>}
                        {targets.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
                      </select>
                    </label>
                    <button type="button" disabled={!destination || actionBusy} className="wb-btn-primary py-1" onClick={chooseTarget}>
                      {targetAction === 'link' ? '确认关联' : '对比制作稿'}
                    </button>
                    <button type="button" className="wb-btn-secondary py-1" onClick={() => setTargetAction('')}>
                      取消
                    </button>
                  </div>
                )}
              </section>

              <BookRecreationPanel
                key={selected}
                project={doc}
                updateProject={updateField}
                llmModels={llmModels}
                saveProject={saveDocument}
                refreshProject={refreshDocument}
                notify={notify}
                onAdopted={reload}
                onOpenVersions={() => {
                  selectVersion(current.versions[0]?.id || '');
                  versionToolbar.current?.scrollIntoView({ block: 'nearest' });
                }}
                hasSavedVersions={Boolean(current.versions?.length)}
                onReturnDraft={linkedProjectId ? (docProj) => adoptIntoLinkedProject(docProj, linkedProjectId) : undefined}
                displayedVersion={currentVersion ? { summary: currentVersion, detail: versionPreview, error: previewError } : null}
                onShowCandidate={() => selectVersion('')}
                editingVersion={editingVersion}
                versionDraft={versionDraft}
                onVersionDraftChange={setVersionDraft}
                onStartEditVersion={startEditVersion}
                onCancelEditVersion={cancelEditVersion}
                onSaveEditVersion={saveEditVersion}
                savingVersion={actionBusy}
                onCoverSelectionChange={setCoverSelection}
                latestReport={current.latest_report}
                serverProgress={current.progress}
              />
            </>
          )}
          {!current && selected && <p className="wb-card p-3 text-xs text-slate-600">正在加载文案…</p>}
        </div>
      </div>

      {picker && currentVersion && (
        <CopyVersionPicker
          project={picker.project}
          documents={picker.documents}
          documentId={selected}
          versionId={currentVersion.id}
          onClose={() => setPicker(null)}
          onAdopted={(project) => {
            setPicker(null);
            notify?.('项目已采用所选版本', 'success');
            onOpenProject(project.id);
          }}
        />
      )}
    </div>
  );
}
