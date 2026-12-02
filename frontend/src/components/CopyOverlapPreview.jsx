import React from 'react';
import { AlertTriangle, Sparkles } from 'lucide-react';

function renderHighlightedText(text, spans) {
  const source = String(text || '');
  if (!Array.isArray(spans) || !spans.length) return source;
  const ordered = [...spans]
    .filter((s) => Number.isInteger(s.start) && Number.isInteger(s.end) && s.end > s.start && s.end <= source.length)
    .sort((a, b) => a.start - b.start);
  if (!ordered.length) return source;

  const nodes = [];
  let cursor = 0;
  for (let i = 0; i < ordered.length; i += 1) {
    const span = ordered[i];
    if (span.start < cursor) continue;
    if (span.start > cursor) {
      nodes.push(<React.Fragment key={`t-${cursor}`}>{source.slice(cursor, span.start)}</React.Fragment>);
    }
    nodes.push(
      <mark
        key={`m-${span.start}-${i}`}
        className="rounded bg-rose-100 px-0.5 text-rose-800 underline decoration-rose-400"
        title={`连续重合 ${span.length || (span.end - span.start)} 字`}
      >
        {source.slice(span.start, span.end)}
      </mark>,
    );
    cursor = span.end;
  }
  if (cursor < source.length) {
    nodes.push(<React.Fragment key={`t-end-${cursor}`}>{source.slice(cursor)}</React.Fragment>);
  }
  return nodes;
}

export default function CopyOverlapPreview({
  candidate,
  onTargetedRevise,
  revising = false,
  copyButton,
}) {
  if (!candidate) return null;
  const overlap = candidate.overlap_report || null;
  const spans = overlap?.overlap_spans || [];
  const roundTrace = Array.isArray(candidate.round_trace) ? candidate.round_trace : [];
  const estPct = overlap?.estimated_overlap_pct;
  const aiCliches = overlap?.ai_cliches || [];
  const marketingHits = overlap?.marketing_hits || [];

  return (
    <div className="space-y-3">
      {roundTrace.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-indigo-100 bg-white px-3 py-2 text-[11px] text-slate-600">
          <span className="font-semibold text-indigo-700">多轮跨模型轨迹：</span>
          {roundTrace.map((item) => (
            <span
              key={`${item.round}-${item.model}`}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5"
            >
              <strong className="text-slate-700">R{item.round}</strong>
              <span className="max-w-[160px] truncate" title={item.model}>{item.model || '默认'}</span>
              <span className="text-slate-400">·</span>
              <span>{item.chars}字</span>
              <span className="text-slate-400">·</span>
              <span className={item.overlap_pct >= 15 ? 'font-semibold text-amber-700' : 'font-semibold text-emerald-700'}>
                预估{item.overlap_pct}%
              </span>
            </span>
          ))}
        </div>
      ) : null}

      {overlap ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E9F2] bg-white px-3 py-2 text-[11px]">
          <div className="flex flex-wrap items-center gap-3">
            <span>
              本地预估重合率：
              <strong className={estPct >= 15 ? 'text-rose-700' : estPct >= 10 ? 'text-amber-700' : 'text-emerald-700'}>
                {estPct}%
              </strong>
            </span>
            <span className="text-slate-500">连续重合片段（≥5字）：{spans.length} 处</span>
            {aiCliches.length ? (
              <span className="inline-flex items-center gap-1 text-amber-700">
                <AlertTriangle className="h-3 w-3" />
                AI套话：{aiCliches.join('、')}
              </span>
            ) : null}
            {marketingHits.length ? (
              <span className="inline-flex items-center gap-1 text-rose-700">
                <AlertTriangle className="h-3 w-3" />
                营销词：{marketingHits.join('、')}
              </span>
            ) : null}
          </div>
          {spans.length > 0 && onTargetedRevise ? (
            <button
              type="button"
              disabled={revising}
              onClick={() => onTargetedRevise(overlap.flagged_phrases || spans.map((s) => s.text))}
              className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3" />
              按高亮片段定向降重
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="rounded-lg border border-[#E5E9F2] bg-white p-2.5">
          <div className="mb-1 flex items-center justify-between gap-2 text-[11px] font-bold text-slate-600">
            {candidate.source_label || '参考稿'}（修改前）
            {copyButton ? copyButton(candidate.before, '修改前文案') : null}
          </div>
          <p className="max-h-56 overflow-auto whitespace-pre-wrap leading-relaxed text-slate-600">
            {candidate.before}
          </p>
        </div>
        <div className="rounded-lg border border-teal-200 bg-white p-2.5">
          <div className="mb-1 flex items-center justify-between gap-2 text-[11px] font-bold text-[#0D9488]">
            <span>AI 候选稿（修改后{spans.length ? ' · 红底为连续重合' : ''}）</span>
            {copyButton ? copyButton(candidate.after, '候选稿') : null}
          </div>
          <p className="max-h-56 overflow-auto whitespace-pre-wrap leading-relaxed text-slate-800">
            {renderHighlightedText(candidate.after, spans)}
          </p>
        </div>
      </div>
    </div>
  );
}
