"""Local rotating tracebacks, with credentials and URL query strings redacted."""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
import sys
import threading
import traceback
from urllib.parse import urlsplit, urlunsplit

MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 2
_lock = threading.RLock()
_secrets = set()

def register_secret(value):
    if value:
        with _lock:
            _secrets.add(str(value))

def redact(value, secrets=()):
    text = str(value)
    with _lock:
        known = _secrets.union(str(x) for x in secrets if x)
    for secret in sorted(known, key=len, reverse=True):
        text = text.replace(secret, '[密钥已隐藏]')
    text = re.sub(r'(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]+', r'\1[密钥已隐藏]', text)
    text = re.sub(r'(?i)\bsk-[A-Za-z0-9_-]+', '[密钥已隐藏]', text)
    text = re.sub(r'''(?ix)(["']?(?:api[_-]?key|access[_-]?token|authorization|password|secret)["']?\s*[:=]\s*["']?)[^\s,"'}]+''', r'\1[密钥已隐藏]', text)
    def clean_url(match):
        try:
            url = urlsplit(match.group(0))
            host = url.netloc.rsplit('@', 1)[-1]
            return urlunsplit((url.scheme, host, url.path, '[查询参数已隐藏]' if url.query else '', ''))
        except ValueError:
            return '[地址已隐藏]'
    return re.sub(r'''https?://[^\s<>"']+''', clean_url, text)

def log_exception(root, error, source, context=''):
    """Keep chained stack frames without dumping locals or HTTP payloads."""
    try:
        path = Path(root) / 'logs' / 'diagnostics.log'
        text = redact(f'{source} {context}\n' + ''.join(traceback.format_exception(type(error), error, error.__traceback__)))
        if len(text)>64*1024:text=text[:32*1024]+'\n[过长异常信息已截断]\n'+text[-32*1024:]
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding='utf-8', delay=True)
            try:
                handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
                record = logging.LogRecord('hu-buddy', logging.ERROR, '', 0, text, (), None)
                handler.handle(record)
            finally:
                handler.close()
        return str(path)
    except (OSError, ValueError):
        if sys.stderr:
            print('BingVBox：诊断日志无法写入，请检查数据目录权限和磁盘空间。', file=sys.stderr)
        return None
