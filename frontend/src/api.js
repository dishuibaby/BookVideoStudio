import { getTaskOutcome } from './taskStatus.js';

const API_BASE = '';
let sessionPromise;

function ensureSession() {
  if (!sessionPromise) {
    sessionPromise = fetch('/api/session', {
      method: 'POST', headers: { 'X-Studio-Client': 'workbench' }, signal: AbortSignal.timeout(8_000),
    })
      .then((res) => {
        if (!res.ok) throw new ApiError(`无法建立本机工作台会话 (${res.status})`, res.status);
      })
      .catch((error) => {
        sessionPromise = null;
        if (error.name === 'TimeoutError') throw new ApiError('连接本机工作台超时，请刷新重试', 408);
        throw error;
      });
  }
  return sessionPromise;
}

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

export function mediaUrl(path) {
  if (!path) return '';
  if (/^(https?:|data:|blob:)/i.test(path)) return path;
  if (path.startsWith('/api/') || path.startsWith('/media/')) return path;
  const clean = String(path).replace(/\\/g, '/').replace(/^\/+/, '');
  return `/api/media?path=${encodeURIComponent(clean)}`;
}

async function parseResponse(res) {
  const ct = res.headers.get('content-type') || '';
  if (ct.includes('application/json')) {
    return await res.json();
  }
  if (ct.startsWith('image/') || ct.startsWith('audio/') || ct.includes('octet-stream')) {
    return await res.blob();
  }
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch {
    return { text };
  }
}

function sendUpload(url, options, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const abort = () => xhr.abort();
    if (options.signal?.aborted) {
      reject(new DOMException('已取消上传', 'AbortError'));
      return;
    }
    xhr.open(options.method, url);
    xhr.responseType = 'blob';
    Object.entries(options.headers).forEach(([key, value]) => xhr.setRequestHeader(key, value));
    xhr.upload.onprogress = (event) => onProgress(event.loaded, event.lengthComputable ? event.total : null);
    xhr.upload.onload = (event) => onProgress(event.loaded, event.lengthComputable ? event.total : null, true);
    xhr.onload = () => {
      const headers = new Headers();
      for (const line of xhr.getAllResponseHeaders().trim().split(/\r?\n/)) {
        const separator = line.indexOf(':');
        if (separator > 0) headers.append(line.slice(0, separator), line.slice(separator + 1).trim());
      }
      resolve(new Response([204, 205, 304].includes(xhr.status) ? null : xhr.response, { status: xhr.status, headers }));
    };
    xhr.onerror = () => reject(new Error('上传连接中断，请重试'));
    xhr.onabort = () => reject(new DOMException('已取消上传', 'AbortError'));
    xhr.onloadend = () => options.signal?.removeEventListener('abort', abort);
    options.signal?.addEventListener('abort', abort, { once: true });
    xhr.send(options.body);
  });
}

export async function request(url, options = {}) {
  const { method = 'GET', body, headers = {}, signal, raw = false, onUploadProgress } = options;
  const fetchHeaders = { ...headers };
  let fetchBody = body;

  if (body && !(body instanceof FormData) && typeof body === 'object') {
    fetchHeaders['Content-Type'] = 'application/json';
    fetchBody = JSON.stringify(body);
  }

  const fetchOptions = {
    method,
    headers: fetchHeaders,
    body: fetchBody,
    signal,
  };
  const initialSession = url === '/api/health' ? null : ensureSession();
  if (initialSession) await initialSession;
  const send = () => onUploadProgress
    ? sendUpload(`${API_BASE}${url}`, fetchOptions, onUploadProgress)
    : fetch(`${API_BASE}${url}`, fetchOptions);
  let res = await send();
  if (res.status === 401 && initialSession) {
    if (sessionPromise === initialSession) sessionPromise = null;
    await ensureSession();
    res = await send();
  }

  if (raw) {
    if (!res.ok) {
      const errData = await parseResponse(res).catch(() => ({}));
      throw new ApiError(errData?.detail || errData?.message || `请求失败 (${res.status})`, res.status, errData);
    }
    return res;
  }

  const data = await parseResponse(res);
  if (!res.ok) {
    const msg =
      (typeof data?.detail === 'string' && data.detail) ||
      (Array.isArray(data?.detail) && data.detail.map((d) => d.msg || JSON.stringify(d)).join('; ')) ||
      data?.message ||
      data?.error ||
      `请求失败 (${res.status})`;
    throw new ApiError(msg, res.status, data);
  }
  return data;
}

export const api = {
  get: (url, opts) => request(url, { ...opts, method: 'GET' }),
  post: (url, body, opts) => request(url, { ...opts, method: 'POST', body }),
  put: (url, body, opts) => request(url, { ...opts, method: 'PUT', body }),
  patch: (url, body, opts) => request(url, { ...opts, method: 'PATCH', body }),
  del: (url, opts) => request(url, { ...opts, method: 'DELETE' }),
  raw: (url, opts) => request(url, { ...opts, raw: true }),
};

let sharedEventSource = null;
const taskEventListeners = new Map();

