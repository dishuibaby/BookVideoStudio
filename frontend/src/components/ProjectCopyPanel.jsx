import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { useConfirm } from './ConfirmDialog';
import CopyVersionPicker, { versionLabel } from './CopyVersionPicker';

export default function ProjectCopyPanel({
  linkRevision, onUnlinked, project, savedProject, saveProject, onSend, onOpenLibrary, onAdopted, notify, returnedCopy, onDismissReturnedCopy, inline = false, cardMode = false,
}) {
  const confirm = useConfirm();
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
  }, [id, updated, linkRevision]);

  const relation = library?.relation;
  const active = relation?.active;
  const currentDocument = library?.documents.find((item) => item.id === active?.document_id);
  const newer = currentDocument?.latest && currentDocument.latest.number > active?.number;
  const available = library?.documents || [];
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
      notify?.('请先在图书二创中准备一份稿件', 'info');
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

  async function resolveAndSend(options = {}) {
    const { newDocument = false, documentId = '' } = options;
    setBusy(true);
    setError('');
    try {
      const saved = await saveProject(null, true);
      if (!saved) return;
      let result = await api.post('/api/projects/' + id + '/copy-library/send', {
        updated: saved.updated,
        new_document: newDocument,
        ...(documentId ? { document_id: documentId } : {}),
      });
      if (!newDocument && result?.source_diff) {
        const diff = result.source_diff;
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
          result = await api.post('/api/projects/' + id + '/copy-library/send', {
            updated: result.project?.updated || saved.updated,
            document_id: result.document_id,
            replace_source: true,
          });
          notify?.('已将最新对标原文同步到二创页面', 'success');
        }
      }
      onSend(result.document_id, result.project);
    } catch (err) {
      setError(err.message || '送稿失败');
    } finally {
      setBusy(false);
    }
  }

  function send(newDocument = false) {
    return resolveAndSend({ newDocument });
  }

  function openLinkedDocument(docId) {
    return resolveAndSend({ newDocument: false, documentId: docId });
  }

  async function unlinkDocument(docId, docTitle) {
    if (busy) return;
    const confirmed = await confirm(
      `确定解除与文案「${docTitle}」的关联？不会删除项目已有文稿或素材。`,
      { title: '解除文案关联', confirmLabel: '确认解除' },
    );
    if (!confirmed) return;
    setBusy(true);
    setError('');
    try {
      const res = await api.del(`/api/projects/${id}/copy-library/link/${docId}`);
      setLibrary((prev) => (prev ? { ...prev, relation: res?.relation || prev.relation } : prev));
      onUnlinked?.();
      notify?.('已解除文案关联', 'success');
    } catch (err) {
      setError(err.message || '解除关联失败');
    } finally {
      setBusy(false);
    }
  }

  if (cardMode) {
    return (
      <>
        <section aria-label="制作稿来源" className="wb-card flex flex-col justify-between gap-2 p-3 text-xs">
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-bold text-slate-800">制作稿来源</h2>
              <span className="truncate max-w-[160px] rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700" title={active ? `${currentDocument?.title || '文案库'} · ${versionLabel(active)}` : '项目工作稿'}>
                {active ? `${currentDocument?.title || '文案库'} · ${versionLabel(active)}${relation.modified ? ' · 已改' : ''}` : '项目工作稿'}
              </span>
            </div>
            {newer && (
              <button type="button" disabled={busy}
                className="w-full rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-left text-[11px] font-medium text-amber-900 hover:bg-amber-100"
                onClick={() => pick(currentDocument.id, currentDocument.latest.id)}>
                有新版 {versionLabel(currentDocument.latest)} · 切换
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button type="button" className="wb-btn-secondary py-1 px-2 text-[11px]" disabled={busy} onClick={() => send()}>
              带稿去二创
            </button>
            <button type="button" className="wb-btn-primary py-1 px-2 text-[11px]" disabled={busy || !library}
              onClick={() => pick(active?.document_id || relation?.documents?.at(-1))}>
              从文案库选稿
            </button>
            {!!relation?.documents?.length && relation.documents.map((docId) => {
              const doc = library.documents.find((item) => item.id === docId);
              return doc && (
                <span key={docId} className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50 text-[11px]">
                  <button type="button" className="px-2 py-1 font-medium text-slate-700 hover:bg-slate-100 rounded-l-lg" disabled={busy}
                    onClick={() => openLinkedDocument(docId)}>
                    {doc.title}
                  </button>
                  <button type="button" className="border-l border-slate-200 px-1.5 py-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 rounded-r-lg"
                    disabled={busy} title={`解除与「${doc.title}」的关联`} aria-label={`解除关联文案 ${doc.title}`}
                    onClick={() => unlinkDocument(docId, doc.title)}>
                    ×
                  </button>
                </span>
              );
            })}
            {!!relation?.documents?.length && (
              <button type="button" className="px-1 py-1 text-[11px] font-medium text-indigo-700 hover:underline" disabled={busy}
                onClick={() => send(true)}>
                另存文案库
              </button>
            )}
          </div>
          {error && <p role="alert" className="text-[11px] text-red-700">{error}</p>}
        </section>
        {comparison && <CopyVersionPicker {...comparison} documents={comparisonDocuments}
          onClose={closeComparison} onAdopted={(updatedProject) => {
            closeComparison();
            onAdopted(updatedProject);
            notify?.('已采用所选版本', 'success');
          }} />}
      </>
    );
  }

  if (inline) {
    return (
      <>
        <div className="flex min-w-0 flex-wrap items-center gap-1.5 text-left">
          <div className="flex min-w-0 max-w-full items-center gap-1.5 text-xs">
            <span className="shrink-0 font-semibold text-slate-700">制作稿来源</span>
            {currentDocument ? (
              <button type="button" disabled={busy}
                className="min-w-0 max-w-full truncate text-left font-medium text-indigo-700 hover:underline"
                title={currentDocument.title} onClick={() => openLinkedDocument(currentDocument.id)}>
                {currentDocument.title}
              </button>
            ) : (
              <span className="text-slate-600">{active ? '文案库' : '项目工作稿'}</span>
            )}
            {active && (
              <span className="min-w-0 truncate text-[11px] text-slate-600" title={versionLabel(active)}>
                {versionLabel(active)}{relation.modified ? ' · 已改' : ''}
              </span>
            )}
          </div>
          <button type="button" className="wb-btn-secondary shrink-0 px-2 py-1 text-[11px]" disabled={busy || !library}
            onClick={() => pick(active?.document_id || relation?.documents?.at(-1))}>
            从文案库选稿
          </button>
          <button type="button" className="wb-btn-secondary shrink-0 px-2 py-1 text-[11px]" disabled={busy} onClick={() => send()}>
            带稿去二创
          </button>
          {!!relation?.documents?.length && (
            <button type="button" className="shrink-0 px-1.5 py-1 text-[11px] font-medium text-indigo-700 hover:underline" disabled={busy}
              onClick={() => send(true)}>
              另存文案库
            </button>
          )}
          {newer && (
            <button type="button" disabled={busy}
              className="max-w-full truncate rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-100"
              title={`新版 ${versionLabel(currentDocument.latest)} · 切换`}
              onClick={() => pick(currentDocument.id, currentDocument.latest.id)}>
              新版 {versionLabel(currentDocument.latest)} · 切换
            </button>
          )}
          {relation?.documents?.filter((docId) => docId !== currentDocument?.id).map((docId) => {
            const doc = library.documents.find((item) => item.id === docId);
            return doc && (
              <span key={docId} className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50 text-[11px]">
                <button type="button" className="px-2 py-1 font-medium text-slate-700 hover:bg-slate-100 rounded-l-lg" disabled={busy}
                  onClick={() => openLinkedDocument(docId)}>
                  {doc.title}
                </button>
                <button type="button" className="border-l border-slate-200 px-1.5 py-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 rounded-r-lg"
                  disabled={busy} title={`解除与「${doc.title}」的关联`} aria-label={`解除关联文案 ${doc.title}`}
                  onClick={() => unlinkDocument(docId, doc.title)}>
                  ×
                </button>
              </span>
            );
          })}
          {error && <span role="alert" className="text-[11px] text-red-700">{error}</span>}
        </div>
        {comparison && <CopyVersionPicker {...comparison} documents={comparisonDocuments}
          onClose={closeComparison} onAdopted={(updatedProject) => {
            closeComparison();
            onAdopted(updatedProject);
            notify?.('已采用所选版本', 'success');
          }} />}
      </>
    );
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
            return doc && (
              <span key={docId} className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50 text-xs">
                <button type="button" className="px-2 py-1 font-medium text-slate-700 hover:bg-slate-100 rounded-l-lg" disabled={busy}
                  onClick={() => openLinkedDocument(docId)}>
                  {doc.title}
                </button>
                <button type="button" className="border-l border-slate-200 px-1.5 py-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 rounded-r-lg"
                  disabled={busy} title={`解除与「${doc.title}」的关联`} aria-label={`解除关联文案 ${doc.title}`}
                  onClick={() => unlinkDocument(docId, doc.title)}>
                  ×
                </button>
              </span>
            );
          })}
          <button type="button" className="px-2 py-1 text-xs font-medium text-indigo-700 hover:underline" disabled={busy}
            onClick={() => send(true)}>另存到文案库</button>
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
