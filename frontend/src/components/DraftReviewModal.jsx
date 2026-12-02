import React, { useEffect, useMemo, useState } from 'react';
import { Check, RotateCcw, Trash2, Undo2, X } from 'lucide-react';

function splitParagraphs(text) {
  const normalized = String(text || '').replace(/\r\n/g, '\n').trim();
  if (!normalized) return [];
  const blocks = normalized.split(/\n{2,}/);
  if (blocks.length > 1) return blocks.map((b) => b.trim()).filter(Boolean);
  return normalized.split('\n').map((b) => b.trim()).filter(Boolean);
}

function charCount(text) {
  return String(text || '').replace(/\s+/g, '').length;
}

function computeInlineDiff(beforeText, afterText) {
  const a = Array.from(String(beforeText || ''));
  const b = Array.from(String(afterText || ''));
  const n = a.length;
  const m = b.length;
  if (n * m > 2_000_000) {
    return [
      ...(beforeText ? [{ type: 'del', text: beforeText }] : []),
      ...(afterText ? [{ type: 'add', text: afterText }] : []),
    ];
  }
  const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops = [];
  let i = 0;
  let j = 0;
  const push = (type, ch) => {
    if (ops.length && ops[ops.length - 1].type === type) {
      ops[ops.length - 1].text += ch;
    } else {
      ops.push({ type, text: ch });
    }
  };
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      push('eq', a[i]);
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      push('del', a[i]);
      i += 1;
    } else {
      push('add', b[j]);
      j += 1;
    }
  }
  while (i < n) {
    push('del', a[i]);
    i += 1;
  }
  while (j < m) {
    push('add', b[j]);
    j += 1;
  }
  return ops;
}

