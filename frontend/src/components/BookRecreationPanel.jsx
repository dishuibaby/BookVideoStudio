import React, { useEffect, useRef, useState } from 'react';
import { api, pollTask } from '../api';
import { copyWorkbenchText } from './UiKit';

const BRIEF_FIELDS = [
  ['author', '作者', 80], ['edition', '商品版本', 120], ['audience', '受众', 120],
  ['target', '目标篇幅或时长', 120], ['purchase_entry', '实际购买入口', 500],
];
const BRIEF_NOTES = [
  ['selling_points', '已核实的卖点', 1200], ['evidence', '出处或商品页依据', 1500],
];
const WAIT_OPTIONS = { timeoutMs: 55 * 60 * 1000 };
const STEPS = ['检查原稿', '拆解原稿', '设计提纲', '生成候选', '复查成稿', '改编文案'];
const ANALYSIS_FIELDS = [
  ['audience', '目标受众与场景'], ['hook', '核心悬念机制'], ['beats', '段落功能链'],
  ['facts', '可保留的内容'], ['risks', '不可照搬与待核实'], ['product_gap', '商品承接与缺口'],
];

function ReviewDetails({ review }) {
  return (
    <div className="space-y-2">
      <p>{review.summary}</p>
      {Boolean(review.findings?.length) && (
        <ul className="divide-y divide-slate-200 px-1">
          {review.findings.map(({ quote, risk, action }, index) => (
            <li key={index} className="py-2 leading-relaxed">
              {quote && <div className="font-semibold text-slate-800">「{quote}」</div>}
              <div>{risk}</div><div className="text-slate-600">{action}</div>
            </li>
          ))}
        </ul>
      )}
      {Boolean(review.questions?.length) && (
        <ul className="list-disc space-y-1 pl-5 text-amber-900">
          {review.questions.map((question, index) => <li key={index}>{question}</li>)}
        </ul>
      )}
    </div>
  );
}

