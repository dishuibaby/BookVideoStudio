import React, { useEffect, useState } from 'react';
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
  X,
  Download,
} from 'lucide-react';
import { api } from '../api';
import { modelsWithCapability } from '../providerModels';
import { jianyingOptions } from '../jianyingOptions';
import { SegGroup } from '../components/UiKit';

const TABS = [
  { value: 'models', label: '模型设置', icon: <Cpu className="h-3.5 w-3.5" /> },
  { value: 'providers', label: '供应商设置', icon: <Server className="h-3.5 w-3.5" /> },
  { value: 'jianying', label: '剪映配置', icon: <Sliders className="h-3.5 w-3.5" /> },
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

export default function SettingsPage({
  settings,
  providers = [],
  commentTemplates = [],
  onReloadAll,
  notify,
}) {
  const [tab, setTab] = useState('models');
  const [saving, setSaving] = useState(false);

  // Tab 1: Active model settings
  const [modelForm, setModelForm] = useState({
    ...Object.fromEntries(ALL_LLM_ROWS.flatMap(({ pKey, mKey }) => [[pKey, ''], [mKey, '']])),
    copy_rewrite_rounds: 3,
    copy_strict_wenpp_gate: false,
    image_concurrency: 2,
    tts_concurrency: 1,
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
  const [editingTpl, setEditingTpl] = useState({ id: '', name: '', content: '' });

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

  // Tab 4: Paths & keys
  const [importingKeys, setImportingKeys] = useState(false);
  const [storage, setStorage] = useState(null);
  const [dataDirectory, setDataDirectory] = useState('');
  const [storageBusy, setStorageBusy] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [pathForm, setPathForm] = useState({
    jianying_draft_root: '',
    archive_root: '',
    whisper_url: 'http://127.0.0.1:8000',
    henghengmao_api_key: '',
    henghengmao_base_url: '',
    doubao_asr_token: '',
    doubao_asr_resource_id: '',
  });

  useEffect(() => {
    if (settings) {
      const intake = settings.intake_config || {};
      setModelForm({
        ...Object.fromEntries(ALL_LLM_ROWS.flatMap(({ pKey, mKey }) => [[pKey, settings[pKey] || ''], [mKey, settings[mKey] || '']])),
        copy_rewrite_rounds: settings.copy_rewrite_rounds === 4 ? 4 : 3,
        copy_strict_wenpp_gate: Boolean(settings.copy_strict_wenpp_gate),
        image_concurrency: settings.image_concurrency ?? 2,
        tts_concurrency: settings.tts_concurrency ?? 1,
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
        whisper_url: settings.whisper_url || 'http://127.0.0.1:8000',
        henghengmao_api_key: '',
        henghengmao_base_url: settings.henghengmao_base_url || intake.hhm_endpoint || '',
        doubao_asr_token: '',
        doubao_asr_resource_id: settings.doubao_asr_resource_id || intake.doubao_resource || '',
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

  // Auto-select first provider when entering providers tab if none selected
  useEffect(() => {
    if (tab === 'providers' && !editingProvider && providers.length > 0) {
      setEditingProvider({ ...providers[0], api_key: '' });
    }
  }, [tab, editingProvider, providers]);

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
    setModelSearch('');
    setOnlyEnabledModels(false);
    setManualModel('');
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
    setSaving(true);
    try {
      const res = editingProvider.id
        ? await api.put(`/api/providers/${editingProvider.id}`, editingProvider)
        : await api.post('/api/providers', editingProvider);
      const saved = res?.profile || res;
      await onReloadAll?.();
      if (saved && saved.id) {
        setEditingProvider({ ...saved, api_key: '' });
      }
      notify?.('供应商已保存，当前页面已更新为最新配置', 'success');
    } catch (err) {
      notify?.(err.message || '保存供应商失败', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteProvider = async (id) => {
    if (!window.confirm('确定删除该供应商？')) return;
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
      setEditingTpl({ id: '', name: '', content: '' });
      await onReloadAll?.();
      notify?.('引导文案模板已保存', 'success');
    } catch (err) {
      notify?.(err.message || '保存模板失败', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteTemplate = async (id) => {
    if (!window.confirm('确定删除该评论区引导文案模板？')) return;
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
    if (!window.confirm('确定删除该剪映预设配置？')) return;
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
              {[['image_concurrency', '生图并发'], ['tts_concurrency', '配音并发']].map(([key, label]) => (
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
                保存模型和并发设置
              </button>
            </div>
          </div>

          {/* Group 1: 图书二创与文案模型 */}
          <div className="space-y-2">
            <div className="text-xs font-bold text-slate-700">一、图书二创与文案模型</div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              {[recReviewRow, recWriteRow, copyRow].filter(Boolean).map((row) => renderModelCard(row, '跟随通用设置'))}
            </div>
          </div>

          {/* Group 2: 视频制作与媒体模型 */}
          <div className="space-y-2">
            <div className="text-xs font-bold text-slate-700">二、视频制作与媒体模型</div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
              {renderModelCard(storyboardRow, '跟随通用设置')}
              {renderModelCard(calibrationRow, '跟随通用设置')}
              {renderModelCard(imageRow, '请选择供应商')}
              {renderModelCard(audioRow, '请选择供应商')}
            </div>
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

                  <div className="max-h-56 overflow-y-auto grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {!filteredModels.length ? (
                      <div className="col-span-full rounded-lg border border-dashed border-slate-200 bg-white py-5 text-center text-xs text-slate-400">
                        {allModels.length
                          ? `未找到包含「${modelSearch}」的模型，请换个关键词试试`
                          : '暂无模型，点击右上角「拉取模型列表」或手动添加'}
                      </div>
                    ) : (
                      filteredModels.map((m) => {
                        const checked = (editingProvider.enabled_models || []).includes(m);
                        return (
                          <button
                            key={m}
                            type="button"
                            onClick={() => toggleEnabledModel(m)}
                            className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-left text-xs transition ${
                              checked
                                ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] font-semibold'
                                : 'bg-white border-[#DCE2EE] text-slate-600 hover:bg-slate-50'
                            }`}
                          >
                            <span
                              className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                                checked ? 'border-[#6366F1] bg-[#6366F1] text-white' : 'border-slate-300 bg-white'
                              }`}
                            >
                              {checked ? <Check className="h-3 w-3" /> : null}
                            </span>
                            <span className="truncate font-mono" title={m}>{m}</span>
                          </button>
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
      {tab === 'comment_guides' ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="wb-card p-4 space-y-2.5 lg:col-span-5">
            <div className="flex items-center justify-between">
              <span className="text-sm font-bold text-slate-800">本地模板列表 ({commentTemplates.length})</span>
              <button
                type="button"
                onClick={() => setEditingTpl({ id: '', name: '', content: '' })}
                className="wb-btn-primary py-1.5 text-xs"
              >
                <Plus className="h-3.5 w-3.5" />
                新建模板
              </button>
            </div>
            <div className="space-y-2">
              {commentTemplates.map((tpl) => (
                <div
                  key={tpl.id}
                  onClick={() => setEditingTpl({ ...tpl })}
                  className={`cursor-pointer rounded-xl border p-3 transition ${
                    editingTpl.id === tpl.id
                      ? 'bg-[#EEF2FF] border-[#6366F1]'
                      : 'bg-white border-[#E5E9F2] hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-semibold text-slate-800">{tpl.name}</span>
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
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                <label className="text-xs font-semibold text-slate-600">模板正文（支持动态变量）</label>
                <div className="flex flex-wrap items-center gap-1.5">
                  {[
                    { tok: '{book_name}', lbl: '书名' },
                    { tok: '{book_name_dot}', lbl: '书·名' },
                    { tok: '{book_name_dash}', lbl: '书-名' },
                    { tok: '{title}', lbl: '标题' },
                    { tok: '{person_name}', lbl: '人物' },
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
      ) : null}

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
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600">本地 Whisper 服务地址</label>
              <input
                type="text"
                value={pathForm.whisper_url}
                onChange={(e) => setPathForm((p) => ({ ...p, whisper_url: e.target.value }))}
                placeholder="http://127.0.0.1:8000"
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
    </div>
  );
}
