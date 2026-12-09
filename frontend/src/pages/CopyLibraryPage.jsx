import React, { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import CopyVersionPicker, { versionLabel } from '../components/CopyVersionPicker';
import { copyWorkbenchText } from '../components/UiKit';
import { isCurrentProjectSnapshot } from '../projectMerge';
import StudioPage from './StudioPage';

export default function CopyLibraryPage({
  location, canLeave, onDirtyChange, onOpenProject, notify, settings, llmModels,
}) {
  const [documents, setDocuments] = useState([]);
  const [selected, setSelected] = useState(location.documentId);
  const [detail, setDetail] = useState(null);
  const [versionName, setVersionName] = useState('');
  const [versionId, setVersionId] = useState(null);
  const [preview, setPreview] = useState(null);
  const [previewError, setPreviewError] = useState('');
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
  const reload = () => refresh((value) => value + 1);
  const visibleDocument = useRef(selected);
  const versionToolbar = useRef(null);
  useEffect(() => {
    visibleDocument.current = selected;
    return () => { visibleDocument.current = null; };
  }, [selected]);

  useEffect(() => {
    const request = new AbortController();
    api.get('/api/copy-library', { signal: request.signal })
      .then(({ documents: rows }) => {
        if (request.signal.aborted) return;
        setDocuments(rows);
        setSelected((current) => rows.some((item) => item.id === current) ? current : rows[0]?.id || '');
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
        setDetail((current) => current?.project.id === selected && !isCurrentProjectSnapshot(result.project, current.project)
          ? { ...result, project: current.project } : result);
        setVersionId((current) => {
          if (current === '' || result.versions.some((item) => item.id === current)) return current;
          return selected === location.documentId && location.returnProjectId ? '' : result.versions[0]?.id || '';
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
  const currentVersion = current?.versions.find((item) => item.id === versionId);
  const versionPreview = currentVersion && preview?.id === versionId ? preview : null;

  function selectVersion(id) {
    setVersionId(id);
    setPreview(null);
    setPreviewError('');
    setTargetAction('');
  }

  function choose(id) {
    setSelected(id);
    setDetail(null);
    setVersionName('');
    selectVersion(null);
    setError('');
  }

  async function create(event) {
    event.preventDefault();
    if (!title.trim() || !canLeave()) return;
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
    setActionBusy(true);
    setError('');
    try {
      const response = await api.get('/api/copy-library/targets');
      setTargets(response.projects);
      setDestination((currentId) => response.projects.some((item) => item.id === currentId)
        ? currentId : response.projects[0]?.id || '');
      setTargetAction(action);
    } catch (err) {
      setError(err.message);
    } finally {
      setActionBusy(false);
    }
  }

  async function chooseTarget() {
    if (!destination || !current || !targetAction) return;
    if (targetAction === 'use' && (!currentVersion || !canLeave())) return;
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

  function updatedProject(project) {
    setDetail((value) => value?.project.id === project.id && isCurrentProjectSnapshot(project, value.project)
      ? { ...value, project } : value);
    setDocuments((rows) => rows.map((item) => item.id === project.id
      ? { ...item, title: project.title, book_name: project.book_name } : item));
  }

  async function archive(project, name, reuseLatest = false) {
    const result = await api.post('/api/copy-library/' + project.id + '/versions', {
      updated: project.updated, name, reuse_latest: reuseLatest,
    });
    if (visibleDocument.current === project.id) {
      updatedProject(result.project);
      setVersionId(result.version.id);
      reload();
    }
    return result.version;
  }

  async function saveVersion(event) {
    event.preventDefault();
    if (!current || versionId !== '' || !versionName.trim() || actionBusy || !canLeave()) return;
    setActionBusy(true);
    setError('');
    try {
      await archive(current.project, versionName.trim());
      setVersionName('');
      notify?.('文案新版本已保存', 'success');
    } catch (err) {
      setError(err.message || '保存版本失败');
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

  async function returnDraft(project) {
    setActionBusy(true);
    try {
      const version = await archive(project, '二创回稿', true);
      await returnVersion(project, version);
    } finally {
      setActionBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-[1680px] space-y-3">
      <header className="wb-card flex flex-wrap items-center justify-between gap-3 p-4">
        <div><h1 className="text-lg font-bold text-slate-800">图书二创</h1>
          {location.returnProjectTitle && <p className="text-xs text-slate-600">来源项目 · {location.returnProjectTitle}</p>}</div>
        <div className="flex flex-wrap gap-2">
          {location.returnProjectId && <button type="button" disabled={actionBusy} className="wb-btn-secondary py-1.5 text-xs"
            onClick={() => { if (canLeave()) onOpenProject(location.returnProjectId); }}>返回项目文案</button>}
          <button type="button" disabled={actionBusy} className="wb-btn-primary py-1.5 text-xs"
            onClick={() => setCreating((value) => !value)}>新建文案</button>
        </div>
      </header>
      {creating && <form onSubmit={create} className="wb-card flex flex-wrap items-end gap-2 p-3">
        <label className="text-xs">文案名称
          <input className="wb-input mt-1 block py-1.5" value={title} onChange={(event) => setTitle(event.target.value)}
            maxLength={80} required />
        </label>
        <label className="text-xs">书名（选填）
          <input className="wb-input mt-1 block py-1.5" value={book} onChange={(event) => setBook(event.target.value)} />
        </label>
        <button type="submit" disabled={actionBusy} className="wb-btn-primary py-1.5 text-xs">创建文案</button>
      </form>}
      {error && <p role="alert" className="wb-card border-red-200 bg-red-50 p-3 text-xs text-red-800">{error}</p>}
      <div className="grid items-start gap-3 lg:grid-cols-[minmax(145px,190px)_minmax(0,1fr)]">
        <aside className="wb-card overflow-hidden" aria-label="文案库">
          <h2 className="border-b border-slate-200 px-3 py-2 text-sm font-bold text-slate-800">文案库</h2>
          <ul className="max-h-96 divide-y divide-slate-100 overflow-y-auto">
            {documents.map((item) => <li key={item.id}>
              <button type="button" aria-pressed={selected === item.id} disabled={actionBusy}
                className={'w-full px-3 py-2 text-left text-xs ' + (selected === item.id ? 'bg-indigo-50 text-indigo-800' : 'hover:bg-slate-50')}
                onClick={() => { if (item.id !== selected && canLeave()) choose(item.id); }}>
                <span className="block break-words font-semibold">{item.title}</span>
                <span className="mt-1 block text-slate-600">{item.version_count} 个版本</span>
              </button>
            </li>)}
          </ul>
          {!documents.length && <p className="p-3 text-xs text-slate-600">新建一篇，或从项目「2 文案」送稿过来。</p>}
        </aside>
        <div className="min-w-0 space-y-3">
          {current && <>
            <div className="wb-card flex flex-wrap items-center justify-between gap-2 p-3">
              <h2 className="min-w-0 break-words font-semibold text-slate-800">{current.project.title}</h2>
            </div>
            <section ref={versionToolbar} aria-label="稿件版本与项目关联" className="wb-card space-y-3 p-3 text-xs">
              <form onSubmit={saveVersion} className="flex items-center gap-2 overflow-x-auto whitespace-nowrap pb-1 [&>*]:shrink-0">
                <label className="font-bold text-slate-800" htmlFor="copy-library-version">稿件版本</label>
                <select id="copy-library-version" aria-label="文案版本" value={versionId || ''} disabled={actionBusy}
                  onChange={(event) => selectVersion(event.target.value)} className="wb-select w-48 py-1.5">
                  <option value="">当前二创候选</option>
                  {current.versions.map((item) => <option key={item.id} value={item.id}>{versionLabel(item)}</option>)}
                </select>
                <button type="button" className="wb-btn-secondary py-1.5" disabled={!versionPreview}
                  onClick={() => copyWorkbenchText(versionPreview.working_text, notify)}>复制所选版本</button>
                {location.returnProjectId && currentVersion && (
                  <button type="button" className="wb-btn-secondary py-1.5" disabled={actionBusy}
                    onClick={() => { if (canLeave()) returnVersion(current.project, currentVersion); }}>带回所选版本</button>
                )}
                <button type="button" className="wb-btn-primary py-1.5"
                  disabled={!currentVersion || actionBusy} onClick={() => prepareTarget('use')}>用于项目</button>
                <button type="button" className="wb-btn-secondary py-1.5"
                  disabled={actionBusy} onClick={() => prepareTarget('link')}>关联项目</button>
                <input className="wb-input w-32 py-1.5" aria-label="版本名称" placeholder="当前稿版本名" required
                  disabled={versionId !== '' || actionBusy}
                  maxLength={40} value={versionName} onChange={(event) => setVersionName(event.target.value)} />
                <button type="submit" className="wb-btn-primary py-1.5"
                  disabled={versionId !== '' || actionBusy || !current.project.working_text?.trim()}>
                  保存为新版本
                </button>
              </form>
              {!!current.projects.length && <div className="flex flex-wrap items-center gap-2 text-slate-600">
                已关联
                {current.projects.map((item) => <button key={item.id} type="button" className="wb-btn-secondary py-1"
                  onClick={() => { if (canLeave()) onOpenProject(item.id); }}>
                  {item.title} · {item.active?.document_id === selected ? versionLabel(item.active) : '尚未采用'}
                </button>)}
              </div>}
              {targetAction && <div className="flex flex-wrap items-center gap-2 rounded-lg bg-indigo-50/50 p-2">
                <label className="flex items-center gap-2">目标项目
                  <select className="wb-select py-1" value={destination} onChange={(event) => setDestination(event.target.value)}>
                    {!targets.length && <option value="">请先新建制作项目</option>}
                    {targets.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
                  </select>
                </label>
                <button type="button" disabled={!destination || actionBusy} className="wb-btn-primary py-1"
                  onClick={chooseTarget}>{targetAction === 'link' ? '确认关联' : '对比制作稿'}</button>
                <button type="button" className="wb-btn-secondary py-1" onClick={() => setTargetAction('')}>取消</button>
              </div>}
            </section>
            <StudioPage key={selected} project={current.project} copyWorkspace settings={settings}
              llmModels={llmModels} notify={notify} onDirtyChange={onDirtyChange}
              onReturnDraft={location.returnProjectId ? returnDraft : undefined}
              displayedVersion={currentVersion ? { summary: currentVersion, detail: versionPreview, error: previewError } : null}
              onShowCandidate={() => selectVersion('')}
              onOpenVersions={() => { selectVersion(''); versionToolbar.current?.scrollIntoView({ block: 'nearest' }); }}
              onProjectUpdated={updatedProject} />
          </>}
          {!current && selected && <p className="wb-card p-3 text-xs text-slate-600">正在加载文案…</p>}
        </div>
      </div>
      {picker && currentVersion && <CopyVersionPicker project={picker.project} documents={picker.documents}
        documentId={selected} versionId={currentVersion.id} onClose={() => setPicker(null)}
        onAdopted={(project) => {
          setPicker(null);
          notify?.('项目已采用所选版本', 'success');
          onOpenProject(project.id);
        }} />}
    </div>
  );
}
