import React, { useEffect, useState } from 'react';
import { api } from '../api';
import CopyVersionPicker, { versionLabel } from './CopyVersionPicker';

export default function ProjectCopyPanel({
  project, savedProject, saveProject, onSend, onOpenLibrary, onAdopted, notify, returnedCopy, onDismissReturnedCopy,
}) {
  const [library, setLibrary] = useState(null);
  const [picker, setPicker] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const id = project.id;
  const updated = savedProject?.updated;
  useEffect(() => {
    const request = new AbortController();
    api.get('/api/copy-library?project_id=' + id, { signal: request.signal })
      .then((value) => { if (!request.signal.aborted) setLibrary(value); })
      .catch((err) => { if (!request.signal.aborted) setError(err.message); });
    return () => request.abort();
  }, [id, updated]);

  const relation = library?.relation;
  const active = relation?.active;
  const currentDocument = library?.documents.find((item) => item.id === active?.document_id);
  const newer = currentDocument?.latest && currentDocument.latest.number > active?.number;
  const available = (library?.documents || []).filter((item) => item.version_count > 0);
  const comparison = picker || (returnedCopy && savedProject?.id === id && {
    project: savedProject, documentId: returnedCopy.documentId, versionId: returnedCopy.versionId,
  });
  const comparisonDocuments = returnedCopy && !available.some((item) => item.id === returnedCopy.documentId)
    ? [{ id: returnedCopy.documentId, title: returnedCopy.title }, ...available] : available;

  function closeComparison() {
    setPicker(null);
    onDismissReturnedCopy?.();
  }

  async function pick(documentId, versionId) {
    if (!available.length) {
      notify?.('请先在图书二创中保存一个版本', 'info');
      return;
    }
    setBusy(true);
    try {
      const saved = await saveProject(null, true);
      if (saved) setPicker({ project: saved, documentId, versionId });
    } finally {
      setBusy(false);
    }
  }

  async function send(newDocument = false) {
    setBusy(true);
    setError('');
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      const result = await api.post('/api/projects/' + id + '/copy-library/send', {
        updated: saved.updated, new_document: newDocument, carry_current: true,
      });
      onSend(result.document_id, result.project);
    } catch (err) {
      setError(err.message || '送稿失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="制作稿来源" className="wb-card space-y-3 p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div><h2 className="font-bold text-slate-800">制作稿来源</h2>
          <p className="text-xs text-slate-600">{active
            ? (currentDocument?.title || '文案库') + ' · ' + versionLabel(active) + (relation.modified ? ' · 项目内已编辑' : '')
            : '项目工作稿'}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="wb-btn-secondary py-1.5 text-xs" disabled={busy} onClick={() => send()}>
            带稿去二创
          </button>
          <button type="button" className="wb-btn-primary py-1.5 text-xs" disabled={busy || !library}
            onClick={() => pick(active?.document_id || relation?.documents?.at(-1))}>从文案库选稿</button>
        </div>
      </div>
      {newer && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <span>文案库已有 {versionLabel(currentDocument.latest)}，项目仍使用 {versionLabel(active)}。</span>
          <button type="button" disabled={busy} className="wb-btn-secondary py-1 text-xs"
            onClick={() => pick(currentDocument.id, currentDocument.latest.id)}>对比并切换版本</button>
        </div>
      )}
      {!!relation?.documents?.length && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
          关联文案
          {relation.documents.map((docId) => {
            const doc = library.documents.find((item) => item.id === docId);
            return doc && <button key={docId} type="button" className="wb-btn-secondary py-1 text-xs" disabled={busy}
              onClick={() => onOpenLibrary(docId)}>{doc.title}</button>;
          })}
          <button type="button" className="px-2 py-1 text-xs font-medium text-indigo-700 hover:underline" disabled={busy}
            onClick={() => send(true)}>另存项目稿到文案库</button>
        </div>
      )}
      {error && <p role="alert" className="text-xs text-red-800">{error}</p>}
      {comparison && <CopyVersionPicker {...comparison} documents={comparisonDocuments}
        onClose={closeComparison} onAdopted={(updatedProject) => {
          closeComparison();
          onAdopted(updatedProject);
          notify?.('已采用所选版本', 'success');
        }} />}
    </section>
  );
}
