import { useEffect, useState } from 'react';
import { api } from '../api';
import { modelsWithCapability } from '../providerModels';
import { FALLBACK_BAILIAN_ASR_MODELS } from '../asrModels';

export const COST_KINDS = { llm: '文本（LLM）', image: '生图', tts: '配音', asr: '转写' };
export const COST_UNITS = {
  llm: [['million_tokens', '每百万 Token']],
  image: [['image', '每张']],
  tts: [['thousand_characters', '每千字符'], ['minute', '每分钟']],
  asr: [['minute', '每分钟']],
};
const KINDS = COST_KINDS;
const UNITS = COST_UNITS;
const choiceKey = (provider, model) => JSON.stringify([provider, model]);

function modelChoices(providers, doubaoResource) {
  const choices = { llm: [], image: [], tts: [], asr: [] };
  for (const provider of providers) {
    for (const kind of ['llm', 'image', 'tts']) {
      const names = new Set([
        ...modelsWithCapability(provider, kind),
        ...(kind === 'llm' ? modelsWithCapability(provider, 'vision') : []),
      ]);
      for (const model of names) {
        choices[kind].push({ provider: provider.id, model, label: `${provider.name} / ${model}` });
      }
    }
    if (provider.provider === 'stepfun' && choices.tts.some((item) => item.provider === provider.id)) {
      const model = provider.asr_model || 'stepaudio-2.5-asr';
      choices.asr.push({ provider: provider.id, model, label: `${provider.name} / ${model}` });
    }
  }
  if (doubaoResource) {
    choices.asr.unshift({ provider: 'doubao-asr', model: doubaoResource, label: `豆包 / ${doubaoResource}` });
  }
  for (const item of FALLBACK_BAILIAN_ASR_MODELS) {
    choices.asr.push({ provider: 'bailian-asr', model: item.value, label: `阿里云百炼 / ${item.value}` });
  }
  return choices;
}

const amountInput = {
  type: 'text',
  inputMode: 'decimal',
  required: true,
  maxLength: 30,
  className: 'wb-input min-w-0 w-full py-1 text-xs',
};

