import React, { useCallback, useEffect, useState } from 'react';
import {
  Wand2,
  Loader2,
  Download,
  Volume2,
  Edit3,
  X,
  Save,
  RefreshCw,
  StopCircle,
  CheckCircle2,
  AlertCircle,
  AlertTriangle,
  Clock,
  FolderOpen,
  History,
  Image as ImageIcon,
  RotateCcw,
} from 'lucide-react';
import { api, pollTask, mediaUrl } from '../api';
import { TaskProgressCard, taskButtonText } from '../components/TaskProgress';
import { SegGroup } from '../components/UiKit';
import { isActiveTaskListStatus } from '../taskStatus';

/* -------------------------------------------------------------------------- */
/* 1. 独立生图实验室 (ImageLabPage)                                            */
/* -------------------------------------------------------------------------- */
const STYLE_DEMO_MOODS = {
  'black-white': {
    bg: 'from-slate-900 via-slate-700 to-zinc-800',
    accent: 'text-slate-100',
    sample: '纯灰阶高对比 · 复古胶片颗粒 · 适合历史人物/传记',
  },
  realistic: {
    bg: 'from-amber-900/90 via-stone-700 to-sky-900',
    accent: 'text-amber-50',
    sample: '电影级写实摄影 · 自然光影层次 · 通用故事',
  },
  'oil-painting': {
    bg: 'from-amber-800 via-orange-700/90 to-emerald-900',
    accent: 'text-amber-50',
    sample: '印象派厚涂笔触 · 柔和暖光 · 适合养生/田园/温情',
  },
  cinematic: {
    bg: 'from-slate-900 via-cyan-900 to-amber-800',
    accent: 'text-cyan-50',
    sample: '宽银幕影院调色 · 景深虚化 · 适合现代故事/商战',
  },
  'ancient-cinematic': {
    bg: 'from-stone-900 via-amber-900 to-red-950',
    accent: 'text-amber-100',
    sample: '东方史诗质感 · 历史厚重氛围 · 适合古代传记/文化',
  },
  'vintage-film': {
    bg: 'from-amber-950 via-yellow-900/90 to-stone-700',
    accent: 'text-amber-100',
    sample: '80年代柯达胶片 · 怀旧暖色温 · 适合年代/知青题材',
  },
  watercolor: {
    bg: 'from-sky-200 via-rose-100 to-amber-100',
    accent: 'text-slate-800',
    sample: '纸本水彩晕染 · 留白透气 · 适合童年回忆/治愈故事',
  },
  illustration: {
    bg: 'from-indigo-600 via-teal-500 to-amber-400',
    accent: 'text-white',
    sample: '极简扁平色块 · 几何构图 · 适合科普/轻量资讯',
  },
  'pixar-3d': {
    bg: 'from-sky-500 via-indigo-500 to-amber-400',
    accent: 'text-white',
    sample: '3D CG 立体光影 · 鲜亮精致 · 适合绘本/温馨故事',
  },
  'ink-wash': {
    bg: 'from-zinc-800 via-stone-500 to-stone-200',
    accent: 'text-zinc-900',
    sample: '中国水墨留白 · 文人意境 · 适合国学/诗词/传统',
  },
  none: {
    bg: 'from-slate-200 via-slate-100 to-white',
    accent: 'text-slate-700',
    sample: '不额外叠加画风词，完全按你的提示词自由发挥',
  },
};