export default function BookRecreationPanel({
  project, updateProject, llmModels, saveProject, refreshProject, notify, disabled, onAdopted, onOpenVersions, onReturnDraft,
  displayedVersion, onShowCandidate,
}) {
  const [mode, setMode] = useState('recreate');
  const [sourceMode, setSourceMode] = useState(() => project.source_text?.trim() || !project.draft_text?.trim() ? 'original' : 'working');
  const [brief, setBrief] = useState(() => project.book_recreation_brief || {});
  const [taskId, setTaskId] = useState('');
  const [outcome, setOutcome] = useState(null);
  const [hookIndex, setHookIndex] = useState(0);
  const [stage, setStage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [applied, setApplied] = useState(false);
  const [editor, setEditor] = useState(null);
  const [candidateView, setView] = useState(0);
  const view = displayedVersion ? 5 : candidateView;
  const controller = useRef(null);
  const heading = useRef(null);
  const recentTaskKey = `book-recreation:${project.id}`;
  const completedTaskKey = recentTaskKey + ':completed';

  function receive(record) {
    const report = record?.result?.book_recreation;
    setOutcome(report || null);
    if (report) {
      setMode(report.mode);
      setSourceMode(report.source_mode || 'original');
      setTaskId(record.id);
      sessionStorage.setItem(completedTaskKey, record.id);
    }
    const alreadyApplied = project.rewrite_report?.task_id === record?.id;
    setHookIndex(alreadyApplied ? project.rewrite_report.hook_index : 0);
    setApplied(alreadyApplied);
    return report;
  }

  useEffect(() => {
    const appliedTask = project.rewrite_report?.mode === 'book_recreation' ? project.rewrite_report.task_id : '';
    const recent = sessionStorage.getItem(recentTaskKey) || sessionStorage.getItem(completedTaskKey) || appliedTask;
    if (recent) {
      const abort = new AbortController();
      controller.current = abort;
      setTaskId(recent);
      setBusy(true);
      pollTask(recent, (record) => setStage(record.message || ''), { ...WAIT_OPTIONS, signal: abort.signal })
        .then(async (record) => {
          if (appliedTask && record.id !== appliedTask) {
            const adopted = await api.get('/api/tasks/' + appliedTask, { signal: abort.signal }).catch(() => null);
            if (adopted?.status === 'succeeded' && Date.parse(adopted.created) > Date.parse(record.created)) {
              record = adopted;
              sessionStorage.setItem(recentTaskKey, adopted.id);
            }
          }
          if (abort.signal.aborted) return;
          const report = receive(record);
          if (report?.mode === 'recreate') {
            setView(report.draft_review && !report.draft_review.blocked ? 5
              : report.draft ? 4 : report.outline ? 2 : report.analysis ? 1 : 0);
          }
        })
        .catch(async (err) => {
          if (abort.signal.aborted) return;
          setError(err.message);
          const lastCompleted = sessionStorage.getItem(completedTaskKey);
          if (!lastCompleted || lastCompleted === recent) return;
          try {
            const completed = await api.get('/api/tasks/' + lastCompleted, { signal: abort.signal });
            if (!abort.signal.aborted) receive(completed);
          } catch {
            // The last completed task may have expired.
          }
        })
        .finally(() => { if (!abort.signal.aborted) setBusy(false); });
    }
    return () => controller.current?.abort();
  }, [recentTaskKey]);

  function changeConfig(setter, value) {
    setter(value);
    setOutcome(null);
    setTaskId('');
    setApplied(false);
    setEditor(null);
    setError('');
    setStage('');
    sessionStorage.removeItem(recentTaskKey);
    sessionStorage.removeItem(completedTaskKey);
  }

  function editProject(patch) {
    changeConfig(updateProject, patch);
  }

  function goTo(index) {
    if (displayedVersion) {
      if (index === 5) return;
      onShowCandidate();
      if (mode === 'check' && index !== 0) {
        changeConfig(setMode, 'recreate');
        index = 0;
      }
    }
    setView(index);
    if (index !== view) requestAnimationFrame(() => heading.current?.focus());
  }

  async function run(step, regenerate = false, editedDraft = null) {
    setBusy(true);
    setError('');
    setStage('正在保存资料…');
    const abort = new AbortController();
    controller.current?.abort();
    controller.current = abort;
    try {
      const saved = await saveProject({ book_recreation_brief: brief }, true);
      if (!saved) throw new Error('请先保存项目');
      if (abort.signal.aborted) return;
      const submission = await api.post(`/api/projects/${saved.id}/copy/recreate`, {
        mode, source_mode: sourceMode, stage: step, regenerate, previous_task_id: taskId,
        ...(editedDraft && { edited_draft: editedDraft }),
      });
      sessionStorage.setItem(recentTaskKey, submission.task_id);
      const completed = await pollTask(submission.task_id, (record) => setStage(record.message || ''), {
        ...WAIT_OPTIONS, signal: abort.signal,
      });
      const report = receive(completed);
      if (step === 'draft_review') {
        setHookIndex(hookIndex);
        if (editedDraft) {
          setEditor(null);
          goTo(report.draft_review.blocked ? 4 : 5);
        }
      } else {
        setEditor(null);
      }
    } catch (err) {
      if (!abort.signal.aborted) setError(err.message || '图书二创失败');
    } finally {
      if (!abort.signal.aborted) setBusy(false);
    }
  }

  async function adopt(returnToProject = false) {
    const sameSelection = adoptedSelection && project.draft_text === candidateText;
    if (!sameSelection && applied && !project.rewrite_report?.adopted_signature) {
      await run('draft_review');
      return;
    }
    if (!returnToProject && project.draft_text?.trim() && project.draft_text !== candidateText
      && !window.confirm('用这份候选替换当前工作稿？')) return;
    setBusy(true);
    setError('');
    try {
      const saved = await saveProject(null, true);
      if (!saved) throw new Error('请先保存项目');
      let draftProject = saved;
      if (!sameSelection || saved.working_text !== candidateText) {
        const result = await api.post(`/api/projects/${saved.id}/copy/apply`, {
          task_id: taskId, hook_index: hookIndex, updated: saved.updated,
        });
        draftProject = result.project;
        await refreshProject();
        setApplied(true);
        onAdopted();
      }
      if (returnToProject) {
        await onReturnDraft(draftProject);
      } else {
        notify?.('已采用到工作稿', 'success');
      }
    } catch (err) {
      setError(err.message || '采用候选失败');
    } finally {
      setBusy(false);
    }
  }

  const { draft, draft_review: draftReview, source_review: sourceReview, outline, analysis } = outcome || {};
  const reviewed = Boolean(draftReview && !draftReview.blocked);
  const completed = [sourceReview, analysis, outline, draft, reviewed, applied];
  const nextRequired = !sourceReview ? 0 : !outline && !draft ? 2 : !draft ? 3 : 4;
  const prerequisite = (view === 5 && !displayedVersion && !reviewed && !editor) || (view === 4 && !draft) || (view === 3 && !outline && !draft)
    ? nextRequired : view === 2 && !sourceReview ? 0 : null;
  const source = sourceMode === 'original' ? project.source_text : project.draft_text;
  const candidateText = draft ? [draft.hooks[hookIndex], ...draft.paragraphs].join('\n\n') : '';
  const length = (candidateText.match(/[\p{L}\p{N}]/gu) || []).length;
  const referenceText = outcome?.reference_text ?? source;
  const sourceLength = (referenceText?.match(/[\p{L}\p{N}]/gu) || []).length;
  const adoptedSelection = applied && project.rewrite_report?.hook_index === hookIndex;
  const off = disabled || busy;

  function editCandidate() {
    setEditor({ ...draft, body: draft.paragraphs.join('\n\n') });
    setError('');
    goTo(5);
  }

  function changeCandidateItem(key, index, value) {
    setEditor((current) => ({ ...current, [key]: current[key].map((text, i) => i === index ? value : text) }));
  }

  function reviewEdits(event) {
    event.preventDefault();
    const { body, ...fields } = editor;
    run('draft_review', false, { ...fields, paragraphs: body.split(/\r?\n/).map((text) => text.trim()).filter(Boolean) });
  }

  return (
    <section className="wb-card overflow-hidden text-sm text-slate-700" aria-label="图书二创向导">
      {(mode === 'recreate' || displayedVersion) && (
        <nav className="border-b border-slate-200 bg-slate-50 p-3 sm:p-4" aria-label="图书二创步骤">
          <ol className="flex flex-wrap gap-2 xl:grid xl:grid-cols-6">
            {STEPS.map((step, index) => (
              <li key={step} className="min-w-0">
                <button type="button" aria-current={index === view ? 'step' : undefined}
                  onClick={() => goTo(index)}
                  className={'flex min-h-11 w-full items-center gap-2 rounded-lg border px-3 py-2 text-left font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-600 ' +
                    (index === view ? 'border-indigo-200 bg-indigo-50 text-indigo-900'
                      : 'border-transparent text-slate-700 hover:border-slate-200 hover:bg-white')}>
                  <span className={'flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs ' +
                    (index === view ? 'bg-indigo-700 text-white' : completed[index] ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-200 text-slate-700')}>
                    {completed[index] ? '✓' : index + 1}
                  </span>
                  <span>{step}{completed[index] && <span className="sr-only">，已完成</span>}</span>
                </button>
              </li>
            ))}
          </ol>
        </nav>
      )}

      <div className="mx-auto min-h-72 w-full max-w-4xl space-y-5 p-4 sm:p-7">
        <h3 ref={heading} tabIndex={-1} className="text-xl font-semibold text-slate-900">
          {mode === 'check' && !displayedVersion ? '合规检查' : STEPS[view]}
        </h3>
        {!displayedVersion && error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-red-800">{error}</p>}
        {!displayedVersion && busy && <p role="status" className="rounded-lg bg-indigo-50 px-3 py-2 text-indigo-900">{stage || '正在读取上次进度…'}</p>}

        {displayedVersion && <>
          <p className="text-sm text-slate-600">
            已保存版本 · V{displayedVersion.summary.number} {displayedVersion.summary.name}
            {displayedVersion.detail && ` · ${(displayedVersion.detail.working_text.match(/[\p{L}\p{N}]/gu) || []).length} 字`}
          </p>
          {displayedVersion.detail ? (
            <div tabIndex={0} aria-label="改编文案全文"
              className="whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-4 text-base leading-relaxed">
              {displayedVersion.detail.working_text}
            </div>
          ) : displayedVersion.error
            ? <p role="alert" className="text-red-800">{displayedVersion.error}</p>
            : <p role="status">正在读取所选版本…</p>}
        </>}

        {view === 0 && <>
          <fieldset disabled={off} className="space-y-4">
            <div className="grid gap-3 md:grid-cols-3">
              <label className="space-y-1">
                <span className="font-semibold">创作模式</span>
                <select className="wb-select w-full" value={mode}
                  onChange={(event) => changeConfig(setMode, event.target.value)}>
                  <option value="recreate">同素材二创</option><option value="check">合规检查</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="font-semibold">使用哪份稿件</span>
                <select className="wb-select w-full" value={sourceMode}
                  onChange={(event) => changeConfig(setSourceMode, event.target.value)}>
                  <option value="original">原始文案</option><option value="working">当前工作稿</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="font-semibold">文案模型</span>
                <select className="wb-select w-full" value={project.llm_models?.copy || ''}
                  onChange={(event) => editProject({ llm_models: { ...project.llm_models, copy: event.target.value } })}>
                  <option value="">跟随工作台默认</option>
                  {llmModels.map((model) => <option key={model.value} value={model.value}>{model.label}</option>)}
                </select>
              </label>
            </div>
            <label className="block space-y-1">
              <span className="font-semibold">{sourceMode === 'original' ? '原始文案' : '当前工作稿'}</span>
              <textarea className="wb-input min-h-40 w-full leading-relaxed" value={source || ''}
                placeholder="粘贴要检查的文案" onChange={(event) => editProject({
                  [sourceMode === 'original' ? 'source_text' : 'draft_text']: event.target.value,
                })} />
            </label>
            <details className="rounded-lg border border-slate-200 p-3">
              <summary className="cursor-pointer font-semibold">书目资料与篇幅</summary>
              <div className="mt-3 grid max-w-[43rem] grid-cols-[repeat(auto-fit,minmax(min(100%,12rem),1fr))] gap-x-4 gap-y-3">
                <label className="block min-w-0 space-y-1">
                  <span>书名</span>
                  <input className="wb-input w-full max-w-52" value={project.book_name || ''}
                    onChange={(event) => editProject({ book_name: event.target.value })} />
                </label>
                <label className="block min-w-0 space-y-1">
                  <span>视频形式</span>
                  <select className="wb-select w-full max-w-52" value={brief.format || 'video'}
                    onChange={(event) => changeConfig(setBrief, { ...brief, format: event.target.value })}>
                    <option value="video">AI 配音视频</option><option value="short">原声短图文</option>
                  </select>
                </label>
                {BRIEF_FIELDS.map(([key, label, limit]) => (
                  <label key={key} className="block min-w-0 space-y-1">
                    <span>{label}</span>
                    <input className="wb-input w-full max-w-52" value={brief[key] || ''} maxLength={limit}
                      onChange={(event) => changeConfig(setBrief, { ...brief, [key]: event.target.value })} />
                  </label>
                ))}
              </div>
              <div className="mt-3 grid max-w-[43rem] gap-3 sm:grid-cols-2">
                {BRIEF_NOTES.map(([key, label, limit]) => (
                  <label key={key} className="block min-w-0 space-y-1">
                    <span>{label}</span>
                    <textarea className="wb-input w-full resize-y" rows={2} value={brief[key] || ''} maxLength={limit}
                      onChange={(event) => changeConfig(setBrief, { ...brief, [key]: event.target.value })} />
                  </label>
                ))}
              </div>
            </details>
          </fieldset>
          {sourceReview && <div className="space-y-3 rounded-lg bg-slate-50 p-4">
            <h4 className="font-semibold text-slate-900">检查结果</h4>
            <ReviewDetails review={sourceReview} />
            {Boolean(sourceReview.facts?.length) && mode === 'recreate' && <>
              <h4 className="font-semibold">可保留的内容</h4>
              <ul className="list-disc space-y-1 pl-5">{sourceReview.facts.map((item, index) => <li key={index}>{item}</li>)}</ul>
            </>}
          </div>}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className={sourceReview && mode === 'recreate' ? 'wb-btn-secondary' : 'wb-btn-primary'}
              disabled={off || !source?.trim()} onClick={() => run('source_review', Boolean(sourceReview))}>
              {sourceReview ? '重新检查' : '开始检查'}
            </button>
            {sourceReview && mode === 'recreate' && <button type="button" className="wb-btn-primary" onClick={() => goTo(1)}>下一步：拆解原稿</button>}
          </div>
        </>}

        {prerequisite !== null && <div className="space-y-3 rounded-lg bg-slate-50 p-4">
          <p>{view === 5 && draftReview?.blocked ? '复查发现待处理的问题，修订并复查后将在这里显示全文。'
            : '请先完成「' + STEPS[prerequisite] + '」。'}</p>
          <button type="button" className="wb-btn-secondary" onClick={() => goTo(prerequisite)}>前往{STEPS[prerequisite]}</button>
        </div>}

        {view === 1 && <>
          {analysis ? <>
            <p>{analysis.summary}</p>
            <dl className="divide-y divide-slate-200 rounded-lg bg-slate-50 px-4">
              {ANALYSIS_FIELDS.map(([key, label]) => (
                <div key={key} className="grid gap-1 py-3 sm:grid-cols-[9rem_1fr]">
                  <dt className="font-semibold">{label}</dt>
                  <dd>{Array.isArray(analysis[key]) ? analysis[key].join(key === 'beats' ? ' → ' : '；') || '无补充' : analysis[key]}</dd>
                </div>
              ))}
            </dl>
          </> : <p>分析选题、开头、段落推进和商品承接，生成一张可用于二创的交接卡。</p>}
          {!source?.trim() && <p>先在「检查原稿」填入要拆解的文字。</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className={analysis ? 'wb-btn-secondary' : 'wb-btn-primary'}
              disabled={off || !source?.trim()} onClick={() => run('analyze', Boolean(analysis))}>{analysis ? '重新拆解' : '开始拆解'}</button>
            {sourceReview && <button type="button" className={analysis ? 'wb-btn-primary' : 'wb-btn-secondary'}
              onClick={() => goTo(2)}>{analysis ? '确认拆解，设计提纲' : '跳过拆解，设计提纲'}</button>}
            {!sourceReview && analysis && <button type="button" className="wb-btn-primary" onClick={() => goTo(0)}>用于二创，先检查原稿</button>}
          </div>
        </>}

        {view === 2 && prerequisite === null && <>
          {outline ? <div className="space-y-4 rounded-lg bg-slate-50 p-4">
            <div><h4 className="font-semibold">新切口</h4><p className="mt-1">{outline.angle}</p></div>
            <div><h4 className="font-semibold">段落安排</h4>
              <ol className="mt-1 list-decimal space-y-1 pl-5">{outline.beats.map((beat, index) => <li key={index}>{beat}</li>)}</ol>
            </div>
            <div><h4 className="font-semibold">收尾</h4><p className="mt-1">{outline.closing}</p></div>
          </div> : <p>根据原稿检查结果，拟出新的切入点、段落安排和收尾。</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className={outline ? 'wb-btn-secondary' : 'wb-btn-primary'}
              disabled={off} onClick={() => run('outline', Boolean(outline))}>{outline ? '重新设计提纲' : '生成提纲'}</button>
            {outline && <button type="button" className="wb-btn-primary" onClick={() => goTo(3)}>确认提纲，下一步</button>}
          </div>
        </>}

        {view === 3 && prerequisite === null && <>
          <p>{draft ? '候选已生成，可以进入复查。' : '按已确认的提纲生成正文、开头和封面标题。'}</p>
          <p className="text-slate-600">对标原稿 {sourceLength} 字 · {brief.target
            ? '指定篇幅 ' + brief.target
            : '按对标原稿字数生成，目标偏差在 10% 以内'}</p>
          <div className="flex flex-wrap justify-end gap-2">
            {outline && <button type="button" className={draft ? 'wb-btn-secondary' : 'wb-btn-primary'}
              disabled={off} onClick={() => run('write_draft', Boolean(draft || error))}>{draft ? '重新生成候选' : '生成候选稿'}</button>}
            {draft && <button type="button" className="wb-btn-primary" onClick={() => goTo(4)}>下一步：复查成稿</button>}
          </div>
        </>}

        {view === 4 && prerequisite === null && <>
          {draftReview ? <div className="space-y-3 rounded-lg bg-slate-50 p-4">
            <h4 className="font-semibold">{reviewed ? '复查已完成' : '待修订的问题'}</h4>
            <ReviewDetails review={draftReview} />
          </div> : <p>检查正文、备选开头和封面标题。</p>}
          <div className="flex flex-wrap justify-end gap-2">
            {draftReview?.blocked && <button type="button" className="wb-btn-secondary" disabled={off}
              onClick={editCandidate}>修改候选</button>}
            {reviewed ? <button type="button" className="wb-btn-primary" onClick={() => goTo(5)}>查看改编文案</button>
              : draftReview?.blocked && outline ? <button type="button" className="wb-btn-primary" disabled={off}
                onClick={() => run('write_draft', true)}>按复查意见修订</button>
                : <button type="button" className="wb-btn-primary" disabled={off}
                  onClick={() => run('draft_review', Boolean(draftReview))}>{draftReview ? '重新复查' : '开始复查'}</button>}
          </div>
        </>}

        {view === 5 && !displayedVersion && editor && (
          <form onSubmit={reviewEdits} className="space-y-4">
            <fieldset disabled={off} className="space-y-4">
              {editor.hooks.map((hook, index) => (
                <label key={index} className="block space-y-1">
                  <span className="font-semibold">开头候选 {index + 1}</span>
                  <textarea className="wb-input w-full resize-y" rows={2} maxLength={220} required
                    value={hook} onChange={(event) => changeCandidateItem('hooks', index, event.target.value)} />
                </label>
              ))}
              <label className="block space-y-1">
                <span className="font-semibold">候选正文（每个自然段另起一行）</span>
                <textarea className="wb-input w-full resize-y" rows={12} required value={editor.body}
                  onChange={(event) => setEditor((current) => ({ ...current, body: event.target.value }))} />
              </label>
              {editor.titles.map((title, index) => (
                <div key={index} className="flex flex-wrap gap-3">
                  <label className="block space-y-1">
                    <span className="font-semibold">封面大字 {index + 1}</span>
                    <input className="wb-input block w-52 max-w-full" maxLength={32} required value={title}
                      onChange={(event) => changeCandidateItem('titles', index, event.target.value)} />
                  </label>
                  {editor.cover_subtitles?.length > 0 && (
                    <label className="block space-y-1">
                      <span className="font-semibold">封面小字 {index + 1}</span>
                      <input className="wb-input block w-72 max-w-full" maxLength={40} required value={editor.cover_subtitles[index]}
                        onChange={(event) => changeCandidateItem('cover_subtitles', index, event.target.value)} />
                    </label>
                  )}
                </div>
              ))}
            </fieldset>
            <div className="flex flex-wrap justify-end gap-2">
              <button type="button" className="wb-btn-secondary" disabled={off} onClick={() => setEditor(null)}>取消修改</button>
              <button type="submit" className="wb-btn-primary" disabled={off}>复查修改后的候选</button>
            </div>
          </form>
        )}

        {view === 5 && !displayedVersion && reviewed && !editor && <>
          {!brief.target && !outcome.length_target && sourceLength > 0 && Math.abs(length - sourceLength) * 10 > sourceLength && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 p-3 text-amber-900">
              <p>这是历史候选，未按当前的对标篇幅规则生成。</p>
              {outline && <button type="button" className="wb-btn-secondary" disabled={off}
                onClick={() => { goTo(3); run('write_draft', true); }}>按原稿篇幅重新生成</button>}
            </div>
          )}
          <fieldset className="space-y-2 rounded-lg border border-slate-200 px-4 pb-3" disabled={off}>
            <legend className="px-1 font-semibold text-slate-900">选择开头</legend>
            {draft.hooks.map((hook, index) => (
              <label key={index} className="flex items-start gap-2 py-1">
                <input type="radio" name="book-recreation-hook" checked={hookIndex === index}
                  onChange={() => setHookIndex(index)} className="mt-1 accent-indigo-600" />
                <span>{hook}{applied && project.rewrite_report?.hook_index === index &&
                  <span className="ml-2 text-xs font-semibold text-emerald-800">已采用</span>}</span>
              </label>
            ))}
          </fieldset>
          <div className="whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-4 text-base leading-relaxed"
            tabIndex={0} aria-label="改编文案全文">{candidateText}</div>
          <section aria-label="封面候选" className="space-y-2">
            <h4 className="font-semibold text-slate-900">封面候选</h4>
            {draft.titles.map((title, index) => {
              const subtitle = draft.cover_subtitles?.[index];
              return <div key={index} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2">
                <div className="min-w-0 break-words">
                  <p><span className="mr-2 text-xs text-slate-600">大字</span><strong>{title}</strong></p>
                  {subtitle && <p><span className="mr-2 text-xs text-slate-600">小字</span>{subtitle}</p>}
                </div>
                <button type="button" className="wb-btn-secondary py-1 text-xs"
                  onClick={() => copyWorkbenchText([title, subtitle].filter(Boolean).join('\n'), notify)}>复制这组</button>
              </div>;
            })}
          </section>
          <details className="rounded-lg border border-slate-200 p-3">
            <summary className="cursor-pointer font-semibold">配音与制作提醒</summary>
            {Boolean(draft.voice_notes.length) && <p className="mt-2">配音易错读　{draft.voice_notes.join('、')}</p>}
            {Boolean(draft.questions.length) && <p className="mt-2 text-amber-900">{draft.questions.join('；')}</p>}
            {Boolean(outcome.long_paragraphs?.length) && <p className="mt-2 text-amber-900">第 {outcome.long_paragraphs.join('、')} 段超过 100 字。</p>}
            {outcome.product_placeholder && <p className="mt-2"><strong>待填商品承接</strong>　{outcome.product_placeholder}</p>}
          </details>
          <div className="flex flex-wrap items-center gap-2">
            <span className="mr-auto text-slate-600">原稿 {sourceLength} 字 · 候选 {length} 字
              {sourceLength > 0 && length !== sourceLength && `（${length > sourceLength ? '+' : '−'}${Math.round(Math.abs(length - sourceLength) * 100 / sourceLength)}%）`}
              · 预计 {Math.round(length / 280 * 60)} 秒配音
            </span>
            <button type="button" className="wb-btn-secondary" disabled={off} onClick={editCandidate}>修改候选</button>
            <button type="button" className="wb-btn-secondary" onClick={() => copyWorkbenchText(candidateText, notify)}>复制正文</button>
            {adoptedSelection ? <button type="button" className="wb-btn-secondary" disabled={off}
              onClick={onOpenVersions}>查看稿件版本</button>
              : <button type="button" className={onReturnDraft ? 'wb-btn-secondary' : 'wb-btn-primary'} disabled={off} onClick={() => adopt()}>
                {applied && !project.rewrite_report?.adopted_signature ? '复查所选开头' : '采用到工作稿'}
              </button>}
            {onReturnDraft && <button type="button" className="wb-btn-primary" disabled={off} onClick={() => adopt(true)}>带回项目</button>}
          </div>
        </>}
        {view > 0 && !displayedVersion && (
          <button type="button" className="wb-btn-secondary" onClick={() => goTo(view - 1)}>上一步</button>
        )}
      </div>
    </section>
  );
}
