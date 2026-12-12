import React, { useEffect, useState } from 'react';
import { api, mediaUrl } from '../api';
import { recommendPool } from '../musicPools';

export default function MusicLibrary({ project, onSelect }) {
  const [library, setLibrary] = useState(null);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState('');
  const [query, setQuery] = useState('');
  const [preview, setPreview] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    api.get('/api/assets/music', { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setLibrary(data); })
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [refresh]);

  const { root, catalog = {}, tracks = [] } = library || {};
  const recommended = recommendPool(project);
  const pools = Object.keys(catalog);
  const pool = selected || recommended || tracks[0]?.pool || pools[0];
  const suggested = tracks.find(t => t.pool === recommended);
  const current = project.bgm_mode === 'custom' && project.bgm
    ? (project.bgm_playlist?.length ? project.bgm_playlist : [project.bgm]) : [];
  const search = query.trim().toLowerCase();
  const matches = name => name.toLowerCase().includes(search);
  const visible = tracks.filter(t => search ? matches(t.name) : t.pool === pool);
  const missing = (search ? pools : [pool]).flatMap(key =>
    (catalog[key] || []).filter(([name, artist]) => matches(name + ' ' + artist)
      && !tracks.some(t => t.pool === key && t.name.toLowerCase().includes(name.toLowerCase()))));
  return (
    <section className="space-y-2 rounded-lg border border-slate-200 p-2.5">
      <div className="flex items-center gap-2">
        <strong>本地曲库</strong>
        <input aria-label="搜索配乐" className="wb-input min-w-0 flex-1 py-1 text-xs" placeholder="搜索全部曲目"
          value={query} onChange={e => setQuery(e.target.value)} />
        <button type="button" className="wb-btn-secondary text-xs" onClick={() => { setPreview(''); setRefresh(v => v + 1); }}>刷新</button>
      </div>
      {error && <p role="alert" className="text-red-600">{error}</p>}
      <div className="flex flex-wrap gap-1">
        {pools.map(key => (
          <button type="button" key={key} aria-pressed={!search && key === pool}
            className={'rounded-md px-2 py-1 ' + (!search && key === pool ? 'bg-teal-700 text-white' : 'bg-slate-100 text-slate-600')}
            onClick={() => { setSelected(key); setQuery(''); setPreview(''); }}>
            {key} · {tracks.filter(t => t.pool === key).length}{key === recommended ? ' 推荐' : ''}
          </button>
        ))}
      </div>
      {root && <p className="select-text break-all text-slate-500">存放位置　{root}{!search && '\\' + pool}</p>}
      {visible.map(({ name, path, pool: group }) => (
        <div key={path}>
          <div className="flex items-center gap-2">
            <span className="min-w-0 flex-1 truncate" title={path}>{search && group + ' · '}{name}</span>
            {path === suggested?.path && <span className="text-teal-700">文案推荐</span>}
            <button type="button" onClick={() => setPreview(preview === path ? '' : path)}>{preview === path ? '收起' : '试听'}</button>
            {current.length > 0 && current.length < 20 && !current.includes(path) &&
              <button type="button" onClick={() => onSelect([...current, path])}>追加</button>}
            <button type="button" className="wb-btn-secondary text-xs" disabled={current.length === 1 && current[0] === path}
              onClick={() => onSelect([path])}>{current.length === 1 && current[0] === path ? '已应用' : current.length ? '替换全部' : '应用'}</button>
          </div>
          {preview === path && <audio controls autoPlay className="mt-1 h-8 w-full" src={mediaUrl(path)} />}
        </div>
      ))}
      {library && !visible.length && <p className="text-slate-500">{search ? '未找到本地音乐' : '将音频放入上方目录，刷新后即可试听和应用。'}</p>}
      {!!missing.length && <details open={!visible.length}>
        <summary className="cursor-pointer text-slate-600">待下载 · {missing.length}</summary>
        {missing.map(([name, artist, term]) => (
          <div key={name} className="mt-2 flex items-center justify-between gap-2">
            <span>{name} <span className="text-slate-500">{artist}</span></span>
            <a className="shrink-0 text-teal-700" href={'https://y.qq.com/n/ryqq/search?w=' + encodeURIComponent(term)}
              target="_blank" rel="noreferrer">QQ 音乐 ↗</a>
          </div>
        ))}
      </details>}
    </section>
  );
}