export default function DraftReviewModal({ open, initialText = '', onClose, onApply }) {
  const [beforeText, setBeforeText] = useState('');
  const [paragraphs, setParagraphs] = useState([]);
  const [tab, setTab] = useState('edit'); // 'edit' | 'diff'

  useEffect(() => {
    if (!open) return;
    const raw = String(initialText || '');
    setBeforeText(raw);
    const items = splitParagraphs(raw).map((text, idx) => ({
      id: `p-${idx}`,
      text,
      deleted: false,
    }));
    setParagraphs(items.length ? items : [{ id: 'p-0', text: raw, deleted: false }]);
    setTab('edit');
  }, [open, initialText]);

  const afterText = useMemo(
    () =>
      paragraphs
        .filter((p) => !p.deleted && String(p.text || '').trim())
        .map((p) => String(p.text || '').trim())
        .join('\n\n'),
    [paragraphs],
  );

  const beforeChars = useMemo(() => charCount(beforeText), [beforeText]);
  const afterChars = useMemo(() => charCount(afterText), [afterText]);
  const deltaChars = afterChars - beforeChars;
  const deltaPct = beforeChars > 0 ? Math.round((deltaChars / beforeChars) * 100) : 0;
  const deletedParagraphsCount = paragraphs.filter((p) => p.deleted).length;

  const diffChunks = useMemo(
    () => (tab === 'diff' ? computeInlineDiff(beforeText, afterText) : []),
    [tab, beforeText, afterText],
  );

  if (!open) return null;

  const handleReset = () => {
    const items = splitParagraphs(beforeText).map((text, idx) => ({
      id: `p-${idx}`,
      text,
      deleted: false,
    }));
    setParagraphs(items.length ? items : [{ id: 'p-0', text: beforeText, deleted: false }]);
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="审稿与删稿"
      className="fixed inset-0 z-[75] flex items-center justify-center bg-slate-950/60 p-3 sm:p-6 backdrop-blur-[2px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div className="flex h-[90dvh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-[#DCE2EE] bg-[#F8FAFC] shadow-2xl">
        {/* Header */}
        <header className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[#E5E9F2] bg-white px-5 py-3.5">
          <div className="space-y-0.5">
            <div className="flex items-center gap-2.5">
              <h2 className="text-base font-bold text-slate-900">审稿 · 逐段删减与前后对比</h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600">
                审稿前 {beforeChars} 字 → 当前 {afterChars} 字
                {deltaChars !== 0 ? (
                  <span className={`ml-1.5 font-bold ${deltaChars < 0 ? 'text-rose-600' : 'text-emerald-700'}`}>
                    （{deltaChars > 0 ? `+${deltaChars}` : `已删 ${Math.abs(deltaChars)}`} 字 / {deltaPct > 0 ? `+${deltaPct}` : deltaPct}%）
                  </span>
                ) : null}
              </span>
              {deletedParagraphsCount > 0 ? (
                <span className="rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-700">
                  已整段删除 {deletedParagraphsCount} 段
                </span>
              ) : null}
            </div>
            <p className="text-xs text-slate-500">
              专注通读与删稿：可直接修改任意段落文字，或点击右侧「删掉本段」整段剔除；切换「修改前后对比」可核对删改明细。
            </p>
          </div>
          <div className="flex items-center gap-2">
            <div className="inline-flex rounded-lg border border-[#DCE2EE] bg-slate-50 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setTab('edit')}
                className={`rounded-md px-3 py-1.5 font-semibold transition ${
                  tab === 'edit' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                审稿编辑
              </button>
              <button
                type="button"
                onClick={() => setTab('diff')}
                className={`rounded-md px-3 py-1.5 font-semibold transition ${
                  tab === 'diff' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                修改前后对比
              </button>
            </div>
            <button
              type="button"
              aria-label="关闭审稿窗口"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </header>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-3">
          {tab === 'edit' ? (
            paragraphs.map((para, idx) => {
              const pChars = charCount(para.text);
              const rows = Math.max(2, Math.min(10, Math.ceil(String(para.text || '').length / 42)));
              return (
                <div
                  key={para.id}
                  className={`rounded-xl border transition ${
                    para.deleted
                      ? 'border-rose-200 bg-rose-50/60 opacity-75'
                      : 'border-[#DCE2EE] bg-white shadow-sm'
                  } p-4`}
                >
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs">
                      <span className="rounded bg-slate-100 px-2 py-0.5 font-bold text-slate-700">
                        第 {idx + 1} 段
                      </span>
                      <span className="text-slate-500">{pChars} 字</span>
                      {para.deleted ? (
                        <span className="rounded bg-rose-100 px-2 py-0.5 font-semibold text-rose-700">
                          已标记删除（不会写入成稿）
                        </span>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setParagraphs((prev) =>
                          prev.map((item) => (item.id === para.id ? { ...item, deleted: !item.deleted } : item)),
                        )
                      }
                      className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold transition ${
                        para.deleted
                          ? 'border-teal-300 bg-teal-50 text-[#0F766E] hover:bg-teal-100'
                          : 'border-rose-200 bg-white text-rose-600 hover:bg-rose-50'
                      }`}
                    >
                      {para.deleted ? (
                        <>
                          <Undo2 className="h-3.5 w-3.5" />
                          恢复本段
                        </>
                      ) : (
                        <>
                          <Trash2 className="h-3.5 w-3.5" />
                          删掉本段
                        </>
                      )}
                    </button>
                  </div>
                  {para.deleted ? (
                    <p className="line-through text-base leading-relaxed text-slate-400">
                      {para.text}
                    </p>
                  ) : (
                    <textarea
                      rows={rows}
                      value={para.text}
                      aria-label={`第 ${idx + 1} 段正文`}
                      onChange={(e) =>
                        setParagraphs((prev) =>
                          prev.map((item) => (item.id === para.id ? { ...item, text: e.target.value } : item)),
                        )
                      }
                      className="w-full resize-y rounded-lg border border-slate-200 bg-[#FCFDFF] px-3.5 py-2.5 text-[18px] leading-[1.85] text-slate-900 focus:border-[#0D9488] focus:outline-none"
                    />
                  )}
                </div>
              );
            })
          ) : (
            <div className="space-y-4">
              <div className="rounded-xl border border-[#DCE2EE] bg-white p-5">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5 text-xs">
                  <span className="font-bold text-slate-800">逐字删改高亮对比</span>
                  <div className="flex items-center gap-3">
                    <span className="inline-flex items-center gap-1 text-rose-700">
                      <span className="inline-block h-2.5 w-2.5 rounded bg-rose-200" /> 红色删除线 = 已删除内容
                    </span>
                    <span className="inline-flex items-center gap-1 text-emerald-700">
                      <span className="inline-block h-2.5 w-2.5 rounded bg-emerald-200" /> 绿色高亮 = 新增/改写内容
                    </span>
                  </div>
                </div>
                <div className="whitespace-pre-wrap text-[18px] leading-[1.9] text-slate-800">
                  {diffChunks.map((part, idx) => {
                    if (part.type === 'del') {
                      return (
                        <del key={idx} className="rounded bg-rose-100 px-0.5 text-rose-800 decoration-rose-500">
                          {part.text}
                        </del>
                      );
                    }
                    if (part.type === 'add') {
                      return (
                        <ins key={idx} className="rounded bg-emerald-100 px-0.5 text-emerald-900 no-underline">
                          {part.text}
                        </ins>
                      );
                    }
                    return <span key={idx}>{part.text}</span>;
                  })}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="mb-2 text-xs font-bold text-slate-500">修改前原文（{beforeChars} 字）</div>
                  <div className="whitespace-pre-wrap text-[16px] leading-[1.85] text-slate-600">{beforeText}</div>
                </div>
                <div className="rounded-xl border border-teal-200 bg-white p-4">
                  <div className="mb-2 text-xs font-bold text-[#0F766E]">修改后成稿（{afterChars} 字）</div>
                  <div className="whitespace-pre-wrap text-[16px] leading-[1.85] text-slate-900">{afterText}</div>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <footer className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-[#E5E9F2] bg-white px-5 py-3">
          <button type="button" onClick={handleReset} className="wb-btn-secondary py-2 text-xs">
            <RotateCcw className="h-3.5 w-3.5" />
            恢复审稿前
          </button>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className="wb-btn-secondary py-2 px-4 text-xs">
              取消
            </button>
            <button
              type="button"
              disabled={!afterText.trim()}
              onClick={() => onApply?.(afterText)}
              className="wb-btn-primary py-2 px-5 text-xs"
            >
              <Check className="h-4 w-4" />
              应用到工作稿
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
