const API_BASE = '';
let sessionPromise;

async function ensureSession() {
  if (!sessionPromise) {
    sessionPromise = fetch('/api/session', { method: 'POST', headers: { 'X-Studio-Client': 'workbench' } })
      .then((res) => {
        if (!res.ok) throw new ApiError(`无法建立本机工作台会话 (${res.status})`, res.status);
      })
      .catch((error) => {
        sessionPromise = null;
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
  if (url !== '/api/health') await ensureSession();
  const send = () => onUploadProgress
    ? sendUpload(`${API_BASE}${url}`, fetchOptions, onUploadProgress)
    : fetch(`${API_BASE}${url}`, fetchOptions);
  let res = await send();
  if (res.status === 401 && url !== '/api/health') {
    sessionPromise = null;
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

/**
 * Poll a background task until it completes, fails, or is cancelled.
 * @param {string} taskId
 * @param {(task: object) => void} onProgress
 * @param {{ intervalMs?: number, signal?: AbortSignal, timeoutMs?: number }} options
 */
export async function pollTask(taskId, onProgress, options = {}) {
  const { intervalMs = 1000, signal, timeoutMs = 15 * 60 * 1000, onConnection } = options;
  if (!taskId) return null;

  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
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
    if (onProgress) onProgress(task);

    const status = String(task?.status || '').toLowerCase();
    if (['done', 'completed', 'succeeded', 'success'].includes(status)) {
      return task;
    }
    if (['failed', 'error'].includes(status)) {
      throw Object.assign(new Error(task?.error || task?.message || '任务执行失败'), { task });
    }
    if (['cancelled', 'canceled'].includes(status)) {
      throw Object.assign(new Error(task?.message || '任务已取消'), { task });
    }
    if (status === 'interrupted') throw Object.assign(new Error(task?.message || '工作台已重启，任务中断'), { task });

    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  throw new Error('等待时间已到，可在记录页查看任务状态');
}

export function formatDuration(seconds) {
  const s = Number(seconds || 0);
  if (!Number.isFinite(s) || s <= 0) return '00:00';
  const mins = Math.floor(s / 60);
  const secs = Math.floor(s % 60);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export function formatSrtTime(seconds) {
  const msTotal = Math.max(0, Math.round(Number(seconds || 0) * 1000));
  const hrs = Math.floor(msTotal / 3600000);
  const mins = Math.floor((msTotal % 3600000) / 60000);
  const secs = Math.floor((msTotal % 60000) / 1000);
  const ms = msTotal % 1000;
  return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')},${String(ms).padStart(3, '0')}`;
}

export function downloadTextFile(filename, content, mime = 'text/plain;charset=utf-8') {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
