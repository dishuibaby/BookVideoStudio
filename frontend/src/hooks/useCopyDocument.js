import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { isCurrentProjectSnapshot, rebaseProjectEdit } from '../projectMerge';

function sameValue(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  if (Array.isArray(a)) return a.length === b.length && a.every((item, idx) => sameValue(item, b[idx]));
  const keysA = Object.keys(a).filter((k) => a[k] !== undefined);
  const keysB = Object.keys(b).filter((k) => b[k] !== undefined);
  return keysA.length === keysB.length && keysA.every((k) => Object.hasOwn(b, k) && sameValue(a[k], b[k]));
}

export function useCopyDocument(initialProject, onProjectUpdated, notify) {
  const [state, setState] = useState(() => ({ base: initialProject || null, local: initialProject || null }));
  const [savingIds, setSavingIds] = useState(() => new Set());
  const stateRef = useRef(state);
  stateRef.current = state;
  const inFlightRef = useRef(new Map());

  const receiveDocument = useCallback((fresh, sent = null) => {
    if (!fresh?.id) return;
    setState((prev) => {
      let next = prev;
      if (!prev.base || prev.base.id !== fresh.id) {
        next = { base: fresh, local: fresh };
      } else if (isCurrentProjectSnapshot(fresh, prev.base)) {
        const rebased = rebaseProjectEdit({ base: prev.base, local: prev.local, conflicts: [] }, fresh, sent);
        next = { base: rebased.base, local: rebased.local };
      }
      stateRef.current = next;
      return next;
    });
  }, []);

  useEffect(() => {
    if (!initialProject?.id) {
      setState({ base: null, local: null });
      return;
    }
    setState((prev) => {
      if (!prev.base || prev.base.id !== initialProject.id) return { base: initialProject, local: initialProject };
      if (initialProject.updated !== prev.base.updated && isCurrentProjectSnapshot(initialProject, prev.base)) {
        const rebased = rebaseProjectEdit({ base: prev.base, local: prev.local, conflicts: [] }, initialProject, null);
        return { base: rebased.base, local: rebased.local };
      }
      return prev;
    });
  }, [initialProject]);

  const updateField = useCallback((patch) => {
    setState((prev) => {
      if (!prev.local) return prev;
      const nextPatch = { ...(typeof patch === 'function' ? patch(prev.local) : patch) };
      if ('draft_text' in nextPatch && !('working_text' in nextPatch)) {
        nextPatch.working_text = nextPatch.draft_text;
      } else if ('working_text' in nextPatch && !('draft_text' in nextPatch)) {
        nextPatch.draft_text = nextPatch.working_text;
      }
      const nextWorking = 'working_text' in nextPatch ? nextPatch.working_text : prev.local.working_text;
      const textChanged = nextWorking !== prev.local.working_text;
      if (textChanged && !('voice_script' in nextPatch)) {
        nextPatch.voice_script = '';
      }
      return { ...prev, local: { ...prev.local, ...nextPatch } };
    });
  }, []);

  const refreshDocument = useCallback(async (signal) => {
    const id = stateRef.current.local?.id;
    if (!id) return null;
    const res = await api.get(`/api/projects/${id}`, { signal });
    const fresh = res?.project || res;
    if (!signal?.aborted && fresh?.id && stateRef.current.local?.id === id) {
      receiveDocument(fresh);
      onProjectUpdated?.(fresh);
    }
    return fresh;
  }, [onProjectUpdated, receiveDocument]);

  const saveDocument = useCallback(async (patchOverride = null, silent = false) => {
    const current = stateRef.current.local;
    const savedDoc = stateRef.current.base;
    if (!current?.id) return null;
    const resolvedPatch = typeof patchOverride === 'function' ? patchOverride(current) : patchOverride;
    const nextDoc = resolvedPatch ? { ...current, ...resolvedPatch } : current;
    if (resolvedPatch) setState((prev) => (prev.local?.id === current.id ? { ...prev, local: nextDoc } : prev));
    const previous = inFlightRef.current.get(current.id);
    if (previous && !resolvedPatch) return previous;
    if (!previous && silent && !resolvedPatch && sameValue(nextDoc, savedDoc)) return savedDoc;

    setSavingIds((ids) => new Set(ids).add(current.id));
    const run = (async () => {
      try {
        const base = await (previous || Promise.resolve(savedDoc));
        if (previous && !base) return null;
        const live = stateRef.current.local;
        const sent = previous && live?.id === current.id ? { ...live, ...resolvedPatch } : nextDoc;
        const res = await api.put(`/api/projects/${current.id}`, {
          ...sent,
          updated: base?.updated ?? sent.updated,
        });
        const saved = res?.project || res || sent;
        if (stateRef.current.local?.id === current.id) receiveDocument(saved, sent);
        onProjectUpdated?.(saved);
        if (!silent) notify?.('文案已保存', 'success');
        return saved;
      } catch (err) {
        if (err?.status === 409) {
          if (stateRef.current.local?.id === current.id) await refreshDocument().catch(() => {});
          notify?.(err.message || '文案已被其他操作更新，已刷新最新内容', 'error');
        } else {
          notify?.(err?.message || '保存失败', 'error');
        }
        return null;
      } finally {
        if (inFlightRef.current.get(current.id) === run) {
          inFlightRef.current.delete(current.id);
          setSavingIds((ids) => {
            const next = new Set(ids);
            next.delete(current.id);
            return next;
          });
        }
      }
    })();
    inFlightRef.current.set(current.id, run);
    return run;
  }, [notify, onProjectUpdated, receiveDocument, refreshDocument]);

  const dirty = useMemo(() => Boolean(state.local && state.base && !sameValue(state.local, state.base)), [state.local, state.base]);

  return {
    doc: state.local,
    savedDoc: state.base,
    dirty,
    saving: savingIds.has(state.local?.id),
    updateField,
    saveDocument,
    receiveDocument,
    refreshDocument,
  };
}
