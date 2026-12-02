import React, { useState } from 'react';

const FALLBACK_STYLES = [
  { id: 'realistic', name: '写实彩色', description: '自然真实光影与高清色彩质感' },
  { id: 'black-white', name: '黑白摄影', description: '高反差黑白纪实影像风格' },
];

export default function VisualStylePicker({ styles = [], value, onChange }) {
  const options = styles.length ? styles : FALLBACK_STYLES;
  const selected = options.find((s) => (s.id || s.name) === value) || options[0];
  const selectedKey = selected?.id || selected?.name || '';
  const [failedId, setFailedId] = useState('');
  const demoUrl = selected?.id ? `/demos/visual-styles/${selected.id}.png?v=2` : '';
  const showImage = Boolean(demoUrl) && failedId !== selected?.id;

  return (
    <div>
      <div className="mb-1.5 text-xs font-semibold text-slate-600">视觉画风</div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
        <div className="grid max-h-60 grid-cols-2 gap-1.5 content-start overflow-y-auto pr-1 sm:col-span-6">
          {options.map((style) => {
            const key = style.id || style.name;
            const active = selectedKey === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => onChange(key)}
                aria-pressed={active}
                className={`w-full rounded-xl border px-2.5 py-2 text-left transition ${
                  active
                    ? 'bg-[#EEF2FF] border-[#6366F1] text-[#4338CA] shadow-sm'
                    : 'bg-white border-[#DCE2EE] text-slate-700 hover:bg-slate-50'
                }`}
              >
                <div className="truncate text-xs font-semibold">{style.name}</div>
              </button>
            );
          })}
        </div>

        <div className="flex flex-col items-center justify-between rounded-xl border border-[#DCE2EE] bg-[#F8FAFC] p-2.5 sm:col-span-6">
          {showImage ? (
            <img
              key={demoUrl}
              src={demoUrl}
              alt={`${selected.name}画风示例`}
              onError={() => setFailedId(selected?.id || '')}
              className="aspect-[4/3] w-full rounded-lg border border-slate-200 bg-white object-cover shadow-sm"
            />
          ) : (
            <div className="flex aspect-[4/3] w-full items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white text-xs text-slate-400">
              自定义画风暂无示例图
            </div>
          )}
          <div className="mt-2 w-full text-center">
            <div className="text-xs font-semibold text-slate-700">{selected?.name || '默认画风'}</div>
            {selected?.description ? (
              <div className="mt-0.5 line-clamp-1 text-[11px] text-slate-500">{selected.description}</div>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
