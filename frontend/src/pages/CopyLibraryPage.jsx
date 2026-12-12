import { useConfirm } from '../components/ConfirmDialog';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Copy, Mic, RefreshCw } from 'lucide-react';
import { api } from '../api';
import { useAutoSavePreference } from '../autoSave';
import BookRecreationPanel, { toTtsHomophoneText } from '../components/BookRecreationPanel';
import CopyProgressBadge from '../components/CopyProgressBadge';
import CopyAssociation from '../components/CopyAssociation';
import CopyVersionPicker, { versionLabel } from '../components/CopyVersionPicker';
import { copyWorkbenchText } from '../components/UiKit';
import { useCopyDocument } from '../hooks/useCopyDocument';
import { isCurrentProjectSnapshot } from '../projectMerge';
import { isActiveTaskListStatus } from '../taskStatus';

import { CostValue, RecreationCosts } from '../components/CostSummary';

function defaultVersionName() {
  const today = new Date();
  return [today.getFullYear(), today.getMonth() + 1, today.getDate()]
    .map((part) => String(part).padStart(2, '0')).join('-');
}

export default function CopyLibraryPage({
  location, canLeave, onDirtyChange, onOpenProject, onProjectSynced, onRefreshPage, refreshingPage = false, notify, llmModels, costRevision = 0,
  queueTasks = [], onTaskSubmitted, onShowQueue,
}) {
  const confirm = useConfirm();
  const [documents, setDocuments] = useState([]);
  const [groups, setGroups] = useState(null);
  const [collapsedGroups, setCollapsedGroups] = useState({});
  const [selected, setSelected] = useState(location.documentId);
  const [detail, setDetail] = useState(null);
  const [versionName, setVersionName] = useState('');
  const [showSaveAsModal, setShowSaveAsModal] = useState(false);
  const returnDraftRef = useRef(null);
  const syncDraftRef = useRef(null);
  const [versionId, setVersionId] = useState('');
  const [preview, setPreview] = useState(null);
  const [previewError, setPreviewError] = useState('');
  const [editingVersion, setEditingVersion] = useState(false);
  const [versionDraft, setVersionDraft] = useState(null);
  const [coverSelection, setCoverSelection] = useState({
    cover_main_title: '',
    cover_sub_title: '',
    cover_visual_prompt: '',
  });
  const [headerTip, setHeaderTip] = useState(null);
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
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [syncModalOpen, setSyncModalOpen] = useState(false);
  const [syncTargetId, setSyncTargetId] = useState('');
  const [syncFields, setSyncFields] = useState(['voice_script']);
  const [syncBusy, setSyncBusy] = useState(false);
  const [overwriteModalOpen, setOverwriteModalOpen] = useState(false);
  const [overwriteVersionId, setOverwriteVersionId] = useState('');
  const [overwriteSyncProject, setOverwriteSyncProject] = useState(false);
  const [overwriteBusy, setOverwriteBusy] = useState(false);
  const [revision, refresh] = useState(0);
  const reload = useCallback(() => refresh((value) => value + 1), []);
  const documentTasks = queueTasks.filter((task) => task.project_id === selected
    && ['book_recreation', 'book_cover_titles', 'book_voice_script'].includes(task.type) && isActiveTaskListStatus(task.status));
  const taskKey = documentTasks.map((task) => task.id).sort().join(',');
  const seenTaskKey = useRef(taskKey);
  useEffect(() => {
    if (seenTaskKey.current === taskKey) return;
    seenTaskKey.current = taskKey;
    reload();
  }, [taskKey, reload]);
  const visibleDocument = useRef(selected);
  const moreMenuRef = useRef(null);

  useEffect(() => {
    visibleDocument.current = selected;
    return () => { visibleDocument.current = null; };
  }, [selected]);

  useEffect(() => {
    if (location.documentId) setSelected(location.documentId);
  }, [location]);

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
  }, [revision, costRevision]);

  useEffect(() => {
    if (!selected) return undefined;
    const request = new AbortController();
    api.get('/api/copy-library/' + selected, { signal: request.signal })
      .then((result) => {
        if (request.signal.aborted) return;
        setDetail((current) => (current?.project.id === selected && !isCurrentProjectSnapshot(result.project, current.project)
          ? { ...result, project: current.project } : result));
        setVersionId((current) => result.versions.some((item) => item.id === current) ? current : '');
      })
      .catch((err) => { if (!request.signal.aborted) setError(err.message); });
    return () => request.abort();
  }, [selected, revision, costRevision, location.documentId, location.returnProjectId]);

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
  const latestEditableVersion = current?.versions.find((item) => !item.archived_copy);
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
    receiveDocument,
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

  const confirmDiscardVersionEdit = useCallback(async () => {
    if (!versionEditingDirty) return true;
    return confirm('当前版本有未保存的修改，确定放弃并切换吗？');
  }, [versionEditingDirty, confirm]);

  const guardedCanLeave = useCallback(async () => {
    if (versionEditingDirty) return confirmDiscardVersionEdit();
    return canLeave ? canLeave() : true;
  }, [canLeave, confirmDiscardVersionEdit, versionEditingDirty]);

  async function selectVersion(id, discardConfirmed = false) {
    if (id === (versionId || '')) return;
    if (!discardConfirmed && !await confirmDiscardVersionEdit()) return;
    setEditingVersion(false);
    setVersionDraft(null);
    setVersionId(id);
    setPreview(null);
    setPreviewError('');
    setTargetAction('');
    setMoreMenuOpen(false);
  }

  function choose(id) {
    setEditingVersion(false);
    setVersionDraft(null);
    setSelected(id);
    setDetail(null);
    setVersionName('');
    setShowSaveAsModal(false);
    setVersionId('');
    setPreview(null);
    setPreviewError('');
    setDestination('');
    setTargetAction('');
    setMoreMenuOpen(false);
    setError('');
  }

  async function create(event) {
    event.preventDefault();
    if (!title.trim() || !await guardedCanLeave()) return;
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

  async function prepareTarget(action, preferredProjectId = '') {
    setMoreMenuOpen(false);
    setActionBusy(true);
    setError('');
    try {
      const response = await api.get('/api/copy-library/targets');
      setTargets(response.projects);
      setDestination((currentId) => {
        const preferred = preferredProjectId || currentId;
        return response.projects.some((item) => item.id === preferred) ? preferred : response.projects[0]?.id || '';
      });
      setTargetAction(action);
    } catch (err) {
      setError(err.message);
    } finally {
      setActionBusy(false);
    }
  }

  async function chooseTarget() {
    if (!destination || !current || !targetAction) return;
    if (targetAction === 'draft') {
      await adoptWorkingDraft(doc, destination);
      return;
    }
    if (targetAction === 'use' && (!currentVersion || !await guardedCanLeave())) return;
    setActionBusy(true);
    setError('');
    try {
      const { project } = await api.get('/api/projects/' + destination);
      setPicker({ project, documents: [{ id: selected, title: current.project.title }] });
      setTargetAction('');
    } catch (err) {
      setError(err.message || '操作失败');
    } finally {
      setActionBusy(false);
    }
  }

  async function archive(project, name, sourceVersionId, coverOverride = null) {
    if (project?.id && (!doc || isCurrentProjectSnapshot(project, doc))) {
      receiveDocument(project);
      updatedProject(project);
    }
    const targetProject = docDirty ? await saveDocument(null, true) : project;
    if (!targetProject) throw new Error('请先保存工作稿');
    const coverMainTitle = (
      coverOverride?.coverMainTitle
      || targetProject.intake_info?.cover_main_title
      || coverSelection.cover_main_title
      || targetProject.intake?.cover_main_title
      || ''
    );
    const coverSubTitle = (
      coverOverride?.coverSubTitle
      || targetProject.intake_info?.cover_sub_title
      || coverSelection.cover_sub_title
      || targetProject.intake?.cover_sub_title
      || ''
    );
    const coverVisualPrompt = (
      coverOverride?.coverVisualPrompt
      || targetProject.intake_info?.cover_visual_prompt
      || coverSelection.cover_visual_prompt
      || targetProject.intake?.cover_visual_prompt
      || ''
    );
    const result = await api.post('/api/copy-library/' + targetProject.id + '/versions', {
      updated: targetProject.updated,
      name,
      cover_main_title: coverMainTitle,
      cover_sub_title: coverSubTitle,
      ...(coverVisualPrompt ? { cover_visual_prompt: coverVisualPrompt } : {}),
      source_version_id: sourceVersionId,
    });
    if (visibleDocument.current === targetProject.id) {
      receiveDocument(result.project);
      updatedProject(result.project);
      reload();
    }
    return result.version;
  }

  async function saveAsNewVersionDirect() {
    if (!doc || actionBusy || !await confirmDiscardVersionEdit()) return;
    setActionBusy(true);
    setError('');
    try {
      let sourceProject = doc;
      let coverOverride = null;
      if (!currentVersion && syncDraftRef.current) {
        const synced = await syncDraftRef.current();
        if (!synced?.project) return;
        sourceProject = synced.project;
        coverOverride = {
          coverMainTitle: synced.coverMainTitle,
          coverSubTitle: synced.coverSubTitle,
        };
      }
      const created = await archive(sourceProject, defaultVersionName(), currentVersion?.id, coverOverride);
      notify?.(`已更新并生成新版本 V${created?.number || ''}`, 'success');
    } catch (err) {
      setError(err.message || '生成新版本失败');
    } finally {
      setActionBusy(false);
    }
  }

  async function saveVersion(event) {
    event.preventDefault();
    if (!doc || actionBusy || !await confirmDiscardVersionEdit()) return;
    setActionBusy(true);
    setError('');
    try {
      let sourceProject = doc;
      let coverOverride = null;
      if (!currentVersion && syncDraftRef.current) {
        const synced = await syncDraftRef.current();
        if (!synced?.project) return;
        sourceProject = synced.project;
        coverOverride = {
          coverMainTitle: synced.coverMainTitle,
          coverSubTitle: synced.coverSubTitle,
        };
      }
      await archive(sourceProject, versionName.trim() || defaultVersionName(), currentVersion?.id, coverOverride);
      setVersionName('');
      setShowSaveAsModal(false);
      notify?.('文案新版本已保存', 'success');
    } catch (err) {
      setError(err.message || '保存版本失败');
    } finally {
      setActionBusy(false);
    }
  }

  async function startEditVersion() {
    const latest = latestEditableVersion;
    if (!latest || !await guardedCanLeave()) return;
    let version = versionPreview;
    if (latest.id !== version?.id) {
      setActionBusy(true);
      setError('');
      try {
        version = await api.get(`/api/copy-library/${selected}/versions/${latest.id}`);
        if (visibleDocument.current !== selected) return;
        await selectVersion(latest.id, true);
        setPreview(version);
      } catch (err) {
        setError(err.message || '读取最近版本失败');
        return;
      } finally {
        setActionBusy(false);
      }
    }
    setVersionDraft({
      working_text: version.working_text || '',
      cover_main_title: version.cover_main_title || '',
      cover_sub_title: version.cover_sub_title || '',
    });
    setEditingVersion(true);
    setMoreMenuOpen(false);
  }

  async function cancelEditVersion() {
    if (!await confirmDiscardVersionEdit()) return;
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
          versions: [result.summary, ...prev.versions.filter((item) => item.id !== currentVersion.id)],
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
    if (visibleDocument.current === project.id && effectiveReturnProjectId) {
      return onOpenProject(effectiveReturnProjectId, {
        documentId: project.id, versionId: version.id, title: project.title,
      });
    }
  }

  async function adoptWorkingDraft(docProject, targetProjectId, opts = {}) {
    if (!docProject || !targetProjectId || actionBusy) return;
    setActionBusy(true);
    setError('');
    try {
      const { project: target } = await api.get(`/api/projects/${targetProjectId}`);
      const decision = await confirm(`保存当前工作稿，并用作项目「${target.title}」的口播稿。完成后会打开该项目的「视频制作」。如只想留一个历史版本，可选「仅另存版本」。`, {
        title: '保存并采用工作稿', confirmLabel: '保存并用于项目', alternateLabel: '仅另存版本',
      });
      if (decision === 'alternate') {
        setVersionName(defaultVersionName());
        setShowSaveAsModal(true);
        setTargetAction('');
        return;
      }
      if (!decision) return;
      const saved = opts.skipSave ? docProject : await saveDocument(null, true);
      if (!saved) return;
      const adopted = await api.post(`/api/projects/${targetProjectId}/copy-library/adopt`, {
        document_id: saved.id,
        document_updated: saved.updated,
        updated: target.updated,
        use_working_draft: true,
        cover_main_title: opts.coverMainTitle || saved.intake_info?.cover_main_title || coverSelection.cover_main_title,
        cover_sub_title: opts.coverSubTitle || saved.intake_info?.cover_sub_title || coverSelection.cover_sub_title,
        cover_visual_prompt: opts.coverVisualPrompt || saved.intake_info?.cover_visual_prompt || coverSelection.cover_visual_prompt || '',
        apply_cover_titles: true,
        auto_confirm: true,
      });
      const expectedText = saved.working_text?.trim() ? saved.working_text : saved.original_text;
      if (adopted?.project?.working_text !== expectedText) {
        throw new Error('项目口播稿与已保存的工作稿不一致，请核对后重试');
      }
      if (adopted?.needs_cover_visual_prefetch) {
        api.post(`/api/projects/${targetProjectId}/cover/suggest`, { visual_only: true }).catch(() => {});
      }
      notify?.('已采用工作稿，正在进入视频制作', 'success');
      onOpenProject(targetProjectId);
    } catch (err) {
      setError(err.message || '同步到视频项目失败');
    } finally {
      setActionBusy(false);
    }
  }

  async function openSyncModal(defaultProjectId) {
    setMoreMenuOpen(false);
    setError('');
    setSyncTargetId(defaultProjectId || destination || '');
    if (!targets.length) {
      try {
        const res = await api.get('/api/copy-library/targets');
        const list = res.projects || [];
        setTargets(list);
        if (!defaultProjectId && !destination && list.length) {
          setSyncTargetId(list[0].id);
        }
      } catch (err) {
        setError(err.message || '读取项目列表失败');
      }
    }
    setSyncModalOpen(true);
  }

  function openOverwriteModal() {
    setMoreMenuOpen(false);
    setError('');
    const versions = current?.versions || [];
    if (!versions.length) return;
    const adoptedVerId = (current?.projects || [])
      .find((item) => item.active?.document_id === selected && item.active?.version_id)
      ?.active?.version_id;
    const defaultId = (adoptedVerId && versions.some((v) => v.id === adoptedVerId))
      ? adoptedVerId
      : (latestEditableVersion?.id || versions[0]?.id || '');
    setOverwriteVersionId(defaultId);
    setOverwriteSyncProject(Boolean(linkedProjectId));
    setOverwriteModalOpen(true);
  }

  async function submitOverwriteVersion(event, docProject, latestDraft) {
    event.preventDefault();
    if (!docProject || !overwriteVersionId || overwriteBusy) return;
    setOverwriteBusy(true);
    setError('');
    try {
      let sourceProject = docProject;
      let coverOverride = null;
      if (!currentVersion && syncDraftRef.current) {
        const synced = await syncDraftRef.current();
        if (!synced?.project) return;
        sourceProject = synced.project;
        coverOverride = {
          coverMainTitle: synced.coverMainTitle,
          coverSubTitle: synced.coverSubTitle,
        };
      } else {
        const saved = await saveDocument(null, true);
        if (saved) sourceProject = saved;
      }
      const draftObj = latestDraft || {};
      const versions = current?.versions || [];
      const targetVer = versions.find((v) => v.id === overwriteVersionId);
      const workingText = activeCopyText || sourceProject.working_text || sourceProject.original_text || '';
      const voiceScript = activeVoiceScript;
      const cm = String(
        coverOverride?.coverMainTitle
        || coverSelection.cover_main_title
        || sourceProject.intake_info?.cover_main_title
        || ''
      ).trim();
      const cs = String(
        coverOverride?.coverSubTitle
        || coverSelection.cover_sub_title
        || sourceProject.intake_info?.cover_sub_title
        || ''
      ).trim();
      const vp = String(
        coverSelection.cover_visual_prompt
        || sourceProject.intake_info?.cover_visual_prompt
        || draftObj.cover_scene
        || ''
      ).trim();
      const videoDescription = String(draftObj.video_description || sourceProject.video_description || '').trim();
      const videoTags = draftObj.video_tags || sourceProject.video_tags || [];
      const bookName = String(sourceProject.book_name || '').trim();
      const bookAuthor = String(sourceProject.book_author || '').trim();

      const res = await api.put(`/api/copy-library/${sourceProject.id}/versions/${overwriteVersionId}`, {
        ...(targetVer?.revision_hash ? { revision_hash: targetVer.revision_hash } : {}),
        working_text: workingText,
        voice_script: voiceScript,
        cover_main_title: cm,
        cover_sub_title: cs,
        cover_visual_prompt: vp,
        video_description: videoDescription,
        video_tags: videoTags,
        book_name: bookName,
        book_author: bookAuthor,
      });

      if (res?.summary) {
        setDetail((prev) => (prev ? {
          ...prev,
          versions: (prev.versions || []).map((v) => (v.id === overwriteVersionId ? res.summary : v)),
        } : prev));
      }
      if (res?.project) {
        receiveDocument(res.project);
        updatedProject(res.project);
      }
      reload();

      if (overwriteSyncProject && linkedProjectId) {
        const availableFields = ['working_text'];
        if (voiceScript) availableFields.push('voice_script');
        if (cm || cs) availableFields.push('cover_titles');
        if (vp) availableFields.push('cover_scene');
        if (videoDescription || videoTags.length) availableFields.push('video_publication');
        if (bookName || bookAuthor) availableFields.push('book_info');
        availableFields.push('pronunciation_map');
        const syncRes = await api.post(`/api/projects/${linkedProjectId}/copy-library/sync-fields`, {
          document_id: sourceProject.id,
          fields: availableFields,
          working_text: workingText,
          voice_script: voiceScript,
          cover_main_title: cm,
          cover_sub_title: cs,
          cover_visual_prompt: vp,
          video_description: videoDescription,
          video_tags: videoTags,
          book_name: bookName,
          book_author: bookAuthor,
          voice_notes: draftObj.voice_notes || [],
        });
        if (syncRes?.project) onProjectSynced?.(syncRes.project);
      }

      setOverwriteModalOpen(false);
      notify?.(
        `已将当前调整覆盖更新到 V${res?.summary?.number || targetVer?.number || ''}${overwriteSyncProject && linkedProjectId ? ' 并同步关联项目' : ''}`,
        'success',
      );
    } catch (err) {
      setError(err.message || '覆盖已存版本失败');
    } finally {
      setOverwriteBusy(false);
    }
  }

  async function submitSelectiveSync(event, docProject, latestDraft) {
    event.preventDefault();
    if (!syncTargetId || !docProject || !syncFields.length || syncBusy) return;
    setSyncBusy(true);
    setError('');
    try {
      const saved = await saveDocument(null, true);
      const docObj = saved || docProject;
      const draftObj = latestDraft || {};
      const payload = {
        document_id: docObj.id,
        fields: syncFields,
        working_text: activeCopyText || docObj.working_text || docObj.original_text || '',
        voice_script: activeVoiceScript,
        cover_main_title: coverSelection.cover_main_title || docObj.intake_info?.cover_main_title || '',
        cover_sub_title: coverSelection.cover_sub_title || docObj.intake_info?.cover_sub_title || '',
        cover_visual_prompt: coverSelection.cover_visual_prompt || docObj.intake_info?.cover_visual_prompt || draftObj.cover_scene || '',
        video_description: draftObj.video_description || docObj.video_description || '',
        video_tags: draftObj.video_tags || docObj.video_tags || [],
        book_name: docObj.book_name || '',
        book_author: docObj.book_author || '',
        voice_notes: draftObj.voice_notes || [],
      };
      const res = await api.post(`/api/projects/${syncTargetId}/copy-library/sync-fields`, payload);
      const labelMap = {
        voice_script: '配音文案',
        working_text: '字幕正文',
        cover_titles: '封面标题',
        cover_scene: '封面画面描述',
        video_publication: '发布简介与话题',
        book_info: '书名与作者',
        pronunciation_map: '配音谐音表',
      };
      const syncedNames = (res?.synced_fields || syncFields).map((f) => labelMap[f] || f).join('、');
      if (res?.project) onProjectSynced?.(res.project);
      setSyncModalOpen(false);
      notify?.(`已按需同步到项目：${syncedNames}`, 'success');
    } catch (err) {
      setError(err.message || '按需同步失败');
    } finally {
      setSyncBusy(false);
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

  const effectiveReturnProjectId = (
    location.returnProjectId
    && selected === location.documentId
    && (!current || current.projects?.some((item) => item.id === location.returnProjectId))
  ) ? location.returnProjectId : '';
  const linkedProjectId = effectiveReturnProjectId || current?.projects?.[0]?.id || '';

  const [visibleCandidate, setVisibleCandidate] = useState(null);
  const updateVisibleCandidate = useCallback((id, text, voiceScript = '') => {
    setVisibleCandidate({ id, text, voiceScript });
  }, []);
  const activeCopyText = currentVersion
    ? (editingVersion ? versionDraft?.working_text : versionPreview?.working_text)
    : ((doc?.id && visibleCandidate?.id === doc.id && visibleCandidate?.text) || doc?.working_text);
  const activeVoiceScript = currentVersion
    ? (editingVersion ? '' : String(versionPreview?.voice_script || '').trim())
    : (doc?.id && visibleCandidate?.id === doc.id
        ? String(visibleCandidate?.voiceScript || '').trim()
        : String(doc?.voice_script || '').trim());

  async function useSavedVersion() {
    if (!currentVersion || !versionPreview || !await guardedCanLeave()) return;
    if (effectiveReturnProjectId) return returnVersion(doc, versionPreview);
    prepareTarget('use', linkedProjectId);
  }

  const renderDocRow = (item, opts = {}) => {
    const isSelected = selected === item.id;
    const isUsedInVideo = Boolean(
      item.used_in_video
      || item.adopted
      || (current?.project.id === item.id && current.projects?.some((p) => p.active?.document_id === item.id)),
    );
    const displayTitle = opts.titleOverride || item.title;
    return (
      <li key={item.id} className="group relative">
        <button
          type="button"
          aria-pressed={isSelected}
          disabled={actionBusy}
          className={`w-full px-3 py-2.5 pr-8 text-left text-xs transition border-y border-transparent ${
            isSelected
              ? 'bg-teal-50/90 text-teal-950 border-teal-200/80 shadow-[inset_0_0_0_1px_rgba(13,148,136,0.12)]'
              : 'hover:bg-slate-50 text-slate-700'
          }`}
          onClick={async () => { if (item.id !== selected && await guardedCanLeave()) choose(item.id); }}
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
            <CopyProgressBadge progress={item.progress} />
            {item.archived_project_count > 0 && (
              <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700">
                {item.archived_project_count === item.linked_project_count
                  ? '已归档' : `已归档 ${item.archived_project_count}/${item.linked_project_count}`}
              </span>
            )}
            <span className="text-[11px] text-slate-500">{item.version_count} 版</span>
            {item.cost && <span className="text-[11px] text-slate-500">成本 <CostValue cost={item.cost} /></span>}
            {isUsedInVideo && (
              <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
                已用于视频
              </span>
            )}
          </div>
        </button>
        <button
          type="button"
          title={`删除「${displayTitle}」`}
          aria-label={`删除文案 ${displayTitle}`}
          disabled={actionBusy}
          onClick={async (e) => {
            e.stopPropagation();
            if (!await confirm(`确定删除历史文稿「${displayTitle}」？已同步到视频项目的成稿不会受影响。`)) return;
            setActionBusy(true);
            setError('');
            try {
              await api.del(`/api/copy-library/${item.id}`);
              notify?.(`已删除「${displayTitle}」`, 'success');
              if (selected === item.id) {
                setSelected('');
                setDetail(null);
              }
              reload();
            } catch (err) {
              setError(err.message || '删除文稿失败');
            } finally {
              setActionBusy(false);
            }
          }}
          className="absolute right-1.5 top-2 hidden rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 group-hover:block"
        >
          ✕
        </button>
      </li>
    );
  };

  const activeGroupDocs = useMemo(() => {
    const grp = projectGroups.find((g) => (g.documents || []).some((d) => d.id === selected));
    return grp?.documents || [];
  }, [projectGroups, selected]);

  return (
    <div className="w-full space-y-2.5">
      <header className="wb-card flex flex-wrap items-center justify-between gap-2 px-4 py-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={() => setSidebarCollapsed((v) => !v)}
            className="wb-btn-secondary py-1 px-2 text-[11px]"
            title={sidebarCollapsed ? '展开文案库列表' : '收起文案库列表'}
          >
            {sidebarCollapsed ? '▶ 文案库' : '◀ 收起列表'}
          </button>
          <h1 className="text-base font-bold text-slate-800">图书二创</h1>
          {current && <CopyAssociation key={selected} anchor={selected} revision={revision}
            disabled={actionBusy} notify={notify} onChanged={() => {
              setTargetAction('');
              setDestination('');
              setPicker(null);
              reload();
            }} />}
        </div>
        {headerTip?.stale && (
          <div className="inline-flex items-center gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs text-indigo-900">
            <span>资料已更新，可点重生成或直接采用</span>
            <button
              type="button"
              disabled={headerTip.disabled}
              onClick={headerTip.onRegenerate}
              className="rounded bg-indigo-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              重新生成
            </button>
            <button
              type="button"
              aria-label="忽略提醒"
              onClick={headerTip.onDismiss}
              className="text-indigo-500 hover:text-indigo-800"
            >
              ×
            </button>
          </div>
        )}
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
          {doc && (
            <button
              type="button"
              disabled={actionBusy || autoSaving}
              className="wb-btn-secondary py-1 px-2.5 text-xs"
              onClick={async () => {
                setAutoSaving(true);
                try {
                  if (!currentVersion && syncDraftRef.current) {
                    const synced = await syncDraftRef.current();
                    if (synced?.project) notify?.('文案已保存', 'success');
                    return;
                  }
                  const cm = coverSelection.cover_main_title;
                  const cs = coverSelection.cover_sub_title;
                  const vp = coverSelection.cover_visual_prompt;
                  const patch = (cm || cs || vp) && (
                    cm !== (doc.intake_info?.cover_main_title || '')
                    || cs !== (doc.intake_info?.cover_sub_title || '')
                    || (vp && vp !== (doc.intake_info?.cover_visual_prompt || ''))
                  ) ? {
                      intake_info: {
                        ...(doc.intake_info || {}),
                        cover_main_title: cm || '',
                        cover_sub_title: cs || '',
                        ...(vp ? { cover_visual_prompt: vp } : {}),
                      },
                    } : null;
                  if (await saveDocument(patch, true)) notify?.('文案已保存', 'success');
                } finally {
                  setAutoSaving(false);
                }
              }}
            >
              保存草稿
            </button>
          )}
          {effectiveReturnProjectId && (
            <button
              type="button"
              disabled={actionBusy}
              className="wb-btn-secondary py-1 px-3 text-xs"
              onClick={async () => { if (await guardedCanLeave()) onOpenProject(effectiveReturnProjectId); }}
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

      <div className={`grid items-start gap-4 ${sidebarCollapsed ? 'grid-cols-1' : 'lg:grid-cols-[220px_minmax(0,1fr)]'}`}>
        {!sidebarCollapsed && (
        <aside className="wb-card overflow-hidden lg:sticky lg:top-0 lg:flex lg:max-h-[calc(100vh-2rem)] lg:flex-col" aria-label="文案库">
          <h2 className="shrink-0 border-b border-slate-200 px-3 py-2 text-sm font-bold text-slate-800">文案库</h2>
          <div className="max-h-[70vh] overflow-y-auto divide-y divide-slate-200 lg:max-h-none lg:min-h-0 lg:flex-1">
            {projectGroups.length > 0 && (
              <div>
                <div className="bg-slate-100/80 px-3 py-1.5 text-[11px] font-bold tracking-wide text-slate-600">项目文案</div>
                <div className="divide-y divide-slate-100">
                  {projectGroups.map((group) => {
                    const docs = group.documents || [];
                    if (!docs.length) return null;
                    const primaryDoc = docs.find((d) => d.id === selected) || docs[0];
                    const totalVersions = docs.reduce((sum, d) => sum + (d.id === current?.project.id ? current.versions.length : (d.version_count || 0)), 0);
                    return (
                      <ul key={group.project_id} className="divide-y divide-slate-100">
                        {renderDocRow(
                          { ...primaryDoc, version_count: totalVersions },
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
        )}

        <div className="min-w-0 space-y-3">
          {current && doc && (
            <>
              {/* Single compact top version & relation bar */}
              <section aria-label="稿件版本与项目关联" className="wb-card sticky top-0 z-20 space-y-2 bg-white/95 px-3 py-2 text-xs shadow-[0_2px_8px_rgba(15,23,42,0.06)] backdrop-blur-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  {/* Left: Document title + Version selector + inline link badge */}
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <h2 className="truncate max-w-[220px] text-sm font-bold text-slate-800">{doc.title}</h2>
                    <RecreationCosts cost={doc.cost} isDocument />
                    <select
                      id="copy-library-version"
                      aria-label="文案版本"
                      value={versionId || ''}
                      disabled={actionBusy}
                      onChange={(event) => selectVersion(event.target.value)}
                      className="wb-select min-h-[32px] w-48 py-1 text-xs"
                    >
                      <option value="">
                        当前工作稿 · 进行中
                      </option>
                      {current.versions.map((item) => (
                        <option key={item.id} value={item.id}>
                          {versionLabel(item)} · {editingVersion && item.id === versionId ? '编辑中' : '已存档'}
                        </option>
                      ))}
                    </select>
                    {activeGroupDocs.length > 1 && (
                      <select
                        aria-label="同项目历史文案"
                        value={selected}
                        disabled={actionBusy}
                        onChange={async (event) => {
                          const id = event.target.value;
                          if (id !== selected && await guardedCanLeave()) choose(id);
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
                        <span
                          key={item.id}
                          className="inline-flex items-center rounded-md border border-slate-200 bg-slate-50 text-[11px] text-slate-600"
                        >
                          <button
                            type="button"
                            title={`点击打开项目：${item.title}`}
                            className="px-2 py-1 hover:bg-slate-100 rounded-l-md"
                            onClick={async () => { if (await guardedCanLeave()) onOpenProject(item.id); }}
                          >
                            {label}{item.archived && ' · 已归档'}
                          </button>
                          <button
                            type="button"
                            disabled={actionBusy}
                            title={`解除与项目「${item.title}」的关联`}
                            aria-label={`解除关联项目 ${item.title}`}
                            className="border-l border-slate-200 px-1.5 py-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 rounded-r-md"
                            onClick={async () => {
                              if (!await confirm(`确定解除本文案与项目「${item.title}」的关联？不会删除项目已有文稿或素材。`)) return;
                              setActionBusy(true);
                              setError('');
                              try {
                                const res = await api.del(`/api/projects/${item.id}/copy-library/link/${selected}`);
                                setDetail((prev) => (prev ? { ...prev, projects: res?.projects || prev.projects.filter((p) => p.id !== item.id) } : prev));
                                reload();
                                notify?.('已解除项目关联', 'success');
                              } catch (err) {
                                setError(err.message || '解除关联失败');
                              } finally {
                                setActionBusy(false);
                              }
                            }}
                          >
                            ×
                          </button>
                        </span>
                      );
                    })}
                  </div>

                  {/* Right: Primary actions + [ 更多 ▾ ] */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    {currentVersion && !editingVersion && (
                      <>
                        <span className="rounded-md bg-slate-100 px-2 py-1 font-medium text-slate-600">已存版本</span>
                        <button type="button" onClick={() => selectVersion('')}
                          className="wb-btn-primary min-h-[32px] py-1 px-2.5 text-xs">继续改写</button>
                        <button
                          type="button"
                          disabled={!versionPreview || !latestEditableVersion || actionBusy}
                          onClick={startEditVersion}
                          className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                        >
                          {currentVersion.id === latestEditableVersion?.id ? '编辑正文' : '编辑最近版本'}
                        </button>
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={async () => {
                            if (!await confirm(`确定删除历史版本 V${currentVersion.number}「${currentVersion.name}」？`)) return;
                            setActionBusy(true);
                            setError('');
                            try {
                              const res = await api.del(`/api/copy-library/${selected}/versions/${currentVersion.id}`);
                              const versions = res.versions || [];
                              setDetail((prev) => (prev ? { ...prev, versions } : prev));
                              const updateCount = (item) => item.id === selected ? { ...item, version_count: versions.length } : item;
                              setDocuments((rows) => rows.map(updateCount));
                              setGroups((value) => value ? {
                                ...value,
                                project_groups: (value.project_groups || []).map((group) => ({ ...group, documents: group.documents.map(updateCount) })),
                                standalone: (value.standalone || []).map(updateCount),
                              } : value);
                              setVersionId('');
                              setPreview(null);
                              reload();
                              notify?.(`已删除历史版本 V${currentVersion.number}`, 'success');
                            } catch (err) {
                              setError(err.message || '删除历史版本失败');
                            } finally {
                              setActionBusy(false);
                            }
                          }}
                          className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs border-rose-200 text-rose-600 hover:bg-rose-50"
                        >
                          删除 V{currentVersion.number}
                        </button>
                      </>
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

                    {!currentVersion && (
                      <button type="button"
                        disabled={actionBusy || (!activeCopyText?.trim() && !doc.original_text?.trim())}
                        onClick={() => returnDraftRef.current?.()}
                        title="采用当前工作稿并进入视频制作"
                        className="wb-btn-primary min-h-[32px] py-1 px-3 text-xs font-semibold">
                        进制作 →
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={actionBusy || syncBusy}
                      onClick={() => openSyncModal(linkedProjectId)}
                      title="弹窗选择只同步配音文案、标题或简介等单项到视频项目"
                      className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                    >
                      按需同步
                    </button>

                    <button
                      type="button"
                      disabled={actionBusy || (currentVersion ? !versionPreview : !activeCopyText?.trim())}
                      onClick={saveAsNewVersionDirect}
                      title="把当前调整直接生成一个新的已保存版本（不覆盖原已保存版本）"
                      className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                    >
                      存为新版本
                    </button>
                    {!currentVersion && Boolean(current?.versions?.length) && (
                      <button
                        type="button"
                        disabled={actionBusy || overwriteBusy || !activeCopyText?.trim()}
                        onClick={openOverwriteModal}
                        title="将当前工作稿的调整直接覆盖写入某个已保存版本"
                        className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                      >
                        覆盖版本
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={!activeCopyText?.trim()}
                      onClick={() => {
                        setMoreMenuOpen(false);
                        copyWorkbenchText(activeCopyText, notify);
                      }}
                      title="复制字幕正文"
                      className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                    >
                      <Copy className="h-3.5 w-3.5" />
                      复制正文
                    </button>
                    <button
                      type="button"
                      disabled={!activeCopyText?.trim() && !activeVoiceScript}
                      onClick={() => {
                        setMoreMenuOpen(false);
                        const vs = activeVoiceScript;
                        const textToCopy = vs || toTtsHomophoneText(activeCopyText);
                        copyWorkbenchText(
                          textToCopy,
                          notify,
                          vs ? '已复制配音文案' : '已复制配音文案（已处理口语数字与安全谐音）',
                        );
                      }}
                      title="复制配音文案（优先复制已生成配音版）"
                      className="wb-btn-secondary min-h-[32px] py-1 px-2.5 text-xs"
                    >
                      <Mic className="h-3.5 w-3.5" />
                      复制配音
                    </button>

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
                        <div className="absolute right-0 top-full z-30 mt-1 w-40 rounded-xl border border-slate-200 bg-white py-1 shadow-lg">
                          <button
                            type="button"
                            disabled={actionBusy || (currentVersion ? !versionPreview : !activeCopyText?.trim())}
                            onClick={() => {
                              setMoreMenuOpen(false);
                              if (!showSaveAsModal) setVersionName(defaultVersionName());
                              setShowSaveAsModal((v) => !v);
                            }}
                            className="block w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                          >
                            命名另存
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
                      placeholder="留空则使用当天日期"
                      maxLength={40}
                      value={versionName}
                      onChange={(event) => setVersionName(event.target.value)}
                    />
                    <button type="submit" disabled={actionBusy} className="wb-btn-primary min-h-[36px] py-1">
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
                      {targetAction === 'draft' ? '采用工作稿' : '对比制作稿'}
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
                onReturnDraft={(docProj, opts) => linkedProjectId
                  ? adoptWorkingDraft(docProj, linkedProjectId, opts) : prepareTarget('draft')}
                returnDraftRef={returnDraftRef}
                syncDraftRef={syncDraftRef}
                displayedVersion={currentVersion ? { summary: currentVersion, detail: versionPreview, error: previewError } : null}
                onUseSavedVersion={useSavedVersion}
                onVisibleCandidateChange={updateVisibleCandidate}
                editingVersion={editingVersion}
                versionDraft={versionDraft}
                onVersionDraftChange={setVersionDraft}
                onCancelEditVersion={cancelEditVersion}
                onSaveEditVersion={saveEditVersion}
                savingVersion={actionBusy}
                onCoverSelectionChange={setCoverSelection}
                onHeaderTipChange={setHeaderTip}
                latestReport={current.latest_report}
                serverProgress={current.progress}
                remoteRecreation={documentTasks.find((task) => task.type === 'book_recreation')}
                remoteCoverTitles={documentTasks.find((task) => task.type === 'book_cover_titles')}
                onTaskSubmitted={onTaskSubmitted}
                onShowQueue={onShowQueue}
              />
            </>
          )}
          {!current && selected && <p className="wb-card p-3 text-xs text-slate-600">正在加载文案…</p>}
        </div>
      </div>

      {syncModalOpen && doc && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[1px]"
          role="dialog"
          aria-modal="true"
          aria-label="按需同步到视频项目"
        >
          <form
            onSubmit={(e) => submitSelectiveSync(e, doc, current?.latest_report?.draft)}
            className="w-full max-w-lg rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-bold text-slate-900">按需同步到视频项目</h3>
              <button
                type="button"
                onClick={() => setSyncModalOpen(false)}
                className="rounded-lg px-2 py-1 text-xs text-slate-500 hover:bg-slate-100"
              >
                关闭
              </button>
            </div>

            <div className="space-y-1.5">
              <label className="block text-xs font-semibold text-slate-700">目标视频项目</label>
              <select
                className="wb-select w-full text-xs"
                value={syncTargetId}
                onChange={(e) => setSyncTargetId(e.target.value)}
                required
              >
                <option value="">请选择要同步到的项目</option>
                {targets.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.title}{item.book_name ? ` · 《${item.book_name}》` : ''}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-700">选择要同步的内容（未勾选的项保持原样）</span>
                <div className="flex items-center gap-2 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setSyncFields([
                      'voice_script', 'working_text', 'cover_titles',
                      'cover_scene', 'video_publication', 'book_info', 'pronunciation_map',
                    ])}
                    className="text-teal-700 hover:underline"
                  >
                    全选
                  </button>
                  <button
                    type="button"
                    onClick={() => setSyncFields([])}
                    className="text-slate-500 hover:underline"
                  >
                    清空
                  </button>
                </div>
              </div>
              {(() => {
                const draftObj = current?.latest_report?.draft || {};
                const vs = activeVoiceScript;
                const wt = String(activeCopyText || doc.working_text || doc.original_text || '').trim();
                const cm = String(coverSelection.cover_main_title || doc.intake_info?.cover_main_title || '').trim();
                const cs = String(coverSelection.cover_sub_title || doc.intake_info?.cover_sub_title || '').trim();
                const vp = String(coverSelection.cover_visual_prompt || doc.intake_info?.cover_visual_prompt || draftObj.cover_scene || '').trim();
                const desc = String(draftObj.video_description || doc.video_description || '').trim();
                const tags = (draftObj.video_tags || doc.video_tags || []).length;
                const bn = String(doc.book_name || '').trim();
                const ba = String(doc.book_author || '').trim();
                const notes = (draftObj.voice_notes || []).length;
                const options = [
                  {
                    id: 'voice_script',
                    label: '配音文案（AI 配音将优先读取）',
                    ready: Boolean(vs),
                    preview: vs ? `${vs.slice(0, 42)}${vs.length > 42 ? '…' : ''}` : '暂未生成配音版，请先点击「重新生成配音版」',
                  },
                  {
                    id: 'working_text',
                    label: '字幕正文',
                    ready: Boolean(wt),
                    preview: wt ? `${wt.slice(0, 42)}${wt.length > 42 ? '…' : ''}` : '暂无正文',
                  },
                  {
                    id: 'cover_titles',
                    label: '封面标题（主标 + 副标）',
                    ready: Boolean(cm || cs),
                    preview: (cm || cs) ? `${cm}${cs ? ` / ${cs}` : ''}` : '暂无封面标题',
                  },
                  {
                    id: 'cover_scene',
                    label: '封面画面描述',
                    ready: Boolean(vp),
                    preview: vp ? `${vp.slice(0, 42)}${vp.length > 42 ? '…' : ''}` : '暂无画面描述',
                  },
                  {
                    id: 'video_publication',
                    label: '发布简介与话题',
                    ready: Boolean(desc || tags),
                    preview: (desc || tags) ? `${desc ? desc.slice(0, 30) : ''}${tags ? ` · ${tags}个话题` : ''}` : '暂无简介与话题',
                  },
                  {
                    id: 'book_info',
                    label: '书名与作者',
                    ready: Boolean(bn || ba),
                    preview: (bn || ba) ? `《${bn || '未填'}》${ba ? ` · ${ba}` : ''}` : '暂无书名作者',
                  },
                  {
                    id: 'pronunciation_map',
                    label: '配音谐音表',
                    ready: Boolean(notes || wt),
                    preview: notes ? `${notes} 条易错读词条` : '基于正文提取内置安全读音规则',
                  },
                ];
                return (
                  <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
                    {options.map((opt) => {
                      const checked = syncFields.includes(opt.id);
                      return (
                        <label
                          key={opt.id}
                          className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-2.5 text-xs transition ${
                            checked ? 'border-teal-500 bg-teal-50/40' : 'border-slate-200 bg-white hover:bg-slate-50'
                          } ${!opt.ready ? 'opacity-60' : ''}`}
                        >
                          <input
                            type="checkbox"
                            className="mt-0.5 accent-[#0D9488]"
                            checked={checked}
                            disabled={!opt.ready}
                            onChange={(e) => {
                              setSyncFields((prev) => (
                                e.target.checked
                                  ? [...prev, opt.id]
                                  : prev.filter((item) => item !== opt.id)
                              ));
                            }}
                          />
                          <div className="min-w-0 flex-1">
                            <div className="font-semibold text-slate-800">{opt.label}</div>
                            <div className="truncate text-[11px] text-slate-500">{opt.preview}</div>
                          </div>
                        </label>
                      );
                    })}
                  </div>
                );
              })()}
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setSyncModalOpen(false)}
                className="wb-btn-secondary text-xs"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={syncBusy || !syncTargetId || !syncFields.length}
                className="wb-btn-primary text-xs"
              >
                {syncBusy ? '同步中…' : `确认同步（${syncFields.length} 项）`}
              </button>
            </div>
          </form>
        </div>
      )}

      {overwriteModalOpen && doc && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[1px]"
          role="dialog"
          aria-modal="true"
          aria-label="覆盖已存版本"
        >
          <form
            onSubmit={(e) => submitOverwriteVersion(e, doc, current?.latest_report?.draft)}
            className="w-full max-w-md rounded-2xl border border-[#E2E8F0] bg-white p-5 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-bold text-slate-900">覆盖已存版本</h3>
              <button
                type="button"
                onClick={() => setOverwriteModalOpen(false)}
                className="rounded-lg px-2 py-1 text-xs text-slate-500 hover:bg-slate-100"
              >
                关闭
              </button>
            </div>
            <p className="text-xs leading-relaxed text-slate-600">
              将当前工作稿的最新调整（正文、配音文案、封面标题、简介与话题）直接覆盖写入所选版本，不会新增版本号。
            </p>
            <div className="space-y-1.5">
              <label className="block text-xs font-semibold text-slate-700">选择要覆盖的已存版本</label>
              <select
                className="wb-select w-full text-xs"
                value={overwriteVersionId}
                onChange={(e) => setOverwriteVersionId(e.target.value)}
                required
              >
                {(current?.versions || []).map((v) => {
                  const isAdopted = (current?.projects || []).some(
                    (item) => item.active?.document_id === selected && item.active?.version_id === v.id,
                  );
                  return (
                    <option key={v.id} value={v.id}>
                      V{v.number} · {v.name}{isAdopted ? '（当前项目已采用）' : ''}
                    </option>
                  );
                })}
              </select>
            </div>
            {linkedProjectId && (
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  className="accent-[#0D9488]"
                  checked={overwriteSyncProject}
                  onChange={(e) => setOverwriteSyncProject(e.target.checked)}
                />
                <span>同时同步更新关联视频项目</span>
              </label>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setOverwriteModalOpen(false)}
                className="wb-btn-secondary text-xs"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={overwriteBusy || !overwriteVersionId}
                className="wb-btn-primary text-xs"
              >
                {overwriteBusy ? '覆盖中…' : '确认覆盖'}
              </button>
            </div>
          </form>
        </div>
      )}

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
