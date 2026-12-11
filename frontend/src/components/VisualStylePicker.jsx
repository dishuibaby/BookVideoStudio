import React, { useState } from 'react';
import { mediaUrl } from '../api';

const FALLBACK_STYLES = [
  { id: 'realistic', name: '写实彩色', description: '自然真实光影与高清色彩质感' },
  { id: 'black-white', name: '黑白摄影', description: '高反差黑白纪实影像风格' },
];

export default function VisualStylePicker({ styles = [], value, onChange }) {
  const options = styles.length ? styles : FALLBACK_STYLES;
  const selected = options.find((s) => (s.id || s.name) === value) || options[0];
  const selectedKey = selected?.id || selected?.name || '';
  const [failedId, setFailedId] = useState('');
  const demoUrl = selected?.preview_image
    ? mediaUrl(selected.preview_image)
    : (selected?.id && !String(selected.id).startsWith('custom_') ? `/demos/visual-styles/${selected.id}.png?v=2` : '');
  const showImage = Boolean(demoUrl) && failedId !== demoUrl;

  return (
    <div>
      <div className="mb-1.5 text-xs font-semibold text-slate-600">视觉画风</div>
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-12 items-start">
        <div className="grid max-h-44 grid-cols-3 gap-1.5 content-start overflow-y-auto pr-1 sm:col-span-8">
          {options.map((style) => {
            const key = style.id || style.name;
            const active = selectedKey === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => onChange(key)}
                aria-pressed={active}
                className={`w-full rounded-lg border px-2 py-1.5 text-left transition ${
                  active
                    ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] shadow-xs'
                    : 'bg-white border-[#DCE2EE] text-slate-700 hover:bg-slate-50'
                }`}
              >
                <div className="truncate text-[11px] font-semibold">{style.name}</div>
              </button>
            );
          })}
        </div>

        <div className="flex flex-col items-center justify-between rounded-xl border border-[#DCE2EE] bg-[#F8FAFC] p-2 sm:col-span-4">
          {showImage ? (
            <img
              key={demoUrl}
              src={demoUrl}
              alt={`${selected.name}画风示例`}
              onError={() => setFailedId(demoUrl)}
              className="aspect-[3/4] w-full max-w-[160px] rounded-lg border border-slate-200 bg-white object-cover shadow-xs"
            />
          ) : (
            <div className="flex aspect-[3/4] w-full max-w-[160px] items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white text-[11px] text-slate-400">
              暂无示例图
            </div>
          )}
          <div className="mt-1.5 w-full text-center">
            <div className="text-[11px] font-semibold text-slate-700 truncate">{selected?.name || '默认画风'}</div>
            {selected?.description ? (
              <div className="mt-0.5 line-clamp-1 text-[10px] text-slate-500">{selected.description}</div>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
