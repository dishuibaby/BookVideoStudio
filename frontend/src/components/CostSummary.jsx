const currency = new Intl.NumberFormat('zh-CN', {
  style: 'currency', currency: 'CNY', minimumFractionDigits: 2, maximumFractionDigits: 6,
});

export function CostValue({ cost, empty = '无记录' }) {
  if (!cost) return null;
  const amount = Number(cost.total);
  const value = amount > 0 && amount < 0.000001 ? '<¥0.000001' : currency.format(amount);
  const labels = [
    cost.count ? value : '',
    cost.pending ? `${cost.pending} 笔待核算` : '',
    cost.historical ? `${cost.historical} 笔历史费用未核算` : '',
  ].filter(Boolean);
  return <span className="tabular-nums">{labels.length ? labels.join(' · ') : empty}</span>;
}

export function RecreationCosts({ cost, source, isDocument }) {
  if (!cost) return null;
  const sourceCost = !isDocument && source ? cost.recreation_sources?.[source] : null;
  const transcription = sourceCost ? cost.source_transcription?.[source] : cost.transcription;
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
      <span>基础二创 <CostValue cost={sourceCost || cost.recreation} /></span>
      <span>转写 <CostValue cost={transcription} /></span>
    </div>
  );
}

export function ProjectCosts({ cost }) {
  if (!cost) return null;
  return (
    <details className="wb-card px-3.5 py-2 text-xs text-slate-700">
      <summary className="cursor-pointer font-semibold">项目成本 <CostValue cost={cost} /></summary>
      <dl className="mt-2 flex flex-wrap gap-x-5 gap-y-1">
        {[['image', '生图'], ['llm', 'LLM'], ['tts', '配音'], ['asr', '转写']].map(([kind, label]) => (
          <div key={kind} className="flex items-baseline gap-1">
            <dt>{label}</dt><dd>{cost.by_kind?.[kind] ? <CostValue cost={cost.by_kind[kind]} /> : '无记录'}</dd>
          </div>
        ))}
        {cost.related && <div className="flex items-baseline gap-1"><dt>关联稿件费用</dt><dd><CostValue cost={cost.related} /></dd></div>}
      </dl>
    </details>
  );
}
