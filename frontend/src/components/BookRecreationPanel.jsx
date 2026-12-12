import { useConfirm } from './ConfirmDialog';
import React, { useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { api, pollTask } from '../api';
import { linkReviewParagraphs, revealReviewItem, reviewSentenceParts } from '../reviewParagraphLinks';
import { copyWorkbenchText } from './UiKit';
import { RecreationCosts } from './CostSummary';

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

const MERGED_DURATION_OPTIONS = [
  ['', '不限时长'],
  ['2分钟 ±30秒', '2分钟 (±30秒)'],
  ['3分钟 ±30秒', '3分钟 (±30秒)'],
  ['4分钟 ±30秒', '4分钟 (±30秒)'],
  ['5分钟 ±30秒', '5分钟 (±30秒)'],
  ['6分钟 ±30秒', '6分钟 (±30秒)'],
  ['7分钟 ±30秒', '7分钟 (±30秒)'],
  ['8分钟 ±30秒', '8分钟 (±30秒)'],
  ['9分钟 ±30秒', '9分钟 (±30秒)'],
  ['10分钟 ±30秒', '10分钟 (±30秒)'],
  ['10分钟 ±1分钟', '10分钟 (±1分钟)'],
];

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
  { key: 'delay_product', label: '卖书往后挪', commerce: true },
  { key: 'stronger_hook', label: '开头更抓人' },
  { key: 'remove_repetition', label: '删掉重复' },
  { key: 'smooth_transition', label: '衔接更自然' },
  { key: 'simpler_words', label: '少用专业词' },
  { key: 'short_sentences', label: '拆短长句' },
  { key: 'tone_down', label: '减少煽情' },
  { key: 'soft_ending', label: '结尾更温和' },
  { key: 'soft_sell', label: '弱化推销感', commerce: true },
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

function SavedRecreationDetails({ version, expanded }) {
  const report = version.recreation_report;
  const original = report?.reference_text || version.original_text;
  const source = report?.source_review;
  const outline = report?.outline;
  const draft = report?.draft;
  const books = [source?.detected_profile, report?.analysis?.detected_profile, outline?.detected_profile]
    .flatMap((profile) => [profile, ...(profile?.related_books || [])])
    .filter((book) => book?.book_name);
  const bookDetails = [...new Set(books.map((book) => [
    book.book_name, book.author, book.selling_points,
  ].filter(Boolean).join(' · ')))];
  const reviewText = (review) => [
    review?.summary,
    ...(review?.findings || []).map(({ quote, risk, action }) => [quote, risk, action].filter(Boolean).join(' · ')),
    ...(review?.questions || []),
  ].filter(Boolean);
  const sections = [
    ['参考原稿', original],
    ['原稿检查', [
      ...reviewText(source), ...(source?.facts || []), ...(source?.mechanisms || []), ...(source?.conflicts || []),
      ...(source?.corrections || []).map(({ wrong, fixed }) => [wrong, fixed].filter(Boolean).join(' → ')),
    ]],
    ['结构分析', report?.analysis && <AnalysisCardGrid analysis={report.analysis} />],
    ['改写提纲', [outline?.angle, ...(outline?.beats || []), outline?.closing].filter(Boolean)],
    ['开头与配套标题', [...(draft?.hooks || []), ...(draft?.titles || []), ...(draft?.cover_subtitles || [])]],
    ['书籍、作者与卖点', [
      [version.book_name, version.book_author].filter(Boolean).join(' · '), ...bookDetails,
    ].filter(Boolean)],
    ['简介与话题', [version.video_description || draft?.video_description, ...(version.video_tags?.length
      ? version.video_tags : draft?.video_tags || [])].filter(Boolean)],
    ['成稿复查', reviewText(report?.draft_review)],
  ];
  return (
    <div key={expanded} className="space-y-2 text-xs">
      {!report && <p className="text-slate-600">这版保留了稿件资料，暂无可恢复的二创步骤记录。</p>}
      {sections.map(([label, content]) => content && content.length !== 0 && (
        <details key={label} open={expanded || label === '成稿复查'} className="rounded-lg border border-slate-200 bg-white p-3">
          <summary className="cursor-pointer font-semibold text-slate-800">{label}</summary>
          <div className="mt-2 max-h-60 overflow-y-auto whitespace-pre-wrap leading-relaxed">
            {Array.isArray(content) ? <FactList items={content} /> : content}
          </div>
        </details>
      ))}
    </div>
  );
}

function SavedRecreationWorkspace({ version, expertMode, largeText, onToggleLarge, onUse, saving }) {
  const [step, setStep] = useState('source');
  const report = version.recreation_report || {};
  const steps = expertMode
    ? [['source', '检查原稿'], ['analysis', '拆解原稿'], ['outline', '设计提纲'], ['draft', '生成候选'], ['review', '复查成稿'], ['final', '改编文案']]
    : [['source', '检查原稿'], ['outline', '拆解提纲'], ['draft', '改写正文'], ['review', '复查优化']];
  const active = steps.some(([id]) => id === step) ? step : 'draft';
  const original = report.reference_text || version.original_text || '';
  const coverTitles = [version.cover_main_title, version.cover_sub_title].filter(Boolean);
  const outline = [report.outline?.angle, ...(report.outline?.beats || []), report.outline?.closing].filter(Boolean);
  const heading = steps.find(([id]) => id === active)?.[1];
  let result;
  if (active === 'source' && report.source_review) result = <ReviewDetails review={report.source_review} />;
  if (active === 'analysis' && report.analysis) result = <AnalysisCardGrid analysis={report.analysis} />;
  if (active === 'outline' && outline.length) result = <FactList items={outline} />;
  if (active === 'review' && report.draft_review) result = <ReviewDetails review={report.draft_review} />;
  if (active === 'draft' || active === 'final') {
    result = <ShotTextBox text={version.working_text} largeText={largeText} onToggleLarge={onToggleLarge} />;
  }
  return (
    <div aria-label="已保存版本的二创流程" className="space-y-4">
      <div className={`grid grid-cols-2 gap-1.5 ${expertMode ? 'md:grid-cols-6' : 'md:grid-cols-4'}`} aria-label="版本步骤">
        {steps.map(([id, label], index) => (
          <button type="button" key={id} aria-pressed={id === active} onClick={() => setStep(id)}
            className={`min-h-9 rounded-lg border px-2 py-1.5 text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700 ${id === active
              ? 'border-teal-700 bg-teal-700 text-white' : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-teal-50'}`}>
            {index + 1}. {label}
          </button>
        ))}
      </div>
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <section className="min-w-0 space-y-3 rounded-xl border border-slate-200 p-3">
          <h3 className="text-sm font-bold text-slate-900">参考原稿</h3>
          <div tabIndex={0} aria-label="所选版本参考原稿" className="max-h-[48vh] min-h-36 overflow-y-auto whitespace-pre-wrap rounded-lg border border-slate-200 p-3 leading-relaxed">
            {original || '这版没有保存参考原稿。'}
          </div>
          {coverTitles.length > 0 && <p className="text-xs leading-relaxed text-slate-700">封面标题 · {coverTitles.join(' / ')}</p>}
          <button type="button" className="wb-btn-primary" disabled={saving} onClick={onUse}>
            查看并使用
          </button>
        </section>
        <section className="min-w-0 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3" aria-label="所选版本结果">
          <h3 className="text-sm font-bold text-slate-900">{active === 'source' ? '原稿检查结果' : heading}</h3>
          {result ? <div className="max-h-[62vh] overflow-y-auto">{result}</div> : (
            <div className="space-y-3">
              <p className="text-sm text-slate-600">这版没有保存这一步的结果，仍可查看已存正文。</p>
              <button type="button" className="wb-btn-secondary text-xs" onClick={() => setStep('draft')}>查看正文</button>
            </div>
          )}
        </section>
      </div>
      <details className="rounded-xl border border-slate-200 px-3 py-2">
        <summary className="cursor-pointer text-xs font-semibold text-slate-800">更多版本资料</summary>
        <div className="mt-2"><SavedRecreationDetails version={version} expanded={false} /></div>
      </details>
    </div>
  );
}

function mapSimpleStepIndex(phase, percent) {
  if (phase === 'source_review') return 0;
  if (phase === 'analyze' || phase === 'outline') return 1;
  if (phase === 'patch_draft' || phase === 'write_draft' || phase === 'write_variants' || phase === 'write_series') return 2;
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
  屏住: '丙住',
  攒钱: '咱钱',
  供养: '共养',
  血泊: '血坡',
  单薄: '单博',
  露脸: '路脸',
  落枕: '烙枕',
  折腾: '遮腾',
};

const TWO_BEFORE_MEASURE_RE = /(?<![0-9第.])2(?=(?:个|张|只|条|本|位|次|遍|趟|声|句|段|步|家|户|口|间|套|件|双|对|副|把|根|颗|粒|块|片|页|篇|章|节|分钟|小时|天|周|年|岁|元|角|分|斤|克|米|里|公里|吨|辆|架|艘|座|栋|层|箱|袋|瓶|碗|杯|盘|桌|床|扇|盏|台|部|支|枝|朵|棵|株|头|匹|群|批|排|行|列|组|份|封|通|场|回|顿|阵|番|轮|项|笔|款|种|类|样))/g;

export function toTtsHomophoneText(text) {
  let out = String(text || '').replace(TWO_BEFORE_MEASURE_RE, '两');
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
  filterMode = 'all',
  navigation,
}) {
  const [customReplies, setCustomReplies] = useState({});
  const itemRefs = useRef({});
  const scrollRequest = navigation?.scrollRequest;
  useEffect(() => {
    if (!scrollRequest) return;
    const target = itemRefs.current[scrollRequest.findingIds[0]];
    revealReviewItem(target?.closest('[data-review-scroll]'), target);
  }, [scrollRequest, filterMode]);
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

  const submitCustomFix = (id, label, contextText, quote = '') => {
    const reply = String(customReplies[id] || '').trim();
    if (!reply || !onToggleQueueFix) return;
    onToggleQueueFix({
      id,
      quote,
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
      {filterMode !== 'questions' && Boolean(review.findings?.length) && (
        <ul className="space-y-2.5">
          {review.findings.map(({ quote, risk, action }, index) => {
            const fid = `f-${index}`;
            const isAcked = Boolean(acked[fid]);
            const isQueued = queuedIds.has(fid);
            const instruction = action || risk;
            const canLocate = navigation?.links.byFinding.has(fid);
            const selected = navigation?.findingIds?.includes(fid);
            const locate = () => navigation?.onSelectFinding(fid);
            return (
              <li
                key={index}
                ref={(el) => { itemRefs.current[fid] = el; }}
                onClick={canLocate ? (event) => {
                  if (!event.target.closest('button, input, textarea, select, label, a')) locate();
                } : undefined}
                data-linked-highlight={selected ? 'true' : undefined}
                className={`rounded-xl border p-3 leading-relaxed space-y-2 transition ${
                  selected ? 'ring-2 ring-indigo-500' : ''
                } ${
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
                    {canLocate ? (
                      <button type="button" aria-pressed={Boolean(selected)} onClick={locate}
                        title="定位正文段落" className="text-left font-semibold text-amber-950 hover:underline">
                        「{quote}」
                      </button>
                    ) : <span className="font-semibold text-amber-950">「{quote}」</span>}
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
                          onToggleQueueFix({ id: fid, quote, label: quote || risk.slice(0, 16), instruction });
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
                          onClick={() => submitCustomFix(fid, quote || risk.slice(0, 14), quote || risk, quote)}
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
      {filterMode !== 'findings' && Boolean(review.questions?.length) && (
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

function ShotTextBox({ text, largeText, onToggleLarge, extraRight, fillHeight = false, navigation }) {
  const shots = useMemo(() => splitShots(text), [text]);
  const scrollRef = useRef(null);
  const scrollRequest = navigation?.scrollRequest;
  useEffect(() => {
    if (!scrollRequest) return;
    const container = scrollRef.current;
    const item = container?.querySelector(`[data-preview-paragraph="${scrollRequest.paragraphIndices[0]}"]`);
    revealReviewItem(container, item?.querySelector('mark') || item);
  }, [scrollRequest]);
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
        ref={scrollRef}
        tabIndex={0}
        aria-label="改编文案全文"
        className={`${fillHeight ? 'flex-1 min-h-0' : 'h-[35vh] max-h-[360px] min-h-[190px]'} overflow-y-auto p-4 space-y-3 ${
          largeText ? 'text-xl leading-loose' : 'text-base leading-relaxed'
        }`}
      >
        {shots.length ? shots.map((line, index) => {
          const selected = navigation?.paragraphIndices?.includes(index);
          const parts = reviewSentenceParts(line, navigation?.quoteRanges?.get(index));
          return (
          <div
            key={index}
            data-preview-paragraph={index}
            aria-pressed={navigation ? Boolean(selected) : undefined}
            role={navigation ? 'button' : undefined}
            tabIndex={navigation ? 0 : undefined}
            onClick={navigation ? () => {
              if (window.getSelection()?.isCollapsed !== false) navigation.onSelectParagraph(index);
            } : undefined}
            onKeyDown={navigation ? (event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                navigation.onSelectParagraph(index);
              }
            } : undefined}
            className={`rounded-xl border p-3.5 ${
              selected ? 'border-indigo-400 bg-indigo-50 ring-1 ring-indigo-400'
                : index % 2 === 0 ? 'border-slate-200/80 bg-white' : 'border-slate-200/80 bg-slate-50/90'
            } ${navigation ? 'cursor-pointer hover:border-indigo-300 focus-visible:outline focus-visible:outline-indigo-500' : ''}`}
          >
            <span className="mr-2.5 inline-flex items-center rounded-md bg-teal-600/12 px-2 py-0.5 text-xs font-bold text-teal-800 tabular-nums">
              第 {String(index + 1).padStart(2, '0')} 段
            </span>
            <span className="whitespace-pre-wrap break-words text-slate-900">{parts
              ? parts.map(({ text, highlighted }, partIndex) => highlighted
                ? <mark key={partIndex} className="rounded-sm bg-amber-200 font-medium text-slate-950">{text}</mark>
                : text)
              : line}</span>
          </div>
          );
        }) : (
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
  hasSavedVersions = false,
  onReturnDraft,
  returnDraftRef,
  syncDraftRef,
  displayedVersion,
  onUseSavedVersion,
  onVisibleCandidateChange,
  editingVersion = false,
  versionDraft = null,
  onVersionDraftChange,
  onCancelEditVersion,
  onSaveEditVersion,
  savingVersion = false,
  onCoverSelectionChange,
  onHeaderTipChange,
  latestReport = null,
  serverProgress = null,
  remoteRecreation,
  remoteCoverTitles,
  onTaskSubmitted,
  onShowQueue,
}) {
  const confirm = useConfirm();
  const [expertMode, setExpertMode] = useState(false);
  const selectedSavedVersionId = displayedVersion?.summary.id;
  useEffect(() => {
    if (selectedSavedVersionId) setExpertMode(false);
  }, [selectedSavedVersionId]);
  const savedSimple = Boolean(displayedVersion && !expertMode);
  const savedVersion = savedSimple ? displayedVersion.detail : null;
  const [workingMode, setMode] = useState('recreate');
  const mode = savedSimple ? 'recreate' : workingMode;
  const [sourceMode, setSourceMode] = useState(() => (project.source_text?.trim() || !project.draft_text?.trim() ? 'original' : 'working'));
  const [workingBrief, setBrief] = useState(() => project.book_recreation_brief || {});
  const [savingGoal, setSavingGoal] = useState(false);
  const brief = savedSimple ? { ...savedVersion?.recreation_report?.brief, author: savedVersion?.book_author || '' } : workingBrief;
  const [taskId, setTaskId] = useState(() => latestReport?.task_id || project.latest_report?.task_id || project.rewrite_report?.task_id || '');
  const [workingOutcome, setOutcome] = useState(() => latestReport || project.latest_report || project.book_recreation_report || null);
  const outcome = savedSimple ? savedVersion?.recreation_report : workingOutcome;
  const [hookIndex, setHookIndex] = useState(0);
  const [coverIndex, setCoverIndex] = useState(() => {
    const rep = latestReport || project.latest_report || project.book_recreation_report;
    const titles = rep?.draft?.titles || [];
    const savedMain = project.intake_info?.cover_main_title || '';
    const idx = savedMain ? titles.indexOf(savedMain) : -1;
    return idx >= 0 ? idx : 0;
  });
  const [stage, setStage] = useState('');
  const [taskProgress, setTaskProgress] = useState({ phase: '', percent: 0 });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [backgroundRecreation, setBackgroundRecreation] = useState(false);
  const [configStale, setConfigStale] = useState(false);
  const off = disabled || busy || savedSimple;

  const showStaleTip = Boolean(!displayedVersion && configStale && outcome && !busy);
  const runRef = useRef(run);
  runRef.current = run;
  useEffect(() => {
    if (!onHeaderTipChange) return;
    if (!showStaleTip) {
      onHeaderTipChange(null);
      return;
    }
    onHeaderTipChange({
      stale: true,
      disabled: off,
      onRegenerate: () => runRef.current(expertMode ? 'source_review' : 'auto', true),
      onDismiss: () => setConfigStale(false),
    });
  }, [showStaleTip, off, expertMode, onHeaderTipChange]);
  const [regeneratingTitles, setRegeneratingTitles] = useState(false);
  const [voiceInstruction, setVoiceInstruction] = useState('');
  const [regeneratingVoiceScript, setRegeneratingVoiceScript] = useState(false);
  const [applied, setApplied] = useState(() => Boolean(project.rewrite_report?.mode === 'book_recreation' && project.rewrite_report?.task_id));
  const [editor, setEditor] = useState(null);
  const [candidateView, setView] = useState(0);
  const [largeText, setLargeText] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [customTune, setCustomTune] = useState('');
  const [variantIndex, setVariantIndex] = useState(0);
  const [episodeIndex, setEpisodeIndex] = useState(0);
  const [showMoreModes, setShowMoreModes] = useState(false);
  const [inspectStep, setInspectStep] = useState(null);
  const outlineDialogRef = useRef(null);

  function openOutline() {
    const dialog = outlineDialogRef.current;
    dialog.showModal();
    dialog.querySelector('[data-outline-scroll]').scrollTop = 0;
  }
  const [ackedFindings, setAckedFindings] = useState({});
  const [pendingFixes, setPendingFixes] = useState([]);
  const [reviewDecision, setReviewDecision] = useState('');
  const [reviewFilter, setReviewFilter] = useState('all');
  const [reviewSelection, setReviewSelection] = useState(null);

  useEffect(() => {
    setAckedFindings({});
    setPendingFixes([]);
    setReviewDecision('');
    setReviewFilter('all');
  }, [taskId]);

  const toggleFindingAck = (key) => setAckedFindings((prev) => ({ ...prev, [key]: !prev[key] }));
  const ackAllQuestions = (ids) => {
    setAckedFindings((prev) => {
      const next = { ...prev };
      ids.forEach((id) => { next[id] = true; });
      return next;
    });
  };
  const allReviewItemIds = useMemo(() => {
    const rev = outcome?.draft_review;
    if (!rev) return [];
    return [
      ...(rev.findings || []).map((_, idx) => `f-${idx}`),
      ...(rev.questions || []).map((_, idx) => `q-${idx}`),
    ];
  }, [outcome?.draft_review]);

  const handleIgnoreAllReview = () => {
    const nextAcked = {};
    allReviewItemIds.forEach((id) => { nextAcked[id] = true; });
    setAckedFindings(nextAcked);
    setPendingFixes([]);
    setReviewDecision('ignored');
    notify?.('已一键忽略全部体检提醒，可直接保存并进入视频制作', 'info');
  };

  const handleConfirmAllReview = () => {
    const nextAcked = {};
    allReviewItemIds.forEach((id) => { nextAcked[id] = true; });
    setAckedFindings(nextAcked);
    setPendingFixes([]);
    setReviewDecision('confirmed');
    notify?.('已一键确认全部体检项，可直接保存并进入视频制作', 'success');
  };

  const handleResetReviewDecision = () => {
    setAckedFindings({});
    setReviewDecision('');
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
    const fixItems = pendingFixes
      .map((x) => ({
        id: x.id || '',
        quote: x.quote || '',
        instruction: String(x.instruction || '').trim(),
      }))
      .filter((x) => x.instruction);
    const combined = fixItems.map((item, idx) => `${idx + 1}. ${item.instruction}`).join('；');
    const ok = await run('auto', false, null, combined.slice(0, 1180), {
      patch_mode: 'targeted_fixes',
      fix_items: fixItems,
    });
    if (ok) setPendingFixes([]);
  };
  const [publishData, setPublishData] = useState({
    views: '', three_second_retention: '', completion_rate: '',
    product_clicks: '', orders: '', violation_feedback: '',
  });
  const view = displayedVersion ? 5 : candidateView;
  const controller = useRef(null);
  const coverController = useRef(null);
  const voiceController = useRef(null);
  const trackedRecreation = useRef('');
  const lastCheckpoint = useRef('');
  const submittingRecreation = useRef(false);
  const heading = useRef(null);

  function receive(record) {
    const body = record?.result?.book_recreation;
    const report = body ? { ...body, task_id: record.id } : record;
    setOutcome(report || null);
    if (report) {
      if (report.mode) setMode(report.mode);
      if (report.source_mode) setSourceMode(report.source_mode);
      if (record?.id) setTaskId(record.id);
      setConfigStale(false);
    }
    const alreadyApplied = Boolean(record?.id && project.rewrite_report?.task_id === record.id);
    setHookIndex(alreadyApplied ? (project.rewrite_report.hook_index || 0) : 0);
    const repTitles = report?.draft?.titles || [];
    const savedMain = project.intake_info?.cover_main_title || '';
    const matchedCoverIdx = savedMain ? repTitles.indexOf(savedMain) : -1;
    setCoverIndex(matchedCoverIdx >= 0 ? matchedCoverIdx : 0);
    setApplied(alreadyApplied);
    return report;
  }

  function showTaskProgress(record) {
    setStage(record.message || '');
    setTaskProgress((prev) => ({ phase: record.phase || prev.phase, percent: Number(record.percent || 0) }));
    if (record.checkpoint) {
      const marker = `${record.id}:${record.checkpoint_revision}`;
      if (marker !== lastCheckpoint.current) {
        lastCheckpoint.current = marker;
        setOutcome({ ...record.checkpoint, task_id: record.id });
      }
    }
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
      const repTitles = serverReport.draft?.titles || [];
      const savedMain = project.intake_info?.cover_main_title || '';
      const matchedCoverIdx = savedMain ? repTitles.indexOf(savedMain) : -1;
      setCoverIndex(matchedCoverIdx >= 0 ? matchedCoverIdx : 0);
    } else {
      setOutcome(null);
      setTaskId(project.rewrite_report?.task_id || '');
    }

  }, [project.id]);

  const activeProgress = serverProgress || project.progress;
  const activeTask = remoteRecreation?.id || ((activeProgress?.active || activeProgress?.overall_status === 'running')
    ? activeProgress.task_id : project.active_task_id);
  const appliedTask = !latestReport && !project.latest_report && !project.book_recreation_report
    && project.rewrite_report?.mode === 'book_recreation' ? project.rewrite_report.task_id : '';

  useEffect(() => {
    const targetTask = activeTask || appliedTask;
    if (!targetTask || trackedRecreation.current === targetTask || submittingRecreation.current) return;

    trackedRecreation.current = targetTask;
    const abort = new AbortController();
    controller.current?.abort();
    controller.current = abort;
    setTaskId(targetTask);
    setBusy(Boolean(activeTask));
    setBackgroundRecreation(Boolean(activeTask));
    if (activeTask) {
      setStage('正在恢复进行中的改写任务…');
    }
    pollTask(
      targetTask,
      showTaskProgress,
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
        if (!abort.signal.aborted) {
          setBusy(false);
          setBackgroundRecreation(false);
        }
      });

  }, [project.id, activeTask, appliedTask]);

  useEffect(() => {
    if (!latestReport || busy) return;
    setOutcome((prev) => {
      if (!prev) return latestReport;
      if (trackedRecreation.current === prev.task_id && latestReport.task_id !== prev.task_id) return prev;
      if (latestReport.task_id && latestReport.task_id !== prev.task_id) return latestReport;
      const titles = (report) => [report.draft, ...(report.variants || []).map((item) => item.draft),
        ...(report.episodes || []).map((item) => item.draft)]
        .map((item) => [item?.titles, item?.cover_subtitles]);
      if (JSON.stringify(titles(latestReport)) !== JSON.stringify(titles(prev))) return latestReport;
      return prev;
    });
    if (latestReport.task_id) {
      setTaskId((prev) => prev || latestReport.task_id);
    }
  }, [latestReport, busy]);

  useEffect(() => () => {
    controller.current?.abort();
    coverController.current?.abort();
    voiceController.current?.abort();
    trackedRecreation.current = '';
    lastCheckpoint.current = '';
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
  }, []);

  const { draft: rawDraft, draft_review: rawDraftReview, source_review: sourceReview, outline, analysis } = outcome || {};
  const bookProfiles = [sourceReview, analysis, outline].map((item) => item?.detected_profile).filter(Boolean);
  const detectedBookName = project.book_name?.trim() || bookProfiles.find((item) => item.book_name)?.book_name || '';
  const matchingBooks = bookProfiles.filter((item) =>
    String(item.book_name || '').replace(/[《》]/g, '').trim() === detectedBookName.replace(/[《》]/g, '').trim()
  );
  const relatedBooks = new Map();
  for (const profile of bookProfiles) {
    for (const book of [profile, ...(profile.related_books || [])]) {
      if (book.book_name && !relatedBooks.get(book.book_name)) relatedBooks.set(book.book_name, book.author || '');
    }
  }
  const detectedBookAuthor = project.book_author || brief.author || matchingBooks.find((item) => item.author)?.author
    || relatedBooks.get(detectedBookName) || '';
  const detectedSellingPoints = matchingBooks.find((item) => item.selling_points)?.selling_points || '';
  const otherBooks = [...relatedBooks].filter(([name]) => name !== detectedBookName);
  const variantsList = Array.isArray(outcome?.variants) ? outcome.variants : [];
  const episodesList = Array.isArray(outcome?.episodes) ? outcome.episodes : [];
  const activeVariant = mode === 'variants' && variantsList.length ? (variantsList[variantIndex] || variantsList[0]) : null;
  const activeEpisode = mode === 'series' && episodesList.length ? (episodesList[episodeIndex] || episodesList[0]) : null;
  const savedTitleMatchIdx = savedVersion?.cover_main_title
    ? (rawDraft?.titles || []).indexOf(savedVersion.cover_main_title)
    : -1;
  const savedHasCustomTitle = Boolean(savedVersion?.cover_main_title && savedTitleMatchIdx < 0);
  const savedDraft = savedVersion ? {
    ...rawDraft,
    hooks: rawDraft?.hooks || [],
    paragraphs: rawDraft?.paragraphs || [],
    titles: savedHasCustomTitle
      ? [savedVersion.cover_main_title, ...(rawDraft?.titles || [])]
      : (rawDraft?.titles || []),
    cover_subtitles: savedHasCustomTitle
      ? [savedVersion.cover_sub_title || '', ...(rawDraft?.cover_subtitles || [])]
      : (rawDraft?.cover_subtitles || []),
  } : null;
  const draft = savedSimple ? savedDraft : activeVariant?.draft || activeEpisode?.draft || rawDraft;
  const shownCoverIndex = savedSimple ? (savedTitleMatchIdx >= 0 ? savedTitleMatchIdx : 0) : coverIndex;
  const draftReview = activeVariant?.draft_review || activeEpisode?.draft_review || rawDraftReview;
  const reviewed = Boolean(draftReview && !draftReview.blocked);

  useEffect(() => {
    if (!draft || savedSimple) return;
    const selectedMain = draft.titles?.[coverIndex] || '';
    const selectedSub = draft.cover_subtitles?.[coverIndex] || '';
    const selectedVisual = draft.cover_scene || '';
    onCoverSelectionChange?.({
      cover_main_title: selectedMain,
      cover_sub_title: selectedSub,
      cover_visual_prompt: selectedVisual,
    });
  }, [coverIndex, draft, onCoverSelectionChange, savedSimple]);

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

  async function changeContentGoal(contentGoal) {
    if (disabled || busy || savingGoal) return;
    setSavingGoal(true);
    try {
      const saved = await saveProject({ book_recreation_brief: { ...workingBrief, content_goal: contentGoal } }, true);
      if (saved) updateBrief({ content_goal: contentGoal });
    } finally {
      setSavingGoal(false);
    }
  }

  function goTo(index) {
    if (displayedVersion) return;
    setView(index);
    if (index !== view) requestAnimationFrame(() => heading.current?.focus());
  }

  async function run(step, regenerate = false, editedDraft = null, quickTune = '', extraPayload = {}) {
    if (displayedVersion) return false;
    setBusy(true);
    setBackgroundRecreation(true);
    setError('');
    const isTargetedPatch = extraPayload?.patch_mode === 'targeted_fixes' && Boolean(outcome?.draft);
    const isQuickTuneWithDraft = Boolean(quickTune && outcome?.draft);
    if (isTargetedPatch) {
      setStage('正在局部修订所选体检项（本地优先 + 托底模型补丁）…');
      setTaskProgress({ phase: 'patch_draft', percent: 45 });
    } else if (isQuickTuneWithDraft) {
      setStage('正在按意见微调正文…');
      setTaskProgress({ phase: 'write_draft', percent: 45 });
    } else if (step === 'complete_product') {
      setStage('正在补写带货结尾…');
      setTaskProgress({ phase: 'write_draft', percent: 45 });
    } else if (step === 'write_draft' || extraPayload.reuse_outline) {
      setStage('正在改写正文…');
      setTaskProgress({ phase: 'write_draft', percent: 45 });
    } else if (step === 'analyze' || step === 'outline') {
      setStage(step === 'analyze' ? '正在拆解原稿…' : '正在设计提纲…');
      setTaskProgress({ phase: step, percent: 20 });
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
    submittingRecreation.current = true;
    let submitted = false;
    try {
      const saved = await saveProject({ book_recreation_brief: brief }, true);
      if (!saved) throw new Error('请先保存项目');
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
      submitted = true;
      onTaskSubmitted?.(submission.task_id);
      notify?.('二创任务已提交到后台，可切换页面', 'info');
      if (abort.signal.aborted) return true;
      trackedRecreation.current = submission.task_id;
      setTaskId(submission.task_id);
      if (!quickTune && !extraPayload.reuse_outline && (step === 'auto' || step === 'all')) setOutcome(null);
      const completed = await pollTask(
        submission.task_id,
        showTaskProgress,
        { ...WAIT_OPTIONS, signal: abort.signal },
      );
      const report = receive(completed);
      if (quickTune || step === 'draft_review' || step === 'complete_product') {
        setHookIndex(hookIndex);
        if (!editedDraft) setCoverIndex(coverIndex);
      }
      if (step === 'draft_review') {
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
      if (!abort.signal.aborted && (quickTune || extraPayload.reuse_outline)) {
        setTaskId(taskId);
        setOutcome(outcome);
      }
      if (!abort.signal.aborted) setError(err.message || '图书二创失败');
      else if (!submitted && err.name !== 'AbortError') notify?.(err.message || '二创任务提交失败', 'error');
      return false;
    } finally {
      submittingRecreation.current = false;
      if (!abort.signal.aborted) {
        setBusy(false);
        setBackgroundRecreation(false);
      }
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
    const abort = new AbortController();
    coverController.current?.abort();
    coverController.current = abort;
    try {
      const payload = {
        task_id: taskId || outcome?.task_id || '',
        text,
        previous_titles: draft?.titles || [],
        append: true,
        background: true,
        ...(mode === 'variants' && variantsList.length ? { variant_index: variantIndex } : {}),
        ...(mode === 'series' && episodesList.length ? { episode_index: episodeIndex } : {}),
      };
      const job = await api.post(`/api/projects/${project.id}/copy/regenerate-cover-titles`, payload);
      onTaskSubmitted?.(job.task_id);
      if (abort.signal.aborted) return;
      const { result: res } = await pollTask(job.task_id, null, { ...WAIT_OPTIONS, signal: abort.signal });
      const nextTitles = Array.isArray(res?.titles) ? res.titles : [];
      const nextSubtitles = Array.isArray(res?.cover_subtitles) ? res.cover_subtitles : [];
      if (!nextTitles.length) throw new Error('未返回有效封面标题');
      const mergeTitleList = (prevDraft) => {
        if (Array.isArray(res?.merged_titles) && res.merged_titles.length) {
          return {
            titles: res.merged_titles,
            cover_subtitles: Array.isArray(res.merged_cover_subtitles) ? res.merged_cover_subtitles : nextSubtitles,
          };
        }
        const curTitles = [...(prevDraft?.titles || [])];
        const curSubs = [...(prevDraft?.cover_subtitles || [])];
        while (curSubs.length < curTitles.length) curSubs.push('');
        const seen = new Set(curTitles.map((item) => String(item || '').trim()).filter(Boolean));
        nextTitles.forEach((t, i) => {
          const clean = String(t || '').trim();
          if (clean && !seen.has(clean)) {
            seen.add(clean);
            curTitles.push(t);
            curSubs.push(nextSubtitles[i] || '');
          }
        });
        return { titles: curTitles, cover_subtitles: curSubs };
      };
      const prevCount = draft?.titles?.length || 0;
      setOutcome((prev) => {
        if (!prev) return prev;
        if (mode === 'variants' && Array.isArray(prev.variants) && prev.variants[variantIndex]) {
          const nextVariants = prev.variants.map((item, idx) => (
            idx === variantIndex
              ? { ...item, draft: { ...item.draft, ...mergeTitleList(item.draft) } }
              : item
          ));
          return { ...prev, variants: nextVariants };
        }
        if (mode === 'series' && Array.isArray(prev.episodes) && prev.episodes[episodeIndex]) {
          const nextEpisodes = prev.episodes.map((item, idx) => (
            idx === episodeIndex
              ? { ...item, draft: { ...item.draft, ...mergeTitleList(item.draft) } }
              : item
          ));
          return { ...prev, episodes: nextEpisodes };
        }
        if (prev.draft) {
          return { ...prev, draft: { ...prev.draft, ...mergeTitleList(prev.draft) } };
        }
        return prev;
      });
      if (!prevCount) setCoverIndex(0);
      await refreshProject?.();
      notify?.(`已新增 ${nextTitles.length} 组封面标题`, 'success');
    } catch (err) {
      if (!abort.signal.aborted) setError(err.message || '重新生成封面标题失败');
    } finally {
      if (!abort.signal.aborted) setRegeneratingTitles(false);
    }
  }

  async function regenerateVoiceScript() {
    const text = (candidateText || draft?.paragraphs?.join('\n\n') || '').trim();
    if (!text) {
      setError('请先生成成稿正文后再生成配音版');
      return;
    }
    setRegeneratingVoiceScript(true);
    setError('');
    const abort = new AbortController();
    voiceController.current?.abort();
    voiceController.current = abort;
    try {
      const payload = {
        task_id: taskId || outcome?.task_id || '',
        hook_index: hookIndex,
        text,
        instruction: voiceInstruction.trim(),
        voice_notes: draft?.voice_notes || [],
        background: true,
        ...(mode === 'variants' && variantsList.length ? { variant_index: variantIndex } : {}),
        ...(mode === 'series' && episodesList.length ? { episode_index: episodeIndex } : {}),
      };
      const job = await api.post(`/api/projects/${project.id}/copy/regenerate-voice-script`, payload);
      onTaskSubmitted?.(job.task_id);
      if (abort.signal.aborted) return;
      const { result: res } = await pollTask(job.task_id, null, { ...WAIT_OPTIONS, signal: abort.signal });
      const nextVoiceScript = String(res?.voice_script || '').trim();
      const nextNotes = Array.isArray(res?.notes) ? res.notes : [];
      const nextHookIdx = typeof res?.hook_index === 'number' ? res.hook_index : hookIndex;
      const nextSourceHash = String(res?.source_hash || '');
      if (!nextVoiceScript) throw new Error('未返回有效配音版文本');
      setOutcome((prev) => {
        if (!prev) return prev;
        const voicePatch = {
          voice_script: nextVoiceScript,
          voice_script_notes: nextNotes,
          voice_script_hook_index: nextHookIdx,
          ...(nextSourceHash ? { voice_script_source_hash: nextSourceHash } : {}),
        };
        if (mode === 'variants' && Array.isArray(prev.variants) && prev.variants[variantIndex]) {
          const nextVariants = prev.variants.map((item, idx) => (
            idx === variantIndex
              ? { ...item, draft: { ...item.draft, ...voicePatch } }
              : item
          ));
          return { ...prev, variants: nextVariants };
        }
        if (mode === 'series' && Array.isArray(prev.episodes) && prev.episodes[episodeIndex]) {
          const nextEpisodes = prev.episodes.map((item, idx) => (
            idx === episodeIndex
              ? { ...item, draft: { ...item.draft, ...voicePatch } }
              : item
          ));
          return { ...prev, episodes: nextEpisodes };
        }
        if (prev.draft) {
          return { ...prev, draft: { ...prev.draft, ...voicePatch } };
        }
        return prev;
      });
      await refreshProject?.();
      notify?.('配音版已生成（托底模型）', 'success');
    } catch (err) {
      if (!abort.signal.aborted) setError(err.message || '重新生成配音版失败');
    } finally {
      if (!abort.signal.aborted) setRegeneratingVoiceScript(false);
    }
  }

  async function applyCandidateToWorkingDraft({ forceAdopt = false } = {}) {
    if (off || editor) {
      notify?.(editor ? '请先完成候选正文的编辑' : '请等当前二创任务结束后再操作', 'info');
      return null;
    }
    const hasDraft = Boolean(draft?.hooks?.length);
    if (!hasDraft) {
      const rawText = String(project.draft_text || source || '').trim();
      if (!rawText) {
        setError('请先填写或生成文案内容');
        return null;
      }
      setBusy(true);
      setError('');
      try {
        const saved = await saveProject(
          project.draft_text?.trim() ? null : { working_text: rawText },
          true,
        );
        if (!saved) throw new Error('请先保存项目');
        return {
          project: saved,
          coverMainTitle: saved.intake_info?.cover_main_title || '',
          coverSubTitle: saved.intake_info?.cover_sub_title || '',
          coverVisualPrompt: saved.intake_info?.cover_visual_prompt || draft?.cover_scene || '',
          versionName: (saved.title || '二创版本').trim().slice(0, 24),
        };
      } catch (err) {
        setError(err.message || '保存失败');
        return null;
      } finally {
        setBusy(false);
      }
    }

    setBusy(true);
    setError('');
    try {
      const saved = await saveProject(null, true);
      if (!saved) throw new Error('请先保存项目');
      let draftProject = saved;
      const selectedMainTitle = draft?.titles?.[coverIndex] || '';
      const selectedSubTitle = draft?.cover_subtitles?.[coverIndex] || '';
      const selectedVisualPrompt = draft?.cover_scene || '';
      const sameSelection = adoptedSelection && saved.working_text === candidateText;
      const coverChanged = Boolean(
        (selectedMainTitle && selectedMainTitle !== (saved.intake_info?.cover_main_title || ''))
        || (selectedSubTitle && selectedSubTitle !== (saved.intake_info?.cover_sub_title || ''))
        || (selectedVisualPrompt && selectedVisualPrompt !== (saved.intake_info?.cover_visual_prompt || ''))
      );
      const descriptionChanged = Boolean(
        draft?.video_description && draft.video_description !== saved.video_description
      );
      const draftTags = Array.isArray(draft?.video_tags) ? draft.video_tags : [];
      const savedTags = Array.isArray(saved.video_tags) ? saved.video_tags : [];
      const tagsChanged = draftTags.length > 0 && JSON.stringify(draftTags) !== JSON.stringify(savedTags);
      const bookMissing = (detectedBookName && !saved.book_name) || (detectedBookAuthor && !saved.book_author);
      const voiceScriptChanged = activeVoiceScript !== String(saved.voice_script || '').trim();
      if (!sameSelection || saved.working_text !== candidateText || coverChanged || descriptionChanged || tagsChanged || bookMissing || voiceScriptChanged) {
        const result = await api.post(`/api/projects/${saved.id}/copy/apply`, {
          task_id: outcome?.task_id || taskId || '',
          hook_index: hookIndex,
          ...(mode === 'variants' && variantsList.length ? { variant_index: variantIndex } : {}),
          ...(mode === 'series' && episodesList.length ? { episode_index: episodeIndex } : {}),
          cover_main_title: selectedMainTitle,
          cover_sub_title: selectedSubTitle,
          voice_script: activeVoiceScript,
          ...(selectedVisualPrompt ? { cover_visual_prompt: selectedVisualPrompt } : {}),
          ...(forceAdopt ? { force_adopt: true } : {}),
          updated: saved.updated,
        });
        draftProject = result.project;
        if (draftProject?.working_text !== candidateText) {
          throw new Error('保存的工作稿与正文预览不一致，请刷新后核对稿件');
        }
        await refreshProject?.();
        setApplied(true);
        onAdopted?.();
      }
      return {
        project: draftProject,
        coverMainTitle: selectedMainTitle,
        coverSubTitle: selectedSubTitle,
        coverVisualPrompt: selectedVisualPrompt || draftProject?.intake_info?.cover_visual_prompt || '',
        versionName: selectedMainTitle ? selectedMainTitle.trim().slice(0, 24) : '二创版本',
      };
    } catch (err) {
      setError(err.message || '采用候选失败');
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function adopt(returnToProject = false) {
    if (off || editor) {
      if (returnToProject) notify?.(editor ? '请先完成候选正文的编辑' : '请等当前二创任务结束后再采用', 'info');
      return;
    }
    const hasDraft = Boolean(draft?.hooks?.length);
    const bypassedReview = reviewDecision === 'ignored' || reviewDecision === 'confirmed';
    let forceAdopt = Boolean(configStale) || bypassedReview || !draftReview;
    if (hasDraft) {
      if (!draftReview && !bypassedReview) {
        if (!await confirm('当前正文尚未复查，仍要采用并替换工作稿吗？')) return;
      } else if (draftReview?.blocked && !bypassedReview) {
        if (!await confirm('当前合规与节奏体检仍有提醒项，确认你已核实并仍要采用这份文案吗？')) return;
        forceAdopt = true;
      } else if (!returnToProject && project.draft_text?.trim() && project.draft_text !== candidateText && !bypassedReview
        && !await confirm('用这份候选替换当前工作稿？')) return;
    }
    const appliedResult = await applyCandidateToWorkingDraft({ forceAdopt });
    if (!appliedResult) return;
    if (returnToProject && onReturnDraft) {
      await onReturnDraft(appliedResult.project, {
        skipSave: true,
        coverMainTitle: appliedResult.coverMainTitle,
        coverSubTitle: appliedResult.coverSubTitle,
        coverVisualPrompt: appliedResult.coverVisualPrompt,
        versionName: appliedResult.versionName,
      });
    } else if (!returnToProject) {
      notify?.(hasDraft ? '已采用到工作稿' : '已保存到工作稿', 'success');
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

  const serverSteps = backgroundRecreation ? {} : (serverProgress || project.progress)?.steps || {};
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

  const source = savedSimple
    ? (outcome?.reference_text || savedVersion?.original_text || '')
    : sourceMode === 'original' ? project.source_text : project.draft_text;
  const candidateText = savedSimple ? (savedVersion?.working_text || '') : draft ? [draft.hooks?.[hookIndex], ...(draft.paragraphs || [])].filter(Boolean).join('\n\n') : '';
  const reviewLinks = useMemo(() => linkReviewParagraphs(splitShots(candidateText), draftReview?.findings || []),
    [candidateText, draftReview]);
  const linkedSelection = reviewSelection?.links === reviewLinks ? reviewSelection : null;
  const reviewNavigation = {
    links: reviewLinks,
    findingIds: linkedSelection?.findingIds,
    scrollRequest: linkedSelection?.from === 'paragraph' && linkedSelection.findingIds.length ? linkedSelection : null,
    onSelectFinding(id) {
      const paragraphIndices = reviewLinks.byFinding.get(id);
      if (!paragraphIndices?.length) return;
      setReviewSelection({ links: reviewLinks, from: 'finding', paragraphIndices, findingIds: [id] });
    },
  };
  const paragraphNavigation = draftReview && {
    paragraphIndices: linkedSelection?.paragraphIndices,
    quoteRanges: linkedSelection?.from === 'finding' ? reviewLinks.quoteRangesByFinding.get(linkedSelection.findingIds[0]) : null,
    scrollRequest: linkedSelection?.from === 'finding' ? linkedSelection : null,
    onSelectParagraph(index) {
      const findingIds = reviewLinks.byParagraph.get(index) || [];
      setReviewSelection({ links: reviewLinks, from: 'paragraph', paragraphIndices: [index], findingIds });
      if (findingIds.length && reviewFilter === 'questions') setReviewFilter('all');
    },
  };
  const unmatchedParagraph = linkedSelection?.from === 'paragraph' && !linkedSelection.findingIds.length
    ? linkedSelection.paragraphIndices[0] + 1 : null;
  const visibleCandidateText = editor
    ? [editor.hooks?.[hookIndex], editor.body].filter(Boolean).join('\n\n')
    : candidateText;
  const voiceScriptMatchesCurrent = Boolean(
    !editor
    && draft?.voice_script
    && (draft.voice_script_hook_index === undefined ? hookIndex === 0 : draft.voice_script_hook_index === hookIndex)
  );
  const activeVoiceScript = voiceScriptMatchesCurrent ? String(draft.voice_script || '').trim() : '';
  useImperativeHandle(returnDraftRef, () => () => adopt(true));
  useImperativeHandle(syncDraftRef, () => () => applyCandidateToWorkingDraft({ forceAdopt: true }));
  const length = countChars(visibleCandidateText);
  const copiedCharacterCount = Array.from(visibleCandidateText).length;
  useEffect(() => {
    if (!displayedVersion) onVisibleCandidateChange?.(project.id, visibleCandidateText, activeVoiceScript);
  }, [displayedVersion, onVisibleCandidateChange, project.id, visibleCandidateText, activeVoiceScript]);
  const referenceText = outcome?.reference_text ?? source;
  const sourceLength = countChars(referenceText);
  const adoptedSelection = applied && project.rewrite_report?.hook_index === hookIndex;

  const corrections = outcome?.corrections || sourceReview?.corrections || [];
  const conflicts = outcome?.conflicts || sourceReview?.conflicts || [];

  const activeTextForMetrics = displayedVersion
    ? (editingVersion ? versionDraft?.working_text : displayedVersion.detail?.working_text)
    : visibleCandidateText;
  const metrics = useMemo(() => {
    const local = computeMechanicalMetrics(activeTextForMetrics, outcome?.long_paragraphs);
    const srv = outcome?.metrics;
    if (!srv || displayedVersion) return local;
    return {
      ...local,
      longCount: srv.voice_and_rhythm_hints?.long_paragraphs?.length ?? local.longCount,
      aiCliches: srv.voice_and_rhythm_hints?.ai_cliche_hits || [],
      polyphones: srv.voice_and_rhythm_hints?.polyphone_hits || [],
    };
  }, [outcome?.metrics, outcome?.long_paragraphs, activeTextForMetrics, displayedVersion]);

  const trafficLight = useMemo(() => {
    if (!draftReview) {
      return { level: 'idle', label: '待复查', tone: 'border-slate-200 bg-slate-50 text-slate-800', dot: 'bg-slate-400' };
    }
    if (!savedSimple && reviewDecision === 'confirmed') {
      return { level: 'green', label: '已一键确认', tone: 'border-emerald-200 bg-emerald-50 text-emerald-900', dot: 'bg-emerald-500' };
    }
    if (!savedSimple && reviewDecision === 'ignored') {
      return { level: 'green', label: '已一键忽略提醒', tone: 'border-slate-200 bg-slate-50 text-slate-800', dot: 'bg-slate-400' };
    }
    if (draftReview?.blocked || outcome?.compliance?.level === 'red') {
      return { level: 'red', label: '有风险待改', tone: 'border-rose-200 bg-rose-50 text-rose-900', dot: 'bg-rose-500' };
    }
    if (draftReview?.findings?.length || draftReview?.questions?.length || metrics.longCount > 0 || outcome?.compliance?.level === 'yellow') {
      return { level: 'yellow', label: '有提醒可微调', tone: 'border-amber-200 bg-amber-50 text-amber-900', dot: 'bg-amber-500' };
    }
    return { level: 'green', label: '合规通过', tone: 'border-emerald-200 bg-emerald-50 text-emerald-900', dot: 'bg-emerald-500' };
  }, [draftReview, outcome?.compliance, metrics.longCount, reviewDecision, savedSimple]);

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
    const {
      body,
      voice_script: _vs,
      voice_script_notes: _vsn,
      voice_script_hook_index: _vshi,
      voice_script_source_hash: _vssh,
      ...fields
    } = editor;
    run('draft_review', false, { ...fields, paragraphs: body.split(/\r?\n/).map((text) => text.trim()).filter(Boolean) });
  }

  const renderResultWorkspace = () => (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-12 items-start">
        {/* Left Column: 3 Hooks + Body Preview + Quick Tune */}
        <div className="space-y-3 xl:col-span-7">
          {(!expertMode || Boolean(draft?.hooks?.length)) && (
            <fieldset className="rounded-xl border border-slate-200 p-2.5 space-y-1.5" disabled={off}>
              <div className="flex items-center justify-between">
                <legend className="text-xs font-semibold text-slate-900">{savedSimple ? "已保存的开头" : "选一个开头（3 选 1）"}</legend>
              </div>
              <div className="grid gap-2 md:grid-cols-3">
                {!(draft?.hooks?.length) && <p className="text-xs text-slate-500">暂无备选开头。</p>}
                {draft?.hooks?.map((hook, index) => {
                  const active = savedSimple ? candidateText.trimStart().startsWith(hook.trim()) : hookIndex === index;
                  const hookLabel = draft.hook_labels?.[index] || `开头 ${index + 1}`;
                  return (
                    <label
                      key={index}
                      className={`flex cursor-pointer flex-col justify-between gap-1 rounded-xl border p-2 transition ${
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
                      <p className="text-xs leading-snug text-slate-800 line-clamp-2">{hook}</p>
                    </label>
                  );
                })}
              </div>
            </fieldset>
          )}

          {savedSimple && editingVersion ? (
            <label className="block space-y-2 rounded-xl border border-indigo-200 bg-white p-3">
              <span className="text-sm font-semibold text-slate-900">编辑此版本正文</span>
              <textarea className="wb-input min-h-[280px] w-full text-base leading-relaxed" disabled={savingVersion}
                value={versionDraft?.working_text || ''} onChange={(event) => onVersionDraftChange?.({ ...versionDraft, working_text: event.target.value })} />
            </label>
          ) : !savedSimple && editor ? (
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
          ) : <ShotTextBox
            text={candidateText}
            largeText={largeText}
            onToggleLarge={() => setLargeText((v) => !v)}
            navigation={paragraphNavigation}
          />}

          {!savedSimple && !editor && mode === 'recreate' && (
            <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-3 space-y-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs font-semibold text-slate-700">一键微调：</span>
                {QUICK_TUNES.filter((item) => !item.commerce || brief.content_goal !== 'pure_content').map((item) => (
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
                {!draftReview && (
                  <button type="button" className="wb-btn-secondary text-xs" disabled={off}
                    onClick={() => run('draft_review', true)}>复查当前稿</button>
                )}
              </form>
            </div>
          )}

          {!savedSimple && !editor && draft && (
            <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-3 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold text-slate-700">
                  配音版文本
                  <span className="ml-1.5 font-normal text-slate-500">托底模型转换（自动处理“2→两”与易错读词）</span>
                </span>
                <button
                  type="button"
                  onClick={() => copyWorkbenchText(
                    activeVoiceScript || toTtsHomophoneText(candidateText),
                    notify,
                    activeVoiceScript ? '已复制配音版文本' : '已复制安全配音稿（已处理口语数字）',
                  )}
                  className="wb-btn-secondary min-h-[28px] py-0.5 px-2.5 text-[11px]"
                >
                  {activeVoiceScript ? '复制配音版' : '复制安全配音'}
                </button>
              </div>
              <form
                className="flex flex-wrap gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (off || regeneratingVoiceScript) return;
                  regenerateVoiceScript();
                }}
              >
                <input
                  type="text"
                  className="wb-input min-h-[38px] flex-1 min-w-[200px] text-xs"
                  placeholder="可选：说明配音调整要求，如：把2张改成两张、某句加停顿、修正多音字"
                  value={voiceInstruction}
                  maxLength={500}
                  disabled={off || regeneratingVoiceScript}
                  onChange={(e) => setVoiceInstruction(e.target.value)}
                />
                <button
                  type="submit"
                  disabled={off || regeneratingVoiceScript}
                  className="wb-btn-secondary min-h-[38px] px-3.5 text-xs whitespace-nowrap"
                >
                  {regeneratingVoiceScript ? '生成中…' : '重新生成配音版'}
                </button>
              </form>
              {draft.voice_script && !voiceScriptMatchesCurrent && (
                <p className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">
                  当前已切换开头，下方配音版对应其他开头，复制或进入制作时将按当前正文处理（可点上方「重新生成配音版」更新）。
                </p>
              )}
              {draft.voice_script && (
                <div className="space-y-1.5 pt-1">
                  {Boolean(draft.voice_script_notes?.length) && (
                    <p className="text-[11px] text-teal-800">
                      本次处理：{draft.voice_script_notes.join('；')}
                    </p>
                  )}
                  <div className="max-h-56 overflow-y-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-white p-2.5 text-xs leading-relaxed text-slate-800">
                    {draft.voice_script}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Right Column: Sticky Action Bar + Cover Titles + Compliance Review + Product Bridge */}
        <div className="space-y-3 xl:col-span-5">
          <div className="sticky top-0 z-10 flex flex-wrap items-center justify-end gap-2 rounded-xl border border-slate-200 bg-white/95 px-3 py-2 shadow-xs backdrop-blur-xs">
            {savedSimple ? (
              <button type="button" className="wb-btn-primary min-h-[34px] text-xs" disabled={!savedVersion || savingVersion}
                onClick={onUseSavedVersion}>查看并使用</button>
            ) : onReturnDraft ? (
              <>
                {draft ? (
                  <button type="button" className="wb-btn-secondary min-h-[34px] text-xs"
                    disabled={off || Boolean(editor)} onClick={() => adopt(false)}>存工作稿</button>
                ) : null}
                <button type="button" className="wb-btn-primary min-h-[34px] text-xs font-semibold"
                  disabled={off || Boolean(editor) || !(draft || source?.trim() || project.draft_text?.trim())} onClick={() => adopt(true)}>
                  进制作 →
                </button>
              </>
            ) : (
              <button
                type="button"
                className="wb-btn-primary min-h-[34px] text-xs"
                disabled={off || !draft || Boolean(editor)}
                onClick={() => adopt(false)}
              >
                存工作稿
              </button>
            )}
          </div>
          {(!expertMode || Boolean(draft?.titles?.length)) && (
            <section aria-label="封面大字与小字" className="rounded-xl border border-slate-200 p-3.5 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <h4 className="text-xs font-semibold text-slate-900 whitespace-nowrap">
                  封面标题
                  <span className="ml-1 font-normal text-slate-500">
                    {savedSimple ? '版本记录' : (draft?.titles?.length > 3 ? `选 1 组 · 共 ${draft.titles.length} 组` : '选 1 组')}
                  </span>
                </h4>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    disabled={off || regeneratingTitles || Boolean(remoteCoverTitles)}
                    className="rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-indigo-700 disabled:opacity-50 whitespace-nowrap shrink-0"
                    onClick={regenerateCoverTitles}
                  >
                    {regeneratingTitles || remoteCoverTitles ? '生成中…' : '再来 3 组'}
                  </button>
                  <button
                    type="button"
                    title="复制选中标题"
                    disabled={!draft?.titles?.length}
                    className="wb-btn-secondary py-1 px-2.5 text-[11px] whitespace-nowrap shrink-0"
                    onClick={() => copyWorkbenchText(
                      [draft?.titles?.[shownCoverIndex], draft?.cover_subtitles?.[shownCoverIndex]].filter(Boolean).join('\n'),
                      notify,
                    )}
                  >
                    复制
                  </button>
                </div>
              </div>
              {savedSimple && editingVersion && (
                <div className="grid gap-2">
                  <label className="text-xs text-slate-700">
                    封面大字
                    <input className="wb-input mt-1 w-full" maxLength={32} disabled={savingVersion}
                      value={versionDraft?.cover_main_title || ''}
                      onChange={(event) => onVersionDraftChange?.({ ...versionDraft, cover_main_title: event.target.value })} />
                  </label>
                  <label className="text-xs text-slate-700">
                    封面小字
                    <input className="wb-input mt-1 w-full" maxLength={40} disabled={savingVersion}
                      value={versionDraft?.cover_sub_title || ''}
                      onChange={(event) => onVersionDraftChange?.({ ...versionDraft, cover_sub_title: event.target.value })} />
                  </label>
                </div>
              )}
              <div className="max-h-[175px] overflow-y-auto pr-1 space-y-1">
                {!draft?.titles?.length && <p className="text-xs text-slate-500">暂无封面标题。</p>}
                {draft?.titles?.map((title, index) => {
                  const subtitle = draft.cover_subtitles?.[index] || '';
                  const active = shownCoverIndex === index;
                  return (
                    <label
                      key={index}
                      className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-1.5 transition ${
                        active ? 'border-indigo-500 bg-indigo-50/70' : 'border-slate-200 hover:border-slate-300'
                      }`}
                    >
                      <input
                        type="radio"
                        name="book-recreation-cover"
                        disabled={off}
                        checked={active}
                        onChange={() => {
                          setCoverIndex(index);
                          updateProject({
                            intake_info: {
                              ...(project.intake_info || {}),
                              cover_main_title: title || '',
                              cover_sub_title: subtitle || '',
                            },
                          });
                        }}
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
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                {!savedSimple && draftReview && (
                  reviewDecision ? (
                    <button
                      type="button"
                      onClick={handleResetReviewDecision}
                      className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      恢复提醒
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={handleIgnoreAllReview}
                        className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        一键忽略
                      </button>
                      <button
                        type="button"
                        onClick={handleConfirmAllReview}
                        className="rounded border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
                      >
                        一键确认
                      </button>
                    </>
                  )
                )}
                <span>{metrics.chars} 字</span>
                <span>约 {metrics.estSeconds} 秒</span>
                <span>均句 {metrics.avgSentence} 字</span>
                <span>{metrics.shotCount} 段</span>
                {metrics.longCount > 0 && <span className="font-semibold text-amber-800">{metrics.longCount} 段偏长</span>}
              </div>
            </div>
            {!savedSimple && pendingFixes.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-2 text-xs">
                <div className="space-y-0.5">
                  <div className="font-semibold text-indigo-900">
                    待修改队列：已选 {pendingFixes.length} 项
                  </div>
                  <div className="text-[11px] text-indigo-700">
                    只修改选中的问题，保留其他内容。修改后可按需复查全文。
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
            {unmatchedParagraph ? <p role="status" className="text-xs">第 {unmatchedParagraph} 段没有可定位的体检记录。</p> : null}
            <div data-review-scroll className="max-h-[480px] overflow-y-auto pr-1 space-y-2">
              {draftReview && ((draftReview.findings?.length || 0) + (draftReview.questions?.length || 0)) > 2 && (
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  {[
                    ['all', `全部 (${(draftReview.findings?.length || 0) + (draftReview.questions?.length || 0)})`],
                    ['findings', `需修改 (${draftReview.findings?.length || 0})`],
                    ['questions', `待核实 (${draftReview.questions?.length || 0})`],
                  ].map(([k, lbl]) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setReviewFilter(k)}
                      className={`rounded-md border px-2 py-0.5 font-medium transition ${
                        reviewFilter === k
                          ? 'border-indigo-500 bg-indigo-50 text-indigo-800'
                          : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                      }`}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              )}
              {draftReview && (
                <ReviewDetails
                  review={draftReview}
                  pendingFixes={savedSimple ? [] : pendingFixes}
                  onToggleQueueFix={savedSimple ? undefined : toggleQueueFix}
                  acked={savedSimple ? {} : ackedFindings}
                  onToggleAck={savedSimple ? undefined : toggleFindingAck}
                  onAckAll={savedSimple ? undefined : ackAllQuestions}
                  onQueueAll={savedSimple ? undefined : queueAllQuestions}
                  filterMode={reviewFilter}
                  navigation={reviewNavigation}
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

      {/* Metrics Footer */}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <span className="mr-auto text-xs text-slate-600">
          原稿 {sourceLength} 有效字 · 成稿 {length} 有效字（复制 {copiedCharacterCount} 字符，含标点和换行）
          {sourceLength > 0 && length !== sourceLength && `（${length > sourceLength ? '+' : '−'}${Math.round(Math.abs(length - sourceLength) * 100 / sourceLength)}%）`}
        </span>
      </div>
    </div>
  );

  return (
    <section className="wb-card overflow-hidden text-sm text-slate-700" aria-label="图书二创工作区">
      {!project.id?.startsWith('copy-') && project.cost && (
        <div className="border-b border-slate-200 px-3.5 py-2">
          <RecreationCosts cost={project.cost} source={outcome?.source_signature} />
        </div>
      )}
      {backgroundRecreation || regeneratingTitles || remoteCoverTitles ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-indigo-100 bg-indigo-50 px-3 py-2 text-xs text-indigo-900">
          <span>{backgroundRecreation ? '二创任务' : '封面标题任务'}{activeTask || remoteCoverTitles ? '已提交后台，可切换页面' : '正在提交到后台'}</span>
          {onShowQueue ? (
            <button type="button" onClick={onShowQueue} className="wb-btn-secondary px-2 py-0.5 text-xs">查看队列</button>
          ) : null}
        </div>
      ) : null}
      {/* Compact Top Mode Bar with inline Book / Track / Target / Model */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <h3 ref={heading} tabIndex={-1} className="text-sm font-bold text-slate-900 shrink-0">
            {displayedVersion
              ? `${expertMode ? "专业分步版" : "小白一键版"} · V${displayedVersion.summary.number} ${displayedVersion.summary.name}`
              : expertMode
                ? `专业分步版 · ${mode === 'check' ? '合规检查' : EXPERT_STEPS[view]}`
                : '小白一键版'}
          </h3>
          {!onHeaderTipChange && !displayedVersion && configStale && outcome && !busy && (
            <span
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-900 shrink-0"
              title="资料已更新：可点击重生成刷新成稿，或直接采用当前成稿"
            >
              <span>资料已更新</span>
              <button
                type="button"
                disabled={off}
                onClick={() => run(expertMode ? 'source_review' : 'auto', true)}
                className="rounded bg-indigo-600 px-1.5 py-0.5 text-[10px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                重生成
              </button>
              <button
                type="button"
                aria-label="忽略提醒"
                onClick={() => setConfigStale(false)}
                className="text-indigo-500 hover:text-indigo-800"
              >
                ×
              </button>
            </span>
          )}
          {displayedVersion && displayedVersion.detail && (
            <span className="text-xs text-slate-500 shrink-0">
            · {countChars(activeTextForMetrics)} 有效字（复制 {Array.from(activeTextForMetrics || '').length} 字符）
            </span>
          )}
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <div className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5" role="group" aria-label="创作目标">
              {[
                ['', '带货'],
                ['pure_content', '纯内容'],
              ].map(([val, lbl]) => {
                const activeGoal = (workingBrief.content_goal ?? brief.content_goal ?? '') === val;
                return (
                  <button
                    key={val || 'commerce'}
                    type="button"
                    disabled={disabled || busy || savingGoal}
                    aria-pressed={activeGoal}
                    title={savedSimple ? '设置下一次改写使用的创作目标' : undefined}
                    onClick={() => changeContentGoal(val)}
                    className={`rounded-md px-2 py-0.5 text-[11px] font-semibold transition ${
                      activeGoal ? 'bg-teal-600 text-white' : 'text-slate-600 hover:bg-slate-100'
                    }`}
                  >
                    {lbl}
                  </button>
                );
              })}
            </div>
              <input
                aria-label="书名"
                className="wb-input h-[30px] w-28 sm:w-32 py-0.5 px-2 text-xs"
                disabled={off}
                placeholder="书名（选填）"
                value={savedSimple ? savedVersion?.book_name || '' : project.book_name || ''}
                onChange={(e) => editProject({ book_name: e.target.value })}
              />
            <label className="inline-flex items-center gap-1">
              <span className="text-[11px] text-slate-500 shrink-0">赛道</span>
              <select
                aria-label="内容赛道"
                className="wb-select h-[30px] w-28 py-0.5 px-2 text-xs"
                disabled={off}
                value={brief.track || 'auto'}
                onChange={(e) => updateBrief({ track: e.target.value })}
              >
                {TRACK_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </label>
            <label className="inline-flex items-center gap-1">
              <span className="text-[11px] text-slate-500 shrink-0">时长</span>
              <select
                aria-label="目标时长"
                className="wb-select h-[30px] w-32 py-0.5 px-2 text-xs"
                disabled={off}
                value={brief.target || ''}
                onChange={(e) => updateBrief({ target: e.target.value })}
              >
                {MERGED_DURATION_OPTIONS.map(([val, label]) => (
                  <option key={val || 'none'} value={val}>{label}</option>
                ))}
                {brief.target && !MERGED_DURATION_OPTIONS.some(([v]) => v === brief.target) && (
                  <option value={brief.target}>{brief.target}</option>
                )}
              </select>
            </label>
            <label className="inline-flex items-center gap-1">
              <span className="text-[11px] text-slate-500 shrink-0">受众</span>
              <select
                aria-label="目标受众"
                className="wb-select h-[30px] w-24 py-0.5 px-1.5 text-xs"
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
            </label>
            <label className="inline-flex items-center gap-1">
              <span className="text-[11px] text-slate-500 shrink-0">模型</span>
              <select
                aria-label="文案模型"
                className="wb-select h-[30px] w-36 py-0.5 px-2 text-xs"
                disabled={off}
                value={project.llm_models?.copy || ''}
                onChange={(e) => {
                  setError('');
                  updateProject({ llm_models: { ...project.llm_models, copy: e.target.value } });
                }}
              >
                <option value="">跟随默认</option>
                {llmModels.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
              </select>
            </label>
          </div>
        </div>
        <div className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5 shadow-xs" role="tablist" aria-label="工作模式切换">
          <button
            type="button"
            role="tab"
            aria-selected={!expertMode}
            onClick={() => {
              setExpertMode(false);
            }}
            className={`min-h-[30px] rounded-md px-2.5 py-1 text-xs font-semibold transition ${
              !expertMode
                ? 'bg-emerald-600 text-white shadow-xs'
                : 'text-slate-700 hover:bg-slate-100'
            }`}
          >
            小白一键版
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={expertMode}
            onClick={() => {
              setExpertMode(true);
            }}
            className={`min-h-[30px] rounded-md px-2.5 py-1 text-xs font-semibold transition ${
              expertMode
                ? 'bg-indigo-600 text-white shadow-xs'
                : 'text-slate-700 hover:bg-slate-100'
            }`}
          >
            分步版
          </button>
        </div>
        {!displayedVersion && draft && (
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              disabled={off}
              onClick={editCandidate}
              className="wb-btn-secondary min-h-[30px] py-1 px-2.5 text-xs"
            >
              修改候选
            </button>
          </div>
        )}
        {savedSimple && savedVersion && (
          <div className="flex flex-wrap items-center gap-1.5">
            <button type="button" className="wb-btn-secondary py-1 text-xs" disabled={!activeTextForMetrics?.trim()}
              onClick={() => copyWorkbenchText(toTtsHomophoneText(activeTextForMetrics), notify, '已复制安全配音稿')}>复制配音</button>
            <button type="button" className="wb-btn-primary py-1 text-xs" disabled={savingVersion || editingVersion}
              onClick={onUseSavedVersion}>查看并使用</button>
          </div>
        )}
      </div>

      {!displayedVersion && bookProfiles.length > 0 && (detectedBookName || otherBooks.length > 0) && (
        <section aria-label="原稿识别书目" className="space-y-1 border-b border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs">
          <h3 className="font-semibold text-slate-800">原稿识别书目</h3>
          {detectedBookName && (
            <p className="text-slate-700">《{detectedBookName}》{detectedBookAuthor ? ` · ${detectedBookAuthor}` : ''}</p>
          )}
          {detectedSellingPoints && <p className="whitespace-pre-wrap break-words text-slate-700">{detectedSellingPoints}</p>}
          {otherBooks.length > 0 && (
            <p className="break-words text-slate-600">
              相关书目 {otherBooks.map(([name, author]) => `《${name}》${author ? ` · ${author}` : ''}`).join('、')}
            </p>
          )}
        </section>
      )}
      {(() => {
        const publication = displayedVersion ? displayedVersion.detail : draft;
        const hasSourceVideo = Boolean(project.source_video?.description || project.source_video?.tags?.length);
        const hasPublication = Boolean(publication?.video_description || publication?.video_tags?.length);
        if (!hasSourceVideo && !hasPublication) return null;
        const pubTags = (publication?.video_tags || []).map((tag) => `#${tag}`).join(' ');
        const srcTags = (project.source_video?.tags || []).map((tag) => `#${tag}`).join(' ');
        const quickCopyText = hasPublication
          ? [publication?.video_description, pubTags].filter(Boolean).join('\n\n')
          : [project.source_video?.description, srcTags].filter(Boolean).join('\n\n');
        return (
          <details className="group border-b border-slate-200 bg-slate-50/50 px-3.5 py-2 text-xs">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-2 font-semibold text-slate-700 select-none">
              <span className="inline-flex items-center gap-1.5">
                <span className="text-[10px] text-slate-500 transition-transform group-open:rotate-90">▶</span>
                <span>简介与话题</span>
                <span className="font-normal text-slate-500">
                  {hasPublication && hasSourceVideo ? '（含发布简介与原视频参考）' : hasPublication ? '（发布简介）' : '（原视频参考）'}
                </span>
              </span>
              <button
                type="button"
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  copyWorkbenchText(quickCopyText, notify, '简介和话题已复制');
                }}
                title="复制简介和话题"
                className="wb-btn-secondary min-h-[26px] px-2.5 py-0.5 text-[11px] font-medium"
              >
                复制简介
              </button>
            </summary>
            <div className="mt-2.5 space-y-2.5 border-t border-slate-200/70 pt-2.5">
              {hasPublication && (
                <div className="space-y-1 rounded-lg bg-emerald-50/40 p-2.5">
                  <div className="font-semibold text-slate-800">发布简介</div>
                  {publication.video_description && (
                    <p className="whitespace-pre-wrap break-words text-slate-700">{publication.video_description}</p>
                  )}
                  {pubTags && <p className="break-words text-indigo-700">{pubTags}</p>}
                </div>
              )}
              {hasSourceVideo && (
                <div className="space-y-1 rounded-lg bg-white p-2.5 border border-slate-200/80">
                  <div className="font-semibold text-slate-700">原视频简介与话题</div>
                  {project.source_video?.description && (
                    <p className="max-h-36 overflow-y-auto whitespace-pre-wrap break-words text-slate-600">{project.source_video.description}</p>
                  )}
                  {srcTags && <p className="break-words text-indigo-700">{srcTags}</p>}
                </div>
              )}
            </div>
          </details>
        );
      })()}

      {/* Expert 6-Step Nav (compact single-row rail) */}
      {expertMode && mode === 'recreate' && !displayedVersion && (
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
      {!expertMode && (
        <div
          role={(busy && !savedSimple) ? 'status' : undefined}
          aria-label="二创执行进度"
          className={`border-b px-3.5 py-2 space-y-1.5 ${
            busy ? 'border-emerald-200 bg-emerald-50/80' : 'border-slate-200 bg-slate-50/60'
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="grid flex-1 min-w-[320px] grid-cols-4 gap-1.5">
              {SIMPLE_PROGRESS_STEPS.map((label, idx) => {
                const activeIdx = mapSimpleStepIndex(taskProgress.phase, taskProgress.percent);
                const hasOutcomeDone = Boolean(
                  (idx === 0 && sourceReview)
                  || (idx === 1 && (outline || (analysis && (mode !== 'recreate' || !backgroundRecreation))))
                  || (idx === 2 && draft)
                  || (idx === 3 && draftReview),
                );
                const isBlockedStep = (!busy || savedSimple) && idx === 3 && Boolean(draftReview?.blocked);
                const isRunningCurrent = busy && !savedSimple && idx === activeIdx;
                const isInspecting = inspectStep === idx;
                const opensOutline = idx === 1 && Boolean(outline);
                return (
                  <button
                    key={label}
                    type="button"
                    onClick={() => {
                      if (opensOutline) {
                        setInspectStep(null);
                        openOutline();
                      } else {
                        setInspectStep((cur) => (cur === idx ? null : idx));
                      }
                    }}
                    aria-haspopup={opensOutline ? 'dialog' : undefined}
                    title={opensOutline ? '查看完整提纲' : savedSimple ? '查看本步已保存结果' : '点击查看本步已保存结果或单独重跑'}
                    className={`flex items-center justify-center gap-1 rounded-md border px-2 py-1 text-[11px] font-semibold transition cursor-pointer ${
                      isRunningCurrent
                        ? 'border-emerald-600 bg-emerald-600 text-white shadow-xs'
                          : isBlockedStep
                            ? 'border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100/70'
                            : hasOutcomeDone
                              ? 'border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100/70'
                              : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
                    } ${isInspecting ? 'ring-2 ring-indigo-500 ring-offset-1' : ''}`}
                  >
                    <span>
                      {(hasOutcomeDone && !isBlockedStep) ? '✓' : `${idx + 1}.`}
                    </span>
                    <span className="truncate">{label}</span>
                  </button>
                );
              })}
            </div>
            <div className="flex items-center gap-2 text-xs font-semibold shrink-0">
              {(busy && !savedSimple) ? (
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
                <span className="text-slate-500">{draft ? '正文已生成 · 待复查' : '共 4 步 · 一键自动执行'}</span>
              )}
            </div>
          </div>
          {(busy && !savedSimple) && (
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-emerald-200/70">
              <div
                className="h-full rounded-full bg-emerald-600 transition-all duration-300"
                style={{ width: `${Math.max(5, Math.min(100, Math.round(taskProgress.percent || 0)))}%` }}
              />
            </div>
          )}
          {outline && (
            <dialog
              ref={outlineDialogRef}
              aria-label="拆解提纲"
              className="fixed left-1/2 top-1/2 m-0 h-fit max-h-[85dvh] w-[calc(100%-2rem)] max-w-3xl -translate-x-1/2 -translate-y-1/2 overflow-hidden rounded-xl bg-white p-0 text-slate-900 shadow-xl backdrop:bg-slate-950/45"
            >
              <div className="flex max-h-[85dvh] flex-col">
                <h2 className="shrink-0 border-b border-slate-200 px-5 py-4 text-base font-bold sm:px-7">拆解提纲</h2>
                <div data-outline-scroll className="min-h-0 space-y-5 overflow-y-auto overscroll-contain px-5 py-5 text-sm leading-7 sm:px-7">
                  {outline.angle && (
                    <section>
                      <h3 className="mb-1 font-semibold">新切口</h3>
                      <p className="whitespace-pre-wrap break-words text-slate-700">{outline.angle}</p>
                    </section>
                  )}
                  {outline.beats?.length > 0 && (
                    <section>
                      <h3 className="mb-1 font-semibold">段落安排 <span className="ml-2 text-xs font-normal text-slate-600">共 {outline.beats.length} 段</span></h3>
                      <ol className="divide-y divide-slate-200">
                        {outline.beats.map((beat, index) => (
                          <li key={index} className="grid grid-cols-[3ch_minmax(0,1fr)] gap-2 py-2.5">
                            <span className="font-semibold tabular-nums text-indigo-700">{index + 1}.</span>
                            <span className="whitespace-pre-wrap break-words text-slate-700">{beat}</span>
                          </li>
                        ))}
                      </ol>
                    </section>
                  )}
                  {outline.closing && (
                    <section>
                      <h3 className="mb-1 font-semibold">收尾承接</h3>
                      <p className="whitespace-pre-wrap break-words text-slate-700">{outline.closing}</p>
                    </section>
                  )}
                </div>
                <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-slate-200 px-5 py-3 sm:px-7">
                  <button
                    type="button"
                    disabled={off || !sourceReview}
                    title={!sourceReview ? '请先完成第 1 步检查原稿' : undefined}
                    onClick={() => {
                      outlineDialogRef.current.close();
                      run('outline', true);
                    }}
                    className="wb-btn-secondary"
                  >
                    重新设计提纲
                  </button>
                  <button type="button" autoFocus className="wb-btn-primary" onClick={() => outlineDialogRef.current.close()}>
                    关闭
                  </button>
                </div>
              </div>
            </dialog>
          )}
          {inspectStep !== null && (
            <div className="rounded-lg border border-indigo-200 bg-white p-3 text-xs space-y-2 shadow-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-bold text-slate-900">
                  第 {inspectStep + 1} 步：{SIMPLE_PROGRESS_STEPS[inspectStep]}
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
                      {sourceReview ? '重新检查原稿' : '检查原稿'}
                    </button>
                  </div>
                </div>
              )}
              {inspectStep === 1 && (
                <div className="space-y-2">
                  {analysis && !outline ? (
                    <p className="text-slate-700">已完成爆款拆解：{analysis.summary}</p>
                  ) : !outline && (
                    <p className="text-slate-500">尚未生成提纲。</p>
                  )}
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={!outline && (off || !sourceReview)}
                      title={!outline && !sourceReview ? '请先完成第 1 步检查原稿' : undefined}
                      onClick={() => {
                        if (outline) openOutline();
                        else run('outline');
                      }}
                      className="wb-btn-secondary py-1 px-2.5 text-[11px]"
                    >
                      {outline ? '查看提纲' : '生成提纲'}
                    </button>
                  </div>
                </div>
              )}
              {inspectStep === 2 && (
                <div className="space-y-2">
                  {draft ? (
                    <p className="text-slate-700">
                      已生成成稿（共 {metrics.chars} 字，{draft.hooks?.length || 0} 个备选开头，{draft.paragraphs?.length || 0} 段正文），可查看下方正文预览。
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
                      {draft ? '重新改写正文' : '生成正文'}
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
                      {draftReview ? '重新复查成稿' : '复查成稿'}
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
        {displayedVersion && expertMode && (
          <div className="space-y-3">
            {displayedVersion.detail?.review_stale && (
              <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
                正文已修改，现有复查结果对应修改前的正文。
              </p>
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
                <SavedRecreationWorkspace key={displayedVersion.summary.id} version={displayedVersion.detail}
                  expertMode={expertMode} largeText={largeText} onToggleLarge={() => setLargeText((value) => !value)}
                  onUse={onUseSavedVersion} saving={savingVersion} />
              )
            ) : displayedVersion.error ? (
              <p role="alert" className="text-rose-800">{displayedVersion.error}</p>
            ) : (
              <p role="status">正在读取所选版本…</p>
            )}
          </div>
        )}

        {/* SIMPLE 3-STEP MODE (Widescreen Left-Right Split) */}
        {!expertMode && (
          <div aria-label="小白一键版工作区" className="grid gap-6 xl:grid-cols-12 items-start">
            {savedSimple && !savedVersion && <p className="xl:col-span-12 text-sm text-slate-600" role={displayedVersion.error ? 'alert' : 'status'}>{displayedVersion.error || '正在读取所选版本…'}</p>}
            {savedVersion?.review_stale && <p className="xl:col-span-12 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">正文已修改，复查结果对应修改前的正文。</p>}
            {/* Left Column: Step 1 Source + Book/Track + Optional Details */}
            <fieldset disabled={savedSimple} className="min-w-0 space-y-4 xl:col-span-5">
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label htmlFor="simple-source-text" className="text-base font-bold text-slate-900">
                    ① 粘贴参考原稿
                  </label>
                  {!savedSimple && project.draft_text?.trim() && (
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
                  className="wb-input min-h-[260px] lg:min-h-[300px] w-full text-[15px] leading-relaxed"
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
                  纯内容稿无需填写购买入口。检查原稿后可查看识别出的书名、作者和书籍看点。
                </div>
              ) : (
              <div className="rounded-xl border border-slate-200 bg-slate-50/40 p-2.5 space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold text-slate-800">补充卖点与购买入口</span>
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
                        className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                      >
                        从原稿识别：{needBook ? `《${detected.book}》` : ''}{needAuthor ? ` · ${detected.author}` : ''} · 一键填入
                      </button>
                    );
                  })()}
                </div>

                {/* 1. 购买入口优先（单行紧凑） */}
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] font-semibold text-slate-700 shrink-0">购买入口：</span>
                  {PURCHASE_ENTRY_PRESETS.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      disabled={off}
                      onClick={() => updateBrief({ purchase_entry: preset })}
                      className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold transition ${
                        brief.purchase_entry === preset
                          ? 'border-indigo-500 bg-indigo-50 text-indigo-800'
                          : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                      }`}
                    >
                      {preset}
                    </button>
                  ))}
                  <input
                    className="wb-input h-[28px] flex-1 min-w-[130px] py-0.5 text-xs"
                    maxLength={500}
                    disabled={off}
                    placeholder="选左侧或自填（选橱窗自动提炼卖点）"
                    value={brief.purchase_entry || ''}
                    onChange={(e) => updateBrief({ purchase_entry: e.target.value })}
                  />
                </div>

                {/* 2. 核心卖点（单行紧凑） */}
                <label className="flex items-center gap-1.5">
                  <span className="text-[11px] font-semibold text-slate-700 shrink-0">核心卖点：</span>
                  <input
                    className="wb-input h-[28px] flex-1 py-0.5 text-xs"
                    maxLength={1200}
                    disabled={off}
                    placeholder="留空自动从原文提炼真实卖点"
                    value={brief.selling_points || ''}
                    onChange={(e) => updateBrief({ selling_points: e.target.value })}
                  />
                </label>

                {/* 3. 作者与商品版本 */}
                <div className="grid gap-1.5 sm:grid-cols-2">
                  {BRIEF_EXTRA_FIELDS.map(([key, label, limit]) => (
                    <label key={key} className="flex items-center gap-1.5">
                      <span className="text-[11px] text-slate-600 shrink-0">{label}</span>
                      <input
                        className="wb-input h-[28px] min-w-0 flex-1 py-0.5 text-xs"
                        disabled={off}
                        value={brief[key] || ''}
                        maxLength={limit}
                        onChange={(e) => updateBrief({ [key]: e.target.value })}
                      />
                    </label>
                  ))}
                </div>

                {mode === 'recreate' && outcome?.mode === mode && draft && !outcome.product_complete && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs">
                    <span className="text-amber-900">补齐书名、核心卖点和购买入口后，可补写结尾并复查</span>
                    <button
                      type="button"
                      disabled={off || !project.book_name?.trim() || !brief.selling_points?.trim() || !brief.purchase_entry?.trim()}
                      onClick={() => run('complete_product')}
                      className="wb-btn-secondary py-1 px-2.5 text-xs"
                    >
                      保存并补齐带货
                    </button>
                  </div>
                )}
              </div>
              )}

              {/* Step 2: Compact 4-column mode pills + top-right CTA */}
              <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/40 p-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-bold text-slate-900">② 选择怎么处理</span>
                    <button
                      type="button"
                      onClick={() => setShowMoreModes((v) => !v)}
                      className="text-[11px] font-semibold text-indigo-700 hover:underline"
                    >
                      {showMoreModes ? '收起进阶 ▴' : '更多玩法 ▾'}
                    </button>
                  </div>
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
                    className="inline-flex min-h-[32px] shrink-0 items-center justify-center rounded-lg bg-emerald-600 px-3 py-1 text-xs font-bold text-white shadow-xs transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {busy
                      ? `${stage || '生成中…'} (${Math.round(taskProgress.percent || 0)}%)`
                      : (mode === 'recreate' && outcome?.draft ? '换新提纲重写' : (MODE_CTA_LABEL[mode] || '一键改写爆款'))}
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  {PRIMARY_MODES.map((m) => (
                    <button
                      key={m.value}
                      type="button"
                      title={m.desc}
                      disabled={off}
                      onClick={() => { setMode(m.value); markFieldChanged(); }}
                      className={`rounded-lg border px-2 py-1.5 text-left transition ${
                        mode === m.value
                          ? 'border-emerald-500 bg-emerald-50/70 ring-1 ring-emerald-500 text-emerald-900'
                          : 'border-slate-200 bg-white text-slate-800 hover:border-slate-300'
                      }`}
                    >
                      <div className="text-xs font-bold truncate">{m.title}</div>
                      <div className="mt-0.5 text-[10px] text-slate-500 truncate">{m.desc}</div>
                    </button>
                  ))}
                </div>

                {(showMoreModes || MORE_MODES.some((m) => m.value === mode)) && (
                  <div className="grid grid-cols-2 gap-1.5 rounded-lg border border-slate-200 bg-white p-1.5">
                    {MORE_MODES.map((m) => (
                      <button
                        key={m.value}
                        type="button"
                        title={m.desc}
                        disabled={off}
                        onClick={() => { setMode(m.value); markFieldChanged(); }}
                        className={`rounded-lg border px-2 py-1 text-left transition ${
                          mode === m.value
                            ? 'border-indigo-500 bg-indigo-50/80 ring-1 ring-indigo-500 text-indigo-900'
                            : 'border-slate-200 bg-white text-slate-800 hover:border-slate-300'
                        }`}
                      >
                        <div className="text-xs font-bold truncate">{m.title}</div>
                        <div className="mt-0.5 text-[10px] text-slate-500 truncate">{m.desc}</div>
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
                  <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs">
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
                  <div className="grid gap-2.5 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 sm:grid-cols-2">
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
                          className="wb-input min-h-[36px] w-full text-xs"
                          disabled={off}
                          placeholder={ph}
                          value={publishData[k] || ''}
                          onChange={(e) => setPublishData((prev) => ({ ...prev, [k]: e.target.value }))}
                        />
                      </label>
                    ))}
                  </div>
                )}

                {/* Opening like/save hook toggle (1A) */}
                {['recreate', 'variants', 'series', 'self_retest', 'transfer'].includes(mode) && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs">
                    <label className="inline-flex items-center gap-2 cursor-pointer font-medium text-slate-700">
                      <input
                        type="checkbox"
                        checked={(brief.opening_like_hook || 'on') !== 'off'}
                        disabled={off}
                        onChange={(e) => updateBrief({ opening_like_hook: e.target.checked ? 'on' : 'off' })}
                        className="rounded border-slate-300 text-emerald-600"
                      />
                      <span>开头融入点赞/收藏软引导</span>
                    </label>
                    <span className="text-[11px] text-slate-500">结尾自动带评论与入口钩子</span>
                  </div>
                )}

                {sourceReview?.hook_suggestions && (sourceReview.hook_suggestions.opening_like_hook || sourceReview.hook_suggestions.closing_hook) && (() => {
                  const entryStr = String(brief.purchase_entry || '').trim();
                  const isShowcase = entryStr.includes('橱窗') && !/(?:左下角|小黄车|购物车)/.test(entryStr);
                  const hookHasLeftBottom = /(?:左下角|小黄车)/.test(sourceReview.hook_suggestions.closing_hook || '');
                  return (
                  <div className="rounded-lg border border-indigo-200/80 bg-indigo-50/50 px-3 py-2 text-[11px] text-indigo-950 space-y-1">
                    <div className="font-semibold text-indigo-900">原文检查推荐互动钩子（生成时自动带入）</div>
                    {sourceReview.hook_suggestions.opening_like_hook && (
                      <div><span className="font-medium text-indigo-700">开头收藏引导：</span>{sourceReview.hook_suggestions.opening_like_hook}</div>
                    )}
                    {sourceReview.hook_suggestions.closing_hook && (
                      <div>
                        <span className="font-medium text-indigo-700">结尾评论/入口：</span>
                        {sourceReview.hook_suggestions.closing_hook}
                        {isShowcase && hookHasLeftBottom ? (
                          <div className="mt-1 rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-medium text-amber-800">
                            当前已选「主页橱窗」入口，生成正文或重新检查时将自动改用主页橱窗引导（不再使用左下角话术）
                          </div>
                        ) : null}
                      </div>
                    )}
                  </div>
                  );
                })()}

                {/* Step 3: Post-generation secondary actions */}
                {mode === 'recreate' && outcome && (
                  <div className="flex flex-wrap items-center gap-2 pt-0.5 text-xs">
                    {outcome.outline && (
                      <button
                        type="button"
                        disabled={off}
                        onClick={() => run('auto', true, null, '', { reuse_outline: true })}
                        className="wb-btn-secondary flex-1 min-w-[88px] py-1 text-xs"
                      >
                        仅重写正文
                      </button>
                    )}
                    {outcome.draft && (
                      <button
                        type="button"
                        disabled={off}
                        onClick={() => run('draft_review', true)}
                        className="wb-btn-secondary flex-1 min-w-[88px] py-1 text-xs"
                      >
                        仅复查体检
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={off || !source?.trim()}
                      onClick={() => run('source_review', true)}
                      className="wb-btn-secondary flex-1 min-w-[84px] py-1 text-xs"
                    >
                      重查原稿
                    </button>
                  </div>
                )}
              </div>
            </fieldset>

            {/* Right Column: Results & Direct Adopt Workspace */}
            <div className="space-y-5 xl:col-span-7">
            {!savedSimple && !draft && !(mode === 'check' && sourceReview) && !(mode === 'diagnose' && analysis) && !(mode === 'iterate' && outcome?.iteration_diagnosis) && (
              <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50/60 p-8 text-center">
                <p className="text-sm font-semibold text-slate-700">右侧将实时展示二创结果、开头选择、封面标题与合规体检</p>
                <p className="text-xs text-slate-500">在左侧粘贴原稿并选择处理方式后点击生成；如果你当前原稿或工作稿已可直接用，也可跳过二创直接保存并进入视频制作。</p>
                {Boolean(source?.trim() || project.draft_text?.trim()) && onReturnDraft && (
                  <button
                    type="button"
                    disabled={off}
                    onClick={() => adopt(true)}
                    className="wb-btn-primary min-h-[40px] px-4 text-xs font-semibold"
                  >
                    直接采用进制作 →
                  </button>
                )}
              </div>
            )}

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
                    onClick={() => { run('auto', true, null, '', { mode: 'recreate' }); }}
                    className="wb-btn-primary min-h-[38px] text-xs"
                  >
                    用此拆解改写 →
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
                        run('auto', true, null, '', { mode: 'recreate', rewrite_advice: tune });
                      }}
                      className="wb-btn-primary min-h-[38px] text-xs"
                    >
                      按建议改写下一版 →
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
            {['recreate', 'variants', 'series', 'self_retest', 'transfer'].includes(mode) && renderResultWorkspace()}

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
                        纯内容稿无需填写购买入口。检查原稿后可查看识别出的书名、作者和书籍看点。
                      </div>
                    ) : (
                    <div className="shrink-0 rounded-xl border border-slate-200 bg-slate-50/50 p-2.5 space-y-1.5">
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
                              className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                            >
                              识别填入：{needBook ? `《${detected.book}》` : ''}{needAuthor ? ` · ${detected.author}` : ''}
                            </button>
                          );
                        })()}
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-slate-600 shrink-0">入口：</span>
                        {PURCHASE_ENTRY_PRESETS.map((preset) => (
                          <button
                            key={preset}
                            type="button"
                            disabled={off}
                            onClick={() => updateBrief({ purchase_entry: preset })}
                            className={`rounded-md border px-2 py-0.5 text-[11px] font-medium ${
                              brief.purchase_entry === preset
                                ? 'border-indigo-500 bg-indigo-50 text-indigo-800'
                                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                            }`}
                          >
                            {preset}
                          </button>
                        ))}
                        <input
                          className="wb-input h-[28px] flex-1 min-w-[130px] py-0.5 text-xs"
                          maxLength={500}
                          disabled={off}
                          placeholder="或输入购买入口"
                          value={brief.purchase_entry || ''}
                          onChange={(e) => updateBrief({ purchase_entry: e.target.value })}
                        />
                      </div>
                      <div className="grid gap-1.5 sm:grid-cols-2">
                        {BRIEF_EXTRA_FIELDS.map(([key, label, limit]) => (
                          <label key={key} className="flex items-center gap-1.5 text-xs">
                            <span className="text-[11px] text-slate-600 shrink-0">{label}</span>
                            <input
                              className="wb-input h-[28px] min-w-0 flex-1 py-0.5 text-xs"
                              disabled={off}
                              value={brief[key] || ''}
                              maxLength={limit}
                              onChange={(e) => updateBrief({ [key]: e.target.value })}
                            />
                          </label>
                        ))}
                      </div>
                      <div className="grid gap-1.5 sm:grid-cols-2">
                        <label className="flex items-center gap-1.5 text-xs">
                          <span className="text-[11px] text-slate-600 shrink-0">卖点</span>
                          <input
                            className="wb-input h-[28px] min-w-0 flex-1 py-0.5 text-xs"
                            maxLength={1200}
                            disabled={off}
                            placeholder="留空自动提炼"
                            value={brief.selling_points || ''}
                            onChange={(e) => updateBrief({ selling_points: e.target.value })}
                          />
                        </label>
                        <label className="flex items-center gap-1.5 text-xs">
                          <span className="text-[11px] text-slate-600 shrink-0">依据</span>
                          <input
                            className="wb-input h-[28px] min-w-0 flex-1 py-0.5 text-xs"
                            maxLength={1500}
                            disabled={off}
                            placeholder="出处或商品页依据（选填）"
                            value={brief.evidence || ''}
                            onChange={(e) => updateBrief({ evidence: e.target.value })}
                          />
                        </label>
                      </div>
                    </div>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap justify-end gap-2 border-t border-slate-100 pt-2.5">
                    {Boolean(source?.trim() || project.draft_text?.trim()) && onReturnDraft && (
                      <button
                        type="button"
                        className="wb-btn-secondary min-h-[38px] text-xs font-semibold mr-auto"
                        disabled={off}
                        onClick={() => adopt(true)}
                      >
                        采用进制作 →
                      </button>
                    )}
                    <button
                      type="button"
                      className={sourceReview && mode === 'recreate' ? 'wb-btn-secondary min-h-[38px] text-xs' : 'wb-btn-primary min-h-[38px] text-xs'}
                      disabled={off || !source?.trim()}
                      onClick={() => run('source_review', Boolean(sourceReview))}
                    >
                      {sourceReview ? '重新检查原稿' : '检查原稿'}
                    </button>
                    {sourceReview && mode === 'recreate' && (
                      <button type="button" className="wb-btn-primary min-h-[38px] text-xs" onClick={() => goTo(1)}>
                        下一步：拆解 →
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
                          {analysis ? '下一步：提纲 →' : '跳过，去提纲 →'}
                        </button>
                      )}
                      {!sourceReview && analysis && (
                        <button type="button" className="wb-btn-primary min-h-[38px] text-xs" onClick={() => goTo(0)}>
                          请先检查原稿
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
                          生成候选 →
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
                          下一步：复查 →
                        </button>
                      )}
                      {draft && onReturnDraft && (
                        <button type="button" className="wb-btn-secondary min-h-[38px] text-xs font-semibold" disabled={off} onClick={() => adopt(true)}>
                          采用进制作 →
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
                  <ShotTextBox fillHeight text={candidateText} largeText={largeText}
                    onToggleLarge={() => setLargeText((v) => !v)} navigation={paragraphNavigation} />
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
                          下一步：预览 →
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
                      {draft && onReturnDraft && (
                        <button type="button" className="wb-btn-secondary min-h-[38px] text-xs font-semibold" disabled={off} onClick={() => adopt(true)}>
                          采用进制作 →
                        </button>
                      )}
                    </div>
                  </div>
                </div>
                <div className="xl:col-span-6 flex flex-col xl:h-[calc(100vh-245px)] xl:min-h-[480px] xl:max-h-[700px]">
                  {draftReview ? (
                    <div className={`flex-1 min-h-0 flex flex-col rounded-xl border p-3.5 gap-2.5 ${trafficLight.tone}`}>
                      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 text-xs font-semibold">
                        <span>{reviewed ? '复查已完成' : '待修订的问题'}</span>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {reviewDecision ? (
                            <button
                              type="button"
                              onClick={handleResetReviewDecision}
                              className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                            >
                              恢复提醒
                            </button>
                          ) : (
                            <>
                              <button
                                type="button"
                                onClick={handleIgnoreAllReview}
                                className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                              >
                                一键忽略
                              </button>
                              <button
                                type="button"
                                onClick={handleConfirmAllReview}
                                className="rounded border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
                              >
                                一键确认
                              </button>
                            </>
                          )}
                          <span>{metrics.chars} 字 · 约 {metrics.estSeconds} 秒</span>
                        </div>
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
                      {unmatchedParagraph ? <p role="status" className="text-xs">第 {unmatchedParagraph} 段没有可定位的体检记录。</p> : null}
                      <div data-review-scroll className="flex-1 min-h-0 overflow-y-auto pr-1 space-y-2">
                        {((draftReview.findings?.length || 0) + (draftReview.questions?.length || 0)) > 2 && (
                          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                            {[
                              ['all', `全部 (${(draftReview.findings?.length || 0) + (draftReview.questions?.length || 0)})`],
                              ['findings', `需修改 (${draftReview.findings?.length || 0})`],
                              ['questions', `待核实 (${draftReview.questions?.length || 0})`],
                            ].map(([k, lbl]) => (
                              <button
                                key={k}
                                type="button"
                                onClick={() => setReviewFilter(k)}
                                className={`rounded-md border px-2 py-0.5 font-medium transition ${
                                  reviewFilter === k
                                    ? 'border-indigo-500 bg-indigo-50 text-indigo-800'
                                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                                }`}
                              >
                                {lbl}
                              </button>
                            ))}
                          </div>
                        )}
                        <ReviewDetails
                          review={draftReview}
                          pendingFixes={pendingFixes}
                          onToggleQueueFix={toggleQueueFix}
                          acked={ackedFindings}
                          onToggleAck={toggleFindingAck}
                          onAckAll={ackAllQuestions}
                          onQueueAll={queueAllQuestions}
                          filterMode={reviewFilter}
                          navigation={reviewNavigation}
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
                    ← 返回复查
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
