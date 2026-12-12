import { useConfirm } from '../components/ConfirmDialog';
import React, { useEffect, useRef, useState } from 'react';
import {
  Check,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Plus,
  RefreshCw,
  Save,
  Search,
  Trash2,
  Edit3,
  KeyRound,
  FolderCog,
  MessageSquareText,
  Cpu,
  Server,
  Sliders,
  Palette,
  Image as ImageIcon,
  Sparkles,
  X,
  Download,
  ArrowLeft,
  ArrowRight,
  ArrowUpToLine,
  Eye,
  EyeOff,
} from 'lucide-react';
import { api, downloadTextFile, mediaUrl } from '../api';
import { modelsWithCapability, providerModelOptions } from '../providerModels';
import { bailianCatalog } from '../asrModels';
import { COST_KINDS, COST_UNITS } from '../components/ModelCostSettings';
import { jianyingOptions } from '../jianyingOptions';
import { SegGroup } from '../components/UiKit';
import coverPresets from '../../../assets/cover-presets.json';

const TABS = [
  { value: 'models', label: '模型设置', icon: <Cpu className="h-3.5 w-3.5" /> },
  { value: 'providers', label: '供应商设置', icon: <Server className="h-3.5 w-3.5" /> },
  { value: 'jianying', label: '剪映配置', icon: <Sliders className="h-3.5 w-3.5" /> },
  { value: 'styles', label: '画风与封面风格', icon: <Palette className="h-3.5 w-3.5" /> },
  { value: 'comment_guides', label: '评论区引导文案', icon: <MessageSquareText className="h-3.5 w-3.5" /> },
  { value: 'paths', label: '本地路径与其他', icon: <FolderCog className="h-3.5 w-3.5" /> },
];

const EMPTY_PROVIDER = {
  id: '',
  name: '',
  base_url: 'http://127.0.0.1:8000/v1',
  api_key: '',
  kinds: ['llm'],
  available_models: [],
  enabled_models: [],
};

const LLM_ROWS = [
  { kind: 'llm', title: '文案 LLM', desc: '改写、检查、分段和提取封面文案（未单配二创分步模型时兜底）', pKey: 'copy_llm_provider_id', mKey: 'copy_llm_model' },
  { kind: 'llm', title: '二创·检查与复查 LLM（1/2/5步）', desc: '检查原稿、拆解原稿、复查成稿与发后诊断（推荐 DeepSeek 等高性价比模型）', pKey: 'recreation_review_llm_provider_id', mKey: 'recreation_review_llm_model' },
  { kind: 'llm', title: '二创·提纲与成稿 LLM（3/4步）', desc: '设计提纲、生成候选正文/多版本/上下集（推荐 Claude / Gemini 高级模型）', pKey: 'recreation_write_llm_provider_id', mKey: 'recreation_write_llm_model' },
  { kind: 'llm', title: '常规轻任务 LLM', desc: '评论引导生成、辅助提取等轻量任务（留空自动沿用二创检查模型）', pKey: 'routine_llm_provider_id', mKey: 'routine_llm_model' },
  { kind: 'llm', title: '分镜 LLM', desc: '拆分分镜和生成绘图提示词', pKey: 'storyboard_llm_provider_id', mKey: 'storyboard_llm_model' },
  { kind: 'llm', title: '校准 LLM', desc: '校准转写文案和字幕', pKey: 'calibration_llm_provider_id', mKey: 'calibration_llm_model' },
];

const COPY_REWRITE_ROUND_ROWS = [
  { kind: 'llm', title: '第 1 轮 · 骨架与脱稿初稿', desc: '提取爆款骨架并脱稿起草', pKey: 'copy_rewrite_r1_llm_provider_id', mKey: 'copy_rewrite_r1_llm_model' },
  { kind: 'llm', title: '第 2 轮 · 跨模型换皮重塑', desc: '重构句式、口语质感与画面感', pKey: 'copy_rewrite_r2_llm_provider_id', mKey: 'copy_rewrite_r2_llm_model' },
  { kind: 'llm', title: '第 3 轮 · 预查重降重精修', desc: '针对连续重合片段局部重构', pKey: 'copy_rewrite_r3_llm_provider_id', mKey: 'copy_rewrite_r3_llm_model' },
  { kind: 'llm', title: '第 4 轮 · 终审收口（4 轮启用）', desc: '口播断句校验与最后降重收口', pKey: 'copy_rewrite_r4_llm_provider_id', mKey: 'copy_rewrite_r4_llm_model' },
];

const ALL_LLM_ROWS = [...LLM_ROWS, ...COPY_REWRITE_ROUND_ROWS];

function WhisperConnection({ form, setForm, presets }) {
  const [discovered, setDiscovered] = useState([]);
  const [checking, setChecking] = useState(false);
  const [status, setStatus] = useState('');
  const [custom, setCustom] = useState(false);
  const options = new Map(presets.map(({ value, label }) => [value, label]));
  for (const model of [...discovered, form.whisper_model].filter(Boolean)) {
    if (!options.has(model)) options.set(model, model);
  }
  const setValue = (key, value) => {
    setStatus('');
    setForm((current) => ({ ...current, [key]: value }));
  };
  const detect = async () => {
    setChecking(true);
    setStatus('');
    setDiscovered([]);
    try {
      const result = await api.post('/api/whisper/health', {
        whisper_url: form.whisper_url,
        whisper_models_path: form.whisper_models_path,
      });
      const models = result.models || [];
      setDiscovered(models);
      setStatus(models.length ? `找到 ${models.length} 个模型` : result.ok ? '服务已连通，没有返回模型列表' : result.error || '无法读取模型列表');
    } catch (error) {
      setStatus(error.message || '无法连接 Whisper');
    } finally {
      setChecking(false);
    }
  };
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-2.5 text-xs">
      <div className="grid gap-2 sm:grid-cols-2">
        {[
          ['whisper_url', 'Whisper 服务地址', 'http://127.0.0.1:8000'],
          ['whisper_transcription_path', '转写接口路径', '/v1/audio/transcriptions'],
          ['whisper_models_path', '模型列表路径', '/v1/models'],
        ].map(([key, label, placeholder]) => (
          <label key={key} className="space-y-1 font-medium text-slate-700">
            <span>{label}</span>
            <input className="wb-input w-full text-xs" value={form[key]} placeholder={placeholder} disabled={checking}
              onChange={(e) => setValue(key, e.target.value)} />
          </label>
        ))}
        <div className="space-y-1">
          <label htmlFor="whisper-model-choice" className="font-medium text-slate-700">Whisper 默认模型</label>
          <div className="flex gap-1.5">
            {custom ? (
              <input id="whisper-model-choice" className="wb-input min-w-0 flex-1 text-xs" value={form.whisper_model}
                onChange={(e) => setValue('whisper_model', e.target.value)} />
            ) : (
              <select id="whisper-model-choice" className="wb-select min-w-0 flex-1 text-xs" value={form.whisper_model}
                onChange={(e) => setValue('whisper_model', e.target.value)}>
                {[...options].map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            )}
            <button type="button" className="wb-btn-secondary shrink-0 px-2 py-1 text-xs" onClick={() => setCustom(!custom)}>
              {custom ? '从列表选择' : '自定义模型'}
            </button>
          </div>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={checking} onClick={detect} className="wb-btn-secondary px-2 py-1 text-xs">
          {checking ? '检测中…' : '测试并读取模型'}
        </button>
        {status && <p role="status" className="break-words text-slate-600">{status}</p>}
      </div>
    </div>
  );
}

function visualDemo(style) {
  if (!style) return '';
  return style.preview_image ? mediaUrl(style.preview_image)
    : (style.id && !String(style.id).startsWith('custom_') ? `/demos/visual-styles/${style.id}.png?v=2` : '');
}

function coverDemo(style) {
  if (!style) return '';
  return style.preview_image ? mediaUrl(style.preview_image)
    : style.demo_url || (style.key && !String(style.key).startsWith('custom_') ? `/demos/cover-styles/${style.key}.png?v=3` : '');
}

function titleDemo(style) {
  if (!style) return '';
  return style.demo_url || (style.key === 'legacy' ? '/demos/cover-styles/paper_ink.png'
    : /^t[1-8]$/.test(style.key) ? `/demos/cover-presets/${style.key}.png` : '');
}

function StyleDemo({ src, alt = '', fit = 'object-cover', emptyLabel = '暂无示例' }) {
  const [failedSource, setFailedSource] = useState(null);
  return src && failedSource !== src ? (
    <img src={src} alt={alt} className={`block h-full w-full ${fit}`} loading="lazy" decoding="async"
      onError={() => setFailedSource(src)} />
  ) : (
    <span className="flex h-full w-full flex-col items-center justify-center gap-2 text-xs text-slate-600">
      <ImageIcon aria-hidden="true" className="h-5 w-5" />{emptyLabel}
    </span>
  );
}