export function ImageLabPage({ imageModels = [], artStyles = [], notify }) {
  const [prompt, setPrompt] = useState('');
  const [ratio, setRatio] = useState('9:16');
  const [resolution, setResolution] = useState('2K');
  const [model, setModel] = useState(imageModels[0]?.value || '');
  const [style, setStyle] = useState(artStyles[0]?.id || 'cinematic');
  const [viewMode, setViewMode] = useState('portrait');
  const [previewItem, setPreviewItem] = useState(null);
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    if (!model && imageModels.length > 0) {
      setModel(imageModels[0].value);
    }
  }, [model, imageModels]);

  useEffect(() => {
    if (artStyles.length > 0 && style !== 'none' && !artStyles.some((s) => s.id === style)) {
      setStyle(artStyles[0].id);
    }
  }, [artStyles, style]);
  const [results, setResults] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');

  const loadHistory = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const { items = [] } = await api.get('/api/lab/history/image');
      setResults((current) => {
        const sessionItems = current.filter((item) => item.origin === 'session');
        const sessionUrls = new Set(sessionItems.map((item) => mediaUrl(item.url)));
        const historyItems = items
          .filter((row) => !row.url || !sessionUrls.has(row.url))
          .map((row) => ({
            id: row.id,
            url: row.url || '',
            available: row.available !== false && Boolean(row.url),
            prompt: row.source?.prompt || '历史图片',
            ratio: row.source?.ratio,
            resolution: row.source?.resolution,
            style: row.source?.style || '',
            ts: row.created ? String(row.created).replace('T', ' ').slice(0, 16) : '',
            origin: 'history',
          }));
        return [...sessionItems, ...historyItems];
      });
    } catch (error) {
      const message = error.message || '读取历史记录失败';
      setHistoryError(message);
      notify?.(message, 'error');
    } finally {
      setHistoryLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handleGenerate = async () => {
    if (!prompt.trim()) {
      notify?.('请输入绘图提示词', 'error');
      return;
    }
    setGenerating(true);
    try {
      const res = await api.post('/api/tools/image/generate', {
        prompt,
        aspect_ratio: ratio,
        resolution,
        model: model || imageModels[0]?.value,
        style,
      });
      let out = res;
      if (res?.task_id) {
        const done = await pollTask(res.task_id);
        out = done?.result || done;
      }
      const url = out?.image_url || out?.url || out?.path;
      if (url) {
        setResults((prev) => [
          {
            id: `session-${Date.now()}`,
            url,
            available: true,
            prompt,
            ratio,
            resolution,
            style,
            ts: new Date().toLocaleTimeString(),
            origin: 'session',
          },
          ...prev,
        ]);
        notify?.('图片生成成功', 'success');
      }
    } catch (err) {
      notify?.(err.message || '生图失败', 'error');
    } finally {
      setGenerating(false);
    }
  };

  const activeStyle = artStyles.find((s) => s.id === style) || (style === 'none' ? { id: 'none', name: '不添加画风', tag: '原词直出', description: '不附加固定画风前后缀' } : null);
  const styleMood = STYLE_DEMO_MOODS[style] || STYLE_DEMO_MOODS.cinematic;
  const demoMatch = results.find((r) => r.available && r.url && r.style === style);
  const styleLabelMap = Object.fromEntries(artStyles.map((s) => [s.id, s.name]));

  return (
    <div className="mx-auto w-full max-w-[1680px] grid grid-cols-1 gap-5 lg:grid-cols-12">
      <div className="wb-card p-5 space-y-4 lg:col-span-4">
        <div>
          <h1 className="text-lg font-bold text-slate-800">独立生图</h1>
          <p className="text-xs text-slate-500">快速测试提示词、画风与单张配图素材</p>
        </div>

        <div>
          <label className="mb-1.5 block text-xs font-semibold text-slate-600">画面比例</label>
          <SegGroup options={['9:16', '3:4', '16:9', '4:3']} value={ratio} onChange={setRatio} size="sm" />
        </div>

        <div>
          <label className="mb-1.5 block text-xs font-semibold text-slate-600">清晰度</label>
          <SegGroup options={['1K', '2K']} value={resolution} onChange={setResolution} size="sm" />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600">生图模型</label>
            <select value={model} onChange={(e) => setModel(e.target.value)} className="wb-select w-full text-xs">
              {imageModels.length ? (
                imageModels.map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))
              ) : (
                <option value="">默认生图模型</option>
              )}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600">预设画风</label>
            <select value={style} onChange={(e) => setStyle(e.target.value)} className="wb-select w-full text-xs">
              <option value="none">不添加画风（纯提示词）</option>
              {artStyles.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Visual Style Demo Preview */}
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold text-slate-800">画风 Demo 效果预览</span>
            {activeStyle?.tag && (
              <span className="rounded-full bg-indigo-50 border border-indigo-200 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
                {activeStyle.tag}
              </span>
            )}
          </div>
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
            {demoMatch ? (
              <div className="relative h-28 w-full bg-slate-900">
                <img src={mediaUrl(demoMatch.url)} alt={activeStyle?.name || style} className="h-full w-full object-cover opacity-90" />
                <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/75 to-transparent px-3 py-2 text-white">
                  <div className="text-xs font-bold">{activeStyle?.name || style} · 实拍样例</div>
                  <div className="text-[11px] opacity-90 line-clamp-1">{demoMatch.prompt}</div>
                </div>
              </div>
            ) : (
              <div className={`bg-gradient-to-r ${styleMood.bg} px-3.5 py-3 ${styleMood.accent}`}>
                <div className="text-xs font-bold">{activeStyle?.name || '预设画风'}</div>
                <div className="mt-1 text-[11px] opacity-90">{styleMood.sample}</div>
              </div>
            )}
            {activeStyle?.description && (
              <div className="px-3 py-2 text-[11px] text-slate-600 border-t border-slate-100">
                {activeStyle.description}
              </div>
            )}
          </div>
          {artStyles.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {artStyles.slice(0, 6).map((s) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => setStyle(s.id)}
                  className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
                    style === s.id
                      ? 'bg-indigo-600 text-white shadow-xs'
                      : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  {s.shortName || s.name}
                </button>
              ))}
            </div>
          )}
        </div>

        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-600">绘图提示词</label>
          <textarea
            rows={5}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="描述主体人物、年代服装、场景光影、构图景别..."
            className="wb-input resize-none"
          />
        </div>

        <button type="button" disabled={generating} onClick={handleGenerate} className="wb-btn-primary w-full">
          {generating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />}
          立即生成图片
        </button>
      </div>

      <div className="wb-card p-5 lg:col-span-8 flex flex-col">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-bold text-slate-800">生成结果与历史 ({results.length})</span>
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px]">
              {[
                { id: 'portrait', label: '竖屏 9:16' },
                { id: 'landscape', label: '横屏 16:9' },
                { id: 'auto', label: '原图完整' },
              ].map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setViewMode(opt.id)}
                  className={`rounded-md px-2.5 py-1 font-semibold transition ${
                    viewMode === opt.id
                      ? 'bg-white text-indigo-700 shadow-xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              disabled={historyLoading}
              onClick={loadHistory}
              className="wb-btn-secondary py-1 px-2.5 text-xs"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${historyLoading ? 'animate-spin' : ''}`} />
              刷新历史
            </button>
          </div>
        </div>
        {historyError ? (
          <div
            role="alert"
            className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800"
          >
            <span className="inline-flex items-center gap-1.5">
              <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
              历史记录加载失败：{historyError}
            </span>
            <button type="button" onClick={loadHistory} className="wb-btn-secondary py-1 px-2 text-xs">
              重试
            </button>
          </div>
        ) : null}
        {!results.length ? (
          <div className="flex flex-1 min-h-[380px] flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-[#F8FAFC] text-slate-400">
            <ImageIcon className="mb-2 h-10 w-10 opacity-40" />
            <p className="text-xs">
              {historyLoading ? '正在读取历史记录...' : historyError ? '历史加载失败，请点击上方重试' : '生成的图片将展示在这里'}
            </p>
          </div>
        ) : (
          <div className="overflow-y-auto max-h-[74vh] pr-1">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {results.map((item, i) => {
                const frameClass =
                  viewMode === 'landscape'
                    ? 'aspect-video bg-slate-900/5'
                    : viewMode === 'auto'
                      ? 'aspect-[3/4] bg-slate-100'
                      : 'aspect-[9/16] bg-slate-900/5';
                const imgClass =
                  viewMode === 'auto'
                    ? 'h-full w-full object-contain'
                    : 'h-full w-full object-cover transition duration-200 hover:scale-[1.02]';
                return (
                  <div key={item.id || i} className="overflow-hidden rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] flex flex-col">
                    {item.available && item.url ? (
                      <button
                        type="button"
                        onClick={() => setPreviewItem(item)}
                        className={`block w-full overflow-hidden ${frameClass} cursor-zoom-in`}
                        title="点击查看大图"
                      >
                        <img src={mediaUrl(item.url)} alt={item.prompt || 'result'} className={imgClass} />
                      </button>
                    ) : (
                      <div className={`flex flex-col items-center justify-center bg-slate-100/80 px-3 text-center text-xs text-slate-400 ${frameClass}`}>
                        <AlertTriangle className="mb-1.5 h-6 w-6 text-amber-500" />
                        <span className="font-semibold text-slate-600">本地图片文件缺失</span>
                        <span className="mt-0.5 text-[11px]">文件可能已被移动或删除</span>
                      </div>
                    )}
                    <div className="p-2.5 space-y-1.5 text-xs">
                      <div className="flex items-center justify-between gap-1.5">
                        <div className="flex flex-wrap items-center gap-1">
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              item.origin === 'session'
                                ? 'bg-teal-50 text-teal-700 border border-teal-200'
                                : 'bg-[#EEF2FF] text-[#4338CA]'
                            }`}
                          >
                            {item.origin === 'session' ? '本次生成' : '历史记录'}
                          </span>
                          {item.style && (
                            <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                              {styleLabelMap[item.style] || item.style}
                            </span>
                          )}
                        </div>
                        {!item.available ? (
                          <span className="rounded bg-amber-50 border border-amber-200 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                            文件缺失
                          </span>
                        ) : null}
                      </div>
                      <p className="line-clamp-2 text-[11px] text-slate-600" title={item.prompt}>
                        {item.prompt}
                      </p>
                      <div className="flex items-center justify-between pt-0.5 text-[11px] text-slate-500">
                        <span className="truncate">
                          {[item.ratio, item.resolution, item.ts].filter(Boolean).join(' · ') || '-'}
                        </span>
                        {item.available && item.url ? (
                          <a
                            href={mediaUrl(item.url)}
                            download={`image-${i + 1}.png`}
                            className="inline-flex shrink-0 items-center gap-1 font-semibold text-[#0D9488] hover:underline"
                          >
                            <Download className="h-3.5 w-3.5" />
                            下载
                          </a>
                        ) : null}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {previewItem && (
        <div
          role="dialog"
          aria-modal="true"
          onClick={() => setPreviewItem(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="max-h-[90vh] max-w-3xl overflow-hidden rounded-2xl bg-white shadow-2xl flex flex-col"
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-4 py-2.5 text-xs">
              <span className="font-bold text-slate-800 truncate">{previewItem.prompt}</span>
              <button type="button" onClick={() => setPreviewItem(null)} className="wb-btn-secondary py-1 px-2.5 text-xs">
                关闭
              </button>
            </div>
            <div className="bg-slate-900 flex items-center justify-center overflow-auto p-2">
              <img src={mediaUrl(previewItem.url)} alt={previewItem.prompt} className="max-h-[78vh] w-auto object-contain" />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 2. 独立配音实验室 (AudioLabPage)                                            */
/* -------------------------------------------------------------------------- */
export function AudioLabPage({ audioModels = [], voiceOptions = [], notify }) {
  const fallbackVoices = [
    { label: '立群（原项目推荐）', value: 'moss_audio_6b1797c8-2329-11f1-8c29-36c83b29da67' },
    { label: 'guoli（原项目推荐）', value: 'voice_1a8a7fb6-e110-4130-9688-96827a7c13e0' },
    { label: '青涩男声（MiniMax 默认）', value: 'male-qn-qingse' },
    { label: '精英男声（MiniMax）', value: 'male-qn-jingying' },
    { label: '成熟女声（MiniMax）', value: 'female-yujie' },
    { label: '甜美女声（MiniMax）', value: 'female-shaonv' },
  ];
  const voices = voiceOptions.length ? voiceOptions : fallbackVoices;
  const [text, setText] = useState('');
  const [model, setModel] = useState(audioModels[0]?.value || '');
  const [voice, setVoice] = useState(voices[0]?.value || 'male-qn-qingse');
  const [speed, setSpeed] = useState(1.0);
  const [generating, setGenerating] = useState(false);
  const [audioProgress, setAudioProgress] = useState(null);
  const [clips, setClips] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');

  const loadHistory = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const { items = [] } = await api.get('/api/lab/history/tts');
      setClips((current) => {
        const sessionItems = current.filter((item) => item.origin === 'session');
        const sessionUrls = new Set(sessionItems.map((item) => mediaUrl(item.url)));
        const historyItems = items
          .filter((row) => !row.url || !sessionUrls.has(row.url))
          .map((row) => ({
            id: row.id,
            url: row.url || '',
            available: row.available !== false && Boolean(row.url),
            text: row.source?.text || '历史配音',
            voice: row.source?.voice,
            speed: row.source?.speed,
            ts: row.created ? String(row.created).replace('T', ' ').slice(0, 16) : '',
            origin: 'history',
          }));
        return [...sessionItems, ...historyItems];
      });
    } catch (error) {
      const message = error.message || '读取配音历史失败';
      setHistoryError(message);
      notify?.(message, 'error');
    } finally {
      setHistoryLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handleGenerate = async () => {
    if (!text.trim()) {
      notify?.('请输入需要配音的文案', 'error');
      return;
    }
    setGenerating(true);
    const started = new Date().toISOString();
    setAudioProgress({ title: '合成配音', status: 'running', phase: 'submit', created: started });
    try {
      const res = await api.post('/api/tools/audio/generate', {
        text,
        model: model || audioModels[0]?.value,
        voice,
        speed: Number(speed),
      });
      let out = res;
      if (res?.task_id) {
        if (res.task) setAudioProgress(res.task);
        const done = await pollTask(res.task_id, setAudioProgress);
        out = done?.result || done;
      }
      const url = out?.audio_url || out?.url || out?.path;
      if (url) {
        const vLabel = voices.find((v) => v.value === voice)?.label || voice;
        setClips((prev) => [
          {
            id: `session-${Date.now()}`,
            url,
            available: true,
            text,
            voice: vLabel,
            speed,
            ts: new Date().toLocaleTimeString(),
            origin: 'session',
          },
          ...prev,
        ]);
        notify?.('配音生成成功', 'success');
      }
    } catch (err) {
      setAudioProgress((task) => ({ ...task, status: err.task?.status || 'failed', message: err.message }));
      notify?.(err.message || '配音生成失败', 'error');
    } finally {
      setGenerating(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div className="wb-card p-5 space-y-4">
        <div>
          <h1 className="text-lg font-bold text-slate-800">独立配音 (AI TTS)</h1>
          <p className="text-xs text-slate-500">使用原项目内置音色快速合成配音并在线试听</p>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600">配音模型</label>
            <select value={model} onChange={(e) => setModel(e.target.value)} className="wb-select w-full text-xs">
              {audioModels.length ? (
                audioModels.map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))
              ) : (
                <option value="">默认配音模型</option>
              )}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600">配音音色（原项目内置）</label>
            <select value={voice} onChange={(e) => setVoice(e.target.value)} className="wb-select w-full text-xs">
              {voices.map((v) => (
                <option key={v.value} value={v.value}>
                  {v.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600">语速 ({speed}x)</label>
            <input
              type="range"
              min="0.6"
              max="1.5"
              step="0.05"
              value={speed}
              onChange={(e) => setSpeed(parseFloat(e.target.value))}
              className="mt-2 w-full accent-[#0D9488]"
            />
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-600">配音文案</label>
          <textarea
            rows={4}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="输入要合成为语音的文本..."
            className="wb-input resize-none"
          />
        </div>

        <div className="flex justify-end">
          <button type="button" disabled={generating} onClick={handleGenerate} className="wb-btn-primary">
            {generating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Volume2 className="h-4 w-4" />}
            {taskButtonText(audioProgress?.status, '合成配音', '正在合成')}
          </button>
        </div>
      </div>

      {audioProgress ? <TaskProgressCard task={audioProgress} /> : null}

      <div className="wb-card p-5 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="text-sm font-bold text-slate-800">试听结果与历史 ({clips.length})</div>
          <button
            type="button"
            disabled={historyLoading}
            onClick={loadHistory}
            className="wb-btn-secondary py-1 px-2.5 text-xs"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${historyLoading ? 'animate-spin' : ''}`} />
            刷新历史
          </button>
        </div>
        {historyError ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800"
          >
            <span className="inline-flex items-center gap-1.5">
              <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
              历史记录加载失败：{historyError}
            </span>
            <button type="button" onClick={loadHistory} className="wb-btn-secondary py-1 px-2 text-xs">
              重试
            </button>
          </div>
        ) : null}
        {!clips.length ? (
          <div className="py-10 text-center text-xs text-slate-400">
            {historyLoading ? '正在读取配音历史...' : historyError ? '历史加载失败，请点击上方重试' : '暂无生成的音频'}
          </div>
        ) : (
          clips.map((c, idx) => (
            <div key={c.id || idx} className="rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-3.5 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  <span
                    className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                      c.origin === 'session'
                        ? 'bg-teal-50 text-teal-700 border border-teal-200'
                        : 'bg-[#EEF2FF] text-[#4338CA]'
                    }`}
                  >
                    {c.origin === 'session' ? '本次生成' : '历史记录'}
                  </span>
                  <span className="font-medium text-slate-700 truncate">{c.text}</span>
                </div>
                <span className="shrink-0 text-[11px]">
                  {[c.voice, c.speed ? `${c.speed}x` : '', c.ts].filter(Boolean).join(' · ')}
                </span>
              </div>
              {c.available && c.url ? (
                <div className="flex items-center gap-3">
                  <audio controls src={mediaUrl(c.url)} className="h-9 flex-1" />
                  <a href={mediaUrl(c.url)} download={`tts-${idx + 1}.mp3`} className="wb-btn-secondary py-1.5 text-xs">
                    <Download className="h-3.5 w-3.5" />
                    下载
                  </a>
                </div>
              ) : (
                <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <span>音频文件已缺失或被移动，无法试听</span>
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 3. 提示词与画风管理 (PromptsPage)                                           */
/* -------------------------------------------------------------------------- */
export function PromptsPage({ prompts = [], visionModels = [], onReload, notify }) {
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState(null);
  const [saving, setSaving] = useState(false);
  const [versions, setVersions] = useState([]);
  const [referenceFile, setReferenceFile] = useState(null);
  const [referenceModel, setReferenceModel] = useState('');
  const [referenceResult, setReferenceResult] = useState('');
  const [analyzingReference, setAnalyzingReference] = useState(false);

  const analyzeReference = async () => {
    if (!referenceFile || !referenceModel) return;
    setAnalyzingReference(true);
    setReferenceResult('');
    try {
      const form = new FormData();
      form.append('file', referenceFile);
      form.append('vision_model', referenceModel);
      const { task_id } = await api.post('/api/prompts/reference-image-analysis/analyze-image', form);
      const done = await pollTask(task_id);
      setReferenceResult(done.result.text);
    } catch (error) {
      notify?.(error.message, 'error');
    } finally {
      setAnalyzingReference(false);
    }
  };
  const editingId = editing?.id;
  const editingKind = editing?.kind === 'style' ? 'style' : 'prompt';
  useEffect(() => {
    setVersions([]);
    if (!editingId) return;
    let mounted = true;
    api.get(`/api/prompts/${encodeURIComponent(editingId)}/versions?kind=${editingKind}`)
      .then((res) => { if (mounted) setVersions(res.versions); })
      .catch((error) => { if (mounted) notify?.(error.message, 'error'); });
    return () => { mounted = false; };
  }, [editingId, editingKind, notify]);

  const getPromptGroup = (p) => {
    const isStyle = p.kind === 'style' || p.category === 'style';
    if (isStyle) return 'style';
    return p.prompt_group || 'other';
  };

  const countBy = (fn) => prompts.filter(fn).length;
  const copyRewriteCount = countBy((p) => getPromptGroup(p) === 'copy_rewrite');
  const storyboardImgCount = countBy((p) => getPromptGroup(p) === 'storyboard_image');
  const otherPromptCount = countBy((p) => ['storyboard_split', 'copy_review', 'cover_image', 'other'].includes(getPromptGroup(p)));
  const styleCount = countBy((p) => getPromptGroup(p) === 'style');

  const GROUP_BADGE = {
    copy_rewrite: { label: '文案改写', cls: 'bg-[#EEF2FF] text-[#4338CA] border border-indigo-200' },
    storyboard_image: { label: '分镜生图', cls: 'bg-teal-50 text-teal-700 border border-teal-200' },
    storyboard_split: { label: '分镜拆句', cls: 'bg-amber-50 text-amber-800 border border-amber-200' },
    copy_review: { label: '文案预审', cls: 'bg-sky-50 text-sky-700 border border-sky-200' },
    cover_image: { label: '封面生图', cls: 'bg-fuchsia-50 text-fuchsia-700 border border-fuchsia-200' },
    style: { label: '视觉画风', cls: 'bg-emerald-50 text-emerald-700 border border-emerald-200' },
    other: { label: '其他提示词', cls: 'bg-slate-100 text-slate-600 border border-slate-200' },
  };

  const visible = prompts.filter((p) => {
    const grp = getPromptGroup(p);
    if (filter === 'copy_rewrite' && grp !== 'copy_rewrite') return false;
    if (filter === 'storyboard_image' && grp !== 'storyboard_image') return false;
    if (filter === 'other_prompts' && !['storyboard_split', 'copy_review', 'cover_image', 'other'].includes(grp)) return false;
    if (filter === 'style' && grp !== 'style') return false;
    const kw = search.trim().toLowerCase();
    if (!kw) return true;
    const tracksHay = Array.isArray(p.track_labels) ? p.track_labels.join(' ') : '';
    const hay = `${p.name || ''} ${p.title || ''} ${p.description || ''} ${p.prompt_group_label || ''} ${tracksHay} ${p.content || ''} ${p.raw_text || ''} ${p.prefix || ''}`.toLowerCase();
    return hay.includes(kw);
  });

  const handleSave = async () => {
    if (!editing) return;
    setSaving(true);
    try {
      await api.put(`/api/prompts/${editing.id}`, editing);
      await onReload?.();
      setEditing(null);
      notify?.(editing.kind === 'style' ? '画风预设已更新' : '提示词已更新', 'success');
    } catch (err) {
      notify?.(err.message || '保存失败', 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="wb-card flex flex-wrap items-center justify-between gap-3 px-5 py-4">
        <div>
          <h1 className="text-lg font-bold text-slate-800">内置提示词与画风库</h1>
          <p className="text-xs text-slate-500">
            已按用途打标并对齐工作台内容赛道（封面生图的 6 套排版模板在工作台「生成封面」弹窗内直接选用与预览）
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜索提示词、赛道或画风..."
            className="wb-input w-52 py-1.5 text-xs"
          />
          <SegGroup
            value={filter}
            onChange={setFilter}
            options={[
              { value: 'all', label: `全部 (${prompts.length})` },
              { value: 'copy_rewrite', label: `文案改写 (${copyRewriteCount})` },
              { value: 'storyboard_image', label: `分镜生图 (${storyboardImgCount})` },
              { value: 'other_prompts', label: `拆句与预审 (${otherPromptCount})` },
              { value: 'style', label: `视觉画风 (${styleCount})` },
            ]}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
        {visible.map((item) => {
          const grp = getPromptGroup(item);
          const isStyle = grp === 'style';
          const badge = GROUP_BADGE[grp] || GROUP_BADGE.other;
          const trackLabels = Array.isArray(item.track_labels) ? item.track_labels : [];
          const previewText = item.content || item.raw_text || item.prompt || item.prefix || '';
          return (
            <div
              key={`${item.kind || 'prompt'}-${item.id}`}
              onClick={() => setEditing({ ...item })}
              className="wb-card cursor-pointer p-4 transition hover:border-[#6366F1] hover:shadow-md flex flex-col justify-between"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-sm font-bold text-slate-800">{item.name || item.title}</h3>
                  <span className={`shrink-0 rounded-md px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                    {isStyle ? (item.tag || badge.label) : (item.prompt_group_label || badge.label)}
                  </span>
                </div>
                {trackLabels.length > 0 ? (
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {trackLabels.map((lbl) => (
                      <span
                        key={lbl}
                        className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600"
                      >
                        赛道：{lbl}
                      </span>
                    ))}
                  </div>
                ) : null}
                {item.description ? <p className="mt-1 text-xs text-slate-500 line-clamp-2">{item.description}</p> : null}
                <p className="mt-2.5 rounded-lg bg-[#F8FAFC] p-2.5 text-xs text-slate-600 line-clamp-4 font-mono whitespace-pre-wrap">
                  {previewText || '（暂无正文内容）'}
                </p>
              </div>
              <div className="mt-3 flex items-center justify-between">
                <span className="text-[11px] text-slate-400">
                  {isStyle ? `ID: ${item.id}` : `${previewText.length} 字`}
                </span>
                <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#0D9488]">
                  <Edit3 className="h-3.5 w-3.5" />
                  查看 / 编辑
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Edit Modal */}
      {editing ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]">
          <div className="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-[#E5E9F2] bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#E5E9F2] px-5 py-3.5">
              <h3 className="text-base font-bold text-slate-800">
                编辑{editing.kind === 'style' ? '画风预设' : '提示词'}：{editing.name || editing.title}
              </h3>
              <button type="button" onClick={() => setEditing(null)} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-5 space-y-3">
              {editing.id === 'reference-image-analysis' ? (
                <div className="space-y-2 rounded-lg border border-slate-200 p-3">
                  <h4 className="text-sm font-semibold">解析参考图</h4>
                  <input aria-label="上传参考图" type="file" accept="image/jpeg,image/png,image/webp"
                    onChange={(event) => setReferenceFile(event.target.files[0] || null)} />
                  <select aria-label="视觉模型" className="wb-select" value={referenceModel}
                    onChange={(event) => setReferenceModel(event.target.value)}>
                    <option value="">选择视觉模型</option>
                    {visionModels.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                  </select>
                  <button type="button" className="wb-btn-primary" onClick={analyzeReference}
                    disabled={analyzingReference || !referenceFile || !referenceModel}>
                    {analyzingReference ? '正在解析…' : '解析图片'}
                  </button>
                  {referenceResult ? (
                    <textarea aria-label="参考图解析结果" className="wb-input" rows={8} value={referenceResult} readOnly />
                  ) : null}
                </div>
              ) : null}
              {versions.length > 0 ? (
                <details className="rounded-xl border border-[#E5E9F2] bg-[#F8FAFC] p-3 text-xs">
                  <summary className="cursor-pointer font-bold text-slate-700 select-none inline-flex items-center gap-1.5">
                    <History className="h-3.5 w-3.5 text-[#6366F1]" />
                    历史保存版本 ({versions.length})
                  </summary>
                  <div className="mt-2.5 max-h-36 overflow-y-auto space-y-1.5">
                    {versions.map((item) => (
                      <div
                        key={item.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E9F2] bg-white px-2.5 py-1.5"
                      >
                        <div className="flex items-center gap-2">
                          <code className="rounded bg-[#EEF2FF] px-1.5 py-0.5 font-mono text-[11px] font-semibold text-[#4338CA]">
                            {String(item.version || '').slice(0, 12)}
                          </code>
                          <span className="text-slate-500">
                            {item.created ? new Date(item.created).toLocaleString() : '-'}
                          </span>
                        </div>
                        <button
                          type="button"
                          className="wb-btn-secondary py-1 px-2 text-[11px]"
                          onClick={() =>
                            setEditing((current) => ({
                              ...current,
                              ...item.data,
                              id: current.id,
                              kind: current.kind,
                            }))
                          }
                        >
                          <RotateCcw className="h-3 w-3" />
                          载入编辑器
                        </button>
                      </div>
                    ))}
                  </div>
                </details>
              ) : null}
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">名称</label>
                <input
                  type="text"
                  value={editing.name || editing.title || ''}
                  onChange={(e) => setEditing((prev) => ({ ...prev, name: e.target.value, title: e.target.value }))}
                  className="wb-input"
                />
              </div>
              {editing.kind === 'style' ? (
                <>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">画风描述</label>
                    <input
                      type="text"
                      value={editing.description || ''}
                      onChange={(e) => setEditing((prev) => ({ ...prev, description: e.target.value }))}
                      className="wb-input text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">前置画风词 (prefix)</label>
                    <textarea
                      rows={4}
                      value={editing.prefix || ''}
                      onChange={(e) => setEditing((prev) => ({ ...prev, prefix: e.target.value }))}
                      className="wb-input font-mono text-xs resize-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">后置画质词 (suffix)</label>
                    <textarea
                      rows={3}
                      value={editing.suffix || ''}
                      onChange={(e) => setEditing((prev) => ({ ...prev, suffix: e.target.value }))}
                      className="wb-input font-mono text-xs resize-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">负向排除词 (negativePrompt)</label>
                    <textarea
                      rows={3}
                      value={editing.negativePrompt || ''}
                      onChange={(e) => setEditing((prev) => ({ ...prev, negativePrompt: e.target.value }))}
                      className="wb-input font-mono text-xs resize-none"
                    />
                  </div>
                </>
              ) : (
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">提示词正文</label>
                  <textarea
                    rows={14}
                    value={editing.content ?? editing.raw_text ?? editing.prompt ?? ''}
                    onChange={(e) =>
                      setEditing((prev) => ({
                        ...prev,
                        content: e.target.value,
                        raw_text: e.target.value,
                        prompt: e.target.value,
                      }))
                    }
                    className="wb-input font-mono text-xs resize-none"
                  />
                </div>
              )}
            </div>
            <div className="flex justify-end gap-2 border-t border-[#E5E9F2] bg-[#F8FAFC] px-5 py-3">
              <button type="button" onClick={() => setEditing(null)} className="wb-btn-secondary">
                取消
              </button>
              <button type="button" disabled={saving} onClick={handleSave} className="wb-btn-primary">
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                保存修改
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 4. 任务与历史记录 (RecordsPage)                                             */
/* -------------------------------------------------------------------------- */
export function RecordsPage({ notify, onOpenProject }) {
  const [tasks, setTasks] = useState([]);
  const [records, setRecords] = useState([]);
  const [days, setDays] = useState(3);
  const [loading, setLoading] = useState(false);

  const loadData = async (d = days) => {
    setLoading(true);
    try {
      const [tRes, rRes] = await Promise.all([
        api.get('/api/tasks?summary=true').catch(() => []),
        api.get(`/api/records?days=${d}`).catch(() => []),
      ]);
      setTasks(Array.isArray(tRes) ? tRes : tRes?.items || tRes?.tasks || []);
      setRecords(Array.isArray(rRes) ? rRes : rRes?.items || rRes?.records || []);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData(days);
    const timer = setInterval(() => loadData(days), 4000);
    return () => clearInterval(timer);
  }, [days]);

  const handleCancel = async (taskId) => {
    try {
      await api.post(`/api/tasks/${taskId}/cancel`);
      notify?.('已发送取消指令', 'info');
      loadData(days);
    } catch (err) {
      notify?.(err.message || '取消失败', 'error');
    }
  };

  const runningTasks = tasks.filter((t) => isActiveTaskListStatus(t.status));
  const interruptedTasks = tasks.filter((task) => task.status === 'interrupted');

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="wb-card flex flex-wrap items-center justify-between gap-3 px-5 py-4">
        <div>
          <h1 className="text-lg font-bold text-slate-800">运行任务与近期记录</h1>
          <p className="text-xs text-slate-500">实时监控后台任务并可随时取消；仅展示最近 {days} 天内的调用记录</p>
        </div>
        <div className="flex items-center gap-2">
          <SegGroup
            size="xs"
            value={days}
            onChange={setDays}
            options={[
              { value: 3, label: '最近 3 天' },
              { value: 7, label: '最近 7 天' },
            ]}
          />
          <button type="button" onClick={() => loadData(days)} disabled={loading} className="wb-btn-secondary py-1.5 text-xs">
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            刷新
          </button>
        </div>
      </div>

      {/* Live running tasks */}
      <div className="wb-card p-5 space-y-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-800">
          <Clock className="h-4 w-4 text-[#0D9488]" />
          <span>进行中的任务 ({runningTasks.length})</span>
        </div>
        {!runningTasks.length ? (
          <div className="rounded-xl border border-dashed border-slate-200 py-8 text-center text-xs text-slate-400">
            当前没有运行中的后台任务
          </div>
        ) : (
          <div className="space-y-2.5">
            {runningTasks.map((task) => (
              <TaskProgressCard key={task.id} task={task} compact action={
                <button type="button" onClick={() => handleCancel(task.id)} className="wb-btn-danger mt-2 py-1 text-xs">
                  <StopCircle className="h-3.5 w-3.5" />
                  取消任务
                </button>
              } />
            ))}
          </div>
        )}
      </div>

      {interruptedTasks.length > 0 ? (
        <section
          className="wb-card border-amber-200 bg-amber-50/75 p-4 space-y-2.5"
          aria-label="中断的任务"
        >
          <div className="flex items-center gap-2 text-sm font-bold text-amber-900">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            <span>重启前中断的任务 ({interruptedTasks.length})</span>
          </div>
          <div className="space-y-2">
            {interruptedTasks.map((task) => (
              <div
                key={task.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-white px-3.5 py-2.5 text-xs"
              >
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="font-semibold text-slate-800">{task.title || task.type || task.id}</div>
                  <p className="text-slate-500">{task.message || '工作台重启导致任务中断，请检查项目状态后重新发起'}</p>
                </div>
                {task.project_id ? (
                  <button
                    type="button"
                    className="wb-btn-secondary shrink-0 py-1.5 text-xs"
                    onClick={() => onOpenProject?.(task.project_id)}
                  >
                    <FolderOpen className="h-3.5 w-3.5 text-[#4338CA]" />
                    打开项目检查后重试
                  </button>
                ) : null}
              </div>
            ))}
          </div>
        </section>
      ) : null}
      {/* Historical SQLite attempts */}
      <div className="wb-card overflow-hidden">
        <div className="border-b border-[#E5E9F2] px-5 py-3 text-sm font-bold text-slate-800">
          历史调用记录 ({records.length})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#E5E9F2] bg-[#F8FAFC] text-slate-500">
                <th className="px-4 py-2.5 font-semibold">时间</th>
                <th className="px-4 py-2.5 font-semibold">类型</th>
                <th className="px-4 py-2.5 font-semibold">模型 / 目标</th>
                <th className="px-4 py-2.5 font-semibold">状态</th>
                <th className="px-4 py-2.5 font-semibold">耗时</th>
                <th className="px-4 py-2.5 font-semibold">摘要 / 错误</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EEF1F7]">
              {!records.length ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-slate-400">
                    暂无历史记录
                  </td>
                </tr>
              ) : (
                records.map((r, i) => {
                  const ok = ['ok', 'done', 'success', 'succeeded'].includes(String(r.status || '').toLowerCase());
                  return (
                    <tr key={r.id || i} className="hover:bg-slate-50/70">
                      <td className="px-4 py-2.5 font-mono text-slate-500">
                        {r.created ? new Date(r.created).toLocaleString() : '-'}
                      </td>
                      <td className="px-4 py-2.5 font-semibold text-slate-700">{r.kind || r.action || '-'}</td>
                      <td className="px-4 py-2.5 font-mono text-slate-600">{r.model || r.target || '-'}</td>
                      <td className="px-4 py-2.5">
                        {ok ? (
                          <span className="inline-flex items-center gap-1 text-teal-600 font-semibold">
                            <CheckCircle2 className="h-3.5 w-3.5" /> 成功
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-rose-600 font-semibold">
                            <AlertCircle className="h-3.5 w-3.5" /> {r.status || '失败'}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-slate-500">
                        {r.elapsed_ms == null ? '-' : `${(r.elapsed_ms / 1000).toFixed(1)}s`}
                      </td>
                      <td className="px-4 py-2.5 text-slate-500 max-w-xs space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              r.cache_hit === true
                                ? 'bg-teal-50 text-teal-700 border border-teal-200'
                                : r.cache_hit === false
                                ? 'bg-[#EEF2FF] text-[#4338CA]'
                                : 'bg-slate-100 text-slate-500'
                            }`}
                          >
                            {r.cache_hit === true ? '缓存命中' : r.cache_hit === false ? '实际调用' : '缓存状态未知'}
                          </span>
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-mono text-slate-600">
                            {r.cost == null ? '费用未知' : `费用 ${r.cost}${r.currency ? ` ${r.currency}` : ''}`}
                          </span>
                        </div>
                        {r.error ? <div className="text-[11px] text-rose-600 break-words">{r.error}</div> : null}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