function ensureTaskEventStream() {
  if (typeof window === 'undefined' || typeof EventSource === 'undefined') return null;
  if (sharedEventSource && sharedEventSource.readyState !== EventSource.CLOSED) {
    return sharedEventSource;
  }
  try {
    const es = new EventSource('/api/events');
    es.addEventListener('task', (event) => {
      try {
        const data = JSON.parse(event.data || '{}');
        if (!data?.id) return;
        const listeners = taskEventListeners.get(data.id);
        if (listeners) {
          listeners.forEach((cb) => cb(data));
        }
      } catch {
        // Ignore malformed SSE payload
      }
    });
    sharedEventSource = es;
    return es;
  } catch {
    return null;
  }
}

export function subscribeTaskEvents(taskId, onUpdate) {
  if (!taskId || typeof onUpdate !== 'function') return () => {};
  ensureTaskEventStream();
  let set = taskEventListeners.get(taskId);
  if (!set) {
    set = new Set();
    taskEventListeners.set(taskId, set);
  }
  set.add(onUpdate);
  return () => {
    const cur = taskEventListeners.get(taskId);
    if (!cur) return;
    cur.delete(onUpdate);
    if (cur.size === 0) taskEventListeners.delete(taskId);
  };
}

/**
 * Poll a background task until it completes, fails, or is cancelled.
 * Uses SSE push updates for instant progress and relaxes fallback polling.
 * @param {string} taskId
 * @param {(task: object) => void} onProgress
 * @param {{ intervalMs?: number, signal?: AbortSignal, timeoutMs?: number }} options
 */
export async function pollTask(taskId, onProgress, options = {}) {
  const { intervalMs = 1000, signal, timeoutMs = 15 * 60 * 1000, onConnection } = options;
  if (!taskId) return null;

  let wakeResolver = null;
  let wakePending = false;
  let checkpointRevision = 0;
  const wake = () => {
    if (wakeResolver) {
      const fn = wakeResolver;
      wakeResolver = null;
      fn();
    } else {
      wakePending = true;
    }
  };
  const unsubscribe = subscribeTaskEvents(taskId, (evt) => {
    if (onProgress) onProgress(evt);
    const outcome = getTaskOutcome(evt?.status);
    const revision = Number(evt?.checkpoint_revision || 0);
    if (revision > checkpointRevision) {
      checkpointRevision = revision;
      wake();
    } else if (outcome && outcome !== 'active') {
      wake();
    }
  });

  const fallbackMs = Math.max(intervalMs, 4000);
  const deadline = Date.now() + timeoutMs;
  try {
    while (Date.now() < deadline) {
      wakePending = false;
      if (signal?.aborted) {
        throw new Error('已取消轮询');
      }
      let task;
      try {
        task = await api.get(`/api/tasks/${encodeURIComponent(taskId)}`, { signal });
      } catch (error) {
        if (signal?.aborted || !onConnection || (error.status && error.status < 500)) throw error;
        onConnection(false);
        await new Promise((resolve) => setTimeout(resolve, intervalMs));
        continue;
      }
      onConnection?.(true);
      checkpointRevision = Math.max(checkpointRevision, Number(task?.checkpoint_revision || 0));
      if (onProgress) onProgress(task);

      const outcome = getTaskOutcome(task?.status);
      if (outcome === 'succeeded') {
        return task;
      }
      if (outcome === 'failed') {
        throw Object.assign(new Error(task?.error || task?.message || '任务执行失败'), { task });
      }
      if (outcome === 'cancelled') {
        throw Object.assign(new Error(task?.message || '任务已取消'), { task });
      }
      if (outcome === 'interrupted') throw Object.assign(new Error(task?.message || '工作台已重启，任务中断'), { task });

      if (wakePending) continue;
      await new Promise((resolve) => {
        const timer = setTimeout(() => {
          wakeResolver = null;
          resolve();
        }, fallbackMs);
        wakeResolver = () => {
          clearTimeout(timer);
          resolve();
        };
      });
    }
    throw new Error('等待时间已到，可在记录页查看任务状态');
  } finally {
    unsubscribe();
  }
}

export function formatDuration(seconds) {
  const s = Number(seconds || 0);
  if (!Number.isFinite(s) || s <= 0) return '00:00';
  const mins = Math.floor(s / 60);
  const secs = Math.floor(s % 60);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export function downloadTextFile(filename, content, mime = 'text/plain;charset=utf-8') {
  downloadBlob(filename, new Blob([content], { type: mime }));
}

function downloadBlob(filename, blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const COVER_IMAGE_EXTENSIONS = {
  'image/jpeg': 'jpg',
  'image/png': 'png',
  'image/webp': 'webp',
  'image/gif': 'gif',
  'image/avif': 'avif',
  'image/bmp': 'bmp',
  'image/tiff': 'tiff',
  'image/svg+xml': 'svg',
  'image/x-icon': 'ico',
};

export async function downloadCoverImage(source, filename) {
  const url = mediaUrl(source);
  const isManaged = url.startsWith('/api/');
  const response = isManaged ? await api.raw(url) : await fetch(url).catch(() => null);
  if (!response?.ok) throw new Error('无法读取封面图片，请重新抓取封面后再保存');

  const image = await response.blob();
  const extension = COVER_IMAGE_EXTENSIONS[image.type.split(';')[0]];
  if (!extension || !image.size) throw new Error('封面图片格式无法识别');
  const safeName = String(filename).replace(/[<>:"/\\|?*\s]+/g, ' ').trim() || 'Cover';
  downloadBlob(safeName + '.' + extension, image);
}