export default function ModelCostSettings({ providers, doubaoResource, notify }) {
  const [expanded, setExpanded] = useState(false);
  const [config, setConfig] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!expanded || config) return undefined;
    const controller = new AbortController();
    api.get('/api/settings/model-costs', { signal: controller.signal })
      .then((settings) => { if (!controller.signal.aborted) setConfig(settings); })
      .catch((err) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [expanded, config, retry]);

  const choices = modelChoices(providers, doubaoResource);
  const patch = (index, change) => setConfig((prev) => ({
    ...prev, prices: prev.prices.map((row, i) => i === index ? { ...row, ...change } : row),
  }));
  const addPrice = () => setConfig((prev) => ({
    ...prev, prices: [...prev.prices, {
      kind: 'llm', unit: UNITS.llm[0][0], provider: '', model: '', currency: 'CNY', input: '', output: '', price: '',
    }],
  }));
  const save = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError('');
    try {
      setConfig(await api.put('/api/settings/model-costs', config));
      notify?.('成本设置已保存', 'success');
    } catch (err) {
      setError(err.message || '保存成本设置失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <details className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5" onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary className="cursor-pointer text-sm font-semibold text-slate-800">成本设置</summary>
      {expanded && (config ? (
        <form className="mt-3 space-y-3" onSubmit={save}>
          <fieldset disabled={saving} className="space-y-2">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <label className="space-y-1 text-xs font-medium text-slate-700">
                <span>1 美元兑换人民币</span>
                <input {...amountInput} aria-label="美元兑人民币汇率" value={config.usd_to_cny}
                  onChange={(event) => setConfig({ ...config, usd_to_cny: event.target.value })} className="wb-input block w-28 py-1 text-xs" />
              </label>
              <button type="button" className="wb-btn-secondary py-1 text-xs" onClick={addPrice}>添加单价</button>
            </div>
            {config.prices.map((row, index) => {
              const models = choices[row.kind];
              const selected = row.provider ? choiceKey(row.provider, row.model) : '';
              const unitLabel = UNITS[row.kind].find(([key]) => key === row.unit)?.[1];
              return (
                <div key={index} className="grid grid-cols-2 items-end gap-2 rounded-lg border border-slate-200 bg-white p-2.5 md:grid-cols-[7rem_minmax(10rem,1fr)_5rem_8rem_9rem_auto]">
                  <label className="space-y-1 text-xs">
                    <span>类型</span>
                    <select className="wb-input block w-full py-1" value={row.kind} onChange={(event) => {
                      const kind = event.target.value;
                      patch(index, { kind, unit: UNITS[kind][0][0], model: '', provider: '' });
                    }}>
                      {Object.entries(KINDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                  </label>
                  <label className="space-y-1 text-xs">
                    <span>供应商 / 模型</span>
                    <select required className="wb-input block w-full py-1" value={selected} onChange={(event) => {
                      const [provider, model] = event.target.value ? JSON.parse(event.target.value) : ['', ''];
                      patch(index, { provider, model });
                    }}>
                      <option value="">请选择模型</option>
                      {selected && !models.some(({ provider, model }) => selected === choiceKey(provider, model))
                        && <option value={selected}>{row.provider} / {row.model}</option>}
                      {models.map(({ provider, model, label }) => (
                        <option key={choiceKey(provider, model)} value={choiceKey(provider, model)}>{label}</option>
                      ))}
                    </select>
                  </label>
                  <label className="space-y-1 text-xs">
                    <span>币种</span>
                    <select className="wb-input block w-full py-1" value={row.currency} onChange={(event) => patch(index, { currency: event.target.value })}>
                      <option value="CNY">人民币</option>
                      <option value="USD">美元</option>
                    </select>
                  </label>
                  <label className="space-y-1 text-xs">
                    <span>计费单位</span>
                    <select className="wb-input block w-full py-1" value={row.unit} onChange={(event) => patch(index, { unit: event.target.value })}>
                      {UNITS[row.kind].map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                  </label>
                  {row.kind === 'llm' ? (
                    <div className="grid grid-cols-2 gap-1.5 text-xs">
                      <label className="space-y-1"><span>输入单价</span><input {...amountInput} value={row.input ?? ''} onChange={(event) => patch(index, { input: event.target.value })} /></label>
                      <label className="space-y-1"><span>输出单价</span><input {...amountInput} value={row.output ?? ''} onChange={(event) => patch(index, { output: event.target.value })} /></label>
                    </div>
                  ) : (
                    <label className="space-y-1 text-xs">
                      <span>单价（{unitLabel}）</span>
                      <input {...amountInput} value={row.price ?? ''} onChange={(event) => patch(index, { price: event.target.value })} />
                    </label>
                  )}
                  <button type="button" className="wb-btn-secondary justify-self-end py-1 text-xs"
                    aria-label={`移除第 ${index + 1} 条单价`}
                    onClick={() => setConfig((prev) => ({ ...prev, prices: prev.prices.filter((_, i) => i !== index) }))}>移除</button>
                </div>
              );
            })}
          </fieldset>
          {error && <p role="alert" className="text-xs text-rose-700">{error}</p>}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-slate-500">价格和汇率用于新调用。零价可填 0，本地 Whisper 接口费为 ¥0。</p>
            <button type="submit" disabled={saving} className="wb-btn-primary py-1 text-xs">{saving ? '保存中…' : '保存成本设置'}</button>
          </div>
        </form>
      ) : (
        <div className="mt-2 text-xs text-slate-600" role="status">
          {error ? <>{error} <button type="button" className="underline" onClick={() => { setError(''); setRetry((value) => value + 1); }}>重试</button></> : '正在加载成本设置…'}
        </div>
      ))}
    </details>
  );
}
