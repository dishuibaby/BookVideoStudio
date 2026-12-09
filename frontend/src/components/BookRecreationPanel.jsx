import React, { useEffect, useMemo, useRef, useState } from 'react';
import { api, pollTask } from '../api';
import { copyWorkbenchText } from './UiKit';

const BRIEF_EXTRA_FIELDS = [
  ['author', '作者', 80],
  ['edition', '商品版本', 120],
];

const AUDIENCE_OPTIONS = [
  '中老年人',
  '宝妈与家长',
  '职场与成长',
  '银发养生人群',
  '传统文化爱好者',
  '大众通用',
];

function extractBookAndAuthor(text) {
  const txt = String(text || '');
  if (!txt.trim()) return { book: '', author: '' };
  const books = [];
  const bookRe = /《([^《》\n]{1,24})》/g;
  let m;
  while ((m = bookRe.exec(txt)) !== null) {
    const cand = m[1].trim();
    if (cand && !books.includes(cand)) books.push(cand);
    if (books.length >= 2) break;
  }
  let author = '';
  const authorMatch = txt.match(/(?:作家|作者|编著|著)[:：\s]*([\u4e00-\u9fa5]{2,4})/)
    || txt.match(/([\u4e00-\u9fa5]{2,4})(?:写进了|所著|著有)/);
  if (authorMatch && authorMatch[1]) {
    author = authorMatch[1].trim();
  }
  return { book: books[0] || '', author };
}

const PURCHASE_ENTRY_PRESETS = ['橱窗', '左下角购买链接'];

const DURATION_OPTIONS = [
  ['', '不限时长'],
  ['2分钟', '2分钟'],
  ['3分钟', '3分钟'],
  ['4分钟', '4分钟'],
  ['5分钟', '5分钟'],
  ['5分半', '5分半'],
  ['6分钟', '6分钟'],
  ['7分钟', '7分钟'],
  ['8分钟', '8分钟'],
  ['9分钟', '9分钟'],
  ['10分钟', '10分钟'],
];

const TOLERANCE_OPTIONS = [
  ['±30秒', '浮动 ±30秒'],
  ['±10秒', '浮动 ±10秒'],
  ['±1分钟', '浮动 ±1分钟'],
  ['+2分钟', '可略长 (+2分)'],
];

function parseTargetDuration(raw) {
  const txt = String(raw || '').trim();
  if (!txt) return { base: '', tol: '±30秒' };
  const parts = txt.split(/\s+/);
  const base = DURATION_OPTIONS.some(([v]) => v === parts[0]) ? parts[0] : (txt.includes('分') ? parts[0] : '');
  const tol = TOLERANCE_OPTIONS.some(([v]) => v === parts[1]) ? parts[1] : '±30秒';
  return { base, tol };
}

function formatTargetDuration(base, tol) {
  if (!base) return '';
  return tol ? `${base} ${tol}` : base;
}

const TRACK_OPTIONS = [
  { value: 'auto', label: '自动识别' },
  { value: 'biography_history', label: '人物传记·历史' },
  { value: 'health_wellness', label: '健康养生' },
  { value: 'family_culture', label: '家庭关系·国学' },
  { value: 'parenting_growth', label: '育儿·成长' },
];

const SIMPLE_PROGRESS_STEPS = ['检查原稿', '拆解提纲', '改写正文', '复查优化'];
const EXPERT_STEPS = ['检查原稿', '拆解原稿', '设计提纲', '生成候选', '复查成稿', '改编文案'];
const ANALYSIS_FIELDS = [
  ['audience', '目标受众与场景'],
  ['hook', '核心悬念机制'],
  ['beats', '段落功能链'],
  ['facts', '可保留的内容'],
  ['risks', '不可照搬与待核实'],
  ['product_gap', '商品承接与缺口'],
];

const QUICK_TUNES = [
  { key: 'more_spoken', label: '再口语一点' },
  { key: 'shorter_20', label: '精简 20%' },
  { key: 'delay_product', label: '卖书往后挪' },
];

const PRIMARY_MODES = [
  { value: 'recreate', title: '爆款改编', desc: '换新开头与口播节奏，保留真实图书事实' },
  { value: 'variants', title: '多版本赛马', desc: '一次出 A/B/C 三版不同切口，测哪个更爆' },
  { value: 'series', title: '上下集续写', desc: '拆成独立成立的 2–3 集系列，每集都能带货' },
  { value: 'check', title: '发前体检', desc: '仅排查违禁词、绝对化宣传和事实风险' },
];

const MORE_MODES = [
  { value: 'self_retest', title: '老爆款翻新', desc: '同品换切口或换案例，避免同号重复限流' },
  { value: 'transfer', title: '借壳换品', desc: '保留原爆款结构，换成另一本书或新案例' },
  { value: 'diagnose', title: '爆款拆解', desc: '只拆解钩子、情绪和转化链，不生成正文' },
  { value: 'iterate', title: '发后数据医生', desc: '输入播放/点击/成交数据，定位下轮只改哪 1 处' },
];

const MODE_CTA_LABEL = {
  recreate: '一键帮我改写成爆款',
  variants: '一键生成 A/B/C 三版赛马稿',
  series: '一键生成上下集系列稿',
  check: '一键帮我查合规',
  self_retest: '一键翻新老爆款',
  transfer: '一键借壳改写成新稿',
  diagnose: '一键拆解爆款结构',
  iterate: '一键诊断漏斗瓶颈',
};

const WAIT_OPTIONS = { timeoutMs: 55 * 60 * 1000 };

function countChars(text) {
  return (String(text || '').match(/[\p{L}\p{N}]/gu) || []).length;
}

