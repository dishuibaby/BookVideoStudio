import React from 'react';

const STATUS_BADGES = {
  idle: { label: '待开始', cls: 'bg-slate-100 text-slate-600' },
  draft: { label: '待复查', cls: 'bg-amber-50 text-amber-800' },
  running: { label: '生成中…', cls: 'bg-indigo-100 text-indigo-700' },
  blocked: { label: '有风险待改', cls: 'bg-rose-100 text-rose-700' },
  ready: { label: '已完成', cls: 'bg-emerald-100 text-emerald-700' },
};

export default function CopyProgressBadge({ progress, label, title, adopted = false }) {
  const preset = STATUS_BADGES[progress?.overall_status] || STATUS_BADGES.idle;
  const status = progress?.overall_label || preset.label;
  return (
    <span title={title} className={`min-w-0 max-w-full truncate rounded px-1.5 py-0.5 text-[11px] font-medium ${preset.cls}`}>
      {label ? `${label} · ` : ''}{status}{adopted ? ' · 已采用' : ''}
    </span>
  );
}
