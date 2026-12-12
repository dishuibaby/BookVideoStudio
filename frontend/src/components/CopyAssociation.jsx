import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown } from 'lucide-react';
import { api } from '../api';
import { useConfirm } from './ConfirmDialog';

export default function CopyAssociation({ anchor, revision, onChanged, notify, disabled }) {
  const confirm = useConfirm();
  const root = useRef(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const video = !anchor.startsWith('copy-');
  const label = video ? '已关联二创稿' : '关联视频制作项目';
  const current = data?.current || [];

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    const timer = setTimeout(async () => {
      try {
        const params = new URLSearchParams({ anchor, q: query.trim(), current_only: String(!open) });
        const result = await api.get('/api/copy-library/association?' + params, { signal: controller.signal });
        if (!controller.signal.aborted) setData(result);
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, open && query ? 180 : 0);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [anchor, revision, open, query]);

  useEffect(() => {
    if (!open) return;
    const outside = (e) => { if (!root.current?.contains(e.target)) setOpen(false); };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);

  async function choose(item) {
    const target = item?.id || '';
    const removed = current.filter((row) => row.id !== target).map((row) => row.title + ' · ' + row.id.slice(-6));
    const displaced = item?.occupied || [];
    setOpen(false);
    setSaving(true);
    try {
      const lines = [
        target && `关联「${item.title} · ${item.id.slice(-6)}」？`,
        removed.length && `解除当前关联「${removed.join('」「')}」`,
        displaced.length && `所选记录将解除与「${displaced.join('」「')}」的关联`,
        '保留现有正文和素材，采用新稿需另行确认。',
      ].filter(Boolean);
      if (!await confirm(lines.join('\n'), { title: target ? '确认关联' : '解除关联', confirmLabel: target ? '确认关联' : '解除关联' })) return;
      await api.put('/api/copy-library/association', { anchor, target, revision: data.revision });
      onChanged();
      notify?.(target ? '关联已更新' : '已解除关联', 'success');
    } catch (err) {
      notify?.(err.message || '关联失败，请重试', 'error');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div ref={root} className="relative min-w-0 text-xs" onKeyDown={(e) => {
      if (e.key === 'Escape') { setOpen(false); root.current.querySelector('button')?.focus(); }
    }}>
      <button type="button" aria-expanded={open} disabled={saving || disabled}
        className="wb-btn-secondary max-w-[245px] py-1 text-xs"
        onClick={() => { setQuery(''); setOpen(!open); }}>
        <span className="shrink-0">{video && !current.length ? '关联二创稿' : label}</span>
        <span className="truncate text-indigo-700">{current.length > 1 ? `${current.length} 条` : current[0]?.title}</span>
        <ChevronDown className="h-3.5 w-3.5 shrink-0" />
      </button>
      {open && (
        <div className="absolute right-0 top-full z-50 mt-1 w-[min(340px,85vw)] md:left-0 md:right-auto rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
          <input autoFocus type="search" aria-label="搜索关联记录" placeholder="搜索标题、书名、日期或编号"
            className="wb-input w-full text-xs" value={query} onChange={(e) => setQuery(e.target.value)} />
          {error ? <p role="alert" className="p-2 text-rose-700">{error}</p> : loading ?
            <p className="p-2 text-slate-500">查找中…</p> : data?.options && (
            <div className="mt-1 max-h-[55vh] overflow-y-auto">
              {[...current, ...data.options].map((item) => {
                const selected = current.includes(item);
                return (
                  <button key={item.id} type="button" disabled={item.unavailable || (selected && current.length === 1 && !item.occupied.length)}
                    onClick={() => choose(item)}
                    className={`flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left hover:bg-slate-100 ${selected ? 'bg-indigo-50 text-indigo-800' : 'text-slate-800'}`}>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-semibold" title={item.title}>{item.title}</span>
                      <span className="mt-1 block truncate text-[11px] text-slate-500">
                        {[item.date, item.id.slice(-6), item.book, item.occupied.length ? '已有其他关联' : ''].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                    {selected && <Check aria-label="当前关联" className="h-4 w-4 shrink-0" />}
                  </button>
                );
              })}
              {!data.options.length && <p className="p-2 text-slate-500">{query ? '没有其他匹配结果' : '输入关键词查找其他记录'}</p>}
              {data.more && <p className="p-2 text-slate-500">显示最匹配的 5 条，可输入更多关键词</p>}
              {current.length > 0 && <button type="button" className="w-full border-t border-slate-100 p-2 text-rose-700"
                onClick={() => choose(null)}>{current.length > 1 ? '解除全部关联' : '解除关联'}</button>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
