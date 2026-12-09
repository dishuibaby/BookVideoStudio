import React, { useEffect, useRef, useState } from 'react';
import { api } from '../api';

export function versionLabel(version) {
  return version ? 'V' + version.number + ' ' + version.name : '尚未采用';
}

function characterCount(text) {
  return (text?.match(/[\p{L}\p{N}]/gu) || []).length;
}

export default function CopyVersionPicker({
  project, documents, documentId: initialDocument, versionId: initialVersion, onClose, onAdopted,
}) {
  const root = useRef(null);
  const [documentId, selectDocument] = useState(initialDocument || documents[0]?.id || '');
  const [versionId, selectVersion] = useState(initialVersion || '');
  const [versions, setVersions] = useState([]);
  const [version, setVersion] = useState(null);
  const [includeOriginal, setIncludeOriginal] = useState(!(project.original_text || project.source_text || '').trim());
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const current = project.working_text ?? project.draft_text ?? '';
  const original = project.original_text ?? project.source_text ?? '';

  useEffect(() => {
    root.current?.showModal();
  }, []);

  useEffect(() => {
    if (!documentId) {
      setLoading(false);
      return undefined;
    }
    const request = new AbortController();
    setLoading(true);
    setVersion(null);
    api.get('/api/copy-library/' + documentId, { signal: request.signal })
      .then((value) => {
        if (request.signal.aborted) return;
        setVersions(value.versions);
        if (documentId === initialDocument && initialVersion) {
          if (value.versions.some((row) => row.id === initialVersion)) {
            selectVersion(initialVersion);
          } else {
            selectVersion('');
            setError('找不到带回的版本，请手动选稿');
          }
        } else {
          selectVersion(value.versions[0]?.id || '');
        }
      })
      .catch((err) => { if (!request.signal.aborted) setError(err.message); })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [documentId, initialDocument, initialVersion]);

  useEffect(() => {
    if (!documentId || !versionId) return undefined;
    const request = new AbortController();
    setVersion(null);
    api.get('/api/copy-library/' + documentId + '/versions/' + versionId, { signal: request.signal })
      .then((value) => { if (!request.signal.aborted) setVersion(value); })
      .catch((err) => { if (!request.signal.aborted) setError(err.message); });
    return () => request.abort();
  }, [documentId, versionId]);

  const eligible = Boolean(version && version.id === versionId && !loading);
  const replaceOriginal = Boolean(includeOriginal && version?.original_text?.trim());
  const textChanges = eligible && (version.working_text !== current || (replaceOriginal && version.original_text !== original));

  async function adopt(event) {
    event.preventDefault();
    if (!eligible || saving) return;
    setSaving(true);
    setError('');
    try {
      const result = await api.post('/api/projects/' + project.id + '/copy-library/adopt', {
        updated: project.updated, document_id: documentId, version_id: versionId, include_original: replaceOriginal,
      });
      onAdopted(result.project);
    } catch (err) {
      setError(err.message || '采用失败，请重新打开项目再试');
    } finally {
      setSaving(false);
    }
  }

  return (
    <dialog ref={root} aria-labelledby="copy-version-heading" onCancel={(event) => {
      event.preventDefault();
      if (!saving) onClose();
    }} className="m-auto max-h-[90vh] w-[min(860px,calc(100%-24px))] rounded-xl border border-slate-200 bg-white p-0 text-slate-700 shadow-xl backdrop:bg-slate-900/50">
      <form onSubmit={adopt} className="space-y-4 p-4 sm:p-5">
        <div className="flex items-center justify-between gap-2">
          <div><h2 id="copy-version-heading" className="font-bold text-slate-800">对比并选稿</h2>
            <p className="text-xs text-slate-600">目标项目 · {project.title || project.name}</p></div>
          <button type="button" disabled={saving} onClick={onClose} className="wb-btn-secondary py-1 text-xs">关闭</button>
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="text-xs">文案
            <select aria-label="选择文案" className="wb-select mt-1 w-full" value={documentId} disabled={saving}
              onChange={(event) => { selectDocument(event.target.value); selectVersion(''); setVersions([]); setVersion(null); setError(''); }}>
              {documents.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
            </select>
          </label>
          <label className="text-xs">版本
            <select aria-label="选择稿件版本" className="wb-select mt-1 w-full" value={versionId}
              disabled={saving || loading || !versions.length}
              onChange={(event) => { selectVersion(event.target.value); setVersion(null); setError(''); }}>
              {!versionId && <option value="">{loading ? '正在加载…' : versions.length ? '请选择版本' : '尚无版本'}</option>}
              {versions.map((item) => <option key={item.id} value={item.id}>{versionLabel(item)}</option>)}
            </select>
          </label>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <article className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <h3 className="mb-2 text-xs font-bold">当前制作稿 · {characterCount(current)} 字</h3>
            <div className="max-h-60 overflow-y-auto whitespace-pre-wrap break-words text-sm leading-relaxed" tabIndex={0}>
              {current || '暂无制作稿'}
            </div>
          </article>
          <article className="rounded-lg border border-indigo-200 bg-indigo-50/40 p-3">
            <h3 className="mb-2 text-xs font-bold">拟采用 · {versionLabel(version)}{version && ` · ${characterCount(version.working_text)} 字`}</h3>
            <div className="max-h-60 overflow-y-auto whitespace-pre-wrap break-words text-sm leading-relaxed" tabIndex={0}>
              {version?.working_text || (error ? '版本加载失败' : '正在读取版本…')}
            </div>
          </article>
        </div>
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={replaceOriginal} disabled={saving || !version?.original_text?.trim()}
            onChange={(event) => setIncludeOriginal(event.target.checked)} />
          同时采用这一版原稿
        </label>
        {replaceOriginal && original !== version.original_text && (
          <details className="rounded border border-slate-200 p-2 text-xs">
            <summary className="cursor-pointer font-semibold">查看将采用的原稿</summary>
            <p className="mt-2 max-h-36 overflow-y-auto whitespace-pre-wrap">{version.original_text}</p>
          </details>
        )}
        <p className="text-xs text-slate-600">
          {textChanges ? '采用后需重新确认口播稿。已有分镜、图片和配音会保留。' : '采用时会记录这篇文案和所选版本。'}
        </p>
        {error && <p role="alert" className="text-xs text-red-800">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" disabled={saving} onClick={onClose} className="wb-btn-secondary py-1.5 text-xs">取消</button>
          <button type="submit" disabled={!eligible || saving} className="wb-btn-primary py-1.5 text-xs">
            {saving ? '正在采用…' : '确认采用此版本'}
          </button>
        </div>
      </form>
    </dialog>
  );
}
