export const FALLBACK_BAILIAN_ASR_MODELS = [
  {
    value: 'qwen-audio-3.1-asr-flash',
    label: 'Qwen-Audio 3.1 ASR Flash（短音频同步·推荐）',
    mode: 'sync',
    supports_local: true,
    supports_timestamps: true,
  },
  {
    value: 'qwen-audio-3.1-asr-flash-filetrans',
    label: 'Qwen-Audio 3.1 Filetrans（长音频异步·推荐）',
    mode: 'async',
    supports_local: false,
    supports_timestamps: true,
  },
  {
    value: 'qwen-audio-3.0-asr-flash',
    label: 'Qwen-Audio 3.0 ASR Flash（短音频同步）',
    mode: 'sync',
    supports_local: true,
    supports_timestamps: true,
  },
  {
    value: 'qwen-audio-3.0-asr-flash-filetrans',
    label: 'Qwen-Audio 3.0 Filetrans（长音频异步）',
    mode: 'async',
    supports_local: false,
    supports_timestamps: true,
  },
  {
    value: 'fun-asr-flash-2026-06-15',
    label: 'Fun-ASR Flash（短音频同步）',
    mode: 'sync',
    supports_local: true,
    supports_timestamps: true,
  },
  {
    value: 'fun-asr',
    label: 'Fun-ASR（长音频异步）',
    mode: 'async',
    supports_local: false,
    supports_timestamps: true,
  },
  {
    value: 'qwen3-asr-flash',
    label: 'Qwen3-ASR Flash（短音频纯文本同步）',
    mode: 'sync',
    supports_local: true,
    supports_timestamps: false,
  },
  {
    value: 'qwen3-asr-flash-filetrans',
    label: 'Qwen3-ASR Filetrans（长音频异步）',
    mode: 'async',
    supports_local: false,
    supports_timestamps: true,
  },
  {
    value: 'paraformer-v2',
    label: 'Paraformer v2（长音频异步）',
    mode: 'async',
    supports_local: false,
    supports_timestamps: true,
  },
  {
    value: 'paraformer-8k-v2',
    label: 'Paraformer 8k v2（8kHz 长音频异步）',
    mode: 'async',
    supports_local: false,
    supports_timestamps: true,
  },
];

export function bailianCatalog(settings) {
  return Array.isArray(settings?.bailian_asr_models) && settings.bailian_asr_models.length
    ? settings.bailian_asr_models
    : FALLBACK_BAILIAN_ASR_MODELS;
}

export function isBailianModelAsync(settings, modelName) {
  const name = String(modelName || settings?.bailian_asr_model || 'qwen-audio-3.1-asr-flash').trim();
  const found = bailianCatalog(settings).find((item) => item.value === name);
  if (found) return found.mode === 'async';
  const lower = name.toLowerCase();
  return lower.includes('filetrans') || lower.startsWith('paraformer') || lower === 'fun-asr';
}

export function isBailianLocalSubtitleCompatible(settings, modelName) {
  const name = String(modelName || settings?.bailian_asr_model || 'qwen-audio-3.1-asr-flash').trim();
  const found = bailianCatalog(settings).find((item) => item.value === name);
  if (found) return Boolean(found.supports_local && found.supports_timestamps);
  const lower = name.toLowerCase();
  if (lower.includes('filetrans') || lower.startsWith('paraformer') || lower === 'fun-asr') return false;
  if (lower.startsWith('qwen3-asr')) return false;
  return true;
}

export function parseAsrSelection(value) {
  const raw = String(value || '').trim();
  if (!raw) return { asr_engine: '', asr_model: '' };
  const idx = raw.indexOf('::');
  if (idx === -1) return { asr_engine: raw, asr_model: '' };
  return {
    asr_engine: raw.slice(0, idx),
    asr_model: raw.slice(idx + 2),
  };
}

export function resolveEffectiveAsr(settings, selectionValue = '', { mode = 'intake' } = {}) {
  const parsed = parseAsrSelection(selectionValue);
  const defaultEngine = settings?.default_asr_engine || 'local_whisper';
  let engine = parsed.asr_engine || defaultEngine;
  let model = parsed.asr_model || '';

  if (mode === 'local_subtitle') {
    if (engine === 'doubao') engine = 'local_whisper';
    if (engine === 'bailian') {
      const candidate = model || settings?.bailian_asr_model || 'qwen-audio-3.1-asr-flash';
      if (!isBailianLocalSubtitleCompatible(settings, candidate)) {
        engine = 'local_whisper';
        model = '';
      } else {
        model = candidate;
      }
    }
  } else if (engine === 'bailian') {
    model = model || settings?.bailian_asr_model || 'qwen-audio-3.1-asr-flash';
  }

  if (engine === 'local_whisper') {
    model = model || settings?.whisper_model || 'faster-whisper-large-v3';
  } else if (engine === 'doubao') {
    model = settings?.doubao_asr_resource_id || 'volc.seedasr.auc';
  }
  return { engine, model };
}

export function describeEffectiveAsr(settings, selectionValue = '', { mode = 'intake' } = {}) {
  const { engine, model } = resolveEffectiveAsr(settings, selectionValue, { mode });
  if (engine === 'bailian') return `阿里云百炼 · ${model}`;
  if (engine === 'doubao') return '豆包云端 ASR';
  return `本地 Whisper (${model})`;
}

export function buildAsrSelectOptions(settings, { mode = 'intake' } = {}) {
  const hasBailianKey = Boolean(settings?.intake_config?.has_bailian_key);
  const catalog = bailianCatalog(settings);
  const customBailian = String(settings?.bailian_asr_model || settings?.intake_config?.bailian_model || '').trim();
  const bailianItems = [...catalog];
  if (customBailian && !bailianItems.some((item) => item.value === customBailian)) {
    bailianItems.unshift({
      value: customBailian,
      label: `${customBailian}（自定义）`,
      mode: isBailianModelAsync(settings, customBailian) ? 'async' : 'sync',
      supports_local: !isBailianModelAsync(settings, customBailian),
      supports_timestamps: isBailianLocalSubtitleCompatible(settings, customBailian),
    });
  }

  const filteredBailian = mode === 'local_subtitle'
    ? bailianItems.filter((item) => item.supports_local && item.supports_timestamps)
    : bailianItems;

  const whisperList = [];
  const seenWhisper = new Set();
  for (const item of settings?.whisper_models || []) {
    const val = String(item?.value || '').trim();
    if (val && !seenWhisper.has(val)) {
      seenWhisper.add(val);
      whisperList.push({ value: `local_whisper::${val}`, label: item?.label || val });
    }
  }
  const activeWhisper = String(settings?.whisper_model || '').trim();
  if (activeWhisper && !seenWhisper.has(activeWhisper)) {
    seenWhisper.add(activeWhisper);
    whisperList.unshift({ value: `local_whisper::${activeWhisper}`, label: activeWhisper });
  }

  const groups = [
    {
      group: hasBailianKey ? '阿里云百炼（非实时语音识别）' : '阿里云百炼（需先在设置填写 Key）',
      options: filteredBailian.map((item) => ({
        value: `bailian::${item.value}`,
        label: hasBailianKey ? item.label : `${item.label} [未填Key]`,
      })),
    },
    {
      group: '本地 / 自建 Whisper',
      options: whisperList,
    },
  ];

  if (mode === 'intake') {
    groups.push({
      group: '豆包云端 ASR',
      options: [{ value: 'doubao::', label: '豆包云端语音识别（V3）' }],
    });
  }

  return {
    defaultLabel: `跟随默认（${describeEffectiveAsr(settings, '', { mode })}）`,
    groups,
  };
}