function StyleGallery({ items, kind, selectedKey, onSelect, onDelete, onMove, onToggleHidden, busy, compact }) {
  const storyboard = kind === 'visual';
  const demo = storyboard ? visualDemo : kind === 'title' ? titleDemo : coverDemo;
  if (!items.length) return <p className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-600">没有匹配的风格</p>;
  return (
    <ul className={storyboard
      ? 'grid list-none grid-cols-[repeat(auto-fill,minmax(min(100%,162px),1fr))] gap-3'
      : compact
        ? 'grid list-none grid-cols-2 gap-2.5 sm:grid-cols-3 2xl:grid-cols-4'
        : kind === 'title' && selectedKey
        ? 'grid list-none grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4'
        : 'grid list-none grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 2xl:grid-cols-7'}>
      {items.map((item, index) => {
        const key = storyboard ? item.id : item.key;
        const selected = selectedKey === key;
        const description = storyboard ? item.tag || item.shortName : item.summary;
        const hidden = kind === 'cover' && Boolean(item.hidden);
        const canReorder = kind === 'cover' && typeof onMove === 'function' && items.length > 1;
        const canToggleHidden = kind === 'cover' && typeof onToggleHidden === 'function';
        const hasFooter = canReorder || canToggleHidden;
        return (
          <li key={key} className="group relative flex min-w-0 flex-col">
            <button type="button" aria-pressed={selected} onClick={() => onSelect(item)}
              className={`block w-full flex-1 overflow-hidden text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700 ${
                hasFooter ? 'rounded-t-xl border border-b-0' : 'h-full rounded-xl border'
              } ${
                selected ? 'border-teal-700 bg-teal-50' : 'border-slate-200 bg-white hover:border-slate-400'
              }`}>
              <span data-style-demo={kind} className={`relative block w-full overflow-hidden bg-slate-100 ${storyboard ? 'aspect-[4/3]' : 'aspect-[3/4]'} ${hidden ? 'opacity-55' : ''}`}>
                <StyleDemo src={demo(item)} />
                {selected && <span aria-hidden="true" className="absolute left-2 top-2 grid h-6 w-6 place-items-center rounded-full bg-teal-700 text-white"><Check className="h-4 w-4" /></span>}
                {hidden && (
                  <span className={`absolute top-2 rounded bg-slate-900/75 px-1.5 py-0.5 text-[10px] font-medium text-white ${selected ? 'left-9' : 'left-2'}`}>
                    不显示
                  </span>
                )}
              </span>
              <span className={`block px-3 py-2.5 ${hidden ? 'opacity-60' : ''}`}>
                <span className="block truncate text-sm font-semibold text-slate-900" title={item.name}>{item.name}</span>
                {description && <span className="mt-0.5 block truncate text-xs text-slate-600" title={description}>{description}</span>}
              </span>
            </button>
            {hasFooter && (
              <div className={`flex items-center justify-between gap-1 rounded-b-xl border px-2 py-1.5 text-[11px] ${
                selected ? 'border-teal-700 bg-teal-50/60' : 'border-slate-200 bg-slate-50/70'
              }`}>
                {canToggleHidden ? (
                  <button
                    type="button"
                    title={hidden ? '点击恢复显示' : '点击设为不显示'}
                    aria-label={hidden ? `显示 ${item.name}` : `隐藏 ${item.name}`}
                    aria-pressed={!hidden}
                    disabled={busy}
                    onClick={(e) => { e.stopPropagation(); onToggleHidden(item); }}
                    className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${
                      hidden
                        ? 'border border-slate-200 bg-white text-slate-500 hover:text-slate-800'
                        : 'border border-teal-200 bg-teal-50 text-teal-800 hover:bg-teal-100'
                    }`}
                  >
                    {hidden ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                    {hidden ? '不显示' : '显示'}
                  </button>
                ) : <span />}
                {canReorder && (
                  <div className="flex items-center gap-0.5">
                    <button
                      type="button"
                      title="置顶"
                      aria-label={`置顶 ${item.name}`}
                      disabled={busy || index === 0}
                      onClick={(e) => { e.stopPropagation(); onMove(key, 'top'); }}
                      className="inline-flex items-center gap-0.5 rounded px-1 py-0.5 text-slate-600 hover:bg-white hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-35"
                    >
                      <ArrowUpToLine className="h-3 w-3" />置顶
                    </button>
                    <button
                      type="button"
                      title="前移"
                      aria-label={`前移 ${item.name}`}
                      disabled={busy || index === 0}
                      onClick={(e) => { e.stopPropagation(); onMove(key, 'prev'); }}
                      className="rounded p-1 text-slate-600 hover:bg-white hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-35"
                    >
                      <ArrowLeft className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      title="后移"
                      aria-label={`后移 ${item.name}`}
                      disabled={busy || index === items.length - 1}
                      onClick={(e) => { e.stopPropagation(); onMove(key, 'next'); }}
                      className="rounded p-1 text-slate-600 hover:bg-white hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-35"
                    >
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
              </div>
            )}
            {onDelete && (!storyboard || item.is_custom || String(item.id).startsWith('custom_')) && (
              <button type="button" aria-label={`删除 ${item.name}`} disabled={busy} onClick={() => onDelete(item)}
                className="absolute right-2 top-2 rounded-md border border-slate-200 bg-white p-1.5 text-slate-700 focus-visible:outline focus-visible:outline-2 hover:text-rose-700">
                <Trash2 className="h-4 w-4" />
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

const TITLE_MIXES = {
  t1: [[1, '怀旧年代剧照']], t2: [[2, '古风工笔绘卷']], t4: [[4, '极简留白水墨']],
  t5: [[5, '禅意山水']], t6: [[3, '纪实老照片'], [6, '壮丽航拍']],
  t7: [['t7', '壮丽航拍']], t8: [['t8', '壮丽航拍']],
};

function TitleStyleDetails({ style, onClose, panelRef }) {
  const demo = titleDemo(style);
  return (
    <aside ref={panelRef} aria-label="标题样式详情" className="space-y-4 border-t border-slate-200 pt-4 xl:border-l xl:border-t-0 xl:pl-5 xl:pt-0">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-slate-900">{style.name}</h3>
        <button type="button" aria-label="关闭标题样式详情" className="wb-btn-secondary p-1.5" onClick={onClose}><X className="h-4 w-4" /></button>
      </div>
      {demo && <a href={demo} target="_blank" rel="noreferrer" className="mx-auto block aspect-[3/4] max-w-52 overflow-hidden rounded-lg bg-slate-100" aria-label="查看原尺寸标题示例">
        <StyleDemo src={demo} alt={style.name} />
      </a>}
      <p className="text-sm leading-relaxed text-slate-700">{style.prompt || '随封面画风使用预设排版。上图以撕纸书卷为例。'}</p>
      {TITLE_MIXES[style.key] && (
        <div className="space-y-2 border-t border-slate-200 pt-3">
          <h4 className="text-sm font-semibold text-slate-800">混搭示例</h4>
          <div className="grid grid-cols-2 gap-2">
            {TITLE_MIXES[style.key].map(([number, name]) => {
              const src = `/demos/cover-presets/mix-${number}.png`;
              return (
                <a href={src} target="_blank" rel="noreferrer" key={number} className="block text-xs font-medium text-teal-800 hover:underline">
                  <span className="mb-1 block aspect-[3/4] overflow-hidden rounded-lg bg-slate-100"><StyleDemo src={src} alt={name} /></span>
                  {name}
                </a>
              );
            })}
          </div>
        </div>
      )}
    </aside>
  );
}

function CoverBackgroundManager() {
  const confirm = useConfirm();
  const [items, setItems] = useState(null);
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.get('/api/cover-backgrounds', { signal: controller.signal })
      .then(({ backgrounds }) => { if (!controller.signal.aborted) setItems(backgrounds); })
      .catch((reason) => { if (!controller.signal.aborted) setError(reason.message); });
    return () => controller.abort();
  }, []);

  async function rename(event) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const { background } = await api.put(`/api/cover-backgrounds/${editing.id}`, { name: editing.name });
      setItems((current) => current.map((item) => item.id === background.id ? background : item));
      setEditing(null);
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(item) {
    if (!await confirm(`从图库删除「${item.name}」？已生成的封面会保留。`)) return;
    setBusy(true);
    setError('');
    try {
      await api.del(`/api/cover-backgrounds/${item.id}`);
      setItems((current) => current.filter((background) => background.id !== item.id));
      setEditing(null);
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="底图管理" className="space-y-4">
      <h3 className="text-sm font-semibold text-slate-900">已上传的封面底图{items && <span className="ml-2 text-xs font-normal text-slate-600">{items.length} 张</span>}</h3>
      {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {!items && !error && <p role="status" className="text-sm text-slate-600">正在读取底图…</p>}
      {items?.length === 0 && <p className="rounded-lg border border-dashed border-slate-300 px-4 py-8 text-center text-sm text-slate-600">图库还没有底图。可在生成封面窗口选择固定底图模式并上传。</p>}
      {items?.length > 0 && (
        <ul className="grid list-none grid-cols-[repeat(auto-fill,minmax(min(100%,168px),1fr))] gap-3">
          {items.map((item) => (
            <li key={item.id} className="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white">
              <a href={item.url} target="_blank" rel="noreferrer" aria-label={`查看原图 ${item.name}`}
                className="block aspect-[4/3] bg-slate-100">
                <StyleDemo src={item.url} alt={item.name} fit="object-contain" />
              </a>
              <div className="space-y-2 p-2.5">
                {editing?.id === item.id ? (
                  <form onSubmit={rename} className="space-y-2">
                    <input autoFocus required maxLength={120} aria-label="底图名称" className="wb-input w-full text-xs"
                      value={editing.name} disabled={busy} onChange={(event) => setEditing({ ...editing, name: event.target.value })} />
                    <div className="flex flex-wrap gap-2">
                      <button type="submit" className="wb-btn-primary px-2 py-1 text-xs" disabled={busy || !editing.name.trim()}>保存名称</button>
                      <button type="button" className="wb-btn-secondary px-2 py-1 text-xs" disabled={busy} onClick={() => setEditing(null)}>取消</button>
                    </div>
                  </form>
                ) : (
                  <>
                    <p className="truncate text-sm font-medium text-slate-900" title={item.name}>{item.name}</p>
                    <p className="text-xs tabular-nums text-slate-600">{item.width} × {item.height}</p>
                    <div className="flex flex-wrap gap-2">
                      <button type="button" className="wb-btn-secondary px-2 py-1 text-xs" disabled={busy}
                        aria-label={`改名 ${item.name}`} onClick={() => { setError(''); setEditing({ id: item.id, name: item.name }); }}>
                        改名
                      </button>
                      <button type="button" className="wb-btn-secondary px-2 py-1 text-xs text-red-700" disabled={busy}
                        aria-label={`删除 ${item.name}`} onClick={() => remove(item)}>
                        删除
                      </button>
                    </div>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function CoverStylePools({ settings, onSaved, notify }) {
  const [pools, setPools] = useState(settings?.cover_style_pools || {});
  const [track, setTrack] = useState('');
  const [saving, setSaving] = useState(false);
  const [modelCosts, setModelCosts] = useState({ usd_to_cny: '6.7', prices: [] });
  const [usdToCny, setUsdToCny] = useState('6.7');
  const [doubaoAsrPrice, setDoubaoAsrPrice] = useState({ currency: 'CNY', price: '' });
  const [providerPrices, setProviderPrices] = useState({});
  const [savingCosts, setSavingCosts] = useState(false);
  const current = (track ? pools.tracks?.[track] : pools.default) || {};
  const titles = settings?.cover_title_styles || [];
  const visuals = settings?.cover_styles || [];
  const shownVisuals = visuals.filter((item) => !item.hidden);
  const selectableVisuals = shownVisuals.length ? shownVisuals : visuals;
  const toggle = (kind, key) => {
    const prior = current[kind] || [];
    const next = { ...current, [kind]: prior.includes(key) ? prior.filter((item) => item !== key) : [...prior, key] };
    setPools(track ? { ...pools, tracks: { ...pools.tracks, [track]: next } } : { ...pools, default: next });
  };
  const selectAllKind = (kind, options) => {
    const allKeys = options.map((item) => item.key);
    const allSelected = allKeys.length > 0 && allKeys.every((key) => (current[kind] || []).includes(key));
    const next = { ...current, [kind]: allSelected ? [] : allKeys };
    setPools(track ? { ...pools, tracks: { ...pools.tracks, [track]: next } } : { ...pools, default: next });
  };
  const save = async () => {
    setSaving(true);
    try {
      const valid = (rule) => ({
        visual: (rule?.visual || []).filter((key) => visuals.some((style) => style.key === key)),
        title: (rule?.title || []).filter((key) => titles.some((style) => style.key === key)),
      });
      const result = await api.put('/api/cover-styles/pools', {
        default: valid(pools.default),
        tracks: Object.fromEntries(Object.entries(pools.tracks || {}).map(([key, rule]) => [key, valid(rule)])),
      });
      setPools(result.cover_style_pools);
      await onSaved?.();
      notify?.('封面默认风格已保存', 'success');
    } catch (error) {
      notify?.(error.message, 'error');
    } finally {
      setSaving(false);
    }
  };
  return (
    <section className="space-y-5" aria-label="赛道封面默认风格">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-semibold text-slate-900">赛道封面默认风格</h2>
      </div>
      <div role="group" aria-label="配置赛道" className="flex flex-wrap gap-2">
        {[{ key: '', name: '全局默认' }, ...(settings?.cover_style_tracks || [])].map(({ key, name }) => (
          <button key={key} type="button" onClick={() => setTrack(key)} aria-pressed={key === track}
            className={`rounded-lg border px-3 py-1.5 text-xs font-medium ${key === track
              ? 'border-teal-700 bg-teal-50 text-teal-900' : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-100'}`}>
            {name}
          </button>
        ))}
      </div>
          <fieldset className="min-w-0 border-t border-slate-200 pt-3">
            <legend className="pr-2 text-sm font-semibold text-slate-900">封面风格</legend>
            <div className="mb-2 flex items-center justify-end">
              <button
                type="button"
                onClick={() => selectAllKind('visual', selectableVisuals)}
                className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50"
              >
                {selectableVisuals.length > 0 && selectableVisuals.every((item) => (current.visual || []).includes(item.key)) ? '清空' : '全选'}
              </button>
            </div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {selectableVisuals.map((item) => (
                <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 px-2 py-1.5 text-xs text-slate-800 hover:border-slate-400 has-[:checked]:border-teal-700 has-[:checked]:bg-teal-50" key={item.key}>
                  <input className="h-4 w-4 shrink-0 accent-teal-700" type="checkbox" checked={(current.visual || []).includes(item.key)} onChange={() => toggle('visual', item.key)} />
                  <span className="h-10 w-[30px] shrink-0 overflow-hidden rounded bg-slate-100">
                    <StyleDemo src={coverDemo(item)} emptyLabel="" />
                  </span>
                  <span>{item.name}</span>
                </label>
              ))}
            </div>
          </fieldset>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-slate-600">{track ? '留空沿用全局默认。' : '多选时，每个项目随机抽一种封面风格。'}同一系列共用一套。</p>
        <button type="button" className="wb-btn-primary text-xs" onClick={save} disabled={saving}>保存默认风格</button>
      </div>
    </section>
  );
}

export default function SettingsPage({
  settings,
  providers = [],
  commentTemplates = [],
  artStyles = [],
  onReloadAll,
  notify,
}) {
  const confirm = useConfirm();
  const [tab, setTab] = useState('models');
  const [styleSection, setStyleSection] = useState('cover');
  const [styleQuery, setStyleQuery] = useState('');
  const [styleEditor, setStyleEditor] = useState('');
  const [showLegacyTitleStyles, setShowLegacyTitleStyles] = useState(false);
  const [coverVisibilityFilter, setCoverVisibilityFilter] = useState('all');
  const [titleStyleKey, setTitleStyleKey] = useState('');
  const [titleForm, setTitleForm] = useState({ name: '', prompt: '', typeset_preset: 't7', demo_ref: '' });
  const [styleImport, setStyleImport] = useState(null);
  const [importingStyles, setImportingStyles] = useState(false);
  const styleDetailsRef = useRef(null);
  const [saving, setSaving] = useState(false);
  const [modelCosts, setModelCosts] = useState({ usd_to_cny: '6.7', prices: [] });
  const [usdToCny, setUsdToCny] = useState('6.7');
  const [doubaoAsrPrice, setDoubaoAsrPrice] = useState({ currency: 'CNY', price: '' });
  const [providerPrices, setProviderPrices] = useState({});
  const [savingCosts, setSavingCosts] = useState(false);

  // Tab 1: Active model settings
  const [modelForm, setModelForm] = useState({
    ...Object.fromEntries(ALL_LLM_ROWS.flatMap(({ pKey, mKey }) => [[pKey, ''], [mKey, '']])),
    copy_rewrite_rounds: 3,
    copy_strict_wenpp_gate: false,
    text_concurrency: 2,
    image_concurrency: 2,
    tts_concurrency: 1,
    storyboard_min_shots: '',
    storyboard_max_shots: '',
    default_asr_engine: 'local_whisper',
    bailian_asr_model: 'qwen-audio-3.1-asr-flash',
    whisper_model: '',
    whisper_url: '',
    whisper_transcription_path: '/v1/audio/transcriptions',
    whisper_models_path: '/v1/models',
    intake_vision_model: '',
    intake_ai_calibrate: true,
    llm_provider_id: '',
    llm_model: '',
    image_provider_id: '',
    image_model: '',
    audio_provider_id: '',
    audio_model: '',
  });

  // Tab 2: Provider CRUD
  const [editingProvider, setEditingProvider] = useState(null);
  const [fetchingModels, setFetchingModels] = useState(false);
  const [modelSearch, setModelSearch] = useState('');
  const [onlyEnabledModels, setOnlyEnabledModels] = useState(false);
  const [manualModel, setManualModel] = useState('');

  // Tab 3: Comment guide templates CRUD
  const [editingTpl, setEditingTpl] = useState({ id: '', category: 'attached_cart', name: '', content: '' });
  const [tplCategoryFilter, setTplCategoryFilter] = useState('all');

  // Tab 3.5: Jianying Presets CRUD & Visible Animation Options
  const [jyPresets, setJyPresets] = useState([]);
  const [editingPreset, setEditingPreset] = useState(null);
  const [visibleJianyingOpts, setVisibleJianyingOpts] = useState({
    group_animations: [],
    text_intros: [],
    text_outros: [],
    text_loops: [],
  });
  const [visAnimTab, setVisAnimTab] = useState('group_animations');
  const [visAnimQuery, setVisAnimQuery] = useState('');
  const [savingVisOpts, setSavingVisOpts] = useState(false);
  const { subtitleFonts, animationOptions, motionOptions } = jianyingOptions(settings);

  // Styles tab state
  const EMPTY_VISUAL_STYLE = {
    name: '', shortName: '', tag: '自定义', description: '', prefix: '', suffix: '', negativePrompt: '', preview_image: '',
  };
  const EMPTY_COVER_STYLE = {
    name: '', summary: '', description: '', preview_image: '',
    typography: '', negative_prompt: '', title_wrap: 'auto', title_max_lines: 2, inherit_project_style: true,
  };
  const [editingVisualId, setEditingVisualId] = useState(null);
  const [visualForm, setVisualForm] = useState(EMPTY_VISUAL_STYLE);
  const [editingCoverKey, setEditingCoverKey] = useState(null);
  const [coverForm, setCoverForm] = useState(EMPTY_COVER_STYLE);
  useEffect(() => {
    if (tab === 'styles' && !window.matchMedia('(min-width: 1280px)').matches) {
      styleDetailsRef.current?.scrollIntoView({ block: 'start' });
    }
  }, [tab, styleSection, styleEditor, titleStyleKey, editingVisualId, editingCoverKey]);
  const [styleBusy, setStyleBusy] = useState(false);
  const [demoBusyKind, setDemoBusyKind] = useState('');

  // Tab 4: Paths & keys
  const [importingKeys, setImportingKeys] = useState(false);
  const [storage, setStorage] = useState(null);
  const [dataDirectory, setDataDirectory] = useState('');
  const [storageBusy, setStorageBusy] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [pathForm, setPathForm] = useState({
    jianying_draft_root: '',
    archive_root: '',
    henghengmao_api_key: '',
    henghengmao_base_url: '',
    doubao_asr_token: '',
    doubao_asr_resource_id: '',
    bailian_asr_api_key: '',
    bailian_asr_base_url: 'https://dashscope.aliyuncs.com/api/v1',
    bailian_asr_model: 'qwen-audio-3.1-asr-flash',
  });

  useEffect(() => {
    if (settings) {
      const intake = settings.intake_config || {};
      setModelForm({
        ...Object.fromEntries(ALL_LLM_ROWS.flatMap(({ pKey, mKey }) => [[pKey, settings[pKey] || ''], [mKey, settings[mKey] || '']])),
        copy_rewrite_rounds: settings.copy_rewrite_rounds === 4 ? 4 : 3,
        copy_strict_wenpp_gate: Boolean(settings.copy_strict_wenpp_gate),
        text_concurrency: settings.text_concurrency ?? 2,
        image_concurrency: settings.image_concurrency ?? 2,
        tts_concurrency: settings.tts_concurrency ?? 1,
        storyboard_min_shots: settings.storyboard_min_shots ?? '',
        storyboard_max_shots: settings.storyboard_max_shots ?? '',
        default_asr_engine: settings.default_asr_engine || 'local_whisper',
        bailian_asr_model: settings.bailian_asr_model || intake.bailian_model || 'qwen-audio-3.1-asr-flash',
        whisper_model: settings.whisper_model || '',
        whisper_url: settings.whisper_url || 'http://127.0.0.1:8000',
        whisper_transcription_path: settings.whisper_transcription_path || '/v1/audio/transcriptions',
        whisper_models_path: settings.whisper_models_path || '/v1/models',
        intake_vision_model: settings.intake_vision_model || '',
        intake_ai_calibrate: settings.intake_ai_calibrate !== false,
        llm_provider_id: settings.llm_provider_id || '',
        llm_model: settings.llm_model || '',
        image_provider_id: settings.image_provider_id || '',
        image_model: settings.image_model || '',
        audio_provider_id: settings.audio_provider_id || '',
        audio_model: settings.audio_model || '',
      });
      setPathForm({
        jianying_draft_root: settings.jianying_draft_root || settings.draft_root || '',
        archive_root: settings.archive_root || '',
        henghengmao_api_key: '',
        henghengmao_base_url: settings.henghengmao_base_url || intake.hhm_endpoint || '',
        doubao_asr_token: '',
        doubao_asr_resource_id: settings.doubao_asr_resource_id || intake.doubao_resource || '',
        bailian_asr_api_key: '',
        bailian_asr_base_url: settings.bailian_asr_base_url || intake.bailian_base_url || 'https://dashscope.aliyuncs.com/api/v1',
        bailian_asr_model: settings.bailian_asr_model || intake.bailian_model || 'qwen-audio-3.1-asr-flash',
      });
      if (Array.isArray(settings.jianying_presets)) {
        setJyPresets(settings.jianying_presets);
        if (!editingPreset && settings.jianying_presets.length) {
          setEditingPreset({ ...settings.jianying_presets[0] });
        }
      }
      if (settings.visible_jianying_options) {
        setVisibleJianyingOpts({
          group_animations: settings.visible_jianying_options.group_animations || [],
          text_intros: settings.visible_jianying_options.text_intros || [],
          text_outros: settings.visible_jianying_options.text_outros || [],
          text_loops: settings.visible_jianying_options.text_loops || [],
        });
      }
    }
  }, [settings]);

  const inferDefaultCostKind = (provider, modelName) => {
    const caps = provider?.model_capabilities?.[modelName] ?? provider?.declared_models?.[modelName] ?? [];
    if (caps.includes('image') && !caps.includes('llm')) return 'image';
    if (caps.includes('tts') && !caps.includes('llm')) return 'tts';
    if (caps.includes('asr') && !caps.includes('llm')) return 'asr';
    return 'llm';
  };

  const buildProviderPrices = (provider, allPrices) => {
    if (!provider?.id) return {};
    const map = {};
    for (const row of allPrices || []) {
      if (row.provider !== provider.id) continue;
      map[row.model] = {
        kind: row.kind || 'llm',
        unit: row.unit || COST_UNITS[row.kind || 'llm'][0][0],
        currency: row.currency || 'CNY',
        input: row.input ?? '',
        output: row.output ?? '',
        price: row.price ?? '',
      };
    }
    return map;
  };

  useEffect(() => {
    const controller = new AbortController();
    api.get('/api/settings/model-costs', { signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) return;
        const nextCosts = { usd_to_cny: res?.usd_to_cny || '6.7', prices: Array.isArray(res?.prices) ? res.prices : [] };
        setModelCosts(nextCosts);
        setUsdToCny(nextCosts.usd_to_cny);
        const doubaoId = settings?.doubao_asr_resource_id;
        const doubaoRow = doubaoId
          ? nextCosts.prices.find((row) => row.provider === 'doubao-asr' && row.model === doubaoId && row.kind === 'asr')
          : null;
        setDoubaoAsrPrice({ currency: doubaoRow?.currency || 'CNY', price: doubaoRow?.price ?? '' });
      })
      .catch(() => {});
    return () => controller.abort();
  }, [settings?.doubao_asr_resource_id]);

  // Auto-select first provider when entering providers tab if none selected
  useEffect(() => {
    if (tab === 'providers' && !editingProvider && providers.length > 0) {
      setEditingProvider({ ...providers[0], api_key: '' });
    }
  }, [tab, editingProvider, providers]);

  useEffect(() => {
    if (!editingProvider?.id) return;
    setProviderPrices(buildProviderPrices(editingProvider, modelCosts.prices));
  }, [editingProvider?.id, modelCosts]);

  const providersByKind = (kind) => providers.filter((provider) => modelsWithCapability(provider, kind).length);

  const getModelsForProvider = (providerId, kind) => {
    const p = providers.find((item) => item.id === providerId);
    return modelsWithCapability(p, kind);
  };

  const handleSaveSettings = async (patch) => {
    setSaving(true);
    try {
      await api.put('/api/settings', patch);
      await onReloadAll?.();
      notify?.('设置已保存', 'success');
    } catch (err) {
      notify?.(err.message || '保存失败', 'error');
    } finally {
      setSaving(false);
    }
  };

  useEffect(() => {
    setStorage(settings?.storage || null);
    setDataDirectory(settings?.storage?.pending || settings?.storage?.current || '');
  }, [settings?.storage]);

  useEffect(() => {
    if (tab !== 'paths') return undefined;
    const controller = new AbortController();
    api.get('/api/storage/data-directory', { signal: controller.signal })
      .then((next) => {
        if (controller.signal.aborted) return;
        setStorage(next);
        setDataDirectory(next.pending || next.current);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [tab]);

  const saveDataDirectory = async () => {
    setStorageBusy(true);
    try {
      const next = await api.put('/api/storage/data-directory', { path: dataDirectory.trim() });
      setStorage(next);
      setDataDirectory(next.pending || next.current);
      notify?.(next.pending ? '已保存，重启后迁移' : '正在使用此数据目录', 'success');
    } catch (error) {
      notify?.(error.message || '保存数据目录失败', 'error');
    } finally {
      setStorageBusy(false);
    }
  };

  const restartForMigration = async () => {
    setRestarting(true);
    try {
      await api.post('/api/storage/restart', {});
      const deadline = Date.now() + 2 * 60 * 1000;
      while (Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        const next = await api.get('/api/storage/data-directory', { signal: AbortSignal.timeout(4000) }).catch(() => null);
        if (!next || next.pending) continue;
        setStorage(next);
        setDataDirectory(next.current);
        await onReloadAll?.();
        notify?.(next.error || '数据已迁移，工作台已重启', next.error ? 'error' : 'success');
        return;
      }
      notify?.('迁移仍在进行，请稍后重新打开工作台查看', 'info');
    } catch (error) {
      notify?.(error.message || '无法重启工作台', 'error');
    } finally {
      setRestarting(false);
    }
  };

  const handleImportLocalKeys = async () => {
    setImportingKeys(true);
    try {
      const res = await api.post('/api/settings/import-local-keys', {});
      await onReloadAll?.();
      const ic = res?.settings?.intake_config || {};
      const parts = [];
      if (ic.has_hhm_key) parts.push('哼哼猫 Key ✓');
      if (ic.has_doubao_key) parts.push('豆包语音 Key ✓');
      notify?.(parts.length ? `本机密钥已同步：${parts.join('，')}` : '未在本机密钥文件中检测到可用 Key', parts.length ? 'success' : 'error');
    } catch (err) {
      notify?.(err.message || '导入本机密钥失败', 'error');
    } finally {
      setImportingKeys(false);
    }
  };

  // Provider actions
  const selectProviderForEdit = (p) => {
    setEditingProvider({ ...p, api_key: '' });
    setProviderPrices(buildProviderPrices(p, modelCosts.prices));
    setModelSearch('');
    setOnlyEnabledModels(false);
    setManualModel('');
  };

  const getModelPriceDraft = (modelName) => {
    if (providerPrices[modelName]) return providerPrices[modelName];
    const kind = inferDefaultCostKind(editingProvider, modelName);
    return { kind, unit: COST_UNITS[kind][0][0], currency: 'CNY', input: '', output: '', price: '' };
  };

  const patchModelPrice = (modelName, change) => {
    setProviderPrices((prev) => {
      const current = prev[modelName] || getModelPriceDraft(modelName);
      const next = { ...current, ...change };
      if (change.kind && change.kind !== current.kind) {
        next.unit = COST_UNITS[change.kind][0][0];
      }
      return { ...prev, [modelName]: next };
    });
  };

  const buildMergedCostPayload = (providerId, enabledModels = []) => {
    const doubaoId = settings?.doubao_asr_resource_id;
    const basePrices = (modelCosts.prices || []).filter((row) => (
      (!providerId || row.provider !== providerId)
      && (!doubaoId || !(row.provider === 'doubao-asr' && row.model === doubaoId && row.kind === 'asr'))
    ));
    const nextPrices = [...basePrices];
    if (doubaoId && String(doubaoAsrPrice.price ?? '').trim() !== '') {
      nextPrices.push({
        provider: 'doubao-asr',
        model: doubaoId,
        kind: 'asr',
        unit: 'minute',
        currency: doubaoAsrPrice.currency || 'CNY',
        price: String(doubaoAsrPrice.price).trim(),
      });
    }
    if (providerId) {
      for (const modelName of Array.from(new Set(enabledModels || []))) {
        const row = providerPrices[modelName];
        if (!row) continue;
        if (row.kind === 'llm') {
          const inp = String(row.input ?? '').trim();
          const out = String(row.output ?? '').trim();
          if (!inp && !out) continue;
          if (!inp || !out) {
            throw new Error(`请同时填写「${modelName}」的输入和输出单价（免费请填 0）`);
          }
          nextPrices.push({
            provider: providerId,
            model: modelName,
            kind: 'llm',
            unit: row.unit || 'million_tokens',
            currency: row.currency || 'CNY',
            input: inp,
            output: out,
          });
        } else {
          const val = String(row.price ?? '').trim();
          if (!val) continue;
          nextPrices.push({
            provider: providerId,
            model: modelName,
            kind: row.kind,
            unit: row.unit || COST_UNITS[row.kind][0][0],
            currency: row.currency || 'CNY',
            price: val,
          });
        }
      }
    }
    return { usd_to_cny: String(usdToCny || '').trim(), prices: nextPrices };
  };

  const handleSaveGlobalCosts = async () => {
    setSavingCosts(true);
    try {
      const payload = buildMergedCostPayload(
        editingProvider?.id || '',
        editingProvider?.enabled_models || [],
      );
      const savedCosts = await api.put('/api/settings/model-costs', payload);
      setModelCosts(savedCosts);
      setUsdToCny(savedCosts.usd_to_cny);
      notify?.('汇率与公共单价已保存', 'success');
    } catch (err) {
      notify?.(err.message || '保存汇率与单价失败', 'error');
    } finally {
      setSavingCosts(false);
    }
  };

  const handleFetchProviderModels = async () => {
    if (!editingProvider?.base_url) {
      notify?.('请先填写供应商 Base URL（支持 HTTP / HTTPS）', 'error');
      return;
    }
    setFetchingModels(true);
    try {
      const url = editingProvider.id
        ? `/api/providers/${editingProvider.id}/fetch-models`
        : '/api/providers/fetch-models';
      const res = await api.post(url, {
        base_url: editingProvider.base_url,
        api_key: editingProvider.api_key,
      });
      const fetched = res?.models || res?.data || [];
      setEditingProvider((prev) => ({
        ...prev,
        available_models: fetched,
        enabled_models: prev.enabled_models?.length ? prev.enabled_models : fetched.slice(0, 5),
      }));
      notify?.(`成功拉取 ${fetched.length} 个可用模型，可在下方搜索筛选`, 'success');
    } catch (err) {
      notify?.(err.message || '拉取模型列表失败', 'error');
    } finally {
      setFetchingModels(false);
    }
  };

  const toggleEnabledModel = (modelId) => {
    setEditingProvider((prev) => {
      const cur = prev.enabled_models || [];
      const next = cur.includes(modelId) ? cur.filter((m) => m !== modelId) : [...cur, modelId];
      return { ...prev, enabled_models: next };
    });
  };

  const handleAddManualModel = () => {
    const m = manualModel.trim();
    if (!m) return;
    setEditingProvider((prev) => {
      const avail = Array.from(new Set([m, ...(prev.available_models || [])]));
      const enabled = Array.from(new Set([...(prev.enabled_models || []), m]));
      return { ...prev, available_models: avail, enabled_models: enabled };
    });
    setManualModel('');
  };

  const handleSaveProvider = async () => {
    if (!editingProvider?.name?.trim() || !editingProvider?.base_url?.trim()) {
      notify?.('请填写供应商名称和接口地址', 'error');
      return;
    }
    try {
      buildMergedCostPayload(editingProvider.id || '__new__', editingProvider.enabled_models || []);
    } catch (err) {
      notify?.(err.message || '模型单价格式有误', 'error');
      return;
    }
    setSaving(true);
    try {
      const res = editingProvider.id
        ? await api.put(`/api/providers/${editingProvider.id}`, editingProvider)
        : await api.post('/api/providers', editingProvider);
      const saved = res?.profile || res;
      const targetId = saved?.id || editingProvider.id || '';
      const targetModels = saved?.enabled_models || editingProvider.enabled_models || [];
      if (targetId) {
        const costPayload = buildMergedCostPayload(targetId, targetModels);
        const savedCosts = await api.put('/api/settings/model-costs', costPayload);
        setModelCosts(savedCosts);
        setUsdToCny(savedCosts.usd_to_cny);
      }
      await onReloadAll?.();
      if (saved && saved.id) {
        setEditingProvider({ ...saved, api_key: '' });
      }
      notify?.('供应商与模型单价已保存', 'success');
    } catch (err) {
      notify?.(err.message || '保存供应商失败', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteProvider = async (id) => {
    if (!await confirm('确定删除该供应商？')) return;
    try {
      await api.del(`/api/providers/${id}`);
      if (editingProvider?.id === id) {
        setEditingProvider(null);
      }
      await onReloadAll?.();
      notify?.('已删除供应商', 'success');
    } catch (err) {
      notify?.(err.message || '删除失败', 'error');
    }
  };

  // Comment template CRUD
  const handleSaveTemplate = async () => {
    if (!editingTpl.name.trim() || !editingTpl.content.trim()) {
      notify?.('请填写模板名称和文案内容', 'error');
      return;
    }
    setSaving(true);
    try {
      if (editingTpl.id) {
        await api.put(`/api/comment-guide/templates/${editingTpl.id}`, editingTpl);
      } else {
        await api.post('/api/comment-guide/templates', editingTpl);
      }
      setEditingTpl({ id: '', category: tplCategoryFilter === 'all' ? 'attached_cart' : tplCategoryFilter, name: '', content: '' });
      await onReloadAll?.();
      notify?.('引导文案模板已保存', 'success');
    } catch (err) {
      notify?.(err.message || '保存模板失败', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteTemplate = async (id) => {
    if (!await confirm('确定删除该评论区引导文案模板？')) return;
    try {
      await api.del(`/api/comment-guide/templates/${id}`);
      await onReloadAll?.();
      notify?.('已删除模板', 'success');
    } catch (err) {
      notify?.(err.message || '删除失败', 'error');
    }
  };

  const insertVar = (token) => {
    setEditingTpl((prev) => ({ ...prev, content: `${prev.content || ''}${token}` }));
  };

  const handleSaveJianyingPreset = async () => {
    if (!editingPreset?.name?.trim()) {
      notify?.('请填写剪映预设名称', 'error');
      return;
    }
    setSaving(true);
    try {
      const next = editingPreset.id && jyPresets.some((p) => p.id === editingPreset.id)
        ? jyPresets.map((p) => (p.id === editingPreset.id ? editingPreset : p))
        : [...jyPresets, { ...editingPreset, id: editingPreset.id || `preset_${Date.now()}` }];
      const res = await api.put('/api/settings/jianying-presets', { presets: next });
      const savedList = res?.presets || next;
      setJyPresets(savedList);
      const cur = savedList.find((p) => p.name === editingPreset.name) || savedList[savedList.length - 1];
      if (cur) setEditingPreset({ ...cur });
      await onReloadAll?.();
      notify?.('剪映预设配置已保存', 'success');
    } catch (err) {
      notify?.(err.message || '保存剪映预设失败', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteJianyingPreset = async (id) => {
    if (!await confirm('确定删除该剪映预设配置？')) return;
    const next = jyPresets.filter((p) => p.id !== id);
    try {
      const res = await api.put('/api/settings/jianying-presets', { presets: next });
      const savedList = res?.presets || next;
      setJyPresets(savedList);
      setEditingPreset(savedList[0] ? { ...savedList[0] } : null);
      await onReloadAll?.();
      notify?.('已删除剪映预设', 'success');
    } catch (err) {
      notify?.(err.message || '删除失败', 'error');
    }
  };

  const renderModelCard = (row, emptyProviderLabel = '跟随通用设置', emptyModelLabel = '请选择模型') => {
    const matchedProviders = providersByKind(row.kind);
    const models = getModelsForProvider(modelForm[row.pKey], row.kind);
    return (
      <div key={row.pKey} className="rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-3 space-y-2 flex flex-col justify-between">
        <div>
          <div className="text-xs font-bold text-slate-800 truncate" title={row.title}>{row.title}</div>
          <div className="mt-0.5 text-[11px] text-slate-500 line-clamp-1" title={row.desc}>{row.desc}</div>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div>
            <label htmlFor={row.pKey} className="mb-0.5 block text-[11px] font-semibold text-slate-600">供应商</label>
            <select
              id={row.pKey}
              value={modelForm[row.pKey]}
              onChange={(e) => {
                const nextPid = e.target.value;
                const nextModels = getModelsForProvider(nextPid, row.kind);
                setModelForm((prev) => ({
                  ...prev,
                  [row.pKey]: nextPid,
                  [row.mKey]: nextModels[0] || '',
                }));
              }}
              className="wb-select w-full py-1.5 text-xs"
            >
              <option value="">{emptyProviderLabel}</option>
              {matchedProviders.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor={row.mKey} className="mb-0.5 block text-[11px] font-semibold text-slate-600">启用模型</label>
            <select
              id={row.mKey}
              value={modelForm[row.mKey]}
              onChange={(e) => setModelForm((prev) => ({ ...prev, [row.mKey]: e.target.value }))}
              className="wb-select w-full py-1.5 text-xs"
            >
              <option value="">{emptyModelLabel}</option>
              {models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>
    );
  };

  const copyRow = LLM_ROWS.find((r) => r.pKey === 'copy_llm_provider_id');
  const recReviewRow = LLM_ROWS.find((r) => r.pKey === 'recreation_review_llm_provider_id');
  const recWriteRow = LLM_ROWS.find((r) => r.pKey === 'recreation_write_llm_provider_id');
  const routineRow = LLM_ROWS.find((r) => r.pKey === 'routine_llm_provider_id');
  const storyboardRow = LLM_ROWS.find((r) => r.pKey === 'storyboard_llm_provider_id');
  const calibrationRow = LLM_ROWS.find((r) => r.pKey === 'calibration_llm_provider_id');
  const generalRow = { kind: 'llm', title: '通用兜底 LLM', desc: '文案、分镜或校准未单独选择时使用', pKey: 'llm_provider_id', mKey: 'llm_model' };
  const imageRow = { kind: 'image', title: '生图模型 (Image)', desc: '用于分镜插画、封面图与独立生图实验室', pKey: 'image_provider_id', mKey: 'image_model' };
  const audioRow = { kind: 'audio', title: '配音模型 (Audio / TTS)', desc: '用于分镜批量 AI 配音与独立配音实验室', pKey: 'audio_provider_id', mKey: 'audio_model' };

  return (
    <div className="mx-auto w-full max-w-[1680px] space-y-3">
      {/* Header + Tabs */}
      <div className="wb-card flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div>
          <h1 className="text-base font-bold text-slate-800">系统设置</h1>
          <p className="text-[11px] text-slate-500">统一管理模型供应商、默认模型、评论区引导模板与本地路径</p>
        </div>
        <SegGroup options={TABS} value={tab} onChange={setTab} size="md" />
      </div>

      {/* TAB 1: 模型设置 */}
      {tab === 'models' ? (
        <div className="wb-card p-4 space-y-4">
          {/* Top Action Bar with Concurrency + Save */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E5E9F2] pb-3">
            <div>
              <h2 className="text-sm font-bold text-slate-800">默认模型与并发设置</h2>
              <p className="text-[11px] text-slate-500">按业务阶段分组配置，修改后点击右侧保存立即生效</p>
            </div>
            <div className="flex flex-wrap items-center gap-2.5">
              {[['text_concurrency', '文本并发'], ['image_concurrency', '生图并发'], ['tts_concurrency', '配音并发']].map(([key, label]) => (
                <label key={key} className="inline-flex items-center gap-1.5 rounded-lg border border-[#DCE2EE] bg-[#F8FAFC] px-2.5 py-1 text-xs font-semibold text-slate-700">
                  <span>{label}</span>
                  <input
                    type="number"
                    min={1}
                    max={8}
                    step={1}
                    value={modelForm[key]}
                    onChange={(event) => setModelForm((previous) => ({ ...previous, [key]: event.target.value }))}
                    className="wb-input w-14 py-0.5 px-1.5 text-center text-xs"
                  />
                </label>
              ))}
              <button
                type="button"
                disabled={saving}
                onClick={() => handleSaveSettings(modelForm)}
                className="wb-btn-primary py-1.5 px-3.5 text-xs"
              >
                {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                保存模型设置
              </button>
            </div>
          </div>

          {/* Group 1: 图书二创与文案模型 */}
          <div className="space-y-2">
            <div className="text-xs font-bold text-slate-700">一、图书二创与文案模型</div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
              {[recReviewRow, recWriteRow, copyRow, routineRow].filter(Boolean).map((row) => renderModelCard(row, '跟随通用设置'))}
            </div>
          </div>

          {/* Group 2: 视频制作与媒体模型 */}
          <div className="space-y-2">
            <div className="text-xs font-bold text-slate-700">二、视频制作与媒体模型</div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
              {renderModelCard(storyboardRow, '跟随通用设置')}
              {renderModelCard(imageRow, '请选择供应商')}
              {renderModelCard(audioRow, '请选择供应商')}
            </div>
          </div>

          <section aria-label="视频抓取与转写" className="space-y-2.5 rounded-xl border border-slate-200 bg-white p-3.5">
            <h3 className="text-xs font-bold text-slate-800">视频抓取与转写</h3>
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              <label className="space-y-1 text-xs font-medium text-slate-700">
                <span>默认转写引擎</span>
                <select value={modelForm.default_asr_engine} className="wb-select w-full text-xs"
                  onChange={(e) => setModelForm((p) => ({ ...p, default_asr_engine: e.target.value }))}>
                  <option value="local_whisper">本地 / 自建 Whisper</option>
                  <option value="bailian">阿里云百炼语音识别</option>
                  <option value="doubao">豆包云端语音识别</option>
                </select>
              </label>
              <label className="space-y-1 text-xs font-medium text-slate-700">
                <span className="inline-flex items-center gap-1.5">
                  <span>百炼默认语音识别模型</span>
                  {settings?.intake_config?.has_bailian_key ? (
                    <span className="rounded bg-emerald-50 px-1.5 py-0.2 text-[10px] font-semibold text-emerald-700">已填Key</span>
                  ) : (
                    <span className="rounded bg-amber-50 px-1.5 py-0.2 text-[10px] font-semibold text-amber-700">未填Key</span>
                  )}
                </span>
                <select value={modelForm.bailian_asr_model} className="wb-select w-full text-xs"
                  onChange={(e) => setModelForm((p) => ({ ...p, bailian_asr_model: e.target.value }))}>
                  {modelForm.bailian_asr_model && !bailianCatalog(settings).some((item) => item.value === modelForm.bailian_asr_model) && (
                    <option value={modelForm.bailian_asr_model}>{modelForm.bailian_asr_model}（自定义）</option>
                  )}
                  {bailianCatalog(settings).map((item) => (
                    <option key={item.value} value={item.value}>{item.label}</option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-xs font-medium text-slate-700">
                <span>封面文字识别模型</span>
                <select value={modelForm.intake_vision_model} className="wb-select w-full text-xs"
                  onChange={(e) => setModelForm((p) => ({ ...p, intake_vision_model: e.target.value }))}>
                  <option value="">不自动识别</option>
                  {modelForm.intake_vision_model && !providerModelOptions(providers, 'vision').some(({ value }) => value === modelForm.intake_vision_model) && (
                    <option value={modelForm.intake_vision_model}>当前模型已停用，请重新选择</option>
                  )}
                  {providerModelOptions(providers, 'vision').map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
            </div>
            <WhisperConnection form={modelForm} setForm={setModelForm} presets={settings?.whisper_models || []} />
            <button type="button" className="text-xs font-medium text-indigo-700 hover:underline" onClick={() => setTab('paths')}>
              配置哼哼猫、豆包与阿里云百炼密钥
            </button>
            <div className="grid gap-2 sm:grid-cols-2">
              {renderModelCard(calibrationRow, '跟随通用设置')}
              <label className="flex items-center gap-1.5 text-xs text-slate-700">
                <input type="checkbox" checked={modelForm.intake_ai_calibrate}
                  onChange={(e) => setModelForm((p) => ({ ...p, intake_ai_calibrate: e.target.checked }))} />
                一键转写后自动用 AI 校准
              </label>
            </div>
          </section>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs">
            <span className="font-semibold text-slate-800">AI 分镜默认镜数</span>
            {[['storyboard_min_shots', '最少'], ['storyboard_max_shots', '最多']].map(([key, label]) => (
              <label key={key} className="inline-flex items-center gap-1.5 text-slate-700">
                {label}
                <input type="number" min={1} max={100} step={1} placeholder="自动"
                  value={modelForm[key]} className="wb-input w-16 py-1 text-xs"
                  onChange={(event) => setModelForm((previous) => ({ ...previous, [key]: event.target.value }))} />
              </label>
            ))}
            <span className="text-[11px] text-slate-500">留空时按文案长度计算</span>
          </div>

          {/* Group 3: 通用兜底 LLM (Single compact row) */}
          <div className="grid grid-cols-1 items-center gap-3 rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] px-3.5 py-2.5 md:grid-cols-12">
            <div className="md:col-span-4">
              <span className="text-xs font-bold text-slate-800">{generalRow.title}</span>
              <span className="ml-2 text-[11px] text-slate-500">{generalRow.desc}</span>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 md:col-span-8">
              <select
                id={generalRow.pKey}
                aria-label="通用兜底供应商"
                value={modelForm[generalRow.pKey]}
                onChange={(e) => {
                  const nextPid = e.target.value;
                  const nextModels = getModelsForProvider(nextPid, generalRow.kind);
                  setModelForm((prev) => ({
                    ...prev,
                    [generalRow.pKey]: nextPid,
                    [generalRow.mKey]: nextModels[0] || '',
                  }));
                }}
                className="wb-select w-full py-1.5 text-xs"
              >
                <option value="">请选择供应商</option>
                {providersByKind('llm').map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
              <select
                id={generalRow.mKey}
                aria-label="通用兜底启用模型"
                value={modelForm[generalRow.mKey]}
                onChange={(e) => setModelForm((prev) => ({ ...prev, [generalRow.mKey]: e.target.value }))}
                className="wb-select w-full py-1.5 text-xs"
              >
                <option value="">请选择模型</option>
                {getModelsForProvider(modelForm[generalRow.pKey], 'llm').map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </div>
          </div>

          {/* Group 4: Legacy multi-round copy rewrite (Collapsed by default) */}
          <details className="rounded-xl border border-[#DCE2EE] bg-white p-3">
            <summary className="cursor-pointer text-xs font-bold text-slate-700 select-none">
              三、旧版多轮跨模型改写（3~4 轮接力）与文PP门禁设置（按需展开）
            </summary>
            <div className="mt-3 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-[#F8FAFC] px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center gap-3">
                  <label className="inline-flex items-center gap-2 font-semibold text-slate-700">
                    <span>默认改写轮数</span>
                    <select
                      aria-label="默认改写轮数"
                      value={modelForm.copy_rewrite_rounds}
                      onChange={(e) => setModelForm((prev) => ({ ...prev, copy_rewrite_rounds: Number(e.target.value) === 4 ? 4 : 3 }))}
                      className="wb-select w-auto py-1 text-xs"
                    >
                      <option value={3}>3 轮（推荐）</option>
                      <option value={4}>4 轮（含终审收口）</option>
                    </select>
                  </label>
                  <label className="inline-flex items-center gap-1.5 font-medium text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(modelForm.copy_strict_wenpp_gate)}
                      onChange={(e) => setModelForm((prev) => ({ ...prev, copy_strict_wenpp_gate: e.target.checked }))}
                      className="rounded border-slate-300 text-[#0D9488] focus:ring-[#0D9488]"
                    />
                    <span>开启文PP &lt;10% 强门禁（未达标不允许确认/拆镜）</span>
                  </label>
                </div>
                <span className="text-[11px] text-slate-500">留空轮次将自动沿用上方「文案 LLM」</span>
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {COPY_REWRITE_ROUND_ROWS.map((row) => renderModelCard(row, '沿用文案 LLM', '沿用文案 LLM'))}
              </div>
            </div>
          </details>
        </div>
      ) : null}

      {/* TAB 2: 供应商设置 */}
      {tab === 'providers' ? (
        <div className="space-y-4">
          <div className="wb-card flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <label className="inline-flex items-center gap-1.5 font-semibold text-slate-700">
                <span>1 美元兑换人民币</span>
                <input
                  type="text"
                  inputMode="decimal"
                  aria-label="美元兑人民币汇率"
                  value={usdToCny}
                  onChange={(e) => setUsdToCny(e.target.value)}
                  className="wb-input w-20 py-1 px-2 text-center text-xs"
                />
              </label>
              {settings?.doubao_asr_resource_id ? (
                <div className="inline-flex items-center gap-1.5 border-l border-slate-200 pl-3 font-medium text-slate-700">
                  <span>豆包转写 ({settings.doubao_asr_resource_id})</span>
                  <select
                    aria-label="豆包转写币种"
                    value={doubaoAsrPrice.currency}
                    onChange={(e) => setDoubaoAsrPrice((p) => ({ ...p, currency: e.target.value }))}
                    className="wb-input w-14 py-1 px-1.5 text-xs"
                  >
                    <option value="CNY">¥</option>
                    <option value="USD">$</option>
                  </select>
                  <input
                    type="text"
                    inputMode="decimal"
                    placeholder="单价"
                    aria-label="豆包转写每分钟单价"
                    value={doubaoAsrPrice.price}
                    onChange={(e) => setDoubaoAsrPrice((p) => ({ ...p, price: e.target.value }))}
                    className="wb-input w-20 py-1 px-2 text-xs"
                  />
                  <span className="text-slate-500">/分钟</span>
                </div>
              ) : null}
              <span className="text-[11px] text-slate-500">
                勾选启用模型后可直接在其右侧填单价（留空暂不计费，填 0 为免费，本地 Whisper 记 ¥0）
              </span>
            </div>
            <button
              type="button"
              disabled={savingCosts}
              onClick={handleSaveGlobalCosts}
              className="wb-btn-secondary py-1 px-3 text-xs"
            >
              {savingCosts ? '保存中…' : '保存汇率'}
            </button>
          </div>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Provider list */}
          <div className="wb-card p-4 space-y-3 lg:col-span-5">
            <div className="flex items-center justify-between">
              <span className="text-sm font-bold text-slate-800">已配置供应商 ({providers.length})</span>
              <button
                type="button"
                onClick={() => selectProviderForEdit({ ...EMPTY_PROVIDER })}
                className="wb-btn-primary py-1.5 text-xs"
              >
                <Plus className="h-3.5 w-3.5" />
                添加供应商
              </button>
            </div>

            <div className="space-y-2">
              {!providers.length ? (
                <div className="rounded-xl border border-dashed border-slate-200 py-10 text-center text-xs text-slate-400">
                  暂无供应商，点击右上角添加
                </div>
              ) : (
                providers.map((p) => {
                  const active = editingProvider?.id === p.id;
                  return (
                    <div
                      key={p.id}
                      onClick={() => selectProviderForEdit(p)}
                      className={`cursor-pointer rounded-xl border p-3 transition ${
                        active
                          ? 'bg-[#EEF2FF] border-[#6366F1]'
                          : 'bg-white border-[#E5E9F2] hover:bg-slate-50'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="font-semibold text-sm text-slate-800 truncate">{p.name}</span>
                          {p.has_key ? (
                            <span className="shrink-0 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 border border-emerald-200">
                              已配 Key
                            </span>
                          ) : null}
                        </div>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              selectProviderForEdit(p);
                            }}
                            className="rounded p-1 text-slate-400 hover:bg-white hover:text-[#4338CA]"
                          >
                            <Edit3 className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleDeleteProvider(p.id);
                            }}
                            className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-500"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                      <div className="mt-1 truncate text-xs text-slate-500 font-mono">{p.base_url}</div>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        {(p.kinds || []).map((k) => (
                          <span
                            key={k}
                            className="rounded bg-[#EEF2FF] px-1.5 py-0.5 text-[10px] font-semibold uppercase text-[#4338CA]"
                          >
                            {k === 'tts' ? 'AUDIO' : k}
                          </span>
                        ))}
                        <span className="text-[11px] text-slate-400">
                          已启用 {(p.enabled_models || []).length} 个模型
                        </span>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>

          {/* Provider Editor */}
          <div className="wb-card p-5 lg:col-span-7">
            {!editingProvider ? (
              <div className="flex h-full min-h-[320px] flex-col items-center justify-center text-slate-400">
                <KeyRound className="mb-2 h-8 w-8 opacity-40" />
                <p className="text-sm">选择左侧供应商编辑，或点击「添加供应商」新建</p>
              </div>
            ) : (() => {
              const allModels = Array.from(
                new Set([
                  ...(editingProvider.enabled_models || []),
                  ...(editingProvider.available_models || []),
                ])
              );
              const kw = modelSearch.trim().toLowerCase();
              const filteredModels = allModels.filter((m) => {
                if (onlyEnabledModels && !(editingProvider.enabled_models || []).includes(m)) {
                  return false;
                }
                if (!kw) return true;
                return m.toLowerCase().includes(kw);
              });
              return (
              <div className="space-y-4">
                <div className="flex items-center justify-between border-b border-[#E5E9F2] pb-3">
                  <div className="flex items-center gap-2">
                    <h2 className="text-sm font-bold text-slate-800">
                      {editingProvider.id ? `编辑供应商：${editingProvider.name || editingProvider.id}` : '新增供应商'}
                    </h2>
                    {editingProvider.has_key ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 border border-emerald-200">
                        <CheckCircle2 className="h-3 w-3" />
                        密钥已保存
                      </span>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    onClick={() => setEditingProvider(null)}
                    className="text-xs text-slate-400 hover:text-slate-600"
                  >
                    收起
                  </button>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">供应商名称</label>
                    <input
                      type="text"
                      value={editingProvider.name}
                      onChange={(e) => setEditingProvider((p) => ({ ...p, name: e.target.value }))}
                      placeholder="例如：OpenAI 中转 / 硅基流动 / 本地网关"
                      className="wb-input"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">支持能力（可多选）</label>
                    <SegGroup
                      multiple
                      size="sm"
                      value={editingProvider.kinds || []}
                      onChange={(kinds) => setEditingProvider((p) => ({ ...p, kinds }))}
                      options={[
                        { value: 'llm', label: 'LLM 文本' },
                        { value: 'image', label: 'Image 生图' },
                        { value: 'audio', label: 'Audio 配音' },
                      ]}
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    接口地址 Base URL（支持 HTTP 与 HTTPS）
                  </label>
                  <input
                    type="text"
                    value={editingProvider.base_url}
                    onChange={(e) => setEditingProvider((p) => ({ ...p, base_url: e.target.value }))}
                    placeholder="http://127.0.0.1:8000/v1 或 https://api.example.com/v1"
                    className="wb-input font-mono text-xs"
                  />
                </div>

                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <label className="text-xs font-semibold text-slate-600">API Key</label>
                    {editingProvider.has_key ? (
                      <span className="text-[11px] font-medium text-emerald-600">✓ 已安全存储，留空则保持原密钥不变</span>
                    ) : null}
                  </div>
                  <input
                    type="password"
                    value={editingProvider.api_key || ''}
                    onChange={(e) => setEditingProvider((p) => ({ ...p, api_key: e.target.value }))}
                    placeholder={editingProvider.has_key ? '已保存密钥（留空保持不变，输入则覆盖）' : 'sk-...'}
                    className="wb-input font-mono text-xs"
                  />
                </div>

                {/* Fetch, search & multi-check enabled models */}
                <div className="rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-3.5 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-700">
                      勾选要启用的模型（显示 {filteredModels.length} / 共 {allModels.length} 个 · 已启用 {(editingProvider.enabled_models || []).length} 个）
                    </span>
                    <button
                      type="button"
                      disabled={fetchingModels}
                      onClick={handleFetchProviderModels}
                      className="wb-btn-secondary py-1 text-xs"
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${fetchingModels ? 'animate-spin' : ''}`} />
                      拉取模型列表
                    </button>
                  </div>

                  {/* Search & Filter Row */}
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="relative flex-1 min-w-[180px]">
                      <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                      <input
                        type="text"
                        value={modelSearch}
                        onChange={(e) => setModelSearch(e.target.value)}
                        placeholder="搜索模型关键词（如 deepseek / gemini / gpt / speech）..."
                        className="wb-input pl-8 pr-7 py-1.5 text-xs"
                      />
                      {modelSearch ? (
                        <button
                          type="button"
                          onClick={() => setModelSearch('')}
                          className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:text-slate-600"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      onClick={() => setOnlyEnabledModels((v) => !v)}
                      className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
                        onlyEnabledModels
                          ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA]'
                          : 'bg-white border-[#DCE2EE] text-slate-600 hover:bg-slate-50'
                      }`}
                    >
                      仅看已启用
                    </button>
                  </div>

                  {/* Manual add model */}
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      value={manualModel}
                      onChange={(e) => setManualModel(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          handleAddManualModel();
                        }
                      }}
                      placeholder="或手动输入模型 ID 添加（回车确认）"
                      className="wb-input flex-1 py-1.5 font-mono text-xs"
                    />
                    <button
                      type="button"
                      onClick={handleAddManualModel}
                      className="wb-btn-secondary py-1.5 text-xs"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      添加模型
                    </button>
                  </div>

                  <div className="max-h-72 overflow-y-auto grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {!filteredModels.length ? (
                      <div className="col-span-full rounded-lg border border-dashed border-slate-200 bg-white py-5 text-center text-xs text-slate-400">
                        {allModels.length
                          ? `未找到包含「${modelSearch}」的模型，请换个关键词试试`
                          : '暂无模型，点击右上角「拉取模型列表」或手动添加'}
                      </div>
                    ) : (
                      filteredModels.map((m) => {
                        const checked = (editingProvider.enabled_models || []).includes(m);
                        if (!checked) {
                          return (
                            <button
                              key={m}
                              type="button"
                              onClick={() => toggleEnabledModel(m)}
                              className="flex items-center gap-2 rounded-lg border border-[#DCE2EE] bg-white px-2.5 py-1.5 text-left text-xs text-slate-600 transition hover:bg-slate-50"
                            >
                              <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded border border-slate-300 bg-white" />
                              <span className="truncate font-mono" title={m}>{m}</span>
                            </button>
                          );
                        }
                        const draft = getModelPriceDraft(m);
                        return (
                          <div
                            key={m}
                            className="sm:col-span-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#6366F1] bg-[#EEF2FF]/75 px-2.5 py-2 text-xs"
                          >
                            <button
                              type="button"
                              onClick={() => toggleEnabledModel(m)}
                              className="flex min-w-0 items-center gap-2 text-left font-semibold text-[#4338CA]"
                            >
                              <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded border border-[#6366F1] bg-[#6366F1] text-white">
                                <Check className="h-3 w-3" />
                              </span>
                              <span className="truncate font-mono" title={m}>{m}</span>
                            </button>
                            <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-700">
                              <select
                                aria-label={`${m} 计费类型`}
                                value={draft.kind}
                                onChange={(e) => patchModelPrice(m, { kind: e.target.value })}
                                className="wb-input w-20 bg-white py-0.5 px-1.5 text-[11px]"
                              >
                                {Object.entries(COST_KINDS).map(([k, label]) => (
                                  <option key={k} value={k}>{label}</option>
                                ))}
                              </select>
                              <select
                                aria-label={`${m} 币种`}
                                value={draft.currency}
                                onChange={(e) => patchModelPrice(m, { currency: e.target.value })}
                                className="wb-input w-12 bg-white py-0.5 px-1 text-[11px]"
                              >
                                <option value="CNY">¥</option>
                                <option value="USD">$</option>
                              </select>
                              {draft.kind === 'tts' ? (
                                <select
                                  aria-label={`${m} 计费单位`}
                                  value={draft.unit}
                                  onChange={(e) => patchModelPrice(m, { unit: e.target.value })}
                                  className="wb-input w-20 bg-white py-0.5 px-1 text-[11px]"
                                >
                                  {COST_UNITS.tts.map(([u, label]) => (
                                    <option key={u} value={u}>{label}</option>
                                  ))}
                                </select>
                              ) : null}
                              {draft.kind === 'llm' ? (
                                <>
                                  <input
                                    type="text"
                                    inputMode="decimal"
                                    placeholder="输入"
                                    aria-label={`${m} 输入单价`}
                                    value={draft.input ?? ''}
                                    onChange={(e) => patchModelPrice(m, { input: e.target.value })}
                                    className="wb-input w-16 bg-white py-0.5 px-1.5 text-xs"
                                  />
                                  <span className="text-slate-400">/</span>
                                  <input
                                    type="text"
                                    inputMode="decimal"
                                    placeholder="输出"
                                    aria-label={`${m} 输出单价`}
                                    value={draft.output ?? ''}
                                    onChange={(e) => patchModelPrice(m, { output: e.target.value })}
                                    className="wb-input w-16 bg-white py-0.5 px-1.5 text-xs"
                                  />
                                  <span className="text-slate-500">/百万Token</span>
                                </>
                              ) : (
                                <>
                                  <input
                                    type="text"
                                    inputMode="decimal"
                                    placeholder="单价"
                                    aria-label={`${m} 单价`}
                                    value={draft.price ?? ''}
                                    onChange={(e) => patchModelPrice(m, { price: e.target.value })}
                                    className="wb-input w-16 bg-white py-0.5 px-1.5 text-xs"
                                  />
                                  {draft.kind !== 'tts' ? (
                                    <span className="text-slate-500">{draft.kind === 'image' ? '/张' : '/分钟'}</span>
                                  ) : null}
                                </>
                              )}
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>

                {(editingProvider.enabled_models || []).length > 0 ? (
                  <details className="rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-3.5 text-xs">
                    <summary className="cursor-pointer font-bold text-slate-700 select-none">
                      逐模型能力声明（{editingProvider.enabled_models.length} 个已启用模型）
                    </summary>
                    <p className="mt-1.5 text-[11px] text-slate-500">
                      工作台和系统默认下拉仅读取已声明的能力，未勾选的能力不会被误猜入工具。
                    </p>
                    <div className="mt-3 space-y-2 max-h-64 overflow-y-auto">
                      {editingProvider.enabled_models.map((modelName) => {
                        const selected =
                          editingProvider.model_capabilities?.[modelName] ??
                          editingProvider.declared_models?.[modelName] ??
                          [];
                        return (
                          <div
                            key={modelName}
                            className="rounded-lg border border-[#E5E9F2] bg-white p-2.5 space-y-2"
                          >
                            <div className="font-mono text-xs font-semibold text-slate-800 break-all">
                              {modelName}
                            </div>
                            <div className="flex flex-wrap gap-2">
                              {Object.entries({
                                llm: '文案 LLM',
                                image: '生图 Image',
                                tts: '配音 TTS',
                                vision: '图片识别 OCR',
                                image_text: '带字封面直出',
                              }).map(([kind, label]) => {
                                const checked = selected.includes(kind);
                                return (
                                  <label
                                    key={kind}
                                    className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] transition select-none ${
                                      checked
                                        ? 'border-[#6366F1] bg-[#EEF2FF] font-semibold text-[#4338CA]'
                                        : 'border-[#DCE2EE] bg-[#F8FAFC] text-slate-600 hover:bg-slate-100'
                                    }`}
                                  >
                                    <input
                                      type="checkbox"
                                      checked={checked}
                                      className="rounded border-slate-300 text-[#6366F1] focus:ring-[#6366F1]"
                                      onChange={(event) => {
                                        const next = event.target.checked
                                          ? Array.from(new Set([...selected, kind]))
                                          : selected.filter((value) => value !== kind);
                                        setEditingProvider((old) => ({
                                          ...old,
                                          model_capabilities: { ...old.model_capabilities, [modelName]: next },
                                        }));
                                      }}
                                    />
                                    <span>{label}</span>
                                  </label>
                                );
                              })}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </details>
                ) : null}
                <div className="flex justify-end gap-2 pt-2">
                  <button type="button" disabled={saving} onClick={handleSaveProvider} className="wb-btn-primary">
                    {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                    保存供应商
                  </button>
                </div>
              </div>
              );
            })()}
          </div>
          </div>
        </div>
      ) : null}

      {/* TAB 2.5: 剪映配置预设 */}
      {tab === 'jianying' ? (
        <div className="space-y-4">
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="wb-card p-4 space-y-2.5 lg:col-span-4">
            <div className="flex items-center justify-between">
              <span className="text-sm font-bold text-slate-800">剪映预设方案 ({jyPresets.length})</span>
              <button
                type="button"
                onClick={() =>
                  setEditingPreset({
                    id: '',
                    name: '新建剪映预设',
                    description: '',
                    subtitle_preset: 'reference',
                    subtitle_font: 'default',
                    subtitle_size: 12,
                    subtitle_y: -0.215,
                    subtitle_color: '#FFDE00',
                    subtitle_bold: false,
                    subtitle_border_width: 0,
                    subtitle_background: true,
                    subtitle_single_line: true,
                    subtitle_max_chars: 9,
                    dynamics_template: { animation: ['缩放'], motion: [], strength: 1.0 },
                    bgm_mode: 'auto_reference',
                    bgm_volume: 3.0,
                    bgm_fade: 2.0,
                    disclaimer_enabled: true,
                    disclaimer_text: '图片由AI生成与网络下载\n科普视频，无不良引导',
                  })
                }
                className="wb-btn-primary py-1.5 text-xs"
              >
                <Plus className="h-3.5 w-3.5" />
                新建预设
              </button>
            </div>
            <div className="space-y-2">
              {jyPresets.map((p) => (
                <div
                  key={p.id}
                  onClick={() => setEditingPreset({ ...p })}
                  className={`cursor-pointer rounded-xl border p-3 transition ${
                    editingPreset?.id === p.id
                      ? 'bg-[#EEF2FF] border-[#6366F1]'
                      : 'bg-white border-[#E5E9F2] hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-800">{p.name}</span>
                    {jyPresets.length > 1 ? (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteJianyingPreset(p.id);
                        }}
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-500"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    ) : null}
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500 line-clamp-2">{p.description || '自定义剪映字幕与动态参数'}</p>
                  <div className="mt-1.5 flex flex-wrap gap-1 text-[10px]">
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                      字体: {p.subtitle_font === 'default' ? '剪映默认字体' : p.subtitle_font}
                    </span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                      字号 {p.subtitle_size}
                    </span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                      运镜 {(p.dynamics_template?.motion?.length
                        ? p.dynamics_template.motion.map((m) => motionOptions.find((x) => x.value === m)?.label || m)
                        : p.dynamics_template?.animation?.length
                        ? p.dynamics_template.animation
                        : ['静止']
                      ).join('/')}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="wb-card p-5 space-y-4 lg:col-span-8">
            {!editingPreset ? (
              <div className="py-16 text-center text-xs text-slate-400">选择左侧预设进行编辑</div>
            ) : (
              <>
                <div className="flex items-center justify-between border-b border-[#E5E9F2] pb-3">
                  <h2 className="text-sm font-bold text-slate-800">编辑剪映预设：{editingPreset.name}</h2>
                  <button type="button" disabled={saving} onClick={handleSaveJianyingPreset} className="wb-btn-primary py-1.5 text-xs">
                    {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                    保存预设
                  </button>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">预设名称</label>
                    <input
                      type="text"
                      value={editingPreset.name || ''}
                      onChange={(e) => setEditingPreset((p) => ({ ...p, name: e.target.value }))}
                      className="wb-input text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">说明</label>
                    <input
                      type="text"
                      value={editingPreset.description || ''}
                      onChange={(e) => setEditingPreset((p) => ({ ...p, description: e.target.value }))}
                      className="wb-input text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">字幕样式基线（原版）</label>
                    <SegGroup
                      size="xs"
                      value={editingPreset.subtitle_preset || 'reference'}
                      onChange={(v) => setEditingPreset((p) => ({ ...p, subtitle_preset: v }))}
                      options={[
                        { value: 'reference', label: '原版推荐（黄字黑底）' },
                        { value: 'legacy', label: '原版经典（白字描边）' },
                      ]}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">字幕字体（原版内置）</label>
                    <select
                      value={editingPreset.subtitle_font || 'default'}
                      onChange={(e) => setEditingPreset((p) => ({ ...p, subtitle_font: e.target.value }))}
                      className="wb-select w-full text-xs"
                    >
                      {subtitleFonts.map((f) => (
                        <option key={f.value} value={f.value}>
                          {f.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">字号（剪映原生字号，推荐 7~14）</label>
                    <input
                      type="number"
                      step="0.5"
                      value={editingPreset.subtitle_size ?? 12}
                      onChange={(e) => setEditingPreset((p) => ({ ...p, subtitle_size: parseFloat(e.target.value) || 12 }))}
                      className="wb-input text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">单行最大字数</label>
                    <input
                      type="number"
                      min={5}
                      max={20}
                      value={editingPreset.subtitle_max_chars ?? 9}
                      onChange={(e) => setEditingPreset((p) => ({ ...p, subtitle_max_chars: Number(e.target.value) || 9 }))}
                      className="wb-input text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">字幕颜色</label>
                    <input
                      type="color"
                      value={editingPreset.subtitle_color || '#FFDE00'}
                      onChange={(e) => setEditingPreset((p) => ({ ...p, subtitle_color: e.target.value }))}
                      className="h-9 w-full cursor-pointer rounded-lg border border-[#DCE2EE] bg-white p-1"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">画面动态（原版运镜）</label>
                    <select
                      value={
                        editingPreset.dynamics_template?.motion?.length
                          ? `motion:${editingPreset.dynamics_template.motion[0]}`
                          : editingPreset.dynamics_template?.animation?.length
                          ? `anim:${editingPreset.dynamics_template.animation[0]}`
                          : 'none'
                      }
                      onChange={(e) => {
                        const val = e.target.value;
                        const strength = Number(editingPreset.dynamics_template?.strength ?? 1.0);
                        setEditingPreset((p) => ({
                          ...p,
                          dynamics_template:
                            val === 'none'
                              ? { animation: [], motion: [], strength }
                              : val.startsWith('motion:')
                              ? { animation: [], motion: [val.slice(7)], strength }
                              : { animation: [val.slice(5)], motion: [], strength },
                        }));
                      }}
                      className="wb-select w-full text-xs"
                    >
                      <optgroup label="无">
                        <option value="none">静止（无动态）</option>
                      </optgroup>
                      <optgroup label="剪映原生动画">
                        {animationOptions.map((a) => (
                          <option key={a.value} value={`anim:${a.value}`}>
                            {a.label}
                          </option>
                        ))}
                      </optgroup>
                      <optgroup label="关键帧运镜">
                        {motionOptions.map((m) => (
                          <option key={m.value} value={`motion:${m.value}`}>
                            {m.label}
                          </option>
                        ))}
                      </optgroup>
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">背景音乐策略（原版）</label>
                    <select
                      value={editingPreset.bgm_mode || 'auto_reference'}
                      onChange={(e) => setEditingPreset((p) => ({ ...p, bgm_mode: e.target.value }))}
                      className="wb-select w-full text-xs"
                    >
                      <option value="auto_reference">自动参考配乐（原版默认）</option>
                      <option value="none">不加背景音乐</option>
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-slate-600">
                      配乐增益 ({editingPreset.bgm_volume ?? 3}×) / 结尾淡出 ({editingPreset.bgm_fade ?? 2}s)
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="number"
                        min={0}
                        max={100}
                        value={editingPreset.bgm_volume ?? 3}
                        onChange={(e) => setEditingPreset((p) => ({ ...p, bgm_volume: parseFloat(e.target.value) || 0 }))}
                        className="wb-input text-xs"
                      />
                      <input
                        type="number"
                        step="0.5"
                        min={0}
                        max={10}
                        value={editingPreset.bgm_fade ?? 2}
                        onChange={(e) => setEditingPreset((p) => ({ ...p, bgm_fade: parseFloat(e.target.value) || 0 }))}
                        className="wb-input text-xs"
                      />
                    </div>
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">默认免责声明（支持换行）</label>
                  <textarea
                    rows={2}
                    value={editingPreset.disclaimer_text || ''}
                    onChange={(e) => setEditingPreset((p) => ({ ...p, disclaimer_text: e.target.value }))}
                    className="wb-input text-xs resize-none"
                  />
                </div>
              </>
            )}
          </div>
        </div>

        {/* 剪辑页展示选项筛选（组合动画 / 文字动画全量配置） */}
        {(() => {
          const catalog = settings?.all_jianying_animations || {};
          const cats = [
            ['group_animations', '组合动画（画面/运镜）'],
            ['text_intros', '文字入场动画'],
            ['text_outros', '文字出场动画'],
            ['text_loops', '文字循环动画'],
          ];
          const items = catalog[visAnimTab] || [];
          const q = visAnimQuery.trim().toLowerCase();
          const filtered = q ? items.filter((it) => it.label.toLowerCase().includes(q) || it.value.toLowerCase().includes(q)) : items;
          const selectedSet = new Set(visibleJianyingOpts[visAnimTab] || []);
          const toggleItem = (val) => {
            setVisibleJianyingOpts((prev) => {
              const cur = prev[visAnimTab] || [];
              const next = cur.includes(val) ? cur.filter((x) => x !== val) : [...cur, val];
              return { ...prev, [visAnimTab]: next };
            });
          };
          const selectFiltered = () => {
            setVisibleJianyingOpts((prev) => {
              const cur = new Set(prev[visAnimTab] || []);
              filtered.forEach((it) => cur.add(it.value));
              return { ...prev, [visAnimTab]: Array.from(cur) };
            });
          };
          const clearFiltered = () => {
            const dropSet = new Set(filtered.map((it) => it.value));
            setVisibleJianyingOpts((prev) => ({
              ...prev,
              [visAnimTab]: (prev[visAnimTab] || []).filter((x) => !dropSet.has(x)),
            }));
          };
          const handleSaveVisOpts = async () => {
            setSavingVisOpts(true);
            try {
              await api.put('/api/settings/jianying-visible-options', visibleJianyingOpts);
              await onReload?.();
              notify?.('已保存剪辑页展示选项配置', 'success');
            } catch (err) {
              notify?.(err.message || '保存失败', 'error');
            } finally {
              setSavingVisOpts(false);
            }
          };
          return (
            <div className="wb-card p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-slate-800">剪辑页展示选项筛选（pyJianYingDraft 全量动画）</h3>
                  <p className="text-[11px] text-slate-500">
                    勾选后才会出现在「剪辑」页面的下拉选择中；默认仅保留原版已有的 21 项组合动画。
                  </p>
                </div>
                <button
                  type="button"
                  disabled={savingVisOpts}
                  onClick={handleSaveVisOpts}
                  className="wb-btn-primary py-1.5 px-3 text-xs"
                >
                  {savingVisOpts ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                  保存展示配置
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-1.5 border-b border-[#EEF1F7] pb-2">
                {cats.map(([key, title]) => {
                  const total = (catalog[key] || []).length;
                  const count = (visibleJianyingOpts[key] || []).length;
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => {
                        setVisAnimTab(key);
                        setVisAnimQuery('');
                      }}
                      className={`rounded-lg border px-2.5 py-1 text-xs transition ${
                        visAnimTab === key
                          ? 'border-[#6366F1] bg-[#EEF2FF] font-semibold text-[#4338CA]'
                          : 'border-[#DCE2EE] bg-white text-slate-600 hover:bg-slate-50'
                      }`}
                    >
                      {title} ({count}/{total})
                    </button>
                  );
                })}
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <input
                  type="text"
                  value={visAnimQuery}
                  onChange={(e) => setVisAnimQuery(e.target.value)}
                  placeholder="搜索动画名称..."
                  className="wb-input w-56 py-1 text-xs"
                />
                <div className="flex items-center gap-1.5">
                  <button type="button" onClick={selectFiltered} className="wb-btn-secondary py-1 px-2.5 text-[11px]">
                    全选当前{q ? '筛选' : '分类'}
                  </button>
                  <button type="button" onClick={clearFiltered} className="wb-btn-secondary py-1 px-2.5 text-[11px]">
                    清空当前{q ? '筛选' : '分类'}
                  </button>
                </div>
              </div>
              <div className="max-h-72 overflow-y-auto rounded-lg border border-[#E5E9F2] bg-[#FAFBFD] p-2.5 grid grid-cols-2 gap-1.5 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
                {filtered.map((item) => {
                  const checked = selectedSet.has(item.value);
                  return (
                    <label
                      key={item.value}
                      className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs cursor-pointer transition ${
                        checked
                          ? 'border-[#6366F1]/50 bg-[#EEF2FF]/70 text-[#3730A3] font-medium'
                          : 'border-transparent bg-white text-slate-700 hover:border-slate-200'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleItem(item.value)}
                        className="rounded border-slate-300 text-[#4F46E5]"
                      />
                      <span className="truncate" title={item.label}>
                        {item.label}
                      </span>
                    </label>
                  );
                })}
                {!filtered.length ? (
                  <p className="col-span-full py-6 text-center text-xs text-slate-400">没有匹配的动画项</p>
                ) : null}
              </div>
            </div>
          );
        })()}
        </div>
      ) : null}

      {/* TAB 3: 评论区引导文案 */}
      {tab === 'comment_guides' ? (() => {
        const guideCats = Array.isArray(settings?.comment_guide_categories) ? settings.comment_guide_categories : [];
        const filteredTpls = tplCategoryFilter === 'all'
          ? commentTemplates
          : commentTemplates.filter((t) => (t.category || 'showcase_no_cart') === tplCategoryFilter);
        return (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="wb-card p-4 space-y-2.5 lg:col-span-5">
            <div className="flex items-center justify-between">
              <span className="text-sm font-bold text-slate-800">实战模板库 ({filteredTpls.length}/{commentTemplates.length})</span>
              <button
                type="button"
                onClick={() => setEditingTpl({ id: '', category: tplCategoryFilter === 'all' ? 'attached_cart' : tplCategoryFilter, name: '', content: '' })}
                className="wb-btn-primary py-1.5 text-xs"
              >
                <Plus className="h-3.5 w-3.5" />
                新建模板
              </button>
            </div>
            {guideCats.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => setTplCategoryFilter('all')}
                  className={`rounded-md border px-2 py-0.5 text-[11px] font-medium ${
                    tplCategoryFilter === 'all' ? 'border-indigo-500 bg-indigo-50 text-indigo-800' : 'border-slate-200 bg-white text-slate-600'
                  }`}
                >
                  全部
                </button>
                {guideCats.map((cat) => (
                  <button
                    key={cat.key}
                    type="button"
                    onClick={() => setTplCategoryFilter(cat.key)}
                    className={`rounded-md border px-2 py-0.5 text-[11px] font-medium ${
                      tplCategoryFilter === cat.key ? 'border-indigo-500 bg-indigo-50 text-indigo-800' : 'border-slate-200 bg-white text-slate-600'
                    }`}
                  >
                    {cat.label}
                  </button>
                ))}
              </div>
            )}
            <div className="max-h-[60vh] overflow-y-auto space-y-2 pr-1">
              {filteredTpls.map((tpl) => (
                <div
                  key={tpl.id}
                  onClick={() => setEditingTpl({ category: 'showcase_no_cart', ...tpl })}
                  className={`cursor-pointer rounded-xl border p-3 transition ${
                    editingTpl.id === tpl.id
                      ? 'bg-[#EEF2FF] border-[#6366F1]'
                      : 'bg-white border-[#E5E9F2] hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-800 truncate">{tpl.name}</span>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDeleteTemplate(tpl.id);
                      }}
                      className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-500"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <p className="mt-1 text-xs text-slate-500 line-clamp-2">{tpl.content}</p>
                </div>
              ))}
            </div>
          </div>

          <div className="wb-card p-5 space-y-4 lg:col-span-7">
            <h2 className="text-sm font-bold text-slate-800">
              {editingTpl.id ? '编辑评论区引导文案模板' : '新建评论区引导文案模板'}
            </h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">模板名称</label>
                <input
                  type="text"
                  value={editingTpl.name}
                  onChange={(e) => setEditingTpl((t) => ({ ...t, name: e.target.value }))}
                  placeholder="例如：书单置顶引流 / 人物故事互动"
                  className="wb-input"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">适用场景</label>
                <select
                  value={editingTpl.category || 'showcase_no_cart'}
                  onChange={(e) => setEditingTpl((t) => ({ ...t, category: e.target.value }))}
                  className="wb-select w-full text-xs"
                >
                  {(guideCats.length ? guideCats : [{ key: 'showcase_no_cart', label: '未挂车 · 主页橱窗' }]).map((cat) => (
                    <option key={cat.key} value={cat.key}>{cat.label}</option>
                  ))}
                </select>
              </div>
            </div>
            <div>
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                <label className="text-xs font-semibold text-slate-600">模板正文（支持动态变量）</label>
                <div className="flex flex-wrap items-center gap-1.5">
                  {[
                    { tok: '{book_name}', lbl: '书名' },
                    { tok: '{author}', lbl: '作者' },
                    { tok: '{edition}', lbl: '版本' },
                    { tok: '{publisher}', lbl: '出版社' },
                    { tok: '{person_name}', lbl: '人物' },
                    { tok: '{episode_title}', lbl: '上下集标题' },
                  ].map((v) => (
                    <button
                      key={v.tok}
                      type="button"
                      onClick={() => insertVar(v.tok)}
                      className="rounded-md border border-[#C7D2FE] bg-[#EEF2FF] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#4338CA] hover:bg-[#E0E7FF]"
                    >
                      + {v.tok} ({v.lbl})
                    </button>
                  ))}
                </div>
              </div>
              <textarea
                rows={6}
                value={editingTpl.content}
                onChange={(e) => setEditingTpl((t) => ({ ...t, content: e.target.value }))}
                placeholder="例如：本期聊到的《{book_name}》，关于{person_name}的故事太戳人了！想读原著的朋友直接看置顶链接👇"
                className="wb-input resize-none"
              />
            </div>
            <div className="flex justify-end">
              <button type="button" disabled={saving} onClick={handleSaveTemplate} className="wb-btn-primary">
                <Save className="h-4 w-4" />
                保存模板
              </button>
            </div>
          </div>
        </div>
        );
      })() : null}

      {/* TAB 4: 本地路径与其他 */}
      {tab === 'paths' ? (
        <div className="wb-card p-5 space-y-5">
          {storage ? (
            <div className="space-y-2 border-b border-[#E5E9F2] pb-4">
              <label htmlFor="studio-data-directory" className="block text-xs font-semibold text-slate-600">数据库和工作台数据目录</label>
              <p className="break-all text-xs text-slate-500">当前目录 {storage.current}</p>
              <div className="flex flex-wrap items-center gap-2">
                <input id="studio-data-directory" value={dataDirectory} onChange={(event) => setDataDirectory(event.target.value)}
                  disabled={!storage.selectable || storageBusy || restarting} className="wb-input min-w-0 flex-1 font-mono text-xs" />
                <button type="button" onClick={saveDataDirectory}
                  disabled={!storage.selectable || storageBusy || restarting || !dataDirectory.trim()}
                  className="wb-btn-secondary">保存数据目录</button>
                {storage.pending ? (
                  <button type="button" onClick={restartForMigration} disabled={storageBusy || restarting}
                    className="wb-btn-primary">{restarting ? '正在重启并迁移…' : '重启并迁移'}</button>
                ) : null}
              </div>
              <p className="text-xs text-slate-500">选择空目录。重启时会复制现有数据库和项目数据，并保留原目录。</p>
              {storage.error ? <p role="status" className="break-all text-xs text-rose-700">{storage.error}</p> : null}
            </div>
          ) : null}
          <div>
            <label htmlFor="studio-default-archive" className="mb-1 block text-xs font-semibold text-slate-600">默认素材归档目录</label>
            <input id="studio-default-archive" value={pathForm.archive_root}
              onChange={(event) => setPathForm((previous) => ({ ...previous, archive_root: event.target.value }))}
              placeholder={settings?.default_archive_root || ''} className="wb-input font-mono text-xs" />
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600">剪映草稿根目录 (draft_root)</label>
              <input
                type="text"
                value={pathForm.jianying_draft_root}
                onChange={(e) => setPathForm((p) => ({ ...p, jianying_draft_root: e.target.value }))}
                placeholder="C:\Users\你的用户名\AppData\Local\JianyingPro\User Data\Projects\com.lveditor.draft"
                className="wb-input font-mono text-xs"
              />
            </div>
          </div>


          <div className="border-t border-[#E5E9F2] pt-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-sm font-bold text-slate-800">哼哼猫（视频号解析抓取）</span>
                {settings?.intake_config?.has_hhm_key ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                    <CheckCircle2 className="h-3 w-3" />
                    已导入本机 Key
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">
                    <AlertCircle className="h-3 w-3" />
                    未配置 Key
                  </span>
                )}
              </div>
              <button
                type="button"
                disabled={importingKeys}
                onClick={handleImportLocalKeys}
                className="wb-btn-secondary py-1 text-xs"
              >
                {importingKeys ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                重新从本机导入哼哼猫 / 豆包密钥
              </button>
            </div>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">哼哼猫 API Key</label>
                <input
                  type="password"
                  value={pathForm.henghengmao_api_key}
                  onChange={(e) => setPathForm((p) => ({ ...p, henghengmao_api_key: e.target.value }))}
                  placeholder={
                    settings?.intake_config?.has_hhm_key
                      ? '✓ 已自动导入本机 Key（留空保持不变，输入则覆盖）'
                      : '请输入哼哼猫 API Key'
                  }
                  className="wb-input font-mono text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">哼哼猫接口地址</label>
                <input
                  type="text"
                  value={pathForm.henghengmao_base_url}
                  onChange={(e) => setPathForm((p) => ({ ...p, henghengmao_base_url: e.target.value }))}
                  placeholder="https://api.meowload.net/openapi/v1/extract/post"
                  className="wb-input font-mono text-xs"
                />
              </div>
            </div>
          </div>

          <div className="border-t border-[#E5E9F2] pt-4">
            <div className="mb-3 flex items-center gap-2">
              <span className="text-sm font-bold text-slate-800">豆包语音 ASR（视频号语音转文案）</span>
              {settings?.intake_config?.has_doubao_key ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                  <CheckCircle2 className="h-3 w-3" />
                  已导入本机 Key
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">
                  <AlertCircle className="h-3 w-3" />
                  未配置 Key
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">豆包语音 API Key / Token</label>
                <input
                  type="password"
                  value={pathForm.doubao_asr_token}
                  onChange={(e) => setPathForm((p) => ({ ...p, doubao_asr_token: e.target.value }))}
                  placeholder={
                    settings?.intake_config?.has_doubao_key
                      ? '✓ 已自动导入本机 Key（留空保持不变，输入则覆盖）'
                      : '请输入豆包语音 V3 API Key'
                  }
                  className="wb-input font-mono text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">Resource ID</label>
                <input
                  type="text"
                  value={pathForm.doubao_asr_resource_id}
                  onChange={(e) => setPathForm((p) => ({ ...p, doubao_asr_resource_id: e.target.value }))}
                  placeholder="volc.seedasr.auc"
                  className="wb-input font-mono text-xs"
                />
              </div>
            </div>
          </div>

          <div className="border-t border-[#E5E9F2] pt-4">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <span className="text-sm font-bold text-slate-800">阿里云百炼语音识别（非实时 ASR）</span>
              {settings?.intake_config?.has_bailian_key ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                  <CheckCircle2 className="h-3 w-3" />
                  已配置 Key
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">
                  <AlertCircle className="h-3 w-3" />
                  未配置 Key
                </span>
              )}
              <span className="text-[11px] text-slate-500">支持同步（5分钟内自动切片）与 Filetrans 异步长音频</span>
            </div>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">阿里云百炼 API Key</label>
                <input
                  type="password"
                  value={pathForm.bailian_asr_api_key}
                  onChange={(e) => setPathForm((p) => ({ ...p, bailian_asr_api_key: e.target.value }))}
                  placeholder={
                    settings?.intake_config?.has_bailian_key
                      ? '✓ 已保存百炼 Key（留空保持不变，输入则覆盖）'
                      : '请输入阿里云百炼 API Key（sk-...）'
                  }
                  className="wb-input font-mono text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">接口地址（Base URL）</label>
                <input
                  type="text"
                  value={pathForm.bailian_asr_base_url}
                  onChange={(e) => setPathForm((p) => ({ ...p, bailian_asr_base_url: e.target.value }))}
                  placeholder="https://dashscope.aliyuncs.com/api/v1"
                  className="wb-input font-mono text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">默认识别模型</label>
                <input
                  type="text"
                  list="bailian-asr-model-presets"
                  value={pathForm.bailian_asr_model}
                  onChange={(e) => setPathForm((p) => ({ ...p, bailian_asr_model: e.target.value }))}
                  placeholder="qwen-audio-3.1-asr-flash"
                  className="wb-input font-mono text-xs"
                />
                <datalist id="bailian-asr-model-presets">
                  {bailianCatalog(settings).map((item) => (
                    <option key={item.value} value={item.value}>{item.label}</option>
                  ))}
                </datalist>
              </div>
            </div>
          </div>

          <div className="flex justify-end pt-2">
            <button
              type="button"
              disabled={saving}
              onClick={() => handleSaveSettings(pathForm)}
              className="wb-btn-primary"
            >
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
              保存路径与密钥
            </button>
          </div>
        </div>
      ) : null}

      {tab === 'styles' ? (() => {
        const labels = { cover: '封面风格', visual: '分镜画风', defaults: '赛道默认', backgrounds: '底图管理' };
        const catalog = styleSection === 'cover' ? (settings?.cover_styles || [])
          : artStyles;
        const query = styleQuery.trim().toLocaleLowerCase();
        const filterStyles = (items) => query ? items.filter((item) => [item.name, item.tag, item.summary, item.shortName]
          .some((value) => value?.toLocaleLowerCase().includes(query))) : items;
        const baseVisibleStyles = filterStyles(catalog);
        const visibleStyles = styleSection === 'cover'
          ? baseVisibleStyles.filter((item) => (
            coverVisibilityFilter === 'visible' ? !item.hidden
              : coverVisibilityFilter === 'hidden' ? Boolean(item.hidden)
                : true
          ))
          : baseVisibleStyles;
        const coverTotalCount = (settings?.cover_styles || []).length;
        const coverVisibleCount = (settings?.cover_styles || []).filter((item) => !item.hidden).length;
        const titleStyles = settings?.cover_title_styles || [];
        const titleStyle = styleSection === 'cover' && showLegacyTitleStyles && titleStyles.find((item) => item.key === titleStyleKey);
        const visualPreviewSrc = visualForm.preview_image ? mediaUrl(visualForm.preview_image)
          : visualDemo(artStyles.find((item) => item.id === editingVisualId));
        const coverPreviewSrc = coverForm.preview_image ? mediaUrl(coverForm.preview_image)
          : coverDemo((settings?.cover_styles || []).find((item) => item.key === editingCoverKey));
        const isVisual = styleSection === 'visual';
        const canEdit = isVisual || styleSection === 'cover';
        const showEditor = canEdit && styleEditor === styleSection;
        const showTitleEditor = styleSection === 'cover' && showLegacyTitleStyles && styleEditor === 'title';
        const showDetails = showEditor || showTitleEditor || Boolean(titleStyle);

        const STYLE_IMPORT_TEMPLATES = {
          cover: {
            filename: 'cover-style-template.json',
            label: '封面画风模板',
            payload: {
              schema_version: 1,
              cover_styles: [
                {
                  key: 'river-dusk-still',
                  name: '江岸暮色',
                  summary: '夕照江岸、朦胧远山与暗部留白',
                  description: '以一眼可辨的江岸或水路为主体，参考温暖夕照、冷暖互补的云雾与电影质感，保持前后景层次。顺着场景的光向保留一块干净的标题空间。',
                  negative_prompt: '杂乱背景、过度锐化、遮挡主体、水印、播放按钮',
                  title_wrap: 'auto',
                  title_max_lines: 2,
                  inherit_project_style: false,
                  demo_ref: 'v5',
                },
              ],
            },
          },
          title: {
            filename: 'title-style-template.json',
            label: '标题风格模板',
            payload: {
              schema_version: 1,
              title_styles: [
                {
                  key: 'ink-gold-keywords',
                  name: '暖白墨字 · 金色着重',
                  prompt: '以有笔势的暖白字为主，配适量深色轮廓和跟随场景光向的投影，从当前标题选一个值得强调的短词，以浅金、浅黄或更醒目的字号提亮。主副标的行数和位置根据主体、留白和横竖构图调整，有集数时可加小红签。',
                  typeset_preset: 't7',
                  demo_ref: 't7',
                },
              ],
            },
          },
        };

        function downloadStyleTemplate(kind) {
          const template = STYLE_IMPORT_TEMPLATES[kind];
          if (!template) return;
          downloadTextFile(
            template.filename,
            JSON.stringify(template.payload, null, 2) + '\n',
            'application/json;charset=utf-8',
          );
          notify?.(`已导出${template.label}（${template.filename}）`, 'success');
        }

        async function importStyles(event) {
          const file = event.target.files?.[0];
          event.target.value = '';
          if (!file) return;
          setImportingStyles(true);
          setStyleImport(null);
          try {
            if (file.size > 600_000) throw new Error('导入文件不能超过 600 KB');
            let payload;
            try {
              payload = JSON.parse((await file.text()).replace(/^\uFEFF/, ''));
            } catch {
              throw new Error('文件不是有效的 JSON。请按模板修正后重新导入。');
            }
            const { summary } = await api.post('/api/cover-styles/import', payload);
            setStyleImport({ summary });
            await onReloadAll?.();
          } catch (error) {
            setStyleImport({ error: error.message });
          } finally {
            setImportingStyles(false);
          }
        }

        async function saveTitleStyle(event) {
          event.preventDefault();
          setStyleBusy(true);
          try {
            const result = await api.post('/api/cover-title-styles', titleForm);
            setStyleEditor('');
            setTitleStyleKey(result.cover_title_styles.at(-1)?.key || '');
            await onReloadAll?.();
            notify?.('标题风格已新增', 'success');
          } catch (error) {
            notify?.(error.message || '保存标题风格失败', 'error');
          } finally {
            setStyleBusy(false);
          }
        }

        function selectStyle(item) {
          setTitleStyleKey('');
          setStyleEditor(styleSection);
          if (isVisual) {
            setEditingVisualId(item.id);
            setVisualForm({
              name: item.name || '', shortName: item.shortName || '', tag: item.tag || '自定义',
              description: item.description || '', prefix: item.prefix || item.positivePrompt || '',
              suffix: item.suffix || '', negativePrompt: item.negativePrompt || '', preview_image: item.preview_image || '',
            });
          } else {
            setEditingCoverKey(item.key);
            setCoverForm({
              name: item.name || '', summary: item.summary || '', description: item.description || '',
              typography: item.typography || '',
              preview_image: item.preview_image || '', negative_prompt: item.negative_prompt || '',
              title_wrap: item.title_wrap || 'legacy', title_max_lines: item.title_max_lines || 2,
              inherit_project_style: item.inherit_project_style !== false,
            });
          }
        }

        function createStyle() {
          setTitleStyleKey('');
          setStyleEditor(styleSection);
          if (isVisual) {
            setEditingVisualId(null);
            setVisualForm(EMPTY_VISUAL_STYLE);
          } else {
            setEditingCoverKey(null);
            setCoverForm(EMPTY_COVER_STYLE);
          }
        }

        async function toggleCoverStyleHidden(item) {
          const nextHidden = !item.hidden;
          setStyleBusy(true);
          try {
            await api.put(`/api/cover-styles/${encodeURIComponent(item.key)}/visibility`, { hidden: nextHidden });
            await onReloadAll?.();
            notify?.(nextHidden ? `已隐藏「${item.name}」` : `已显示「${item.name}」`, 'success');
          } catch (error) {
            notify?.(error.message || '切换封面风格显示状态失败', 'error');
          } finally {
            setStyleBusy(false);
          }
        }

        async function moveCoverStyle(key, action) {
          const keys = (settings?.cover_styles || []).map((item) => item.key);
          const idx = keys.indexOf(key);
          if (idx < 0) return;
          const next = [...keys];
          if (action === 'top') {
            if (idx === 0) return;
            next.splice(idx, 1);
            next.unshift(key);
          } else if (action === 'prev') {
            if (idx === 0) return;
            [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
          } else if (action === 'next') {
            if (idx >= next.length - 1) return;
            [next[idx], next[idx + 1]] = [next[idx + 1], next[idx]];
          } else {
            return;
          }
          setStyleBusy(true);
          try {
            await api.put('/api/cover-styles/order', { keys: next });
            await onReloadAll?.();
          } catch (error) {
            notify?.(error.message || '保存封面风格排序失败', 'error');
          } finally {
            setStyleBusy(false);
          }
        }

        async function deleteStyle(item, kind = styleSection) {
          const storyboard = kind === 'visual';
          const title = kind === 'title';
          if (!storyboard && !await confirm(`删除「${item.name}」？已生成的封面会保留。`, {
            danger: true, confirmLabel: '删除',
          })) return;
          setStyleBusy(true);
          try {
            const endpoint = storyboard ? 'styles' : title ? 'cover-title-styles' : 'cover-styles';
            await api.del(`/api/${endpoint}/${encodeURIComponent(storyboard ? item.id : item.key)}`);
            if (title && titleStyleKey === item.key) setTitleStyleKey('');
            if ((!title && showEditor) && (storyboard ? editingVisualId === item.id : editingCoverKey === item.key)) {
              setStyleEditor('');
            }
            await onReloadAll?.();
            notify?.(`已删除「${item.name}」`, 'success');
          } catch (error) {
            notify?.(error.message || '删除风格失败', 'error');
          } finally {
            setStyleBusy(false);
          }
        }

        return (
          <section aria-label="画风与封面风格" className="wb-card overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-3 px-4 pb-2 pt-4 sm:px-5">
              <h2 className="text-base font-semibold text-slate-900">风格库</h2>
              <div role="group" aria-label="风格库分类" className="flex flex-wrap items-center gap-1">
                {Object.entries(labels).map(([key, label]) => (
                  <button type="button" key={key} aria-pressed={key === styleSection}
                    onClick={() => { setStyleSection(key); setStyleQuery(''); }}
                    className={`rounded-lg px-3 py-2 text-sm font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700 ${
                      key === styleSection ? 'bg-teal-50 text-teal-800' : 'text-slate-700 hover:bg-slate-100'
                    }`}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="border-t border-slate-200 p-4 sm:p-5">
              <div hidden={styleSection !== 'defaults'}>
                <CoverStylePools settings={settings} onSaved={onReloadAll} notify={notify} />
              </div>
              {styleSection === 'backgrounds' && <CoverBackgroundManager />}
              {canEdit && (
                <div className={`grid items-start gap-5 ${showDetails ? 'xl:grid-cols-[minmax(0,1fr)_22rem]' : ''}`}>
                  <div className="min-w-0 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-baseline gap-2">
                        <h3 className="text-sm font-semibold text-slate-900">{isVisual ? '分镜画风' : '封面风格预览'}</h3>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        {!isVisual && (
                          <label className="wb-btn-secondary cursor-pointer px-2.5 py-1.5 text-xs focus-within:outline focus-within:outline-2">
                            {importingStyles ? '导入中…' : '一键导入风格'}
                            <input type="file" accept=".json,application/json" aria-label="一键导入风格"
                              className="sr-only" disabled={importingStyles || styleBusy} onChange={importStyles} />
                          </label>
                        )}
                        <label className="relative block w-44 max-w-full sm:w-52">
                          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-500" />
                          <input type="search" aria-label="搜索风格" placeholder="搜索风格"
                            value={styleQuery} onChange={(event) => setStyleQuery(event.target.value)}
                            className="wb-input w-full pl-8 text-sm" />
                        </label>
                        {canEdit && (
                          <button type="button" disabled={styleBusy || Boolean(demoBusyKind)}
                            className="wb-btn-secondary px-2.5 py-1.5 text-xs" onClick={createStyle}>
                            <Plus className="h-4 w-4" />新增{isVisual ? '分镜画风' : '封面画风'}
                          </button>
                        )}
                      </div>
                    </div>
                    {!isVisual && styleImport && (
                      <p role={styleImport.error ? 'alert' : 'status'} className={`rounded-lg px-3 py-2 text-xs ${styleImport.error ? 'bg-rose-50 text-rose-800' : 'bg-teal-50 text-teal-900'}`}>
                        {styleImport.error || `已新增封面画风 ${styleImport.summary.cover_styles.added} 项、标题风格 ${styleImport.summary.title_styles.added} 项，跳过 ${styleImport.summary.cover_styles.unchanged + styleImport.summary.title_styles.unchanged} 项重复配置。`}
                      </p>
                    )}
                    <div className={styleSection === 'cover' && showLegacyTitleStyles ? 'grid items-start gap-5 md:grid-cols-2' : ''}>
                      <div className="min-w-0 space-y-2">
                        {!isVisual && (
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2">
                              <h4 className="text-sm font-semibold text-slate-800">封面画风</h4>
                              <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                                显示中 {coverVisibleCount} / {coverTotalCount}
                              </span>
                              <div role="group" aria-label="显示状态筛选" className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-[11px]">
                                {[
                                  ['all', '全部'],
                                  ['visible', '显示中'],
                                  ['hidden', '已隐藏'],
                                ].map(([value, label]) => (
                                  <button
                                    key={value}
                                    type="button"
                                    aria-pressed={coverVisibilityFilter === value}
                                    onClick={() => setCoverVisibilityFilter(value)}
                                    className={`rounded-md px-2 py-0.5 font-medium transition ${
                                      coverVisibilityFilter === value
                                        ? 'bg-teal-700 text-white'
                                        : 'text-slate-600 hover:text-slate-900'
                                    }`}
                                  >
                                    {label}
                                  </button>
                                ))}
                              </div>
                            </div>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <button
                                type="button"
                                aria-pressed={showLegacyTitleStyles}
                                onClick={() => {
                                  const next = !showLegacyTitleStyles;
                                  setShowLegacyTitleStyles(next);
                                  if (!next) {
                                    setTitleStyleKey('');
                                    if (styleEditor === 'title') setStyleEditor('');
                                  }
                                }}
                                className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                                  showLegacyTitleStyles
                                    ? 'border-teal-700 bg-teal-50 text-teal-800'
                                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                                }`}
                              >
                                {showLegacyTitleStyles ? '收起旧版标题风格库' : '旧版标题风格库（默认关闭）'}
                              </button>
                              <button type="button" className="wb-btn-secondary px-2 py-1 text-xs"
                                onClick={() => downloadStyleTemplate('cover')}>
                                <Download className="h-3.5 w-3.5" />下载封面模板
                              </button>
                            </div>
                          </div>
                        )}
                        <StyleGallery items={visibleStyles} kind={styleSection} compact={!isVisual && showLegacyTitleStyles}
                          selectedKey={showEditor ? (isVisual ? editingVisualId : editingCoverKey) : ''}
                          onSelect={selectStyle} onDelete={canEdit ? deleteStyle : undefined}
                          onMove={!isVisual && !query && coverVisibilityFilter === 'all' ? moveCoverStyle : undefined}
                          onToggleHidden={!isVisual ? toggleCoverStyleHidden : undefined}
                          busy={styleBusy || Boolean(demoBusyKind)} />
                      </div>
                      {styleSection === 'cover' && showLegacyTitleStyles && (
                        <div className="min-w-0 space-y-2 md:border-l md:border-slate-200 md:pl-4">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <h4 className="text-sm font-semibold text-slate-800">旧版标题风格库</h4>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <button type="button" className="wb-btn-secondary px-2 py-1 text-xs"
                                onClick={() => downloadStyleTemplate('title')}>
                                <Download className="h-3.5 w-3.5" />下载标题模板
                              </button>
                              <button type="button" className="wb-btn-secondary px-2 py-1 text-xs" disabled={styleBusy || importingStyles}
                                onClick={() => {
                                  setTitleStyleKey('');
                                  setTitleForm({ name: '', prompt: '', typeset_preset: 't7', demo_ref: '' });
                                  setStyleEditor('title');
                                }}>
                                <Plus className="h-4 w-4" />新增标题风格
                              </button>
                            </div>
                          </div>
                          <StyleGallery items={filterStyles(titleStyles)} kind="title" compact selectedKey={titleStyleKey}
                            onSelect={(item) => { setTitleStyleKey(item.key); setStyleEditor(''); }}
                            onDelete={(item) => deleteStyle(item, 'title')} busy={styleBusy || Boolean(demoBusyKind)} />
                        </div>
                      )}
                    </div>
                  </div>
                  {titleStyle && <TitleStyleDetails style={titleStyle} panelRef={styleDetailsRef} onClose={() => setTitleStyleKey('')} />}
                  {showTitleEditor && (
                    <aside ref={styleDetailsRef} aria-label="新增标题风格" className="space-y-4 border-t border-slate-200 pt-4 xl:border-l xl:border-t-0 xl:pl-5 xl:pt-0">
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="text-sm font-semibold text-slate-900">新增标题风格</h3>
                        <button type="button" aria-label="关闭标题风格编辑" className="wb-btn-secondary p-1.5"
                          onClick={() => setStyleEditor('')}><X className="h-4 w-4" /></button>
                      </div>
                      <form className="space-y-3 text-xs" onSubmit={saveTitleStyle}>
                        <label className="block space-y-1">
                          <span>风格名称</span>
                          <input required maxLength={32} className="wb-input w-full"
                            value={titleForm.name} onChange={(event) => setTitleForm({ ...titleForm, name: event.target.value })} />
                        </label>
                        <label className="block space-y-1">
                          <span>标题风格提示词</span>
                          <textarea required maxLength={1200} rows={5} className="wb-input w-full"
                            value={titleForm.prompt} onChange={(event) => setTitleForm({ ...titleForm, prompt: event.target.value })} />
                        </label>
                        <label className="block space-y-1">
                          <span>本地排字参考</span>
                          <select className="wb-select w-full" value={titleForm.typeset_preset}
                            onChange={(event) => setTitleForm({ ...titleForm, typeset_preset: event.target.value })}>
                            {coverPresets.title.map((item) =>
                              <option key={item.key} value={item.key}>{item.name}</option>)}
                          </select>
                        </label>
                        <label className="block space-y-1">
                          <span>使用内置示例（可选）</span>
                          <select className="wb-select w-full" value={titleForm.demo_ref}
                            onChange={(event) => setTitleForm({ ...titleForm, demo_ref: event.target.value })}>
                            <option value="">无示例</option>
                            {coverPresets.title.map((item) =>
                              <option key={item.key} value={item.key}>{item.name}</option>)}
                          </select>
                        </label>
                        <button type="submit" className="wb-btn-primary px-3 py-1.5" disabled={styleBusy}>保存标题风格</button>
                      </form>
                    </aside>
                  )}
                  {showEditor && (
                    <aside ref={styleDetailsRef} aria-label="风格详情与编辑" className="space-y-4 border-t border-slate-200 pt-4 xl:border-l xl:border-t-0 xl:pl-5 xl:pt-0">
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="text-sm font-semibold text-slate-900">{isVisual
                          ? (editingVisualId ? visualForm.name || '画风详情' : '新增分镜画风')
                          : (editingCoverKey ? coverForm.name || '画风详情' : '新增封面画风')}</h3>
                        <button type="button" aria-label="关闭风格编辑" className="wb-btn-secondary p-1.5"
                          onClick={() => setStyleEditor('')}><X className="h-4 w-4" /></button>
                      </div>
                      {isVisual ? (
            <form
              className="min-w-0 space-y-4 text-xs"
              onSubmit={async (e) => {
                e.preventDefault();
                if (!visualForm.name.trim() || !visualForm.prefix.trim()) return;
                setStyleBusy(true);
                try {
                  if (editingVisualId) {
                    await api.put(`/api/styles/${editingVisualId}`, visualForm);
                    notify?.(`已保存画风「${visualForm.name}」`, 'success');
                  } else {
                    await api.post('/api/styles', visualForm);
                    setVisualForm(EMPTY_VISUAL_STYLE);
                    notify?.('已新增视觉画风', 'success');
                  }
                  await onReloadAll?.();
                } catch (err) {
                  notify?.(err.message || '保存视觉画风失败', 'error');
                } finally {
                  setStyleBusy(false);
                }
              }}
            >
              {/* Detail Card Preview */}
              <div className="flex items-start gap-3 border-b border-slate-200 pb-3">
                <div className="w-28 shrink-0">
                  <div className="aspect-[4/3] w-full overflow-hidden rounded-md bg-slate-100">
                    <StyleDemo src={visualPreviewSrc} alt={visualForm.name || '画风示例'} />
                  </div>
                </div>
                <div className="min-w-0 space-y-2">
                  <p className="text-xs leading-relaxed text-slate-700">{visualForm.description || '可在下方生成示例图。'}</p>
                  {visualPreviewSrc && (
                    <a href={visualPreviewSrc} target="_blank" rel="noreferrer" className="text-xs font-medium text-teal-800 hover:underline">
                      查看原图
                    </a>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  className="wb-input text-xs"
                  required
                  placeholder="画风名称 *（如：宋代工笔花鸟）"
                  value={visualForm.name}
                  onChange={(e) => setVisualForm((v) => ({ ...v, name: e.target.value }))}
                />
                <input
                  className="wb-input text-xs"
                  placeholder="标签（如：国风插画）"
                  value={visualForm.tag}
                  onChange={(e) => setVisualForm((v) => ({ ...v, tag: e.target.value }))}
                />
              </div>
              <input
                className="wb-input text-xs"
                placeholder="画风简介（选填）"
                value={visualForm.description}
                onChange={(e) => setVisualForm((v) => ({ ...v, description: e.target.value }))}
              />
              <textarea
                className="wb-input text-xs"
                rows={2}
                required
                placeholder="正向提示词前缀 prefix *（如：Chinese Song dynasty meticulous ink-wash painting, soft mineral colors...）"
                value={visualForm.prefix}
                onChange={(e) => setVisualForm((v) => ({ ...v, prefix: e.target.value }))}
              />
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  className="wb-input text-xs"
                  placeholder="正向提示词后缀 suffix（选填）"
                  value={visualForm.suffix}
                  onChange={(e) => setVisualForm((v) => ({ ...v, suffix: e.target.value }))}
                />
                <input
                  className="wb-input text-xs"
                  placeholder="负向提示词 negativePrompt（选填）"
                  value={visualForm.negativePrompt}
                  onChange={(e) => setVisualForm((v) => ({ ...v, negativePrompt: e.target.value }))}
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <button
                  type="button"
                  disabled={demoBusyKind !== '' || styleBusy || !visualForm.prefix.trim()}
                  onClick={async () => {
                    setDemoBusyKind('visual');
                    try {
                      const res = await api.post('/api/styles/demo-image', { kind: 'visual', ...visualForm });
                      if (res?.path) {
                        setVisualForm((v) => ({ ...v, preview_image: res.path }));
                        notify?.('Demo 图已生成，点击右侧保存即可持久化', 'success');
                      }
                    } catch (err) {
                      notify?.(err.message || '生成 Demo 图失败', 'error');
                    } finally {
                      setDemoBusyKind('');
                    }
                  }}
                  className="wb-btn-secondary py-1.5 px-2.5 text-xs"
                >
                  {demoBusyKind === 'visual' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5 text-indigo-600" />}
                  {demoBusyKind === 'visual' ? '生成中…' : '生成 Demo 图'}
                </button>
                <button type="submit" disabled={styleBusy || demoBusyKind !== ''} className="wb-btn-primary py-1.5 px-3 text-xs">
                  <Save className="h-3.5 w-3.5" />{editingVisualId ? '保存修改' : '添加视觉画风'}
                </button>
              </div>
            </form>
                      ) : (
            <form
              className="min-w-0 space-y-4 text-xs"
              onSubmit={async (e) => {
                e.preventDefault();
                if (!coverForm.name.trim() || !coverForm.description.trim()) return;
                setStyleBusy(true);
                try {
                  if (editingCoverKey) {
                    await api.put(`/api/cover-styles/${editingCoverKey}`, coverForm);
                    notify?.(`已保存封面风格「${coverForm.name}」`, 'success');
                  } else {
                    await api.post('/api/cover-styles', coverForm);
                    setCoverForm(EMPTY_COVER_STYLE);
                    notify?.('已新增封面风格', 'success');
                  }
                  await onReloadAll?.();
                } catch (err) {
                  notify?.(err.message || '保存封面风格失败', 'error');
                } finally {
                  setStyleBusy(false);
                }
              }}
            >
              <div className="flex items-start gap-3 border-b border-slate-200 pb-3">
                <div className="w-28 shrink-0">
                  <div className="aspect-[3/4] w-full overflow-hidden rounded-md bg-slate-100">
                    <StyleDemo src={coverPreviewSrc} alt={coverForm.name || '画风示例'} />
                  </div>
                </div>
                <div className="min-w-0 space-y-2">
                  <p className="text-xs leading-relaxed text-slate-700">{coverForm.summary || coverForm.description || '可在下方生成示例图。'}</p>
                  {coverPreviewSrc && (
                    <a href={coverPreviewSrc} target="_blank" rel="noreferrer" className="text-xs font-medium text-teal-800 hover:underline">
                      查看原图
                    </a>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  className="wb-input text-xs"
                  required
                  placeholder="风格名称 *（如：极简白底黑字）"
                  value={coverForm.name}
                  onChange={(e) => setCoverForm((v) => ({ ...v, name: e.target.value }))}
                />
                <input
                  className="wb-input text-xs"
                  placeholder="一句话简介（如：高留白杂志感排版）"
                  value={coverForm.summary}
                  onChange={(e) => setCoverForm((v) => ({ ...v, summary: e.target.value }))}
                />
              </div>
              <textarea
                className="wb-input text-xs"
                rows={3}
                required
                aria-label="画面提示词"
                placeholder="画面提示词（构图、光线、配色和留白）"
                value={coverForm.description}
                onChange={(e) => setCoverForm((v) => ({ ...v, description: e.target.value }))}
              />
              <textarea className="wb-input text-xs" rows={2} aria-label="字体与排版提示词" placeholder="字体与排版提示词（选填）"
                value={coverForm.typography} onChange={(e) => setCoverForm((v) => ({ ...v, typography: e.target.value }))} />
              <textarea className="wb-input text-xs" rows={2} placeholder="反向提示词（例如荧光色、杂乱背景、文字挡脸）"
                value={coverForm.negative_prompt}
                onChange={(e) => setCoverForm((v) => ({ ...v, negative_prompt: e.target.value }))} />
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <label className="flex items-center gap-1">
                  标题换行
                  <select className="wb-select w-auto text-xs" value={coverForm.title_wrap}
                    onChange={(e) => setCoverForm((v) => ({ ...v, title_wrap: e.target.value }))}>
                    <option value="auto">自动换行</option>
                    <option value="preserve">保留输入行</option>
                    <option value="legacy">风格原有规则</option>
                  </select>
                </label>
                <label className="flex items-center gap-1">
                  横排最多
                  <select className="wb-select w-auto text-xs" value={coverForm.title_max_lines}
                    onChange={(e) => setCoverForm((v) => ({ ...v, title_max_lines: Number(e.target.value) }))}>
                    <option value={2}>2 行</option><option value={3}>3 行</option>
                  </select>
                </label>
                <label className="flex items-center gap-1">
                  <input type="checkbox" checked={coverForm.inherit_project_style}
                    onChange={(e) => setCoverForm((v) => ({ ...v, inherit_project_style: e.target.checked }))} />
                  继承项目画风
                </label>
                {editingCoverKey && (
                  <button type="button" className="wb-btn-secondary px-2 py-1 text-xs"
                    disabled={styleBusy || settings?.default_cover_style === editingCoverKey}
                    onClick={async () => {
                      setStyleBusy(true);
                      try {
                        await api.put('/api/cover-styles/default', { key: editingCoverKey });
                        await onReloadAll?.();
                        notify?.('已设为全局兜底画风', 'success');
                      } catch (error) {
                        notify?.(error.message || '设置默认失败', 'error');
                      } finally {
                        setStyleBusy(false);
                      }
                    }}>
                    {settings?.default_cover_style === editingCoverKey ? '当前全局兜底' : '设为全局兜底'}
                  </button>
                )}
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <button
                  type="button"
                  disabled={demoBusyKind !== '' || styleBusy || !coverForm.description.trim()}
                  onClick={async () => {
                    setDemoBusyKind('cover');
                    try {
                      const res = await api.post('/api/styles/demo-image', { kind: 'cover', key: editingCoverKey, ...coverForm });
                      if (res?.path) {
                        setCoverForm((v) => ({ ...v, preview_image: res.path }));
                        notify?.('封面 Demo 图已生成，点击右侧保存即可持久化', 'success');
                      }
                    } catch (err) {
                      notify?.(err.message || '生成 Demo 图失败', 'error');
                    } finally {
                      setDemoBusyKind('');
                    }
                  }}
                  className="wb-btn-secondary py-1.5 px-2.5 text-xs"
                >
                  {demoBusyKind === 'cover' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5 text-indigo-600" />}
                  {demoBusyKind === 'cover' ? '生成中…' : '生成 Demo 图'}
                </button>
                <button type="submit" disabled={styleBusy || demoBusyKind !== ''} className="wb-btn-primary py-1.5 px-3 text-xs">
                  <Save className="h-3.5 w-3.5" />{editingCoverKey ? '保存修改' : '添加封面风格'}
                </button>
              </div>
            </form>
                      )}
                    </aside>
                  )}
                </div>
              )}
            </div>
          </section>
        );
      })() : null}
    </div>
  );
}