function splitShots(text) {
  return String(text || '')
    .split(/\r?\n\s*\r?\n|\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

function computeMechanicalMetrics(text, longParagraphs = []) {
  const chars = countChars(text);
  const shots = splitShots(text);
  const sentences = String(text || '')
    .split(/[。！？!?…\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const avgSentence = sentences.length ? Math.round(chars / sentences.length) : 0;
  const estSeconds = Math.max(1, Math.round((chars / 280) * 60));
  return {
    chars,
    shotCount: shots.length,
    avgSentence,
    estSeconds,
    longCount: Array.isArray(longParagraphs) ? longParagraphs.length : shots.filter((s) => countChars(s) > 100).length,
  };
}

function mapSimpleStepIndex(phase, percent) {
  if (phase === 'source_review') return 0;
  if (phase === 'analyze' || phase === 'outline') return 1;
  if (phase === 'write_draft' || phase === 'write_variants' || phase === 'write_series') return 2;
  if (phase && (phase.startsWith('draft_review') || phase === 'iterate')) return 3;
  const p = Number(percent || 0);
  if (p >= 75) return 3;
  if (p >= 45) return 2;
  if (p >= 20) return 1;
  return 0;
}

const BUILTIN_HOMOPHONES = {
  土坯: '土披',
  含辛茹苦: '含辛如苦',
  揣着: '踹着',
  踮着: '电着',
  攥着: '钻着',
  屏住: '丙住',
  咽回: '燕回',
  咽下: '燕下',
  模样: '模养',
  攒钱: '咱钱',
  供养: '共养',
  着落: '招落',
  血泊: '血坡',
  倔强: '绝将',
  单薄: '单博',
  勉强: '勉抢',
  作坊: '左坊',
  露脸: '路脸',
  落枕: '烙枕',
  折腾: '遮腾',
};

function toTtsHomophoneText(text) {
  let out = String(text || '');
  Object.keys(BUILTIN_HOMOPHONES)
    .sort((a, b) => b.length - a.length)
    .forEach((k) => {
      out = out.split(k).join(BUILTIN_HOMOPHONES[k]);
    });
  return out;
}

function FactList({ items = [], emptyText = '暂无条目' }) {
  if (!items?.length) {
    return <p className="text-xs text-slate-500">{emptyText}</p>;
  }
  return (
    <ol className="space-y-2 text-xs">
      {items.map((item, idx) => {
        const raw = String(item || '').trim();
        const match = raw.match(/^(稿中叙述|原稿事实|书中情节|参考)[:：]\s*(.+)$/);
        const tag = match ? match[1] : '';
        const body = match ? match[2] : raw;
        return (
          <li
            key={idx}
            className={`flex items-start gap-2.5 rounded-lg border border-slate-200/85 px-3 py-2 leading-relaxed ${
              idx % 2 === 0 ? 'bg-white' : 'bg-slate-50/90'
            }`}
          >
            <span className="mt-0.5 inline-flex h-5 min-w-[24px] shrink-0 items-center justify-center rounded-md bg-teal-600/12 px-1 text-[11px] font-bold text-teal-800 tabular-nums">
              {String(idx + 1).padStart(2, '0')}
            </span>
            <div className="min-w-0 flex-1 text-slate-800">
              {tag && (
                <span className="mr-1.5 inline-block rounded bg-slate-200/75 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700 align-middle">
                  {tag}
                </span>
              )}
              <span className="align-middle">{body}</span>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function AnalysisCardGrid({ analysis }) {
  if (!analysis) return null;
  const fieldColors = {
    audience: 'bg-sky-50 text-sky-900 border-sky-200',
    hook: 'bg-amber-50 text-amber-900 border-amber-200',
    beats: 'bg-indigo-50 text-indigo-900 border-indigo-200',
    facts: 'bg-emerald-50 text-emerald-900 border-emerald-200',
    risks: 'bg-rose-50 text-rose-900 border-rose-200',
    product_gap: 'bg-violet-50 text-violet-900 border-violet-200',
  };
  return (
    <div className="space-y-2.5 text-xs">
      {analysis.summary && (
        <div className="rounded-xl border border-slate-200 bg-slate-100/75 px-3.5 py-2.5 text-slate-800 leading-relaxed">
          <span className="mr-2 inline-block rounded bg-slate-700 px-1.5 py-0.5 text-[10px] font-bold text-white">总结</span>
          <span>{analysis.summary}</span>
        </div>
      )}
      <div className="space-y-2">
        {ANALYSIS_FIELDS.map(([key, label]) => {
          const val = analysis[key];
          const badgeCls = fieldColors[key] || 'bg-slate-100 text-slate-800 border-slate-200';
          return (
            <div key={key} className="rounded-xl border border-slate-200/90 bg-white p-2.5 space-y-1.5">
              <span className={`inline-block rounded-md border px-2 py-0.5 text-[11px] font-bold ${badgeCls}`}>
                {label}
              </span>
              {Array.isArray(val) ? (
                key === 'beats' ? (
                  <ol className="space-y-1 pt-0.5">
                    {(val.length ? val : ['无补充']).map((b, i) => (
                      <li key={i} className="flex items-start gap-2 rounded-md bg-slate-50 px-2.5 py-1.5 text-slate-800">
                        <span className="mt-0.5 inline-flex h-4 min-w-[18px] shrink-0 items-center justify-center rounded bg-indigo-100 px-1 text-[10px] font-bold text-indigo-800">
                          {i + 1}
                        </span>
                        <span className="leading-relaxed">{b}</span>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <ul className="space-y-1 pt-0.5">
                    {(val.length ? val : ['无补充']).map((item, i) => (
                      <li key={i} className="rounded-md bg-slate-50 px-2.5 py-1.5 text-slate-800 leading-relaxed">
                        {item}
                      </li>
                    ))}
                  </ul>
                )
              ) : (
                <p className="rounded-md bg-slate-50 px-2.5 py-1.5 text-slate-800 leading-relaxed">{val || '无补充'}</p>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ReviewDetails({
  review,
  pendingFixes = [],
  onToggleQueueFix,
  acked = {},
  onToggleAck,
  onAckAll,
  onQueueAll,
}) {
  const [customReplies, setCustomReplies] = useState({});
  const itemRefs = useRef({});
  if (!review) return null;
  const queuedIds = new Set(pendingFixes.map((item) => item.id));

  const scrollToNextPending = (currentId) => {
    const orderedIds = [
      ...(review.findings || []).map((_, idx) => `f-${idx}`),
      ...(review.questions || []).map((_, idx) => `q-${idx}`),
    ];
    const start = orderedIds.indexOf(currentId);
    const nextId = orderedIds.slice(start + 1).find((id) => !acked[id] && !queuedIds.has(id));
    if (nextId && itemRefs.current[nextId]) {
      requestAnimationFrame(() => {
        itemRefs.current[nextId]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      });
    }
  };

  const submitCustomFix = (id, label, contextText) => {
    const reply = String(customReplies[id] || '').trim();
    if (!reply || !onToggleQueueFix) return;
    onToggleQueueFix({
      id,
      label,
      instruction: `针对「${contextText.slice(0, 60)}」，按用户确认结果处理：${reply}`,
      forceSet: true,
    });
    scrollToNextPending(id);
  };
  return (
    <div className="space-y-3 text-xs">
      {review.summary && (
        <div className="rounded-xl border border-slate-200 bg-slate-100/80 px-3 py-2.5 text-slate-800 leading-relaxed">
          <span className="mr-2 inline-block rounded bg-slate-700 px-1.5 py-0.5 text-[10px] font-bold text-white align-middle">
            总评
          </span>
          <span className="align-middle font-medium">{review.summary}</span>
        </div>
      )}
      {Boolean(review.findings?.length) && (
        <ul className="space-y-2.5">
          {review.findings.map(({ quote, risk, action }, index) => {
            const fid = `f-${index}`;
            const isAcked = Boolean(acked[fid]);
            const isQueued = queuedIds.has(fid);
            const instruction = action || risk;
            return (
              <li
                key={index}
                ref={(el) => { itemRefs.current[fid] = el; }}
                className={`rounded-xl border p-3 leading-relaxed space-y-2 transition ${
                  isAcked
                    ? 'border-slate-200 bg-slate-50/70 opacity-60'
                    : isQueued
                      ? 'border-indigo-300 bg-indigo-50/30 shadow-xs'
                      : 'border-slate-200/95 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)]'
                }`}
              >
                {quote && (
                  <div className="flex items-start gap-2 rounded-lg border border-amber-200/80 bg-amber-50/85 px-2.5 py-1.5">
                    <span className="mt-0.5 shrink-0 rounded bg-amber-500 px-1.5 py-0.5 text-[10px] font-bold text-white">
                      原文
                    </span>
                    <span className="font-semibold text-amber-950">「{quote}」</span>
                  </div>
                )}
                <div className="flex items-start gap-2 rounded-lg border border-rose-200/70 bg-rose-50/75 px-2.5 py-1.5">
                  <span className="mt-0.5 shrink-0 rounded bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                    问题
                  </span>
                  <span className={isAcked ? 'line-through text-slate-600' : 'text-rose-950 font-medium'}>
                    {risk}
                  </span>
                </div>
                {action && (
                  <div className="flex items-start gap-2 rounded-lg border border-emerald-200/75 bg-emerald-50/75 px-2.5 py-1.5">
                    <span className="mt-0.5 shrink-0 rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                      建议
                    </span>
                    <span className="text-emerald-950">{action}</span>
                  </div>
                )}
                {(onToggleQueueFix || onToggleAck) && (
                  <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                    {onToggleQueueFix && !isAcked && (
                      <button
                        type="button"
                        onClick={() => {
                          onToggleQueueFix({ id: fid, label: quote || risk.slice(0, 16), instruction });
                          if (!isQueued) scrollToNextPending(fid);
                        }}
                        className={`rounded-md border px-2.5 py-1 text-[11px] font-semibold transition ${
                          isQueued
                            ? 'border-indigo-500 bg-indigo-600 text-white'
                            : 'border-indigo-300 bg-indigo-50/60 text-indigo-800 hover:bg-indigo-100'
                        }`}
                      >
                        {isQueued ? '✓ 已加入待修改' : '+ 加入待修改'}
                      </button>
                    )}
                    {onToggleAck && (
                      <button
                        type="button"
                        onClick={() => {
                          onToggleAck(fid);
                          if (!isAcked) scrollToNextPending(fid);
                        }}
                        className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                          isAcked
                            ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                            : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'
                        }`}
                      >
                        {isAcked ? '✓ 已核实忽略' : '已核实忽略'}
                      </button>
                    )}
                    {onToggleQueueFix && !isAcked && (
                      <div className="flex w-full items-center gap-1.5 pt-1">
                        <input
                          type="text"
                          value={customReplies[fid] || ''}
                          onChange={(e) => setCustomReplies((prev) => ({ ...prev, [fid]: e.target.value }))}
                          placeholder="或输入你的真实答案/具体改法（如：改化名为陈玉珍）"
                          className="wb-input min-h-[28px] flex-1 py-0.5 px-2 text-[11px]"
                        />
                        <button
                          type="button"
                          disabled={!String(customReplies[fid] || '').trim()}
                          onClick={() => submitCustomFix(fid, quote || risk.slice(0, 14), quote || risk)}
                          className="shrink-0 rounded-md border border-indigo-300 bg-indigo-50 px-2 py-1 text-[11px] font-semibold text-indigo-800 hover:bg-indigo-100 disabled:opacity-40"
                        >
                          按输入加入待修改
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {Boolean(review.questions?.length) && (
        <div className="space-y-2 pt-1">
          {(onAckAll || onQueueAll) && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50/90 px-2.5 py-1.5">
              <span className="text-[11px] font-bold text-amber-950">
                待核实内容（共 {review.questions.length} 项）
              </span>
              <div className="flex items-center gap-1.5">
                {onQueueAll && (
                  <button
                    type="button"
                    onClick={() => {
                      const items = review.questions
                        .map((q, idx) => ({
                          id: `q-${idx}`,
                          label: `待核实${idx + 1}`,
                          instruction: `对于无法核实的细节（${q.slice(0, 60)}），改为温和的“年代故事演绎/概括表达”，不做未核实的史实或官方背书`,
                          forceSet: true,
                        }))
                        .filter((item) => !acked[item.id]);
                      onQueueAll(items);
                    }}
                    className="rounded border border-indigo-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-indigo-800 hover:bg-indigo-50"
                  >
                    一键全部保守改写
                  </button>
                )}
                {onAckAll && (
                  <button
                    type="button"
                    onClick={() => onAckAll(review.questions.map((_, idx) => `q-${idx}`))}
                    className="rounded border border-amber-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-100/70"
                  >
                    一键全部已核实
                  </button>
                )}
              </div>
            </div>
          )}
          <ul className="space-y-2">
          {review.questions.map((question, index) => {
            const qid = `q-${index}`;
            const qAcked = Boolean(acked[qid]);
            const qQueued = queuedIds.has(qid);
            const conservativeInstruction = `对于无法核实的细节（${question.slice(0, 60)}），改为温和的“年代故事演绎/概括表达”，不做未核实的史实或官方背书`;
            return (
              <li
                key={index}
                ref={(el) => { itemRefs.current[qid] = el; }}
                className={`flex flex-col gap-2 rounded-xl border border-amber-200/90 bg-amber-50/75 px-3 py-2.5 text-amber-950 ${
                  qAcked ? 'opacity-55' : ''
                }`}
              >
                <div className="flex items-start gap-2">
                  <span className="mt-0.5 shrink-0 rounded bg-amber-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                    待核实 {index + 1}
                  </span>
                  <span className={`leading-relaxed ${qAcked ? 'line-through' : 'font-medium'}`}>{question}</span>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {onToggleQueueFix && !qAcked && (
                    <button
                      type="button"
                      onClick={() => {
                        onToggleQueueFix({ id: qid, label: `待核实${index + 1}`, instruction: conservativeInstruction });
                        if (!qQueued) scrollToNextPending(qid);
                      }}
                      className={`rounded-md border px-2.5 py-1 text-[11px] font-semibold transition ${
                        qQueued
                          ? 'border-indigo-500 bg-indigo-600 text-white'
                          : 'border-indigo-300 bg-white text-indigo-700 hover:bg-indigo-50'
                      }`}
                    >
                      {qQueued ? '✓ 已加入待修改' : '按演绎保守改写'}
                    </button>
                  )}
                  {onToggleAck && (
                    <button
                      type="button"
                      onClick={() => {
                        onToggleAck(qid);
                        if (!qAcked) scrollToNextPending(qid);
                      }}
                      className={`rounded-md border px-2.5 py-1 text-[11px] font-medium ${
                        qAcked
                          ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                          : 'border-amber-300 bg-white text-amber-900 hover:bg-amber-100/70'
                      }`}
                    >
                      {qAcked ? '✓ 已核实' : '标为已核实'}
                    </button>
                  )}
                  {onToggleQueueFix && !qAcked && (
                    <div className="flex w-full items-center gap-1.5 pt-1">
                      <input
                        type="text"
                        value={customReplies[qid] || ''}
                        onChange={(e) => setCustomReplies((prev) => ({ ...prev, [qid]: e.target.value }))}
                        placeholder="输入答案或处理方式（如：挂主页橱窗 / 改成年代演绎）"
                        className="wb-input min-h-[28px] flex-1 bg-white py-0.5 px-2 text-[11px]"
                      />
                      <button
                        type="button"
                        disabled={!String(customReplies[qid] || '').trim()}
                        onClick={() => submitCustomFix(qid, `待核实${index + 1}`, question)}
                        className="shrink-0 rounded-md border border-indigo-300 bg-white px-2 py-1 text-[11px] font-semibold text-indigo-800 hover:bg-indigo-50 disabled:opacity-40"
                      >
                        按输入加入待修改
                      </button>
                    </div>
                  )}
                </div>
              </li>
            );
          })}
          </ul>
        </div>
      )}
    </div>
  );
}

function ShotTextBox({ text, largeText, onToggleLarge, extraRight, fillHeight = false }) {
  const shots = useMemo(() => splitShots(text), [text]);
  return (
    <div className={`rounded-xl border border-slate-200 bg-white ${fillHeight ? 'flex-1 min-h-0 flex flex-col' : ''}`}>
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2">
        <span className="text-xs font-semibold text-slate-700">文案段落预览（共 {shots.length} 段）</span>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onToggleLarge}
            aria-pressed={largeText}
            className={`min-h-[32px] rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              largeText
                ? 'border-indigo-500 bg-indigo-50 text-indigo-800'
                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
            }`}
          >
            大字模式
          </button>
          {extraRight}
        </div>
      </div>
      <div
        tabIndex={0}
        aria-label="改编文案全文"
        className={`${fillHeight ? 'flex-1 min-h-0' : 'h-[52vh] max-h-[540px] min-h-[280px]'} overflow-y-auto p-4 space-y-3 ${
          largeText ? 'text-xl leading-loose' : 'text-base leading-relaxed'
        }`}
      >
        {shots.length ? shots.map((line, index) => (
          <div
            key={index}
            className={`rounded-xl border border-slate-200/80 p-3.5 ${
              index % 2 === 0 ? 'bg-white' : 'bg-slate-50/90'
            }`}
          >
            <span className="mr-2.5 inline-flex items-center rounded-md bg-teal-600/12 px-2 py-0.5 text-xs font-bold text-teal-800 tabular-nums">
              第 {String(index + 1).padStart(2, '0')} 段
            </span>
            <span className="whitespace-pre-wrap break-words text-slate-900">{line}</span>
          </div>
        )) : (
          <p className="text-slate-500">暂无正文内容</p>
        )}
      </div>
    </div>
  );
}

export default function BookRecreationPanel({
  project,
  updateProject,
  llmModels = [],
  saveProject,
  refreshProject,
  notify,
  disabled = false,
  onAdopted,
  onOpenVersions,
  hasSavedVersions = false,
  onReturnDraft,
  displayedVersion,
  onShowCandidate,
  editingVersion = false,
  versionDraft = null,
  onVersionDraftChange,
  onStartEditVersion,
  onCancelEditVersion,
  onSaveEditVersion,
  savingVersion = false,
  onCoverSelectionChange,
  latestReport = null,
  serverProgress = null,
}) {
  const [expertMode, setExpertMode] = useState(false);
  const [mode, setMode] = useState('recreate');
  const [sourceMode, setSourceMode] = useState(() => (project.source_text?.trim() || !project.draft_text?.trim() ? 'original' : 'working'));
  const [brief, setBrief] = useState(() => project.book_recreation_brief || {});
  const [taskId, setTaskId] = useState(() => latestReport?.task_id || project.latest_report?.task_id || project.rewrite_report?.task_id || '');
  const [outcome, setOutcome] = useState(() => latestReport || project.latest_report || project.book_recreation_report || null);
  const [hookIndex, setHookIndex] = useState(0);
  const [coverIndex, setCoverIndex] = useState(0);
  const [stage, setStage] = useState('');
  const [taskProgress, setTaskProgress] = useState({ phase: '', percent: 0 });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [regeneratingTitles, setRegeneratingTitles] = useState(false);
  const [applied, setApplied] = useState(() => Boolean(project.rewrite_report?.mode === 'book_recreation' && project.rewrite_report?.task_id));
  const [configStale, setConfigStale] = useState(false);
  const [editor, setEditor] = useState(null);
  const [candidateView, setView] = useState(0);
  const [largeText, setLargeText] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [customTune, setCustomTune] = useState('');
  const [variantIndex, setVariantIndex] = useState(0);
  const [episodeIndex, setEpisodeIndex] = useState(0);
  const [showMoreModes, setShowMoreModes] = useState(false);
  const [inspectStep, setInspectStep] = useState(null);
  const [copyMenuOpen, setCopyMenuOpen] = useState(false);
  const [ackedFindings, setAckedFindings] = useState({});
  const [pendingFixes, setPendingFixes] = useState([]);

  useEffect(() => {
    setAckedFindings({});
    setPendingFixes([]);
  }, [taskId]);

  const toggleFindingAck = (key) => setAckedFindings((prev) => ({ ...prev, [key]: !prev[key] }));
  const ackAllQuestions = (ids) => {
    setAckedFindings((prev) => {
      const next = { ...prev };
      ids.forEach((id) => { next[id] = true; });
      return next;
    });
  };
  const toggleQueueFix = (item) => {
    setPendingFixes((prev) => {
      const exists = prev.some((x) => x.id === item.id);
      if (item.forceSet) {
        return exists ? prev.map((x) => (x.id === item.id ? item : x)) : [...prev, item];
      }
      return exists ? prev.filter((x) => x.id !== item.id) : [...prev, item];
    });
  };
  const queueAllQuestions = (items) => {
    setPendingFixes((prev) => {
      const byId = new Map(prev.map((x) => [x.id, x]));
      items.forEach((it) => byId.set(it.id, it));
      return Array.from(byId.values());
    });
  };
  const applyPendingFixes = async () => {
    if (!pendingFixes.length || off) return;
    const combined = pendingFixes.map((x, idx) => `${idx + 1}. ${x.instruction}`).join('；');
    const ok = await run('auto', false, null, combined.slice(0, 1180));
    if (ok) setPendingFixes([]);
  };
  const [publishData, setPublishData] = useState({
    views: '', three_second_retention: '', completion_rate: '',
    product_clicks: '', orders: '', violation_feedback: '',
  });
  const view = displayedVersion ? 5 : candidateView;
  const controller = useRef(null);
  const heading = useRef(null);

  function receive(record) {
    const report = record?.result?.book_recreation || record;
    setOutcome(report || null);
    if (report) {
      if (report.mode) setMode(report.mode);
      if (report.source_mode) setSourceMode(report.source_mode);
      if (record?.id) setTaskId(record.id);
      setConfigStale(false);
    }
    const alreadyApplied = Boolean(record?.id && project.rewrite_report?.task_id === record.id);
    setHookIndex(alreadyApplied ? (project.rewrite_report.hook_index || 0) : 0);
    setCoverIndex(0);
    setApplied(alreadyApplied);
    return report;
  }

  useEffect(() => {
    setBrief(project.book_recreation_brief || {});
    setSourceMode(project.source_text?.trim() || !project.draft_text?.trim() ? 'original' : 'working');
    setConfigStale(false);
    setEditor(null);
    setError('');
    setStage('');

    const serverReport = latestReport || project.latest_report || project.book_recreation_report || null;
    if (serverReport) {
      setOutcome(serverReport);
      if (serverReport.mode) setMode(serverReport.mode);
      if (serverReport.source_mode) setSourceMode(serverReport.source_mode);
      setTaskId(serverReport.task_id || project.rewrite_report?.task_id || '');
    } else {
      setOutcome(null);
      setTaskId(project.rewrite_report?.task_id || '');
    }

    const activeProgress = serverProgress || project.progress;
    const activeTask = activeProgress?.active ? activeProgress.task_id : (activeProgress?.overall_status === 'running' ? activeProgress.task_id : project.active_task_id);
    const appliedTask = !serverReport && project.rewrite_report?.mode === 'book_recreation' ? project.rewrite_report.task_id : '';
    const targetTask = activeTask || appliedTask;

    if (!targetTask) return undefined;

    const abort = new AbortController();
    controller.current?.abort();
    controller.current = abort;
    setTaskId(targetTask);
    setBusy(Boolean(activeTask));
    if (activeTask) {
      setStage('正在恢复进行中的改写任务…');
      setTaskProgress((prev) => (prev.percent > 0 ? prev : { phase: 'write_draft', percent: 35 }));
    }
    pollTask(
      targetTask,
      (record) => {
        setStage(record.message || '');
        setTaskProgress({ phase: record.phase || '', percent: Number(record.percent || 0) });
      },
      { ...WAIT_OPTIONS, signal: abort.signal },
    )
      .then((record) => {
        if (abort.signal.aborted || !record) return;
        const report = receive(record);
        if (report?.mode === 'recreate') {
          setView(report.draft_review && !report.draft_review.blocked ? 5
            : report.draft ? 4 : report.outline ? 2 : report.analysis ? 1 : 0);
        }
      })
      .catch((err) => {
        if (!abort.signal.aborted && activeTask) setError(err.message);
      })
      .finally(() => {
        if (!abort.signal.aborted) setBusy(false);
      });

    return () => abort.abort();
  }, [project.id]);

  useEffect(() => {
    if (!latestReport || busy) return;
    setOutcome((prev) => {
      if (!prev) return latestReport;
      if (latestReport.task_id && prev.task_id && latestReport.task_id !== prev.task_id) return latestReport;
      return prev;
    });
    if (latestReport.task_id) {
      setTaskId((prev) => prev || latestReport.task_id);
    }
  }, [latestReport, busy]);

  useEffect(() => () => {
    controller.current?.abort();
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
  }, []);

  const { draft: rawDraft, draft_review: rawDraftReview, source_review: sourceReview, outline, analysis } = outcome || {};
  const variantsList = Array.isArray(outcome?.variants) ? outcome.variants : [];
  const episodesList = Array.isArray(outcome?.episodes) ? outcome.episodes : [];
  const activeVariant = mode === 'variants' && variantsList.length ? (variantsList[variantIndex] || variantsList[0]) : null;
  const activeEpisode = mode === 'series' && episodesList.length ? (episodesList[episodeIndex] || episodesList[0]) : null;
  const draft = activeVariant?.draft || activeEpisode?.draft || rawDraft;
  const draftReview = activeVariant?.draft_review || activeEpisode?.draft_review || rawDraftReview;
  const reviewed = Boolean(draftReview && !draftReview.blocked);

  useEffect(() => {
    if (!draft) return;
    const selectedMain = draft.titles?.[coverIndex] || '';
    const selectedSub = draft.cover_subtitles?.[coverIndex] || '';
    onCoverSelectionChange?.({ cover_main_title: selectedMain, cover_sub_title: selectedSub });
  }, [coverIndex, draft, onCoverSelectionChange]);

  function markFieldChanged() {
    setError('');
    if (outcome) setConfigStale(true);
  }

  function editProject(patch) {
    updateProject(patch);
    markFieldChanged();
  }

  function updateBrief(patch) {
    setBrief((prev) => ({ ...prev, ...patch }));
    markFieldChanged();
  }

  function goTo(index) {
    if (displayedVersion) {
      if (index === 5) return;
      onShowCandidate?.();
    }
    setView(index);
    if (index !== view) requestAnimationFrame(() => heading.current?.focus());
  }

  async function run(step, regenerate = false, editedDraft = null, quickTune = '', extraPayload = {}) {
    setBusy(true);
    setError('');
    const isQuickTuneWithDraft = Boolean(quickTune && outcome?.draft);
    if (isQuickTuneWithDraft) {
      const needOutline = configStale || /换切口|重写提纲|重构提纲|调整结构|换角度|补齐带货|上下集/.test(quickTune);
      setStage(needOutline ? '已跳过原稿检查，正在从第 2 步重构提纲…' : '已跳过前两步，正在从第 3 步改写正文…');
      setTaskProgress({ phase: needOutline ? 'outline' : 'write_draft', percent: needOutline ? 30 : 48 });
    } else if (step === 'auto' && outcome?.source_review) {
      const skipOutline = Boolean(extraPayload?.reuse_outline) || (!configStale && !regenerate && Boolean(outcome?.outline));
      setStage(skipOutline ? '已复用原稿检查与提纲，正在第 3 步改写正文…' : '已复用第 1 步原稿检查，正在第 2 步设计提纲…');
      setTaskProgress({ phase: skipOutline ? 'write_draft' : 'outline', percent: skipOutline ? 45 : 30 });
    } else if (step === 'draft_review') {
      setStage('正在直接复查当前成稿与合规风险…');
      setTaskProgress({ phase: 'draft_review', percent: 75 });
    } else {
      setStage('正在保存资料并启动第 1 步检查…');
      setTaskProgress({ phase: 'source_review', percent: 8 });
    }
    const abort = new AbortController();
    controller.current?.abort();
    controller.current = abort;
    try {
      const saved = await saveProject({ book_recreation_brief: brief }, true);
      if (!saved) throw new Error('请先保存项目');
      if (abort.signal.aborted) return false;
      const submission = await api.post(`/api/projects/${saved.id}/copy/recreate`, {
        mode,
        source_mode: sourceMode,
        stage: step,
        track: brief.track || 'auto',
        regenerate,
        previous_task_id: taskId,
        ...(mode === 'iterate' ? { publish_data: publishData } : {}),
        ...(quickTune ? { quick_tune: quickTune } : {}),
        ...(editedDraft && { edited_draft: editedDraft }),
        ...extraPayload,
      });
      setTaskId(submission.task_id);
      const completed = await pollTask(
        submission.task_id,
        (record) => {
          setStage(record.message || '');
          setTaskProgress({ phase: record.phase || '', percent: Number(record.percent || 0) });
        },
        { ...WAIT_OPTIONS, signal: abort.signal },
      );
      const report = receive(completed);
      if (step === 'draft_review') {
        setHookIndex(hookIndex);
        if (editedDraft) {
          setEditor(null);
          goTo(report?.draft_review?.blocked ? 4 : 5);
        }
      } else {
        setEditor(null);
        if (step === 'auto' && report?.mode === 'recreate') {
          setView(report.draft_review && !report.draft_review.blocked ? 5 : report.draft ? 4 : 0);
        }
      }
      if (quickTune) setCustomTune('');
      return true;
    } catch (err) {
      if (!abort.signal.aborted) setError(err.message || '图书二创失败');
      return false;
    } finally {
      if (!abort.signal.aborted) setBusy(false);
    }
  }

  async function regenerateCoverTitles() {
    const text = (candidateText || draft?.paragraphs?.join('\n\n') || '').trim();
    if (!text) {
      setError('请先生成成稿正文后再重新生成封面标题');
      return;
    }
    setRegeneratingTitles(true);
    setError('');
    try {
      const payload = {
        task_id: taskId || outcome?.task_id || '',
        text,
        previous_titles: draft?.titles || [],
        ...(mode === 'variants' && variantsList.length ? { variant_index: variantIndex } : {}),
        ...(mode === 'series' && episodesList.length ? { episode_index: episodeIndex } : {}),
      };
      const res = await api.post(`/api/projects/${project.id}/copy/regenerate-cover-titles`, payload);
      const nextTitles = Array.isArray(res?.titles) ? res.titles : [];
      const nextSubtitles = Array.isArray(res?.cover_subtitles) ? res.cover_subtitles : [];
      if (!nextTitles.length) throw new Error('未返回有效封面标题');
      setOutcome((prev) => {
        if (!prev) return prev;
        if (mode === 'variants' && Array.isArray(prev.variants) && prev.variants[variantIndex]) {
          const nextVariants = prev.variants.map((item, idx) => (
            idx === variantIndex
              ? { ...item, draft: { ...item.draft, titles: nextTitles, cover_subtitles: nextSubtitles } }
              : item
          ));
          return { ...prev, variants: nextVariants };
        }
        if (mode === 'series' && Array.isArray(prev.episodes) && prev.episodes[episodeIndex]) {
          const nextEpisodes = prev.episodes.map((item, idx) => (
            idx === episodeIndex
              ? { ...item, draft: { ...item.draft, titles: nextTitles, cover_subtitles: nextSubtitles } }
              : item
          ));
          return { ...prev, episodes: nextEpisodes };
        }
        if (prev.draft) {
          return { ...prev, draft: { ...prev.draft, titles: nextTitles, cover_subtitles: nextSubtitles } };
        }
        return prev;
      });
      setCoverIndex(0);
      notify?.('已重新生成 3 组封面标题', 'success');
    } catch (err) {
      setError(err.message || '重新生成封面标题失败');
    } finally {
      setRegeneratingTitles(false);
    }
  }

  async function adopt(returnToProject = false) {
    const sameSelection = adoptedSelection && project.draft_text === candidateText;
    if (!sameSelection && applied && !project.rewrite_report?.adopted_signature) {
      await run('draft_review');
      return;
    }
    let forceAdopt = Boolean(configStale);
    if (draftReview?.blocked) {
      if (!window.confirm('当前合规与节奏体检仍有提醒项，确认你已核实并仍要采用这份文案到工作稿吗？')) return;
      forceAdopt = true;
    } else if (!returnToProject && project.draft_text?.trim() && project.draft_text !== candidateText
      && !window.confirm('用这份候选替换当前工作稿？')) return;
    setBusy(true);
    setError('');
    try {
      const saved = await saveProject(null, true);
      if (!saved) throw new Error('请先保存项目');
      let draftProject = saved;
      if (!sameSelection || saved.working_text !== candidateText) {
        const result = await api.post(`/api/projects/${saved.id}/copy/apply`, {
          task_id: taskId || outcome?.task_id || '',
          hook_index: hookIndex,
          ...(mode === 'variants' && variantsList.length ? { variant_index: variantIndex } : {}),
          ...(mode === 'series' && episodesList.length ? { episode_index: episodeIndex } : {}),
          cover_main_title: draft?.titles?.[coverIndex] || '',
          cover_sub_title: draft?.cover_subtitles?.[coverIndex] || '',
          ...(forceAdopt ? { force_adopt: true } : {}),
          updated: saved.updated,
        });
        draftProject = result.project;
        await refreshProject?.();
        setApplied(true);
        onAdopted?.();
      }
      if (returnToProject && onReturnDraft) {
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

  function toggleSpeak(text) {
    if (typeof window === 'undefined' || !window.speechSynthesis || typeof window.SpeechSynthesisUtterance === 'undefined') {
      notify?.('当前浏览器不支持语音试听，可直接复制正文预览', 'info');
      return;
    }
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }
    const sample = String(text || '').trim().slice(0, 95);
    if (!sample) {
      notify?.('暂无可试听的正文', 'info');
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new window.SpeechSynthesisUtterance(sample);
    utterance.lang = 'zh-CN';
    utterance.rate = 1.05;
    utterance.onend = () => setSpeaking(false);
    utterance.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(utterance);
  }

  const serverSteps = (serverProgress || project.progress)?.steps || {};
  const completed = [
    Boolean(sourceReview || serverSteps['1'] === 'done'),
    Boolean(analysis || serverSteps['2'] === 'done'),
    Boolean(outline || serverSteps['3'] === 'done'),
    Boolean(draft || serverSteps['4'] === 'done'),
    Boolean(reviewed || serverSteps['5'] === 'done'),
    Boolean(applied || serverSteps['6'] === 'done'),
  ];
  const nextRequired = !sourceReview ? 0 : !outline && !draft ? 2 : !draft ? 3 : 4;
  const prerequisite = expertMode && ((view === 5 && !displayedVersion && !reviewed && !editor)
    || (view === 4 && !draft) || (view === 3 && !outline && !draft))
    ? nextRequired
    : (expertMode && view === 2 && !sourceReview ? 0 : null);

  const source = sourceMode === 'original' ? project.source_text : project.draft_text;
  const candidateText = draft ? [draft.hooks?.[hookIndex], ...(draft.paragraphs || [])].filter(Boolean).join('\n\n') : '';
  const length = countChars(candidateText);
  const referenceText = outcome?.reference_text ?? source;
  const sourceLength = countChars(referenceText);
  const adoptedSelection = applied && project.rewrite_report?.hook_index === hookIndex;
  const off = disabled || busy;

  const corrections = outcome?.corrections || sourceReview?.corrections || [];
  const conflicts = outcome?.conflicts || sourceReview?.conflicts || [];

  const activeTextForMetrics = displayedVersion
    ? (editingVersion ? versionDraft?.working_text : displayedVersion.detail?.working_text)
    : candidateText;
  const metrics = useMemo(() => {
    const local = computeMechanicalMetrics(activeTextForMetrics, outcome?.long_paragraphs);
    const srv = outcome?.metrics;
    if (!srv || displayedVersion) return local;
    return {
      ...local,
      chars: srv.effective_characters?.draft ?? local.chars,
      estSeconds: srv.estimated_ai_voice_seconds ?? local.estSeconds,
      longCount: srv.voice_and_rhythm_hints?.long_paragraphs?.length ?? local.longCount,
      aiCliches: srv.voice_and_rhythm_hints?.ai_cliche_hits || [],
      polyphones: srv.voice_and_rhythm_hints?.polyphone_hits || [],
    };
  }, [outcome?.metrics, outcome?.long_paragraphs, activeTextForMetrics, displayedVersion]);

  const trafficLight = useMemo(() => {
    if (draftReview?.blocked || outcome?.compliance?.level === 'red') {
      return { level: 'red', label: '有风险待改', tone: 'border-rose-200 bg-rose-50 text-rose-900', dot: 'bg-rose-500' };
    }
    if (draftReview?.findings?.length || draftReview?.questions?.length || metrics.longCount > 0 || outcome?.compliance?.level === 'yellow') {
      return { level: 'yellow', label: '有提醒可微调', tone: 'border-amber-200 bg-amber-50 text-amber-900', dot: 'bg-amber-500' };
    }
    return { level: 'green', label: '合规通过', tone: 'border-emerald-200 bg-emerald-50 text-emerald-900', dot: 'bg-emerald-500' };
  }, [draftReview, outcome?.compliance, metrics.longCount]);

  function editCandidate() {
    setEditor({ ...draft, body: (draft.paragraphs || []).join('\n\n') });
    setError('');
    goTo(5);
  }

  function changeCandidateItem(key, index, value) {
    setEditor((current) => ({ ...current, [key]: current[key].map((text, i) => (i === index ? value : text)) }));
  }

  function reviewEdits(event) {
    event.preventDefault();
    const { body, ...fields } = editor;
    run('draft_review', false, { ...fields, paragraphs: body.split(/\r?\n/).map((text) => text.trim()).filter(Boolean) });
  }

  const renderResultWorkspace = () => (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-12 items-start">
        {/* Left Column: 3 Hooks + Body Preview + Quick Tune */}
        <div className="space-y-3 xl:col-span-7">
          {Boolean(draft?.hooks?.length) && (
            <fieldset className="rounded-xl border border-slate-200 p-3 space-y-2" disabled={off}>
              <div className="flex items-center justify-between">
                <legend className="text-xs font-semibold text-slate-900">选一个开头（3 选 1）</legend>
              </div>
              <div className="grid gap-2 md:grid-cols-3">
                {draft.hooks.map((hook, index) => {
                  const active = hookIndex === index;
                  const hookLabel = draft.hook_labels?.[index] || `开头 ${index + 1}`;
                  return (
                    <label
                      key={index}
                      className={`flex cursor-pointer flex-col justify-between gap-1.5 rounded-xl border p-2.5 transition ${
                        active
                          ? 'border-indigo-500 bg-indigo-50/70 shadow-sm'
                          : 'border-slate-200 bg-white hover:border-slate-300'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[11px] font-semibold text-indigo-800">
                          {hookLabel}
                        </span>
                        <input
                          type="radio"
                          name="book-recreation-hook"
                          checked={active}
                          onChange={() => setHookIndex(index)}
                          className="h-3.5 w-3.5 shrink-0 accent-indigo-600"
                        />
                      </div>
                      <p className="text-xs leading-relaxed text-slate-800 line-clamp-4">{hook}</p>
                    </label>
                  );
                })}
              </div>
            </fieldset>
          )}

          <ShotTextBox
            text={candidateText}
            largeText={largeText}
            onToggleLarge={() => setLargeText((v) => !v)}
          />

          {mode === 'recreate' && (
            <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-3 space-y-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs font-semibold text-slate-700">一键微调：</span>
                {QUICK_TUNES.map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    disabled={off}
                    onClick={() => run('auto', true, null, item.key)}
                    className="min-h-[32px] rounded-full border border-slate-300 bg-white px-3 py-1 text-xs font-medium text-slate-700 hover:border-indigo-400 hover:bg-indigo-50 hover:text-indigo-800 disabled:opacity-50"
                  >
                    {item.label}
                  </button>
                ))}
              </div>
              <form
                className="flex flex-wrap gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!customTune.trim() || off) return;
                  run('auto', true, null, customTune.trim());
                }}
              >
                <input
                  type="text"
                  className="wb-input min-h-[38px] flex-1 min-w-[200px] text-xs"
                  placeholder="输入一句微调要求，例如：结尾再温柔一点、去掉专业术语"
                  value={customTune}
                  maxLength={120}
                  disabled={off}
                  onChange={(e) => setCustomTune(e.target.value)}
                />
                <button type="submit" disabled={off || !customTune.trim()} className="wb-btn-secondary min-h-[38px] px-3.5 text-xs">
                  按要求微调
                </button>
              </form>
            </div>
          )}
        </div>

        {/* Right Column: Cover Titles + Compliance Review + Product Bridge */}
        <div className="space-y-3 xl:col-span-5">
          {Boolean(draft?.titles?.length) && (
            <section aria-label="封面大字与小字" className="rounded-xl border border-slate-200 p-3.5 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <h4 className="text-xs font-semibold text-slate-900 whitespace-nowrap">
                  封面标题<span className="ml-1 font-normal text-slate-500">选 1 组</span>
                </h4>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    disabled={regeneratingTitles || busy}
                    className="rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-indigo-700 disabled:opacity-50 whitespace-nowrap shrink-0"
                    onClick={regenerateCoverTitles}
                  >
                    {regeneratingTitles ? '生成中…' : '换一批'}
                  </button>
                  <button
                    type="button"
                    title="复制选中标题"
                    className="wb-btn-secondary py-1 px-2.5 text-[11px] whitespace-nowrap shrink-0"
                    onClick={() => copyWorkbenchText(
                      [draft.titles[coverIndex], draft.cover_subtitles?.[coverIndex]].filter(Boolean).join('\n'),
                      notify,
                    )}
                  >
                    复制
                  </button>
                </div>
              </div>
              <div className="space-y-1.5">
                {draft.titles.map((title, index) => {
                  const subtitle = draft.cover_subtitles?.[index] || '';
                  const active = coverIndex === index;
                  return (
                    <label
                      key={index}
                      className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 transition ${
                        active ? 'border-indigo-500 bg-indigo-50/70' : 'border-slate-200 hover:border-slate-300'
                      }`}
                    >
                      <input
                        type="radio"
                        name="book-recreation-cover"
                        checked={active}
                        onChange={() => setCoverIndex(index)}
                        className="h-3.5 w-3.5 shrink-0 accent-indigo-600"
                      />
                      <div className="min-w-0 break-words">
                        <p className="text-xs font-bold text-slate-900">{title}</p>
                        {subtitle && <p className="text-[11px] text-slate-600">{subtitle}</p>}
                      </div>
                    </label>
                  );
                })}
              </div>
            </section>
          )}

          <div className={`rounded-xl border p-3.5 space-y-2.5 ${trafficLight.tone}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold">
                <span className={`inline-block h-2.5 w-2.5 rounded-full ${trafficLight.dot}`} />
                <span>合规与节奏体检 · {trafficLight.label}</span>
              </div>
              <div className="flex flex-wrap gap-2 text-[11px]">
                <span>{metrics.chars} 字</span>
                <span>约 {metrics.estSeconds} 秒</span>
                <span>均句 {metrics.avgSentence} 字</span>
                <span>{metrics.shotCount} 段</span>
                {metrics.longCount > 0 && <span className="font-semibold text-amber-800">{metrics.longCount} 段偏长</span>}
              </div>
            </div>
            {pendingFixes.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-2 text-xs">
                <div className="space-y-0.5">
                  <div className="font-semibold text-indigo-900">
                    待修改队列：已选 {pendingFixes.length} 项
                  </div>
                  <div className="text-[11px] text-indigo-700">
                    {configStale
                      ? '资料有变动：将从第 2 步重构提纲 → 第 3 步改写 → 第 4 步复查'
                      : '局部修订：跳过原稿检查，直接从第 3 步改写正文 → 第 4 步复查'}
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setPendingFixes([])}
                    className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                  >
                    清空
                  </button>
                  <button
                    type="button"
                    disabled={off}
                    onClick={applyPendingFixes}
                    className="wb-btn-primary py-1 px-2.5 text-[11px]"
                  >
                    {busy ? `正在修改… ${Math.round(taskProgress.percent || 0)}%` : `一键批量修改这 ${pendingFixes.length} 项`}
                  </button>
                </div>
              </div>
            )}
            <div className="max-h-[480px] overflow-y-auto pr-1">
              {draftReview && (
                <ReviewDetails
                  review={draftReview}
                  pendingFixes={pendingFixes}
                  onToggleQueueFix={toggleQueueFix}
                  acked={ackedFindings}
                  onToggleAck={toggleFindingAck}
                  onAckAll={ackAllQuestions}
                  onQueueAll={queueAllQuestions}
                />
              )}
            </div>
            {Boolean(draft?.voice_notes?.length) && (
              <p className="text-[11px] text-slate-700 pt-1 border-t border-slate-200/70">
                配音易错读：{draft.voice_notes.join('、')}
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Action Footer */}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <span className="mr-auto text-xs text-slate-600">
          原稿 {sourceLength} 字 · 成稿 {length} 字
          {sourceLength > 0 && length !== sourceLength && `（${length > sourceLength ? '+' : '−'}${Math.round(Math.abs(length - sourceLength) * 100 / sourceLength)}%）`}
        </span>
        <div className="relative">
          <button
            type="button"
            className="wb-btn-secondary min-h-[40px] text-xs"
            onClick={() => setCopyMenuOpen((v) => !v)}
          >
            外部复制 ▾
          </button>
          {copyMenuOpen && (
            <div className="absolute right-0 bottom-full z-20 mb-1 w-44 rounded-xl border border-slate-200 bg-white py-1 shadow-lg">
              <button
                type="button"
                className="block w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50"
                onClick={() => {
                  setCopyMenuOpen(false);
                  copyWorkbenchText(candidateText, notify);
                }}
              >
                复制字幕正文（正确汉字）
              </button>
              <button
                type="button"
                className="block w-full px-3 py-2 text-left text-xs text-slate-700 hover:bg-slate-50"
                onClick={async () => {
                  setCopyMenuOpen(false);
                  await navigator.clipboard?.writeText(toTtsHomophoneText(candidateText));
                  notify?.('已复制配音稿（多音字已转为无歧义谐音）', 'success');
                }}
              >
                复制配音稿（谐音代读）
              </button>
            </div>
          )}
        </div>
        <button type="button" className="wb-btn-secondary min-h-[40px] text-xs" disabled={off} onClick={editCandidate}>
          修改候选
        </button>
        {adoptedSelection ? (
          <button type="button" className="wb-btn-secondary min-h-[40px] text-xs" disabled={off} onClick={onOpenVersions}>
            查看稿件版本
          </button>
        ) : (
          <button
            type="button"
            className={onReturnDraft ? 'wb-btn-secondary min-h-[40px] text-xs' : 'wb-btn-primary min-h-[40px] text-xs'}
            disabled={off}
            onClick={() => adopt(false)}
          >
            {applied && !project.rewrite_report?.adopted_signature ? '复查所选开头' : (onReturnDraft ? '仅存到文案库' : '采用到工作稿')}
          </button>
        )}
        {onReturnDraft && (
          <button type="button" className="wb-btn-primary min-h-[40px] text-xs" disabled={off} onClick={() => adopt(true)}>
            采用并进入视频制作 →
          </button>
        )}
      </div>
    </div>
  );

  return (
    <section className="wb-card overflow-hidden text-sm text-slate-700" aria-label="图书二创工作区">
      {/* Compact Top Mode Bar with inline Book / Track / Target / Model */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <h3 ref={heading} tabIndex={-1} className="text-sm font-bold text-slate-900 shrink-0">
            {displayedVersion
              ? `版本详情 · V${displayedVersion.summary.number} ${displayedVersion.summary.name}`
              : expertMode
                ? `专业分步版 · ${mode === 'check' ? '合规检查' : EXPERT_STEPS[view]}`
                : '小白一键版'}
          </h3>
          {displayedVersion && displayedVersion.detail && (
            <span className="text-xs text-slate-500 shrink-0">
              · {countChars(editingVersion ? versionDraft?.working_text : displayedVersion.detail.working_text)} 字
            </span>
          )}
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <div className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5" role="group" aria-label="创作目标">
              {[
                ['', '带货'],
                ['pure_content', '纯内容'],
              ].map(([val, lbl]) => {
                const activeGoal = (brief.content_goal || '') === val;
                return (
                  <button
                    key={val || 'commerce'}
                    type="button"
                    disabled={off}
                    onClick={() => updateBrief({ content_goal: val })}
                    className={`rounded-md px-2 py-0.5 text-[11px] font-semibold transition ${
                      activeGoal ? 'bg-teal-600 text-white' : 'text-slate-600 hover:bg-slate-100'
                    }`}
                  >
                    {lbl}
                  </button>
                );
              })}
            </div>
            {(brief.content_goal || '') !== 'pure_content' && (
              <input
                aria-label="书名"
                className="wb-input h-[30px] w-28 sm:w-32 py-0.5 px-2 text-xs"
                disabled={off}
                placeholder="书名（选填）"
                value={project.book_name || ''}
                onChange={(e) => editProject({ book_name: e.target.value })}
              />
            )}
            <select
              aria-label="内容赛道"
              className="wb-select h-[30px] w-28 sm:w-32 py-0.5 px-2 text-xs"
              disabled={off}
              value={brief.track || 'auto'}
              onChange={(e) => updateBrief({ track: e.target.value })}
            >
              {TRACK_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
            {(() => {
              const { base, tol } = parseTargetDuration(brief.target);
              return (
                <>
                  <select
                    aria-label="目标时长"
                    className="wb-select h-[30px] w-24 py-0.5 px-2 text-xs"
                    disabled={off}
                    value={base}
                    onChange={(e) => updateBrief({ target: formatTargetDuration(e.target.value, tol) })}
                  >
                    {DURATION_OPTIONS.map(([val, label]) => (
                      <option key={val || 'none'} value={val}>{label}</option>
                    ))}
                  </select>
                  {base && (
                    <select
                      aria-label="时长浮动范围"
                      className="wb-select h-[30px] w-24 py-0.5 px-1.5 text-xs"
                      disabled={off}
                      value={tol}
                      onChange={(e) => updateBrief({ target: formatTargetDuration(base, e.target.value) })}
                    >
                      {TOLERANCE_OPTIONS.map(([val, label]) => (
                        <option key={val} value={val}>{label}</option>
                      ))}
                    </select>
                  )}
                </>
              );
            })()}
            <select
              aria-label="目标受众"
              className="wb-select h-[30px] w-28 py-0.5 px-1.5 text-xs"
              disabled={off}
              value={brief.audience || '中老年人'}
              onChange={(e) => updateBrief({ audience: e.target.value })}
            >
              {AUDIENCE_OPTIONS.map((aud) => (
                <option key={aud} value={aud}>{aud}</option>
              ))}
              {brief.audience && !AUDIENCE_OPTIONS.includes(brief.audience) && (
                <option value={brief.audience}>{brief.audience}</option>
              )}
            </select>
            <select
              aria-label="文案模型"
              className="wb-select h-[30px] w-36 sm:w-44 py-0.5 px-2 text-xs"
              disabled={off}
              value={project.llm_models?.copy || ''}
              onChange={(e) => {
                setError('');
                updateProject({ llm_models: { ...project.llm_models, copy: e.target.value } });
              }}
            >
              <option value="">模型：跟随默认</option>
              {llmModels.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </div>
        </div>
        <div className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5 shadow-xs" role="tablist" aria-label="工作模式切换">
          {hasSavedVersions && onOpenVersions && (
            <button
              type="button"
              role="tab"
              aria-selected={Boolean(displayedVersion)}
              onClick={() => onOpenVersions()}
              className={`min-h-[30px] rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                displayedVersion
                  ? 'bg-slate-800 text-white shadow-xs'
                  : 'text-slate-700 hover:bg-slate-100'
              }`}
            >
              已存版本
            </button>
          )}
          <button
            type="button"
            role="tab"
            aria-selected={!displayedVersion && !expertMode}
            onClick={() => {
              if (displayedVersion) onShowCandidate?.();
              setExpertMode(false);
            }}
            className={`min-h-[30px] rounded-md px-2.5 py-1 text-xs font-semibold transition ${
              !displayedVersion && !expertMode
                ? 'bg-emerald-600 text-white shadow-xs'
                : 'text-slate-700 hover:bg-slate-100'
            }`}
          >
            小白一键版
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={!displayedVersion && expertMode}
            onClick={() => {
              if (displayedVersion) onShowCandidate?.();
              setExpertMode(true);
            }}
            className={`min-h-[30px] rounded-md px-2.5 py-1 text-xs font-semibold transition ${
              !displayedVersion && expertMode
                ? 'bg-indigo-600 text-white shadow-xs'
                : 'text-slate-700 hover:bg-slate-100'
            }`}
          >
            专业分步版（1→6步）
          </button>
        </div>
      </div>

      {/* Expert 6-Step Nav (compact single-row rail) */}
      {expertMode && (mode === 'recreate' || displayedVersion) && (
        <nav className="border-b border-slate-200 bg-slate-50/70 px-3.5 py-2" aria-label="图书二创步骤">
          <ol className="grid grid-cols-3 gap-1.5 sm:grid-cols-6">
            {EXPERT_STEPS.map((step, index) => (
              <li key={step} className="min-w-0">
                <button
                  type="button"
                  aria-current={index === view ? 'step' : undefined}
                  onClick={() => goTo(index)}
                  className={`flex min-h-[34px] w-full items-center justify-center gap-1.5 rounded-lg border px-2 py-1 text-xs font-semibold transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-600 ${
                    index === view
                      ? 'border-indigo-300 bg-indigo-600 text-white shadow-xs'
                      : completed[index]
                        ? 'border-emerald-200 bg-emerald-50/80 text-emerald-800 hover:bg-emerald-100/70'
                        : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300'
                  }`}
                >
                  <span
                    className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] ${
                      index === view
                        ? 'bg-white/20 text-white'
                        : completed[index]
                          ? 'bg-emerald-600 text-white'
                          : 'bg-slate-200 text-slate-700'
                    }`}
                  >
                    {completed[index] ? '✓' : index + 1}
                  </span>
                  <span className="truncate">{step}{completed[index] && <span className="sr-only">，已完成</span>}</span>
                </button>
              </li>
            ))}
          </ol>
        </nav>
      )}

      {/* Persistent 4-Step Progress Rail for Simple Mode */}
      {!displayedVersion && !expertMode && (
        <div
          role={busy ? 'status' : undefined}
          aria-label="二创执行进度"
          className={`border-b px-3.5 py-2 space-y-1.5 ${
            busy ? 'border-emerald-200 bg-emerald-50/80' : 'border-slate-200 bg-slate-50/60'
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="grid flex-1 min-w-[320px] grid-cols-4 gap-1.5">
              {SIMPLE_PROGRESS_STEPS.map((label, idx) => {
                const activeIdx = mapSimpleStepIndex(taskProgress.phase, taskProgress.percent);
                const hasOutcomeDone = !busy && Boolean(
                  (idx === 0 && sourceReview)
                  || (idx === 1 && (outline || analysis || draft))
                  || (idx === 2 && draft)
                  || (idx === 3 && draftReview),
                );
                const isBlockedStep = !busy && idx === 3 && Boolean(draftReview?.blocked);
                const isRunningCurrent = busy && idx === activeIdx;
                const isRunningDone = busy && idx < activeIdx;
                const isInspecting = inspectStep === idx;
                return (
                  <button
                    key={label}
                    type="button"
                    onClick={() => setInspectStep((cur) => (cur === idx ? null : idx))}
                    title="点击查看本步已保存结果或单独重跑"
                    className={`flex items-center justify-center gap-1 rounded-md border px-2 py-1 text-[11px] font-semibold transition cursor-pointer ${
                      isRunningCurrent
                        ? 'border-emerald-600 bg-emerald-600 text-white shadow-xs'
                        : isRunningDone
                          ? 'border-emerald-200 bg-emerald-100 text-emerald-800'
                          : isBlockedStep
                            ? 'border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100/70'
                            : hasOutcomeDone
                              ? 'border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100/70'
                              : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
                    } ${isInspecting ? 'ring-2 ring-indigo-500 ring-offset-1' : ''}`}
                  >
                    <span>
                      {(isRunningDone || (hasOutcomeDone && !isBlockedStep)) ? '✓' : `${idx + 1}.`}
                    </span>
                    <span className="truncate">{label}</span>
                  </button>
                );
              })}
            </div>
            <div className="flex items-center gap-2 text-xs font-semibold shrink-0">
              {busy ? (
                <>
                  <span className="text-emerald-900">{stage || '正在改写爆款文案…'}</span>
                  <span className="rounded bg-emerald-600 px-1.5 py-0.5 text-[11px] text-white">
                    {Math.round(taskProgress.percent || 0)}%
                  </span>
                </>
              ) : draftReview ? (
                <span className={draftReview.blocked ? 'text-amber-800' : 'text-emerald-700'}>
                  {draftReview.blocked ? '已生成 · 有待改提醒' : '已完成 · 可采用到工作稿'}
                </span>
              ) : (
                <span className="text-slate-500">共 4 步 · 一键自动执行</span>
              )}
            </div>
          </div>
          {busy && (
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-emerald-200/70">
              <div
                className="h-full rounded-full bg-emerald-600 transition-all duration-300"
                style={{ width: `${Math.max(5, Math.min(100, Math.round(taskProgress.percent || 0)))}%` }}
              />
            </div>
          )}
          {inspectStep !== null && (
            <div className="rounded-lg border border-indigo-200 bg-white p-3 text-xs space-y-2 shadow-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-bold text-slate-900">
                  第 {inspectStep + 1} 步：{SIMPLE_PROGRESS_STEPS[inspectStep]}（已自动保存数据）
                </span>
                <button
                  type="button"
                  onClick={() => setInspectStep(null)}
                  className="text-slate-500 hover:text-slate-800 px-1.5"
                >
                  收起 ▴
                </button>
              </div>
              {inspectStep === 0 && (
                <div className="space-y-2">
                  {sourceReview ? (
                    <>
                      <p className="text-slate-700 leading-relaxed">{sourceReview.summary}</p>
                      <div className="flex flex-wrap gap-2 text-[11px] text-slate-500">
                        <span>可保留事实：{sourceReview.facts?.length || 0} 条</span>
                        <span>错别字纠错：{sourceReview.corrections?.length || 0} 处</span>
                        <span>风险提醒：{sourceReview.findings?.length || 0} 处</span>
                      </div>
                    </>
                  ) : (
                    <p className="text-slate-500">尚未检查原稿。可直接单独执行第 1 步，或点下方绿色按钮全流程生成。</p>
                  )}
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={off || !source?.trim()}
                      onClick={() => run('source_review', Boolean(sourceReview))}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      {sourceReview ? '重新检查原稿' : '单独执行第 1 步：检查原稿'}
                    </button>
                  </div>
                </div>
              )}
              {inspectStep === 1 && (
                <div className="space-y-2">
                  {outline ? (
                    <div className="space-y-1 text-slate-700">
                      <div><span className="font-semibold text-slate-900">新切口：</span>{outline.angle}</div>
                      <div><span className="font-semibold text-slate-900">段落安排：</span>{outline.beats?.length || 0} 段（{outline.beats?.slice(0, 3).join(' → ')}{outline.beats?.length > 3 ? '…' : ''}）</div>
                    </div>
                  ) : analysis ? (
                    <p className="text-slate-700">已完成爆款拆解：{analysis.summary}</p>
                  ) : (
                    <p className="text-slate-500">尚未生成提纲。</p>
                  )}
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={off || !sourceReview}
                      title={!sourceReview ? '请先完成第 1 步检查原稿' : undefined}
                      onClick={() => run('outline', Boolean(outline))}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      {outline ? '重新设计提纲' : '生成第 2 步提纲'}
                    </button>
                  </div>
                </div>
              )}
              {inspectStep === 2 && (
                <div className="space-y-2">
                  {draft ? (
                    <p className="text-slate-700">
                      已生成成稿（共 {metrics.chars} 字，{draft.hooks?.length || 0} 个备选开头，{draft.paragraphs?.length || 0} 段正文），下方已可直接预览与微调。
                    </p>
                  ) : (
                    <p className="text-slate-500">尚未生成改写正文。</p>
                  )}
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={off || !outline}
                      title={!outline ? '请先完成第 2 步提纲' : undefined}
                      onClick={() => run('write_draft', true)}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      {draft ? '重新改写正文' : '生成第 3 步正文'}
                    </button>
                  </div>
                </div>
              )}
              {inspectStep === 3 && (
                <div className="space-y-2">
                  {draftReview ? (
                    <p className="text-slate-700">{draftReview.summary}</p>
                  ) : (
                    <p className="text-slate-500">尚未执行成稿复查优化。</p>
                  )}
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={off || !draft}
                      title={!draft ? '请先完成第 3 步改写正文' : undefined}
                      onClick={() => run('draft_review', Boolean(draftReview))}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      {draftReview ? '重新复查成稿' : '执行第 4 步复查'}
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <div className="w-full space-y-5 p-4 sm:p-6">
        {!displayedVersion && error && (
          <div role="alert" className="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800">
            <span>{error}</span>
            <button
              type="button"
              aria-label="关闭提示"
              onClick={() => setError('')}
              className="shrink-0 rounded px-1.5 py-0.5 text-xs font-semibold text-rose-600 hover:bg-rose-100"
            >
              ✕
            </button>
          </div>
        )}

        {!displayedVersion && configStale && outcome && !busy && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-sm text-indigo-900">
            <span>资料已更新，点击重新生成成稿</span>
            <button
              type="button"
              disabled={off}
              onClick={() => run(expertMode ? 'source_review' : 'auto', true)}
              className="wb-btn-primary min-h-[38px] text-xs"
            >
              重新生成成稿
            </button>
          </div>
        )}

        {/* Expert mode progress bar when running */}
        {!displayedVersion && expertMode && busy && (
          <div role="status" className="rounded-xl border border-indigo-200 bg-indigo-50/70 px-4 py-2.5 space-y-1.5">
            <div className="flex items-center justify-between text-xs font-semibold text-indigo-950">
              <span>{stage || '正在处理当前步骤…'}</span>
              <span>{Math.round(taskProgress.percent || 0)}%</span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-indigo-200/70">
              <div
                className="h-full rounded-full bg-indigo-600 transition-all duration-300"
                style={{ width: `${Math.max(5, Math.min(100, Math.round(taskProgress.percent || 0)))}%` }}
              />
            </div>
          </div>
        )}

        {/* Displayed Saved Version (view & in-place edit) */}
        {displayedVersion && (
          <div className="space-y-3">
            {displayedVersion.detail?.review_stale && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
                <span>该版本正文已手动修改，建议重新做一次合规复查。</span>
                <button
                  type="button"
                  disabled={busy || savingVersion}
                  onClick={() => {
                    onShowCandidate?.();
                    run('source_review', true);
                  }}
                  className="wb-btn-secondary min-h-[38px] text-xs"
                >
                  快速复查
                </button>
              </div>
            )}

            {displayedVersion.detail ? (
              editingVersion ? (
                <div className="grid gap-5 xl:grid-cols-12 items-start">
                  <div className="xl:col-span-8 rounded-xl border border-indigo-200 bg-white p-3 space-y-2">
                    <label className="block text-xs font-semibold text-slate-700">正文内容（可直接修改，覆盖当前版本）</label>
                    <textarea
                      className="wb-input h-[52vh] max-h-[540px] min-h-[280px] w-full overflow-y-auto text-base leading-relaxed"
                      value={versionDraft?.working_text ?? ''}
                      disabled={savingVersion}
                      onChange={(e) => onVersionDraftChange?.({ ...versionDraft, working_text: e.target.value })}
                    />
                  </div>
                  <div className="xl:col-span-4 space-y-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                    <h4 className="text-sm font-bold text-slate-900">封面与保存</h4>
                    <label className="block space-y-1 text-xs font-semibold text-slate-700">
                      <span>封面大字</span>
                      <input
                        className="wb-input min-h-[44px] w-full text-sm"
                        maxLength={32}
                        disabled={savingVersion}
                        value={versionDraft?.cover_main_title ?? ''}
                        onChange={(e) => onVersionDraftChange?.({ ...versionDraft, cover_main_title: e.target.value })}
                      />
                    </label>
                    <label className="block space-y-1 text-xs font-semibold text-slate-700">
                      <span>封面小字</span>
                      <input
                        className="wb-input min-h-[44px] w-full text-sm"
                        maxLength={40}
                        disabled={savingVersion}
                        value={versionDraft?.cover_sub_title ?? ''}
                        onChange={(e) => onVersionDraftChange?.({ ...versionDraft, cover_sub_title: e.target.value })}
                      />
                    </label>
                    <div className="flex flex-wrap justify-end gap-2 pt-2">
                      <button
                        type="button"
                        disabled={savingVersion}
                        onClick={onCancelEditVersion}
                        className="wb-btn-secondary min-h-[44px]"
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        disabled={savingVersion || !versionDraft?.working_text?.trim()}
                        onClick={onSaveEditVersion}
                        className="wb-btn-primary min-h-[44px]"
                      >
                        {savingVersion ? '保存中…' : `覆盖保存 V${displayedVersion.summary.number}`}
                      </button>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="grid gap-5 xl:grid-cols-12 items-start">
                  <div className="xl:col-span-8">
                    <ShotTextBox
                      text={displayedVersion.detail.working_text}
                      largeText={largeText}
                      onToggleLarge={() => setLargeText((v) => !v)}
                    />
                  </div>
                  <div className="xl:col-span-4 space-y-3">
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2 text-xs text-slate-700">
                      <div className="text-sm font-bold text-slate-900">版本体检摘要</div>
                      <div className="grid grid-cols-2 gap-2 pt-1">
                        <div className="rounded-lg bg-white p-2.5 border border-slate-200">
                          <div className="text-slate-500">有效字数</div>
                          <div className="mt-0.5 text-base font-bold text-slate-900">{metrics.chars} 字</div>
                        </div>
                        <div className="rounded-lg bg-white p-2.5 border border-slate-200">
                          <div className="text-slate-500">预估时长</div>
                          <div className="mt-0.5 text-base font-bold text-slate-900">{metrics.estSeconds} 秒</div>
                        </div>
                        <div className="rounded-lg bg-white p-2.5 border border-slate-200">
                          <div className="text-slate-500">平均句长</div>
                          <div className="mt-0.5 text-base font-bold text-slate-900">{metrics.avgSentence} 字</div>
                        </div>
                        <div className="rounded-lg bg-white p-2.5 border border-slate-200">
                          <div className="text-slate-500">自然段数</div>
                          <div className="mt-0.5 text-base font-bold text-slate-900">{metrics.shotCount} 段</div>
                        </div>
                      </div>
                    </div>
                    {(displayedVersion.detail.cover_main_title || displayedVersion.detail.cover_sub_title) && (
                      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm space-y-1">
                        <div className="text-xs font-semibold text-slate-500">配套封面标题</div>
                        {displayedVersion.detail.cover_main_title && (
                          <div className="font-bold text-slate-900">{displayedVersion.detail.cover_main_title}</div>
                        )}
                        {displayedVersion.detail.cover_sub_title && (
                          <div className="text-xs text-slate-600">{displayedVersion.detail.cover_sub_title}</div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )
            ) : displayedVersion.error ? (
              <p role="alert" className="text-rose-800">{displayedVersion.error}</p>
            ) : (
              <p role="status">正在读取所选版本…</p>
            )}
          </div>
        )}

        {/* SIMPLE 3-STEP MODE (Widescreen Left-Right Split) */}
        {!displayedVersion && !expertMode && (
          <div className="grid gap-6 xl:grid-cols-12 items-start">
            {/* Left Column: Step 1 Source + Book/Track + Optional Details */}
            <div className="space-y-4 xl:col-span-5">
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label htmlFor="simple-source-text" className="text-base font-bold text-slate-900">
                    ① 粘贴参考原稿
                  </label>
                  {project.draft_text?.trim() && (
                    <select
                      aria-label="选择稿件来源"
                      className="wb-select min-h-[40px] text-xs"
                      value={sourceMode}
                      disabled={off}
                      onChange={(e) => {
                        setSourceMode(e.target.value);
                        markFieldChanged();
                      }}
                    >
                      <option value="original">原始文案</option>
                      <option value="working">当前工作稿</option>
                    </select>
                  )}
                </div>
                <textarea
                  id="simple-source-text"
                  disabled={off}
                  value={source || ''}
                  onChange={(e) => editProject({ [sourceMode === 'original' ? 'source_text' : 'draft_text']: e.target.value })}
                  placeholder="把爆款参考文案或原稿粘贴到这里…"
                  className="wb-input min-h-[380px] lg:min-h-[440px] w-full text-[16px] leading-relaxed"
                />
                {Boolean(corrections.length) && (
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-3 text-sm">
                    <p className="font-semibold text-emerald-900">已自动发现并修正错别字/表达：</p>
                    <ul className="mt-1.5 space-y-1">
                      {corrections.map((item, idx) => (
                        <li key={idx} className="text-slate-800">
                          <span className="line-through text-rose-700">{item.wrong}</span>
                          <span className="mx-2 text-slate-400">→</span>
                          <span className="font-semibold text-emerald-800">{item.fixed}</span>
                          {item.reason && <span className="ml-2 text-xs text-slate-500">({item.reason})</span>}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {Boolean(conflicts.length) && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                    <p className="font-semibold">原稿与商品资料存在以下冲突，请留意：</p>
                    <ul className="mt-1 list-disc space-y-1 pl-5">
                      {conflicts.map((item, idx) => (
                        <li key={idx}>{typeof item === 'string' ? item : item.message || JSON.stringify(item)}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              {(brief.content_goal || '') === 'pure_content' ? (
                <div className="rounded-xl border border-teal-200 bg-teal-50/70 px-3.5 py-2.5 text-xs text-teal-900">
                  当前为「纯内容（不带货）」模式：不引入书籍、卖点与购买入口，体检与改写不再纠结书目和来源。
                </div>
              ) : (
              <div className="rounded-xl border border-slate-200 bg-slate-50/40 p-3.5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-bold text-slate-800">补充卖点与购买入口</span>
                  {(() => {
                    const detected = extractBookAndAuthor(source);
                    const needBook = detected.book && !String(project.book_name || '').trim();
                    const needAuthor = detected.author && !String(brief.author || '').trim();
                    if (!needBook && !needAuthor) return null;
                    return (
                      <button
                        type="button"
                        disabled={off}
                        onClick={() => {
                          if (needBook) editProject({ book_name: detected.book });
                          if (needAuthor) updateBrief({ author: detected.author });
                        }}
                        className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                      >
                        从原稿识别：{needBook ? `《${detected.book}》` : ''}{needAuthor ? ` · ${detected.author}` : ''} · 一键填入
                      </button>
                    );
                  })()}
                </div>

                {/* 1. 购买入口优先 */}
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-slate-700">实际购买入口：</span>
                    {PURCHASE_ENTRY_PRESETS.map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        disabled={off}
                        onClick={() => updateBrief({ purchase_entry: preset })}
                        className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition ${
                          brief.purchase_entry === preset
                            ? 'border-indigo-500 bg-indigo-50 text-indigo-800'
                            : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                        }`}
                      >
                        {preset}
                      </button>
                    ))}
                  </div>
                  <input
                    className="wb-input min-h-[34px] w-full text-xs"
                    maxLength={500}
                    disabled={off}
                    placeholder="选择上方入口或自定义（如：橱窗 / 左下角购买链接）"
                    value={brief.purchase_entry || ''}
                    onChange={(e) => updateBrief({ purchase_entry: e.target.value })}
                  />
                  <p className="text-[11px] text-slate-500">
                    提示：选「橱窗」时，AI 会自动从原文提炼真实卖点并用自然口播话术引导。
                  </p>
                </div>

                {/* 2. 核心卖点 */}
                <label className="block space-y-1">
                  <span className="text-xs font-semibold text-slate-700">已核实的卖点（留空自动从原文提炼）</span>
                  <textarea
                    className="wb-input w-full text-xs"
                    rows={2}
                    maxLength={1200}
                    disabled={off}
                    placeholder="留空时，AI 会自动从原稿提炼真实主题价值与卖点"
                    value={brief.selling_points || ''}
                    onChange={(e) => updateBrief({ selling_points: e.target.value })}
                  />
                </label>

                {/* 3. 作者与商品版本 */}
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {BRIEF_EXTRA_FIELDS.map(([key, label, limit]) => (
                    <label key={key} className="block space-y-1">
                      <span className="text-xs text-slate-700">{label}</span>
                      <input
                        className="wb-input min-h-[36px] w-full text-xs"
                        disabled={off}
                        value={brief[key] || ''}
                        maxLength={limit}
                        onChange={(e) => updateBrief({ [key]: e.target.value })}
                      />
                    </label>
                  ))}
                </div>

                {outcome && !outcome.product_complete && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs">
                    <span className="text-amber-900">当前成稿为纯内容收尾，补齐入口后可点右侧补全带货段</span>
                    <button
                      type="button"
                      disabled={off}
                      onClick={() => run('auto', false)}
                      className="wb-btn-secondary py-1 px-2.5 text-xs"
                    >
                      保存资料并补齐带货收尾
                    </button>
                  </div>
                )}
              </div>
              )}
            </div>

            {/* Right Column: Step 2 Mode + Step 3 CTA + Results */}
            <div className="space-y-5 xl:col-span-7">

            {/* Step 2: 4+4 mode cards, mode-specific inputs, book name, 4-track selector */}
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="block text-base font-bold text-slate-900">② 选择怎么处理</span>
                <button
                  type="button"
                  onClick={() => setShowMoreModes((v) => !v)}
                  className="text-xs font-semibold text-indigo-700 hover:underline"
                >
                  {showMoreModes ? '收起进阶玩法 ▴' : '更多爆款玩法（翻新 / 借壳 / 拆解 / 复盘）▾'}
                </button>
              </div>
              <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                {PRIMARY_MODES.map((m) => (
                  <button
                    key={m.value}
                    type="button"
                    title={m.desc}
                    disabled={off}
                    onClick={() => { setMode(m.value); markFieldChanged(); }}
                    className={`rounded-lg border px-2.5 py-2 text-left transition ${
                      mode === m.value
                        ? 'border-emerald-500 bg-emerald-50/70 ring-1 ring-emerald-500'
                        : 'border-slate-200 bg-white hover:border-slate-300'
                    }`}
                  >
                    <div className="text-xs font-bold text-slate-900 truncate">{m.title}</div>
                    <div className="mt-0.5 text-[11px] text-slate-500 truncate">{m.desc}</div>
                  </button>
                ))}
              </div>

              {(showMoreModes || MORE_MODES.some((m) => m.value === mode)) && (
                <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-200 bg-slate-50/70 p-2 lg:grid-cols-4">
                  {MORE_MODES.map((m) => (
                    <button
                      key={m.value}
                      type="button"
                      title={m.desc}
                      disabled={off}
                      onClick={() => { setMode(m.value); markFieldChanged(); }}
                      className={`rounded-lg border px-2.5 py-1.5 text-left transition ${
                        mode === m.value
                          ? 'border-indigo-500 bg-indigo-50/80 ring-1 ring-indigo-500'
                          : 'border-slate-200 bg-white hover:border-slate-300'
                      }`}
                    >
                      <div className="text-xs font-bold text-slate-900 truncate">{m.title}</div>
                      <div className="mt-0.5 text-[11px] text-slate-500 truncate">{m.desc}</div>
                    </button>
                  ))}
                </div>
              )}

              {mode === 'self_retest' && (
                <div className="flex flex-wrap gap-3 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 text-sm">
                  <span className="font-semibold text-indigo-950">翻新策略：</span>
                  {[
                    ['same_product_new_angle', '同品换切口（换进入视角与案例）'],
                    ['new_case_same_frame', '换案例留框架（保留钩子机制换新故事）'],
                  ].map(([val, label]) => (
                    <label key={val} className="flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="radio"
                        name="retest-strategy"
                        checked={(brief.retest_strategy || 'same_product_new_angle') === val}
                        onChange={() => updateBrief({ retest_strategy: val })}
                        className="accent-indigo-600"
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </div>
              )}

              {mode === 'transfer' && (
                <label className="block space-y-1 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3">
                  <span className="text-sm font-semibold text-indigo-950">要换成的书名 / 人物 / 新案例（必填）</span>
                  <input
                    className="wb-input min-h-[44px] w-full text-base"
                    disabled={off}
                    maxLength={300}
                    placeholder="例如：换成《曾国藩家书》里给子女写信教分寸的案例"
                    value={brief.transfer_target || ''}
                    onChange={(e) => updateBrief({ transfer_target: e.target.value })}
                  />
                </label>
              )}

              {mode === 'recreate' && (
                <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-slate-50/80 px-3.5 py-2.5 text-xs">
                  <span className="font-semibold text-slate-800">分集位置：</span>
                  {[
                    ['', '自动识别'],
                    ['single', '单集完整'],
                    ['part1', '上集（末尾留悬念）'],
                    ['part2', '下集（钩子+前情桥）'],
                  ].map(([val, label]) => (
                    <label key={val || 'auto'} className="flex items-center gap-1.5 cursor-pointer text-slate-700">
                      <input
                        type="radio"
                        name="episode-position"
                        checked={(brief.episode_position || '') === val}
                        onChange={() => updateBrief({ episode_position: val })}
                        className="accent-indigo-600"
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                  {!(brief.episode_position || '') && (
                    <span className="ml-auto rounded-full bg-indigo-50 border border-indigo-200 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700">
                      当前自动识别：{(
                        /上集(?:说到|讲到|提到)|接着上集|接上集|上一集(?:说到|讲到)/.test((source || '').trim().slice(0, 160))
                        || /(?:[-—_·\s]下|[（(]下集?[）)]|下集)$/.test((project.title || '').trim())
                      ) ? '下集（将保留前情桥）' : (
                        /下集(?:再说|接着|继续|分解|咱们|见)|看下集|下回分解/.test((source || '').trim().slice(-180))
                        || /(?:[-—_·\s]上|[（(]上集?[）)]|上集)$/.test((project.title || '').trim())
                      ) ? '上集（末尾留悬念）' : '单集完整'}
                    </span>
                  )}
                </div>
              )}

              {mode === 'series' && (
                <div className="flex flex-wrap items-center gap-4 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 text-sm">
                  <span className="font-semibold text-indigo-950">系列集数：</span>
                  {[['2', '上下两集'], ['3', '上中下三集']].map(([val, label]) => (
                    <label key={val} className="flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="radio"
                        name="series-episodes"
                        checked={(brief.series_episodes || '2') === val}
                        onChange={() => updateBrief({ series_episodes: val })}
                        className="accent-indigo-600"
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </div>
              )}

              {mode === 'iterate' && (
                <div className="grid gap-2.5 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 sm:grid-cols-3">
                  {[
                    ['views', '播放量', '如：1.2万'],
                    ['three_second_retention', '3秒停留率', '如：38%'],
                    ['completion_rate', '完播率', '如：12%'],
                    ['product_clicks', '商品点击', '如：180次'],
                    ['orders', '成交单数', '如：3单'],
                    ['violation_feedback', '违规反馈（选填）', '如：无 / 提示医疗夸大'],
                  ].map(([k, lbl, ph]) => (
                    <label key={k} className="block space-y-1 text-xs">
                      <span className="font-semibold text-indigo-950">{lbl}</span>
                      <input
                        className="wb-input min-h-[40px] w-full text-sm"
                        disabled={off}
                        placeholder={ph}
                        value={publishData[k] || ''}
                        onChange={(e) => setPublishData((prev) => ({ ...prev, [k]: e.target.value }))}
                      />
                    </label>
                  ))}
                </div>
              )}

            </div>

            {/* Step 3: Big emerald CTA + focused action bar */}
            <div className="pt-1 space-y-2">
              <button
                type="button"
                disabled={
                  off
                  || (mode === 'iterate'
                    ? !source?.trim() && !Object.values(publishData).some((v) => String(v || '').trim())
                    : !source?.trim())
                  || (mode === 'transfer' && !brief.transfer_target?.trim())
                }
                onClick={() => run('auto', Boolean(outcome))}
                className="flex min-h-[46px] w-full items-center justify-center rounded-xl bg-emerald-600 px-6 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy
                  ? `${stage || '正在生成中…'} (${Math.round(taskProgress.percent || 0)}%)`
                  : (mode === 'recreate' && outcome?.draft ? '换新提纲重新改写' : (MODE_CTA_LABEL[mode] || '一键帮我改写成爆款'))}
              </button>
              {mode === 'recreate' && outcome && (
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  {outcome.outline && (
                    <button
                      type="button"
                      disabled={off}
                      onClick={() => run('auto', true, null, '', { reuse_outline: true })}
                      className="wb-btn-secondary flex-1 min-w-[110px] py-1.5 text-xs"
                    >
                      仅重写正文
                    </button>
                  )}
                  {outcome.draft && (
                    <button
                      type="button"
                      disabled={off}
                      onClick={() => run('draft_review', true)}
                      className="wb-btn-secondary flex-1 min-w-[110px] py-1.5 text-xs"
                    >
                      仅复查体检
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={off || !source?.trim()}
                    onClick={() => run('source_review', true)}
                    className="wb-btn-secondary flex-1 min-w-[100px] py-1.5 text-xs"
                  >
                    重查原稿
                  </button>
                </div>
              )}
            </div>

            {/* Check-only result */}
            {mode === 'check' && sourceReview && (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2">
                <h4 className="text-base font-bold text-slate-900">合规检查结果</h4>
                <ReviewDetails review={sourceReview} />
              </div>
            )}

            {/* Diagnose result */}
            {mode === 'diagnose' && analysis && (
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-base font-bold text-slate-900">爆款结构拆解卡</h4>
                  <button
                    type="button"
                    disabled={off}
                    onClick={() => { setMode('recreate'); run('auto', true); }}
                    className="wb-btn-primary min-h-[38px] text-xs"
                  >
                    直接拿这份拆解去改写 →
                  </button>
                </div>
                <AnalysisCardGrid analysis={analysis} />
              </div>
            )}

            {/* Iterate funnel diagnosis result */}
            {mode === 'iterate' && outcome?.iteration_diagnosis && (
              <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-base font-bold text-indigo-950">
                    漏斗诊断结果 · 瓶颈：{outcome.iteration_diagnosis.bottleneck}
                  </h4>
                  {source?.trim() && (
                    <button
                      type="button"
                      disabled={off}
                      onClick={() => {
                        const tune = outcome.iteration_diagnosis.single_variable_change || '';
                        setMode('recreate');
                        run('auto', true, null, tune);
                      }}
                      className="wb-btn-primary min-h-[38px] text-xs"
                    >
                      按此建议一键改写下一版 →
                    </button>
                  )}
                </div>
                <p className="text-sm text-slate-800">{outcome.iteration_diagnosis.funnel_summary}</p>
                <div className="rounded-lg bg-white p-3 text-sm border border-indigo-100">
                  <span className="font-bold text-indigo-800">下一轮只改这 1 个变量：</span>
                  <span>{outcome.iteration_diagnosis.single_variable_change}</span>
                </div>
                <ul className="list-disc pl-5 text-sm text-slate-700 space-y-1">
                  {(outcome.iteration_diagnosis.next_actions || []).map((act, i) => <li key={i}>{act}</li>)}
                </ul>
                {outcome.iteration_diagnosis.compliance_note && (
                  <p className="text-xs text-amber-900">{outcome.iteration_diagnosis.compliance_note}</p>
                )}
              </div>
            )}

            {/* Variants A/B/C selector */}
            {mode === 'variants' && variantsList.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {variantsList.map((v, idx) => (
                  <button
                    key={v.id || idx}
                    type="button"
                    onClick={() => { setVariantIndex(idx); setHookIndex(0); setCoverIndex(0); }}
                    className={`min-h-[44px] rounded-xl border px-3.5 py-2 text-left text-xs font-semibold transition ${
                      variantIndex === idx
                        ? 'border-indigo-500 bg-indigo-50 text-indigo-900'
                        : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    <div>{v.label}</div>
                    <div className="mt-0.5 text-[11px] font-normal text-slate-500">
                      {v.variable} · {v.draft_review?.blocked ? '待修改' : '合规通过'}
                    </div>
                  </button>
                ))}
              </div>
            )}

            {/* Series episode selector */}
            {mode === 'series' && episodesList.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {episodesList.map((ep, idx) => (
                  <button
                    key={ep.episode || idx}
                    type="button"
                    onClick={() => { setEpisodeIndex(idx); setHookIndex(0); setCoverIndex(0); }}
                    className={`min-h-[44px] rounded-xl border px-3.5 py-2 text-left text-xs font-semibold transition ${
                      episodeIndex === idx
                        ? 'border-indigo-500 bg-indigo-50 text-indigo-900'
                        : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    <div>第 {ep.episode || idx + 1} 集 · {ep.title}</div>
                    <div className="mt-0.5 text-[11px] font-normal text-slate-500">
                      {ep.draft_review?.blocked ? '待修改' : '独立可发'}
                    </div>
                  </button>
                ))}
              </div>
            )}

            {/* Recreate result in simple mode */}
            {['recreate', 'variants', 'series', 'self_retest', 'transfer'].includes(mode) && draft && !editor && renderResultWorkspace()}
            {['recreate', 'variants', 'series', 'self_retest', 'transfer'].includes(mode) && editor && (
              <form onSubmit={reviewEdits} className="space-y-4">
                <fieldset disabled={off} className="space-y-4">
                  {editor.hooks.map((hook, index) => (
                    <label key={index} className="block space-y-1">
                      <span className="font-semibold">开头候选 {index + 1}</span>
                      <textarea
                        className="wb-input w-full resize-y"
                        rows={2}
                        maxLength={220}
                        required
                        value={hook}
                        onChange={(e) => changeCandidateItem('hooks', index, e.target.value)}
                      />
                    </label>
                  ))}
                  <label className="block space-y-1">
                    <span className="font-semibold">候选正文（每个自然段另起一行）</span>
                    <textarea
                      className="wb-input h-[52vh] max-h-[540px] min-h-[280px] w-full overflow-y-auto text-base leading-relaxed"
                      required
                      value={editor.body}
                      onChange={(e) => setEditor((cur) => ({ ...cur, body: e.target.value }))}
                    />
                  </label>
                </fieldset>
                <div className="flex flex-wrap justify-end gap-2">
                  <button type="button" className="wb-btn-secondary min-h-[44px]" disabled={off} onClick={() => setEditor(null)}>
                    取消修改
                  </button>
                  <button type="submit" className="wb-btn-primary min-h-[44px]" disabled={off}>
                    复查修改后的候选
                  </button>
                </div>
              </form>
            )}
            </div>
          </div>
        )}

        {/* EXPERT 6-STEP MODE (Fixed-Viewport Left-Right Split with Independent Scroll) */}
        {!displayedVersion && expertMode && (
          <div className="space-y-4">
            {view === 0 && (
              <div className="grid gap-4 xl:grid-cols-12 items-stretch">
                <div className="xl:col-span-6 flex flex-col gap-3 rounded-xl border border-slate-200/90 bg-white p-3.5 xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  <div className="flex shrink-0 flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-bold text-slate-900">参考原稿</span>
                      <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
                        {[
                          ['recreate', '同素材二创'],
                          ['check', '仅查合规'],
                        ].map(([val, lbl]) => (
                          <button
                            key={val}
                            type="button"
                            disabled={off}
                            onClick={() => { setMode(val); markFieldChanged(); }}
                            className={`rounded-md px-2 py-0.5 font-medium transition ${
                              mode === val ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-white'
                            }`}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                    </div>
                    {project.draft_text?.trim() && (
                      <select
                        aria-label="使用哪份稿件"
                        className="wb-select min-h-[32px] py-0.5 text-xs"
                        disabled={off}
                        value={sourceMode}
                        onChange={(e) => { setSourceMode(e.target.value); markFieldChanged(); }}
                      >
                        <option value="original">原始文案</option>
                        <option value="working">当前工作稿</option>
                      </select>
                    )}
                  </div>
                  <div className="flex-1 min-h-0 flex flex-col gap-2.5 overflow-y-auto pr-1">
                    <textarea
                      className="wb-input min-h-[220px] flex-1 w-full resize-none text-[15px] leading-relaxed"
                      disabled={off}
                      value={source || ''}
                      placeholder="粘贴要检查的文案…"
                      onChange={(e) => editProject({ [sourceMode === 'original' ? 'source_text' : 'draft_text']: e.target.value })}
                    />
                    {(brief.content_goal || '') === 'pure_content' ? (
                      <div className="shrink-0 rounded-xl border border-teal-200 bg-teal-50/70 px-3 py-2 text-xs text-teal-900">
                        当前为「纯内容（不带货）」模式：不引入书籍与购买入口，体检与改写不再纠结书目和来源。
                      </div>
                    ) : (
                    <div className="shrink-0 rounded-xl border border-slate-200 bg-slate-50/50 p-3 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-bold text-slate-800">补充卖点、购买入口与出处</span>
                        {(() => {
                          const detected = extractBookAndAuthor(source);
                          const needBook = detected.book && !String(project.book_name || '').trim();
                          const needAuthor = detected.author && !String(brief.author || '').trim();
                          if (!needBook && !needAuthor) return null;
                          return (
                            <button
                              type="button"
                              disabled={off}
                              onClick={() => {
                                if (needBook) editProject({ book_name: detected.book });
                                if (needAuthor) updateBrief({ author: detected.author });
                              }}
                              className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                            >
                              识别填入：{needBook ? `《${detected.book}》` : ''}{needAuthor ? ` · ${detected.author}` : ''}
                            </button>
                          );
                        })()}
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-xs text-slate-600">入口：</span>
                        {PURCHASE_ENTRY_PRESETS.map((preset) => (
                          <button
                            key={preset}
                            type="button"
                            disabled={off}
                            onClick={() => updateBrief({ purchase_entry: preset })}
                            className={`rounded-md border px-2 py-0.5 text-xs font-medium ${
                              brief.purchase_entry === preset
                                ? 'border-indigo-500 bg-indigo-50 text-indigo-800'
                                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                            }`}
                          >
                            {preset}
                          </button>
                        ))}
                        <input
                          className="wb-input min-h-[30px] flex-1 min-w-[140px] py-0.5 text-xs"
                          maxLength={500}
                          disabled={off}
                          placeholder="或输入购买入口"
                          value={brief.purchase_entry || ''}
                          onChange={(e) => updateBrief({ purchase_entry: e.target.value })}
                        />
                      </div>
                      <div className="grid gap-2 sm:grid-cols-2">
                        {BRIEF_EXTRA_FIELDS.map(([key, label, limit]) => (
                          <label key={key} className="block space-y-0.5 text-xs">
                            <span className="text-slate-600">{label}</span>
                            <input
                              className="wb-input min-h-[30px] w-full py-0.5 text-xs"
                              disabled={off}
                              value={brief[key] || ''}
                              maxLength={limit}
                              onChange={(e) => updateBrief({ [key]: e.target.value })}
                            />
                          </label>
                        ))}
                      </div>
                      <div className="grid gap-2 sm:grid-cols-2">
                        <label className="block space-y-0.5 text-xs">
                          <span className="text-slate-600">已核实卖点（留空自动提炼）</span>
                          <textarea
                            className="wb-input w-full text-xs"
                            rows={2}
                            maxLength={1200}
                            disabled={off}
                            value={brief.selling_points || ''}
                            onChange={(e) => updateBrief({ selling_points: e.target.value })}
                          />
                        </label>
                        <label className="block space-y-0.5 text-xs">
                          <span className="text-slate-600">出处或商品页依据（选填）</span>
                          <textarea
                            className="wb-input w-full text-xs"
                            rows={2}
                            maxLength={1500}
                            disabled={off}
                            value={brief.evidence || ''}
                            onChange={(e) => updateBrief({ evidence: e.target.value })}
                          />
                        </label>
                      </div>
                    </div>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap justify-end gap-2 border-t border-slate-100 pt-2.5">
                    <button
                      type="button"
                      className={sourceReview && mode === 'recreate' ? 'wb-btn-secondary min-h-[38px] text-xs' : 'wb-btn-primary min-h-[38px] text-xs'}
                      disabled={off || !source?.trim()}
                      onClick={() => run('source_review', Boolean(sourceReview))}
                    >
                      {sourceReview ? '重新检查原稿' : '第 1 步：开始检查原稿'}
                    </button>
                    {sourceReview && mode === 'recreate' && (
                      <button type="button" className="wb-btn-primary min-h-[38px] text-xs" onClick={() => goTo(1)}>
                        下一步：拆解原稿 →
                      </button>
                    )}
                  </div>
                </div>
                <div className="xl:col-span-6 flex flex-col rounded-xl border border-slate-200/90 bg-slate-50/70 p-3.5 xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  {sourceReview ? (
                    <>
                      <div className="flex shrink-0 items-center justify-between gap-2 pb-2.5 border-b border-slate-200/80">
                        <h4 className="text-sm font-bold text-slate-900">原稿检查结果</h4>
                        <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
                          {sourceReview.findings?.length || 0} 项提醒 · {sourceReview.facts?.length || 0} 条可用事实
                        </span>
                      </div>
                      <div className="flex-1 min-h-0 overflow-y-auto pt-3 pr-1 space-y-3">
                        <ReviewDetails review={sourceReview} />
                        {Boolean(sourceReview.facts?.length) && mode === 'recreate' && (
                          <div className="border-t border-slate-200 pt-3 space-y-2">
                            <h5 className="text-xs font-bold text-slate-900">可保留的真实内容</h5>
                            <FactList items={sourceReview.facts} />
                          </div>
                        )}
                      </div>
                    </>
                  ) : (
                    <div className="flex flex-1 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-white/60 p-6 text-xs text-slate-500">
                      点击左侧「开始检查原稿」后，错别字纠错、风险提示与可保留事实将显示在这里，方便左右对照。
                    </div>
                  )}
                </div>
              </div>
            )}

            {prerequisite !== null && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/60 p-4 text-xs">
                <p className="font-medium text-amber-950">
                  {view === 5 && draftReview?.blocked
                    ? '复查发现待处理的问题，修订并复查后将在这里显示全文。'
                    : `当前尚未完成前置步骤，请先完成「${EXPERT_STEPS[prerequisite]}」。`}
                </p>
                <button type="button" className="wb-btn-secondary min-h-[36px] text-xs" onClick={() => goTo(prerequisite)}>
                  前往「{EXPERT_STEPS[prerequisite]}」
                </button>
              </div>
            )}

            {view === 1 && (
              <div className="grid gap-4 xl:grid-cols-12 items-stretch">
                <div className="xl:col-span-5 flex flex-col rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  <div className="flex shrink-0 items-center justify-between gap-2 pb-2.5 border-b border-slate-200/80">
                    <h4 className="text-sm font-bold text-slate-900">原稿核查参考</h4>
                    {sourceReview?.facts?.length > 0 && (
                      <span className="rounded-full bg-teal-600/12 px-2 py-0.5 text-[11px] font-semibold text-teal-800">
                        共 {sourceReview.facts.length} 条事实节点
                      </span>
                    )}
                  </div>
                  <div className="flex-1 min-h-0 overflow-y-auto pt-3 pr-1">
                    {sourceReview?.facts?.length ? (
                      <FactList items={sourceReview.facts} />
                    ) : (
                      <p className="text-slate-500">{source?.trim() ? `当前原稿共 ${sourceLength} 字，可直接点击右侧「开始拆解」。` : '请先在第 1 步填入原稿。'}</p>
                    )}
                  </div>
                </div>
                <div className="xl:col-span-7 flex flex-col rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  <div className="flex shrink-0 items-center justify-between gap-2 pb-2.5 border-b border-slate-200/80">
                    <h4 className="text-sm font-bold text-slate-900">爆款结构拆解卡</h4>
                  </div>
                  <div className="flex-1 min-h-0 overflow-y-auto pt-3 pr-1">
                    {analysis ? (
                      <AnalysisCardGrid analysis={analysis} />
                    ) : (
                      <div className="flex h-full min-h-[220px] items-center justify-center rounded-xl border border-dashed border-slate-200 bg-white/60 p-6 text-xs text-slate-500">
                        分析选题、开头悬念、段落推进和商品承接，生成一张可用于二创的结构交接卡。
                      </div>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap justify-between gap-2 border-t border-slate-200/80 pt-2.5 mt-2.5">
                    <button type="button" className="wb-btn-secondary min-h-[38px] text-xs" onClick={() => goTo(0)}>
                      ← 上一步
                    </button>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        className={analysis ? 'wb-btn-secondary min-h-[38px] text-xs' : 'wb-btn-primary min-h-[38px] text-xs'}
                        disabled={off || !source?.trim()}
                        onClick={() => run('analyze', Boolean(analysis))}
                      >
                        {analysis ? '重新拆解' : '开始拆解'}
                      </button>
                      {sourceReview && (
                        <button
                          type="button"
                          className={analysis ? 'wb-btn-primary min-h-[38px] text-xs' : 'wb-btn-secondary min-h-[38px] text-xs'}
                          onClick={() => goTo(2)}
                        >
                          {analysis ? '下一步：设计提纲 →' : '跳过拆解，设计提纲 →'}
                        </button>
                      )}
                      {!sourceReview && analysis && (
                        <button type="button" className="wb-btn-primary min-h-[38px] text-xs" onClick={() => goTo(0)}>
                          先完成第 1 步原稿检查
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {view === 2 && prerequisite === null && (
              <div className="grid gap-4 xl:grid-cols-12 items-stretch">
                <div className="xl:col-span-5 flex flex-col rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  <div className="flex shrink-0 items-center justify-between gap-2 pb-2.5 border-b border-slate-200/80">
                    <h4 className="text-sm font-bold text-slate-900">参考结构与卖点</h4>
                  </div>
                  <div className="flex-1 min-h-0 overflow-y-auto pt-3 pr-1 space-y-2.5">
                    {analysis ? (
                      <>
                        <div className="rounded-xl border border-slate-200 bg-white p-2.5 text-slate-700 leading-relaxed">
                          {analysis.summary}
                        </div>
                        {analysis.beats?.length > 0 && (
                          <ol className="space-y-1.5">
                            {analysis.beats.map((b, i) => (
                              <li key={i} className="flex items-start gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-slate-700 leading-relaxed">
                                <span className="mt-0.5 inline-flex h-4 min-w-[18px] shrink-0 items-center justify-center rounded bg-indigo-100 px-1 text-[10px] font-bold text-indigo-800">
                                  {i + 1}
                                </span>
                                <span>{b}</span>
                              </li>
                            ))}
                          </ol>
                        )}
                      </>
                    ) : (
                      <p className="text-slate-500">已基于第 1 步原稿检查结果准备设计新切口与提纲。</p>
                    )}
                  </div>
                </div>
                <div className="xl:col-span-7 flex flex-col rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  <div className="flex shrink-0 items-center justify-between gap-2 pb-2.5 border-b border-slate-200/80">
                    <h4 className="text-sm font-bold text-slate-900">重构提纲</h4>
                  </div>
                  <div className="flex-1 min-h-0 overflow-y-auto pt-3 pr-1">
                    {outline ? (
                      <div className="space-y-3">
                        <div className="rounded-xl border border-indigo-200/80 bg-indigo-50/70 p-3 space-y-1">
                          <span className="inline-block rounded bg-indigo-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                            新切口
                          </span>
                          <p className="text-indigo-950 font-medium leading-relaxed">{outline.angle}</p>
                        </div>
                        <div className="space-y-1.5">
                          <span className="inline-block rounded bg-slate-700 px-1.5 py-0.5 text-[10px] font-bold text-white">
                            段落安排（共 {outline.beats.length} 段）
                          </span>
                          <ol className="space-y-1.5">
                            {outline.beats.map((beat, idx) => (
                              <li key={idx} className="flex items-start gap-2.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-slate-800 leading-relaxed">
                                <span className="mt-0.5 inline-flex h-5 min-w-[22px] shrink-0 items-center justify-center rounded bg-slate-100 px-1 text-[11px] font-bold text-slate-700">
                                  {idx + 1}
                                </span>
                                <span>{beat}</span>
                              </li>
                            ))}
                          </ol>
                        </div>
                        <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/70 p-3 space-y-1">
                          <span className="inline-block rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                            收尾承接
                          </span>
                          <p className="text-emerald-950 leading-relaxed">{outline.closing}</p>
                        </div>
                      </div>
                    ) : (
                      <div className="flex h-full min-h-[220px] items-center justify-center rounded-xl border border-dashed border-slate-200 bg-white/60 p-6 text-xs text-slate-500">
                        根据原稿检查结果，拟出新的切入点、段落安排和商品收尾。
                      </div>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap justify-between gap-2 border-t border-slate-200/80 pt-2.5 mt-2.5">
                    <button type="button" className="wb-btn-secondary min-h-[38px] text-xs" onClick={() => goTo(1)}>
                      ← 上一步
                    </button>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        className={outline ? 'wb-btn-secondary min-h-[38px] text-xs' : 'wb-btn-primary min-h-[38px] text-xs'}
                        disabled={off}
                        onClick={() => run('outline', Boolean(outline))}
                      >
                        {outline ? '重新设计提纲' : '生成提纲'}
                      </button>
                      {outline && (
                        <button type="button" className="wb-btn-primary min-h-[38px] text-xs" onClick={() => goTo(3)}>
                          确认提纲，生成候选 →
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {view === 3 && prerequisite === null && (
              <div className="grid gap-4 xl:grid-cols-12 items-stretch">
                <div className="xl:col-span-5 flex flex-col rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  <div className="flex shrink-0 items-center justify-between gap-2 pb-2.5 border-b border-slate-200/80">
                    <h4 className="text-sm font-bold text-slate-900">已确认提纲与篇幅</h4>
                    <span className="text-[11px] text-slate-500">
                      对标 {sourceLength} 字 · {brief.target ? brief.target : '按原稿篇幅'}
                    </span>
                  </div>
                  <div className="flex-1 min-h-0 overflow-y-auto pt-3 pr-1 space-y-2.5">
                    {outline && (
                      <>
                        <div className="rounded-lg border border-indigo-200/80 bg-indigo-50/70 p-2.5 font-semibold text-indigo-950 leading-relaxed">
                          {outline.angle}
                        </div>
                        <ol className="space-y-1.5">
                          {outline.beats.map((b, i) => (
                            <li key={i} className="flex items-start gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-slate-700 leading-relaxed">
                              <span className="mt-0.5 inline-flex h-4 min-w-[18px] shrink-0 items-center justify-center rounded bg-slate-100 px-1 text-[10px] font-bold text-slate-700">
                                {i + 1}
                              </span>
                              <span>{b}</span>
                            </li>
                          ))}
                        </ol>
                      </>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap justify-between gap-2 border-t border-slate-200/80 pt-2.5 mt-2.5">
                    <button type="button" className="wb-btn-secondary min-h-[38px] text-xs" onClick={() => goTo(2)}>
                      ← 上一步
                    </button>
                    <div className="flex flex-wrap gap-2">
                      {outline && (
                        <button
                          type="button"
                          className={draft ? 'wb-btn-secondary min-h-[38px] text-xs' : 'wb-btn-primary min-h-[38px] text-xs'}
                          disabled={off}
                          onClick={() => run('write_draft', Boolean(draft || error))}
                        >
                          {draft ? '重新生成候选' : '生成候选稿'}
                        </button>
                      )}
                      {draft && (
                        <button type="button" className="wb-btn-primary min-h-[38px] text-xs" onClick={() => goTo(4)}>
                          下一步：复查成稿 →
                        </button>
                      )}
                    </div>
                  </div>
                </div>
                <div className="xl:col-span-7 flex flex-col xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  {draft ? (
                    <ShotTextBox fillHeight text={candidateText} largeText={largeText} onToggleLarge={() => setLargeText((v) => !v)} />
                  ) : (
                    <div className="flex flex-1 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/50 p-6 text-xs text-slate-500">
                      点击左侧「生成候选稿」后，将按已确认的提纲生成正文、开头和封面标题，并在此直接预览。
                    </div>
                  )}
                </div>
              </div>
            )}

            {view === 4 && prerequisite === null && (
              <div className="grid gap-4 xl:grid-cols-12 items-stretch">
                <div className="xl:col-span-6 flex flex-col gap-2.5 xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  <ShotTextBox fillHeight text={candidateText} largeText={largeText} onToggleLarge={() => setLargeText((v) => !v)} />
                  <div className="flex shrink-0 flex-wrap justify-between gap-2">
                    <button type="button" className="wb-btn-secondary min-h-[38px] text-xs" onClick={() => goTo(3)}>
                      ← 上一步
                    </button>
                    <div className="flex flex-wrap gap-2">
                      {draft && (
                        <button type="button" className="wb-btn-secondary min-h-[38px] text-xs" disabled={off} onClick={editCandidate}>
                          手动修改候选
                        </button>
                      )}
                      {reviewed ? (
                        <button type="button" className="wb-btn-primary min-h-[38px] text-xs" onClick={() => goTo(5)}>
                          下一步：改编定稿与采用 →
                        </button>
                      ) : draftReview?.blocked && outline ? (
                        <button type="button" className="wb-btn-primary min-h-[38px] text-xs" disabled={off} onClick={() => run('write_draft', true)}>
                          按复查意见修订
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="wb-btn-primary min-h-[38px] text-xs"
                          disabled={off}
                          onClick={() => run('draft_review', Boolean(draftReview))}
                        >
                          {draftReview ? '重新复查' : '开始复查'}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
                <div className="xl:col-span-6 flex flex-col xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  {draftReview ? (
                    <div className={`flex-1 min-h-0 flex flex-col rounded-xl border p-3.5 gap-2.5 ${trafficLight.tone}`}>
                      <div className="flex shrink-0 items-center justify-between text-xs font-semibold">
                        <span>{reviewed ? '复查已完成' : '待修订的问题'}</span>
                        <span>{metrics.chars} 字 · 约 {metrics.estSeconds} 秒</span>
                      </div>
                      {pendingFixes.length > 0 && (
                        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-2 text-xs">
                          <span className="font-semibold text-indigo-900">待修改队列：{pendingFixes.length} 项</span>
                          <div className="flex items-center gap-1.5">
                            <button type="button" onClick={() => setPendingFixes([])} className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px]">清空</button>
                            <button type="button" disabled={off} onClick={applyPendingFixes} className="wb-btn-primary py-1 px-2.5 text-[11px]">
                              {busy ? `修改中 ${Math.round(taskProgress.percent || 0)}%` : '一键批量修改'}
                            </button>
                          </div>
                        </div>
                      )}
                      <div className="flex-1 min-h-0 overflow-y-auto pr-1">
                        <ReviewDetails
                          review={draftReview}
                          pendingFixes={pendingFixes}
                          onToggleQueueFix={toggleQueueFix}
                          acked={ackedFindings}
                          onToggleAck={toggleFindingAck}
                        />
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-1 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/50 p-6 text-xs text-slate-500">
                      点击左下角「开始复查」后，将在此逐条检查 AI 味、多音字读音与平台规范，支持加入待修改队列一键批量修订。
                    </div>
                  )}
                </div>
              </div>
            )}

            {view === 5 && editor && (
              <form onSubmit={reviewEdits} className="space-y-4">
                <fieldset disabled={off} className="space-y-4">
                  {editor.hooks.map((hook, index) => (
                    <label key={index} className="block space-y-1">
                      <span className="font-semibold">开头候选 {index + 1}</span>
                      <textarea
                        className="wb-input w-full resize-y"
                        rows={2}
                        maxLength={220}
                        required
                        value={hook}
                        onChange={(e) => changeCandidateItem('hooks', index, e.target.value)}
                      />
                    </label>
                  ))}
                  <label className="block space-y-1">
                    <span className="font-semibold">候选正文（每个自然段另起一行）</span>
                    <textarea
                      className="wb-input h-[52vh] max-h-[540px] min-h-[280px] w-full overflow-y-auto text-base leading-relaxed"
                      required
                      value={editor.body}
                      onChange={(e) => setEditor((cur) => ({ ...cur, body: e.target.value }))}
                    />
                  </label>
                  {editor.titles.map((title, index) => (
                    <div key={index} className="flex flex-wrap gap-3">
                      <label className="block space-y-1">
                        <span className="font-semibold">封面大字 {index + 1}</span>
                        <input
                          className="wb-input block w-52 max-w-full"
                          maxLength={32}
                          required
                          value={title}
                          onChange={(e) => changeCandidateItem('titles', index, e.target.value)}
                        />
                      </label>
                      {editor.cover_subtitles?.length > 0 && (
                        <label className="block space-y-1">
                          <span className="font-semibold">封面小字 {index + 1}</span>
                          <input
                            className="wb-input block w-72 max-w-full"
                            maxLength={40}
                            required
                            value={editor.cover_subtitles[index]}
                            onChange={(e) => changeCandidateItem('cover_subtitles', index, e.target.value)}
                          />
                        </label>
                      )}
                    </div>
                  ))}
                </fieldset>
                <div className="flex flex-wrap justify-end gap-2">
                  <button type="button" className="wb-btn-secondary min-h-[44px]" disabled={off} onClick={() => setEditor(null)}>
                    取消修改
                  </button>
                  <button type="submit" className="wb-btn-primary min-h-[44px]" disabled={off}>
                    复查修改后的候选
                  </button>
                </div>
              </form>
            )}

            {view === 5 && reviewed && !editor && (
              <div className="space-y-3">
                {renderResultWorkspace()}
                <div className="pt-1">
                  <button type="button" className="wb-btn-secondary min-h-[38px] text-xs" onClick={() => goTo(4)}>
                    ← 返回第 5 步复查成稿
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
