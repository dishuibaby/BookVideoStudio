import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Loader2, RefreshCw, Save, Sparkles, Wand2 } from 'lucide-react';

function formatCueTime(us) {
  return `${((Number(us) || 0) / 1e6).toFixed(1)}s`;
}

function makeCueId(baseId) {
  return `${baseId || 'cue'}-${Math.random().toString(36).slice(2, 8)}`;
}

export default function ShotSubtitlePanel({
  shot,
  shotIndex,
  maxChars = 9,
  compact = false,
  busy = false,
  aligning = false,
  onAlignShot,
  onDirtyChange,
  onSaveSubtitles,
  onResegmentShot,
  onOptimizeShot,
}) {
  const sourceCues = useMemo(
    () => (Array.isArray(shot?.subtitles) ? shot.subtitles : []),
    [shot?.subtitles],
  );
  const [draftCues, setDraftCues] = useState(sourceCues);
  const inputRefs = useRef([]);
  const editorId = useId();

  useEffect(() => {
    setDraftCues(sourceCues.map((c) => ({ ...c })));
  }, [shot?.id, sourceCues]);

  const dirty = useMemo(() => {
    if (draftCues.length !== sourceCues.length) return true;
    return draftCues.some(
      (c, i) =>
        String(c?.text || '') !== String(sourceCues[i]?.text || '') ||
        Number(c?.start_us || 0) !== Number(sourceCues[i]?.start_us || 0) ||
        Number(c?.end_us || 0) !== Number(sourceCues[i]?.end_us || 0),
    );
  }, [draftCues, sourceCues]);

  useEffect(() => {
    if (!dirty) return;
    onDirtyChange?.(editorId, true);
    return () => onDirtyChange?.(editorId, false);
  }, [dirty, editorId, onDirtyChange]);

  const handleLineChange = (idx, value) => {
    setDraftCues((prev) => prev.map((c, i) => (i === idx ? { ...c, text: value } : c)));
  };

  const splitCueAt = (idx, posStart, posEnd) => {
    const cur = draftCues[idx];
    if (!cur) return;
    const raw = String(cur.text || '');
    const leftText = raw.slice(0, posStart ?? raw.length).trim();
    const rightText = raw.slice(posEnd ?? posStart ?? raw.length).trim();
    if (!leftText || !rightText) return;

    const st = Number(cur.start_us || 0);
    const ed = Math.max(st + 34_000, Number(cur.end_us || st + 34_000));
    const dur = ed - st;
    const leftWeight = Math.max(1, leftText.replace(/\s+/g, '').length);
    const rightWeight = Math.max(1, rightText.replace(/\s+/g, '').length);
    let mid = st + Math.round((dur * leftWeight) / (leftWeight + rightWeight));
    if (dur >= 68_000) {
      mid = Math.max(st + 34_000, Math.min(ed - 34_000, mid));
    }

    const firstCue = { ...cur, text: leftText, start_us: st, end_us: mid, provenance: 'manual_split' };
    const secondCue = {
      ...cur,
      id: makeCueId(cur.id),
      text: rightText,
      start_us: mid,
      end_us: ed,
      provenance: 'manual_split',
    };

    setDraftCues((prev) => [...prev.slice(0, idx), firstCue, secondCue, ...prev.slice(idx + 1)]);
    requestAnimationFrame(() => {
      const nextInput = inputRefs.current[idx + 1];
      if (nextInput) {
        nextInput.focus();
        nextInput.setSelectionRange(0, 0);
      }
    });
  };

  const mergeCueWithPrev = (idx) => {
    if (idx <= 0) return;
    const prevCue = draftCues[idx - 1];
    const curCue = draftCues[idx];
    if (!prevCue || !curCue) return;
    const prevText = String(prevCue.text || '').trim();
    const curText = String(curCue.text || '').trim();
    const joinWithSpace =
      prevText &&
      curText &&
      /[A-Za-z0-9]$/.test(prevText) &&
      /^[A-Za-z0-9]/.test(curText);
    const mergedText = prevText + (joinWithSpace ? ' ' : '') + curText;
    const caretPos = prevText.length + (joinWithSpace ? 1 : 0);
    const mergedCue = {
      ...prevCue,
      text: mergedText,
      start_us: Number(prevCue.start_us || 0),
      end_us: Math.max(Number(prevCue.end_us || 0), Number(curCue.end_us || 0)),
      provenance: 'manual_merge',
    };

    setDraftCues((prev) => [...prev.slice(0, idx - 1), mergedCue, ...prev.slice(idx + 1)]);
    requestAnimationFrame(() => {
      const prevInput = inputRefs.current[idx - 1];
      if (prevInput) {
        prevInput.focus();
        prevInput.setSelectionRange(caretPos, caretPos);
      }
    });
  };

  const handleSave = () => {
    if (!shot || !dirty || busy) return;
    const cleaned = draftCues
      .map((c) => ({
        ...c,
        text: String(c?.text || '').trim(),
      }))
      .filter((c) => c.text.length > 0);
    onSaveSubtitles?.(shot, cleaned);
  };

  const hasSubtitlesOrAudio =
    sourceCues.length > 0 || (Number(shot?.duration_us || 0) > 0 && String(shot?.text || '').trim());

  return (
    <div className={`rounded-xl border border-[#DCE2EE] bg-white ${compact ? 'p-2.5' : 'p-3'} space-y-2.5 text-xs`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="font-bold text-slate-800">
            第 {(shotIndex ?? 0) + 1} 镜字幕（{draftCues.length} 条）
          </span>
          {dirty ? (
            <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
              未保存
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            disabled={busy || aligning || dirty || !(shot?.audio_path || shot?.audio_url)}
            onClick={() => onAlignShot?.(shot)}
            title={dirty ? '请先保存字幕' : '按本镜配音重新对齐字幕时间'}
            className="wb-btn-secondary py-1 px-2 text-[11px]"
          >
            {aligning ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3 text-[#0D9488]" />}
            校准字幕
          </button>
          <button
            type="button"
            disabled={busy || !hasSubtitlesOrAudio}
            onClick={() => onResegmentShot?.(shot)}
            title="按不断词、不拆短句规则重排本镜字幕"
            className="wb-btn-secondary py-1 px-2 text-[11px]"
          >
            {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Wand2 className="h-3 w-3 text-[#0D9488]" />}
            重排字幕
          </button>
          <button
            type="button"
            disabled={busy || !hasSubtitlesOrAudio}
            onClick={() => onOptimizeShot?.(shot, 'local')}
            title="默认方案：对照本镜旁白本地纠偏去多余标点并重排"
            className="wb-btn-secondary py-1 px-2 text-[11px]"
          >
            <Sparkles className="h-3 w-3 text-indigo-600" />
            优化字幕
          </button>
          <button
            type="button"
            disabled={busy || !hasSubtitlesOrAudio}
            onClick={() => onOptimizeShot?.(shot, 'llm')}
            title="调用大模型语义纠偏并重排本镜字幕"
            className="wb-btn-secondary py-1 px-2 text-[11px]"
          >
            AI 优化
          </button>
          <button
            type="button"
            disabled={busy || !dirty}
            onClick={handleSave}
            className={`py-1 px-2.5 text-[11px] ${dirty ? 'wb-btn-primary' : 'wb-btn-secondary opacity-50'}`}
          >
            <Save className="h-3 w-3" />
            保存字幕
          </button>
        </div>
      </div>

      {draftCues.length ? (
        <>
          <div className="text-[11px] text-slate-400">
            提示：光标处按 <kbd className="rounded border border-slate-200 bg-slate-50 px-1 font-mono text-[10px] text-slate-600">Enter</kbd> 拆成两行（自动按字数分时间），行首按 <kbd className="rounded border border-slate-200 bg-slate-50 px-1 font-mono text-[10px] text-slate-600">Backspace</kbd> 并回上一行
          </div>
          <div className={`divide-y divide-slate-100 ${compact ? 'max-h-64' : 'max-h-[420px]'} overflow-y-auto pr-0.5`}>
            {draftCues.map((cue, idx) => {
              const txt = String(cue?.text || '');
              const over = txt.trim().length > Number(maxChars || 9);
              return (
                <div key={cue?.id || idx} className="flex items-center gap-2 py-1.5 first:pt-0 last:pb-0">
                  <span className="w-5 shrink-0 font-mono text-[11px] text-slate-400">
                    {String(idx + 1).padStart(2, '0')}
                  </span>
                  <span className="w-20 shrink-0 font-mono text-[11px] text-slate-500">
                    {formatCueTime(cue?.start_us)}–{formatCueTime(cue?.end_us)}
                  </span>
                  <input
                    ref={(el) => {
                      inputRefs.current[idx] = el;
                    }}
                    type="text"
                    disabled={aligning}
                    value={txt}
                    aria-label={`第 ${idx + 1} 行字幕`}
                    onChange={(e) => handleLineChange(idx, e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                        e.preventDefault();
                        handleSave();
                      } else if (e.key === 'Enter' && !e.shiftKey && !e.altKey) {
                        e.preventDefault();
                        splitCueAt(idx, e.currentTarget.selectionStart, e.currentTarget.selectionEnd);
                      } else if (
                        e.key === 'Backspace' &&
                        idx > 0 &&
                        e.currentTarget.selectionStart === 0 &&
                        e.currentTarget.selectionEnd === 0
                      ) {
                        e.preventDefault();
                        mergeCueWithPrev(idx);
                      }
                    }}
                    className="wb-input min-w-0 flex-1 py-1 px-2 text-xs text-slate-800"
                  />
                  <span className={`w-9 shrink-0 text-right font-mono text-[11px] ${over ? 'font-semibold text-amber-600' : 'text-slate-400'}`}>
                    {txt.trim().length}字
                  </span>
                </div>
              );
            })}
          </div>
        </>
      ) : (
        <div className="rounded-lg bg-slate-50 py-4 text-center text-[11px] text-slate-400">
          当前镜头暂无字幕（可先配音或导入音频）
        </div>
      )}
    </div>
  );
}
