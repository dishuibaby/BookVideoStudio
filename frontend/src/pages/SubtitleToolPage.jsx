import { useConfirm } from '../components/ConfirmDialog';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  History,
  RefreshCw,
  Upload,
  Wand2,
  Download,
  FileText,
  FolderPlus,
  Link2,
  Plus,
  Trash2,
  Sparkles,
  Loader2,
} from 'lucide-react';
import { api, pollTask, downloadTextFile } from '../api';
import {
  formatSubtitleSrt,
  formatSubtitleTimestamp,
  microsecondsToSeconds,
  normalizeSubtitleCues,
  secondsToMicroseconds,
} from '../subtitleTiming';
import { CopyButton, SegGroup, copyWorkbenchText } from '../components/UiKit';
import { TaskProgressCard, taskButtonText, uploadTaskProgress } from '../components/TaskProgress';
import { isActiveTaskStatus } from '../taskStatus';
import { buildAsrSelectOptions, parseAsrSelection, resolveEffectiveAsr } from '../asrModels';

const WHISPER_STEPS = ['上传音频', '提取音轨', 'Whisper识别', '断句规则', '文本校准'];

export default function SubtitleToolPage({
  activeProject,
  settings,
  llmModels = [],
  onMatchProject,
  onCreateProjectFromSubtitles,
  notify,
}) {
  const confirm = useConfirm();
  const fileRef = useRef(null);
  const [file, setFile] = useState(null);
  const [cues, setCues] = useState([]);
  const [resegmentPreview, setResegmentPreview] = useState(null);
  const [history, setHistory] = useState([]);
  const [historyError, setHistoryError] = useState('');
  const [referenceText, setReferenceText] = useState(activeProject?.draft_text || activeProject?.source_text || '');

  // Rules
  const [maxCharsPerLine, setMaxCharsPerLine] = useState(18);
  const [removePunctuation, setRemovePunctuation] = useState(true);
  const [mergeShortSec, setMergeShortSec] = useState(0.8);
  const [language, setLanguage] = useState('zh');

  // Calibration
  const [calibrateMode, setCalibrateMode] = useState('local'); // none | local | llm
  const [selectedLlm, setSelectedLlm] = useState('');
  const [asrChoice, setAsrChoice] = useState('');
  const asrOptions = useMemo(() => buildAsrSelectOptions(settings, { mode: 'local_subtitle' }), [settings]);
  const effectiveAsr = useMemo(() => resolveEffectiveAsr(settings, asrChoice, { mode: 'local_subtitle' }), [settings, asrChoice]);

  // Task progress
  const [taskState, setTaskState] = useState(null);
  const [calibrating, setCalibrating] = useState(false);
  const [matching, setMatching] = useState(false);
  const [checkingWhisper, setCheckingWhisper] = useState(false);
  const abortRef = useRef(null);

  const effectiveLlm = selectedLlm;

  const loadHistory = () => api.get('/api/lab/history/subtitle').then(({ items }) => {
    setHistory(items);
    setHistoryError('');
  }).catch((error) => {
    const message = error.message || '读取字幕历史失败';
    setHistoryError(message);
    notify?.(message, 'error');
  });
  useEffect(() => { loadHistory(); }, []);

  const startTask = (title, phase) => {
    const now = new Date().toISOString();
    setTaskState({ title, phase, status: 'running', created: now, phase_started: now });
  };
  const patchTask = (details) => setTaskState((previous) => ({
    ...previous,
    ...(details.phase && details.phase !== previous?.phase ? { phase_started: new Date().toISOString(), work: null } : {}),
    ...details,
  }));
  const uploadProgress = (...args) => uploadTaskProgress(patchTask, ...args);
  const onTask = ({ id, status, phase, phase_started, waiting_for, message, work }) => {
    patchTask({ taskId: id, status, phase, phase_started, waiting_for, message, work });
  };

  const previewResegment = async () => {
    startTask('字幕重新断句', 'match');
    try {
      const result = await api.post('/api/tools/subtitle/resegment', {
        cues, max_chars: maxCharsPerLine, merge_short_sec: mergeShortSec, strip_punct: removePunctuation,
      });
      setResegmentPreview({ before: cues, after: result.cues });
      patchTask({ status: 'succeeded', message: `已分为 ${result.cues.length} 条字幕，可查看预览` });
    } catch (error) {
      patchTask({ status: 'failed', message: error.message });
      notify?.(error.message, 'error');
    }
  };

  const fullPlainText = useMemo(() => cues.map((c) => c.text).join('\n'), [cues]);

  const checkWhisper = async () => {
    setCheckingWhisper(true);
    try {
      const status = await api.get('/api/whisper/health');
      if (!status.ok) {
        notify?.('本地语音识别服务未就绪，请检查 Whisper 服务', 'error');
      } else {
        notify?.('本地语音识别服务可用', 'success');
      }
    } catch (error) {
      notify?.(error.message || '检测本地识别服务失败', 'error');
    } finally {
      setCheckingWhisper(false);
    }
  };

  const handleStartTranscribe = async () => {
    if (!file) {
      notify?.('请先选择音频或视频文件', 'error');
      return;
    }
    abortRef.current = new AbortController();
    startTask('音频转字幕', 'upload');

    try {
      const form = new FormData();
      form.append('file', file);
      if (asrChoice) {
        const parsed = parseAsrSelection(asrChoice);
        if (parsed.asr_engine) form.append('asr_engine', parsed.asr_engine);
        if (parsed.asr_model) form.append('model', parsed.asr_model);
      }
      form.append('language', language);
      form.append('max_chars', String(maxCharsPerLine));
      form.append('remove_punctuation', String(removePunctuation));
      form.append('merge_short_sec', String(mergeShortSec));
      form.append('calibrate_mode', calibrateMode);
      if (calibrateMode === 'llm' && effectiveLlm) {
        form.append('llm_model', effectiveLlm);
      }
      if (referenceText.trim()) {
        form.append('reference_text', referenceText.trim());
      }

      const res = await api.post('/api/tools/subtitle/transcribe', form, {
        onUploadProgress: uploadProgress, signal: abortRef.current.signal,
      });
      if (res.task) onTask(res.task);
      const result = res.task_id ? (await pollTask(res.task_id, onTask, { signal: abortRef.current.signal })).result : res;
      const resultCues = result?.cues || [];
      setCues(normalizeSubtitleCues(resultCues));
      patchTask({ status: 'succeeded', message: `共生成 ${resultCues.length} 条字幕` });
      notify?.(`识别完成，共 ${resultCues.length} 条字幕`, 'success');
    } catch (err) {
      if (abortRef.current?.signal.aborted) return;
      patchTask({ status: err.task?.status || 'failed', message: err.message });
      notify?.(err.message || '识别失败', 'error');
    }
  };

  const handleCancelTask = async () => {
    abortRef.current?.abort();
    if (taskState?.taskId) {
      await api.post(`/api/tasks/${taskState.taskId}/cancel`).catch(() => {});
    }
    setTaskState((prev) => (prev ? { ...prev, status: 'cancelled', message: '已手动取消' } : null));
  };

  const handleCalibrateNow = async () => {
    if (!cues.length) {
      notify?.('当前没有可校准的字幕条', 'error');
      return;
    }
    setCalibrating(true);
    startTask('字幕校准', 'calibrate');
    try {
      const res = await api.post('/api/tools/subtitle/calibrate', {
        cues,
        mode: calibrateMode,
        llm_model: calibrateMode === 'llm' ? effectiveLlm : undefined,
        reference_text: referenceText,
        max_chars: maxCharsPerLine,
        remove_punctuation: removePunctuation,
      });
      if (res.task) onTask(res.task);
      const result = res?.task_id ? (await pollTask(res.task_id, onTask)).result : res;
      if (!Array.isArray(result?.cues)) throw new Error('校准未返回字幕');
      setCues(normalizeSubtitleCues(result.cues));
      patchTask({ status: 'succeeded', message: `已校准 ${result.cues.length} 条字幕` });
      notify?.('字幕校准完成', 'success');
    } catch (err) {
      patchTask({ status: err.task?.status || 'failed', message: err.message });
      notify?.(err.message || '校准失败', 'error');
    } finally {
      setCalibrating(false);
    }
  };

  const validateCueTimes = () => {
    const invalidIndex = cues.findIndex(({ start_us, end_us }) =>
      !Number.isFinite(start_us) || !Number.isFinite(end_us) || start_us < 0 ||
      Math.round(end_us / 1000) <= Math.round(start_us / 1000)
    );
    if (invalidIndex === -1) return true;
    notify?.(`第 ${invalidIndex + 1} 条字幕时间无效，请检查开始和结束时间`, 'error');
    return false;
  };

  const copyText = (text) => copyWorkbenchText(text, notify);

  const handleExportSrt = () => {
    if (!cues.length || !validateCueTimes()) return;
    const srt = formatSubtitleSrt(cues);
    downloadTextFile(`${file?.name?.replace(/\.[^.]+$/, '') || 'subtitles'}.srt`, srt);
  };

  const handleExportTxt = () => {
    if (!cues.length) return;
    downloadTextFile(`${file?.name?.replace(/\.[^.]+$/, '') || 'subtitles'}.txt`, fullPlainText);
  };

  const handleMatchToCurrent = async () => {
    if (!activeProject?.id) {
      notify?.('请先在首页打开一个项目', 'error');
      return;
    }
    if (!cues.length) {
      notify?.('请先识别字幕', 'error');
      return;
    }
    if (!validateCueTimes()) return;
    setMatching(true);
    startTask('字幕匹配到分镜', file ? 'upload' : 'match');
    try {
      await onMatchProject?.(activeProject.id, cues, file, { onTask, onUploadProgress: uploadProgress });
      patchTask({ status: 'succeeded', phase: 'write', message: '字幕已写入分镜' });
    } catch (error) {
      patchTask({ status: error.task?.status || 'failed', message: error.message });
    } finally {
      setMatching(false);
    }
  };

  const handleCreateNew = async () => {
    if (!cues.length) {
      notify?.('请先识别字幕', 'error');
      return;
    }
    setMatching(true);
    try {
      await onCreateProjectFromSubtitles?.(cues, file?.name || '字幕新建项目');
    } finally {
      setMatching(false);
    }
  };

  const updateCue = (idx, patch) => {
    setCues((prev) => prev.map((c, i) => (i === idx ? { ...c, ...patch } : c)));
  };

  const removeCue = (idx) => {
    setCues((prev) => prev.filter((_, i) => i !== idx));
  };

  const addCue = () => {
    const last = cues[cues.length - 1];
    const start_us = last?.end_us ?? 0;
    setCues((prev) => [...prev, { start_us, end_us: start_us + 2_500_000, text: '' }]);
  };

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      {/* Top Card: Upload & Rules */}
      <div className="wb-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold text-slate-800">音频转字幕</h1>
            <p className="text-xs text-slate-500">
              支持 MP3 / WAV / M4A / MP4，可选本地 Whisper 或阿里云百炼语音识别，支持规则断句与 AI 校准
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {effectiveAsr.engine === 'local_whisper' ? (
              <button type="button" className="wb-btn-secondary" onClick={checkWhisper} disabled={checkingWhisper}>
                {checkingWhisper ? '正在检测服务' : '检测本地识别服务'}
              </button>
            ) : null}
            <input
              ref={fileRef}
              type="file"
              accept="audio/*,video/*"
              className="hidden"
              onChange={(e) => {
                setFile(e.target.files?.[0] || null);
                setCues([]);
                setTaskState(null);
              }}
            />
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              disabled={isActiveTaskStatus(taskState?.status) || calibrating || matching}
              className="wb-btn-secondary"
            >
              <Upload className="h-4 w-4 text-[#0D9488]" />
              {file ? file.name : '选择音频 / 视频文件'}
            </button>
            <button
              type="button"
              onClick={handleStartTranscribe}
              disabled={!file || isActiveTaskStatus(taskState?.status) || calibrating || matching}
              className="wb-btn-primary"
            >
              {isActiveTaskStatus(taskState?.status) ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Wand2 className="h-4 w-4" />
              )}
              开始识别
            </button>
          </div>
        </div>

        {/* Rules & Calibration Settings */}
        <div className="grid grid-cols-1 gap-4 rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-4 lg:grid-cols-12">
          <div className="space-y-3 lg:col-span-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-bold text-slate-700">语音识别与断句规则</div>
              <label className="flex items-center gap-1.5 text-xs text-slate-600">
                <span className="font-semibold">识别模型</span>
                <select
                  aria-label="音频转字幕识别模型"
                  value={asrChoice}
                  onChange={(e) => setAsrChoice(e.target.value)}
                  className="wb-select max-w-xs py-1 text-xs"
                >
                  <option value="">{asrOptions.defaultLabel}</option>
                  {asrOptions.groups.map((grp) => (
                    <optgroup key={grp.group} label={grp.group}>
                      {grp.options.map((opt) => (
                        <option key={opt.value} value={opt.value}>{opt.label}</option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-4 text-xs">
              <label className="flex items-center gap-1.5 text-slate-600">
                <span>单行最大字数</span>
                <input
                  type="number"
                  min={8}
                  max={40}
                  value={maxCharsPerLine}
                  onChange={(e) => setMaxCharsPerLine(Number(e.target.value) || 18)}
                  className="wb-input w-16 py-1 text-xs"
                />
              </label>
              <label className="flex items-center gap-1.5 text-slate-600">
                <span>合并短句(&lt;秒)</span>
                <input
                  type="number"
                  step="0.1"
                  min={0}
                  max={3}
                  value={mergeShortSec}
                  onChange={(e) => setMergeShortSec(Number(e.target.value) || 0)}
                  className="wb-input w-16 py-1 text-xs"
                />
              </label>
              <label className="inline-flex items-center gap-1.5 text-slate-600 cursor-pointer">
                <input
                  type="checkbox"
                  checked={removePunctuation}
                  onChange={(e) => setRemovePunctuation(e.target.checked)}
                  className="rounded border-slate-300 text-[#0D9488] focus:ring-[#0D9488]"
                />
                <span>去除句末标点</span>
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <span className="text-xs font-semibold text-slate-600">校准方式：</span>
              <SegGroup
                size="xs"
                value={calibrateMode}
                onChange={setCalibrateMode}
                options={[
                  { value: 'local', label: '本地校准' },
                  { value: 'llm', label: 'AI 大模型校准' },
                  { value: 'none', label: '不校准' },
                ]}
              />
              {calibrateMode === 'llm' ? (
                <select
                  value={effectiveLlm}
                  onChange={(e) => setSelectedLlm(e.target.value)}
                  className="wb-select py-1 text-xs"
                >
                  <option value="">跟随校准模型设置</option>
                  {llmModels.map((model) => (
                    <option key={model.value} value={model.value}>{model.label}</option>
                  ))}
                </select>
              ) : null}
            </div>
          </div>

          <div className="space-y-1.5 lg:col-span-6">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-slate-700">参考文案（用于错别字 / 专有名词校准）</span>
              <button
                type="button"
                disabled={calibrating || !cues.length || isActiveTaskStatus(taskState?.status) || matching}
                onClick={handleCalibrateNow}
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#4338CA] hover:underline disabled:opacity-40"
              >
                {calibrating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                立即执行校准
              </button>
            </div>
            <div className="mb-1 flex justify-end">
              <CopyButton text={referenceText} label="校准参考文案" onCopy={copyText} />
            </div>
            <textarea
              rows={4}
              value={referenceText}
              onChange={(e) => setReferenceText(e.target.value)}
              placeholder="粘贴原始文案或二创口播稿，校准时将自动修正人名、书名与同音错字..."
              className="wb-input resize-none text-sm leading-relaxed"
            />
          </div>
        </div>
      </div>

      {/* 5-Step Progress Banner */}
      {taskState ? (
        <TaskProgressCard task={taskState} action={isActiveTaskStatus(taskState.status) && taskState.title === '音频转字幕' ? (
          <button type="button" className="wb-btn-secondary mt-2 py-1 text-xs" onClick={handleCancelTask}>取消任务</button>
        ) : null} />
      ) : null}

      {/* Editable Cue Table + Actions */}
      <details
        className="wb-card p-4 text-xs"
        onToggle={(event) => {
          if (event.currentTarget.open) loadHistory();
        }}
      >
        <summary className="cursor-pointer list-none flex items-center justify-between font-bold text-slate-800 select-none">
          <span className="inline-flex items-center gap-1.5">
            <History className="h-4 w-4 text-[#6366F1]" />
            识别历史 ({history.length})
          </span>
          <span className="text-[11px] font-medium text-[#4338CA]">点击展开 / 收起</span>
        </summary>
        <div className="mt-3 space-y-2">
          {historyError ? (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800"
            >
              <span className="inline-flex items-center gap-1.5">
                <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
                识别历史读取失败：{historyError}
              </span>
              <button type="button" onClick={loadHistory} className="wb-btn-secondary py-1 px-2 text-xs">
                <RefreshCw className="h-3 w-3" />
                重试
              </button>
            </div>
          ) : !history.length ? (
            <div className="rounded-lg border border-dashed border-slate-200 bg-[#F8FAFC] py-4 text-center text-slate-400">
              暂无识别历史记录
            </div>
          ) : (
            <div className="max-h-56 overflow-y-auto space-y-1.5">
              {history.map((item) => (
                <div
                  key={item.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] px-3 py-2"
                >
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <span className="font-semibold text-slate-800 truncate max-w-xs">
                      {item.source?.filename || '未命名音频'}
                    </span>
                    {item.source?.model ? (
                      <span className="rounded bg-white border border-[#E5E9F2] px-1.5 py-0.5 font-mono text-[10px] text-slate-500">
                        {item.source.model}
                      </span>
                    ) : null}
                    <span className="rounded bg-[#EEF2FF] px-1.5 py-0.5 text-[10px] font-semibold text-[#4338CA]">
                      {item.cues?.length || 0} 条字幕
                    </span>
                    {item.available === false ? (
                      <span className="inline-flex items-center gap-1 rounded bg-amber-50 border border-amber-200 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                        <AlertTriangle className="h-3 w-3" />
                        源音频缺失
                      </span>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    className="wb-btn-secondary py-1 px-2.5 text-xs"
                    disabled={isActiveTaskStatus(taskState?.status) || calibrating || matching || !item.cues?.length}
                    onClick={async () => {
                      if (!cues.length || await confirm('载入历史字幕将替换当前编辑器内容，是否继续？')) {
                        setCues(normalizeSubtitleCues(item.cues || []));
                        setFile(null);
                      }
                    }}
                  >
                    载入字幕
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </details>

      {resegmentPreview ? (
        <section
          className="wb-card border-indigo-200 bg-[#F8FAFF] p-4 text-xs space-y-3"
          aria-label="断句预览"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="font-bold text-[#3730A3]">
                重新断句预览（共 {resegmentPreview.after.length} 条字幕，原 {resegmentPreview.before.length} 条）
              </div>
              <p className="text-slate-600">
                应用前可核对文字与微秒时间轴；按当前断句规则重新切分，无需重新语音识别。
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                className="wb-btn-secondary py-1.5 text-xs"
                onClick={() => setResegmentPreview(null)}
              >
                关闭预览
              </button>
              <button
                type="button"
                className="wb-btn-primary py-1.5 text-xs"
                disabled={resegmentPreview.before !== cues}
                onClick={() => {
                  setCues(resegmentPreview.after);
                  setResegmentPreview(null);
                  notify?.('已应用重新断句结果', 'success');
                }}
              >
                应用断句
              </button>
            </div>
          </div>
          {resegmentPreview.before !== cues ? (
            <div className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-amber-800">
              <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
              编辑器字幕已修改，请重新点击「预览重新断句」后再应用
            </div>
          ) : null}
          <ol className="max-h-52 overflow-y-auto divide-y divide-[#EEF1F7] rounded-xl border border-[#DCE2EE] bg-white">
            {resegmentPreview.after.map((cue, idx) => (
              <li key={cue.id || idx} className="flex items-start gap-3 px-3 py-1.5">
                <span className="shrink-0 font-mono text-[11px] text-slate-400">#{idx + 1}</span>
                <span className="shrink-0 font-mono text-[11px] text-[#4338CA]">
                  {formatSubtitleTimestamp(cue.start_us)} → {formatSubtitleTimestamp(cue.end_us)}
                </span>
                <span className="text-slate-700">{cue.text}</span>
              </li>
            ))}
          </ol>
        </section>
      ) : null}
      <div className="wb-card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E9F2] px-4 py-3">
          <div className="flex items-center gap-2">
            <span className="text-sm font-bold text-slate-800">字幕时间轴编辑器</span>
            <span className="rounded-full bg-[#EEF2FF] px-2 py-0.5 text-xs font-semibold text-[#4338CA]">
              {cues.length} 条
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={previewResegment} disabled={!cues.length || calibrating || matching || isActiveTaskStatus(taskState?.status)} className="wb-btn-secondary py-1.5 text-xs">预览重新断句</button>
            <button type="button" onClick={addCue} className="wb-btn-secondary py-1.5 text-xs">
              <Plus className="h-3.5 w-3.5" />
              新增字幕
            </button>
            <button
              type="button"
              onClick={handleExportSrt}
              disabled={!cues.length}
              className="wb-btn-secondary py-1.5 text-xs"
            >
              <Download className="h-3.5 w-3.5" />
              导出 SRT
            </button>
            <CopyButton text={fullPlainText} label="全部字幕文案" onCopy={copyText} />
            <button
              type="button"
              onClick={handleExportTxt}
              disabled={!cues.length}
              className="wb-btn-secondary py-1.5 text-xs"
            >
              <FileText className="h-3.5 w-3.5" />
              导出 TXT
            </button>
            <button
              type="button"
              disabled={!cues.length || matching || !activeProject?.id}
              onClick={handleMatchToCurrent}
              className="wb-btn-primary py-1.5 text-xs"
              title={activeProject?.name ? `匹配到：${activeProject.name}` : '请先打开一个项目'}
            >
              <Link2 className="h-3.5 w-3.5" />
              匹配到当前项目
            </button>
            <button
              type="button"
              disabled={!cues.length || matching}
              onClick={handleCreateNew}
              className="wb-btn-next py-1.5 text-xs"
            >
              <FolderPlus className="h-3.5 w-3.5" />
              以此新建项目
            </button>
          </div>
        </div>

        <div className="max-h-[460px] overflow-y-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 z-10 bg-[#F8FAFC] text-slate-500">
              <tr className="border-b border-[#E5E9F2]">
                <th className="px-3 py-2.5 w-14 font-semibold">#</th>
                <th className="px-3 py-2.5 w-28 font-semibold">开始(秒)</th>
                <th className="px-3 py-2.5 w-28 font-semibold">结束(秒)</th>
                <th className="px-3 py-2.5 font-semibold">字幕内容</th>
                <th className="px-3 py-2.5 w-14 text-center font-semibold">删</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EEF1F7]">
              {!cues.length ? (
                <tr>
                  <td colSpan={5} className="py-14 text-center text-slate-400">
                    选择音视频文件并点击「开始识别」，识别结果将在此处显示并支持逐条编辑
                  </td>
                </tr>
              ) : (
                cues.map((cue, idx) => (
                  <tr key={idx} className="hover:bg-slate-50/70">
                    <td className="px-3 py-2 font-mono text-slate-400">{idx + 1}</td>
                    <td className="px-3 py-2">
                      <input
                        type="number"
                        min="0"
                        step="0.000001"
                        value={microsecondsToSeconds(cue.start_us)}
                        onChange={(e) => updateCue(idx, { start_us: secondsToMicroseconds(e.target.value) })}
                        className="wb-input py-1 font-mono text-xs"
                      />
                    </td>
                    <td className="px-3 py-2">
                      <input
                        type="number"
                        min="0"
                        step="0.000001"
                        value={microsecondsToSeconds(cue.end_us)}
                        onChange={(e) => updateCue(idx, { end_us: secondsToMicroseconds(e.target.value) })}
                        className="wb-input py-1 font-mono text-xs"
                      />
                    </td>
                    <td className="px-3 py-2">
                      <input
                        type="text"
                        value={cue.text ?? ''}
                        onChange={(e) => updateCue(idx, { text: e.target.value })}
                        className="wb-input py-1 text-xs"
                      />
                    </td>
                    <td className="px-3 py-2 text-center">
                      <button
                        type="button"
                        onClick={() => removeCue(idx)}
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-500"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
