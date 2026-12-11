"""Pricing snapshots and summaries for production provider attempts."""
from contextvars import ContextVar
from copy import deepcopy
from decimal import Decimal, InvalidOperation, localcontext
import json
import re


SETTING = "studio_model_costs"
DEFAULT = {"usd_to_cny": "6.7", "prices": []}
KINDS = ("image", "llm", "tts", "asr")
UNITS = {
    "llm": ("million_tokens",),
    "image": ("image",),
    "tts": ("thousand_characters", "minute"),
    "asr": ("minute",),
}
ENTITY = re.compile(r"(?:copy-)?[a-f0-9]{32}\Z")
recreation_source = ContextVar("recreation_cost_source", default=("", []))


def number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or amount > Decimal("1000000000000000"):
        return None
    if amount.as_tuple().exponent < -12:
        return None
    return amount


def decimal_text(value):
    return format(value, "f")


def validate_settings(payload):
    rate = number(payload.get("usd_to_cny"))
    rows = payload.get("prices")
    if rate is None or rate == 0 or not isinstance(rows, list) or len(rows) > 2000:
        raise ValueError("请填写大于 0 的美元汇率及有效的单价")
    prices = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("单价格式有误")
        provider, model, kind, unit, currency = (
            row.get(key) for key in ("provider", "model", "kind", "unit", "currency")
        )
        if not all(isinstance(value, str) and value.strip() and len(value) <= 300
                   for value in (provider, model, kind, unit, currency)):
            raise ValueError("请选择供应商、模型和计费方式")
        provider, model = provider.strip(), model.strip()
        if unit not in UNITS.get(kind, ()) or currency not in {"USD", "CNY"}:
            raise ValueError("计费单位或币种有误")
        identity = (provider, model, kind)
        if identity in seen:
            raise ValueError("同一供应商、模型和能力只能设置一条单价")
        seen.add(identity)
        price = {"provider": provider, "model": model, "kind": kind, "unit": unit, "currency": currency}
        for key in ("input", "output") if kind == "llm" else ("price",):
            value = number(row.get(key))
            if value is None:
                raise ValueError("单价须为非负数字，最多支持 12 位小数")
            price[key] = decimal_text(value)
        prices.append(price)
    return {"usd_to_cny": decimal_text(rate), "prices": prices}


def purpose(kind, scope, task_type):
    if task_type in {"intake", "batch_intake"} and kind in {"llm", "asr"}:
        return "production" if scope.endswith("/intake-ocr") else "transcription"
    if "/book-recreation/" in scope or task_type in {
        "book_recreation", "book_voice_script", "book_cover_titles", "rewrite", "copy_targeted_revise",
    }:
        return "recreation"
    return "production"


def snapshot(store, kind, scope, inputs, provider, current):
    entity = current.get("project_id") if current else ""
    if not isinstance(entity, str) or not ENTITY.fullmatch(entity):
        entity = scope.split("/", 1)[0]
    if kind not in KINDS or not ENTITY.fullmatch(entity):
        return None
    origin = ""
    if entity.startswith("copy-"):
        meta = store.setting("studio_copy_meta:" + entity, {})
        candidate = meta.get("origin_project_id", "") if isinstance(meta, dict) else ""
        if isinstance(candidate, str) and ENTITY.fullmatch(candidate) and not candidate.startswith("copy-"):
            origin = candidate
    config = store.setting(SETTING, DEFAULT)
    model = inputs.get("model")
    pricing = next((row for row in config["prices"]
                    if (row["provider"], row["model"], row["kind"]) == (provider, model, kind)), None)
    task_type = (current or {}).get("type")
    role = purpose(kind, scope, task_type)
    source, refs = recreation_source.get() if role == "recreation" else ("", [])
    return {
        "entity": entity, "owner": origin or entity, "purpose": role,
        "source": source, "transcription_refs": refs,
        "task": (current or {}).get("id", ""),
        "rate": config["usd_to_cny"], "pricing": pricing,
        "local": provider == "local-whisper",
    }


def _quantity(usage, *keys):
    for key in keys:
        value = number(usage.get(key))
        if value is not None:
            return value
    return None


def charge(billing, kind, data):
    pricing = billing.get("pricing")
    if billing.get("local"):
        return Decimal(0)
    if not pricing:
        return None
    usage = data.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    measured = data.get("billing_usage") or {}
    inputs = data.get("inputs") or {}
    with localcontext() as context:
        context.prec = 100
        if kind == "llm":
            incoming = _quantity(usage, "prompt_tokens", "input_tokens")
            outgoing = _quantity(usage, "completion_tokens", "output_tokens")
            prices = [Decimal(pricing["input"]), Decimal(pricing["output"])]
            if any(price and value is None for price, value in zip(prices, (incoming, outgoing))):
                return None
            amount = ((incoming or 0) * prices[0] + (outgoing or 0) * prices[1]) / 1_000_000
        else:
            price = Decimal(pricing["price"])
            if price == 0:
                return Decimal(0)
            unit = pricing["unit"]
            if unit == "image":
                quantity = _quantity(measured, "images")
                divisor = 1
            elif unit == "thousand_characters":
                quantity = _quantity(measured, "characters")
                if quantity is None and isinstance(inputs.get("text"), str):
                    quantity = len(inputs["text"])
                divisor = 1000
            else:
                quantity = _quantity(measured, "duration_us")
                divisor = 60_000_000
            if quantity is None:
                return None
            amount = quantity * price / divisor
        return amount * Decimal(billing["rate"]) if pricing["currency"] == "USD" else amount


def update_charge(kind, data, status):
    billing = data.get("billing")
    if not billing:
        return
    if data.get("billing_confirmed") or status == "succeeded":
        billing["state"] = "confirmed"
        amount = charge(billing, kind, data)
        if amount is not None:
            billing["amount"] = decimal_text(amount)
    elif billing.get("state") != "confirmed":
        billing["state"] = "pending" if status in {"waiting_remote", "uncertain", "interrupted"} else ""


def _bucket():
    return {"total": Decimal(0), "count": 0, "pending": 0, "historical": 0}


def _add(bucket, amount, state):
    if state == "historical":
        bucket["historical"] += 1
    elif amount is None:
        bucket["pending"] += 1
    else:
        with localcontext() as context:
            context.prec = 110
            bucket["total"] += amount
        bucket["count"] += 1


def _summary():
    return {**_bucket(), "by_kind": {}, "by_purpose": {}}


def _add_entry(summary, kind, role, amount, state):
    _add(summary, amount, state)
    _add(summary["by_kind"].setdefault(kind, _bucket()), amount, state)
    _add(summary["by_purpose"].setdefault(role, _bucket()), amount, state)


def _serialize(value):
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    return value


def _merge_bucket(target, other):
    with localcontext() as context:
        context.prec = 110
        for key in ("total", "count", "pending", "historical"):
            target[key] += other[key]


def clean_refs(refs):
    if not isinstance(refs, list):
        return []
    return [value for value in refs if isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value)]


def transcription_refs(store, document_ids):
    from studio_copy_library import DOCUMENT_PREFIX

    with store.connect() as connection:
        rows = connection.execute("""
            SELECT ids.value, json_extract(settings.value, '$.intake_info.transcription_cost_attempts')
            FROM json_each(?) AS ids JOIN settings ON settings.key = ? || ids.value
        """, (json.dumps(list(document_ids)), DOCUMENT_PREFIX))
        return {row[0]: clean_refs(json.loads(row[1])) for row in rows if row[1]}


class CostSummaries:
    def __init__(self, store, *, entity_ids=None, transcription_refs=()):
        self.total = _summary()
        self.entities = {}
        self.owners = {}
        self.sources = {}
        self.source_refs = {}
        self.transcriptions = {}
        refs = set(transcription_refs)
        with store.connect() as connection:
            # Project detail reads only its own attempts, linked-owner attempts and
            # the exact transcription references needed by the copy.
            where = ""
            args = ()
            if entity_ids is not None:
                args = tuple(json.dumps(list(values)) for values in (entity_ids, entity_ids, entity_ids, refs))
                where = """
                    AND (json_extract(data, '$.billing.entity') IN (SELECT value FROM json_each(?))
                    OR json_extract(data, '$.billing.owner') IN (SELECT value FROM json_each(?))
                    OR (json_extract(data, '$.billing') IS NULL AND
                      substr(scope, 1, instr(scope || '/', '/') - 1) IN (SELECT value FROM json_each(?)))
                    OR id IN (SELECT value FROM json_each(?)))
                """
            rows = connection.execute("""
                SELECT id, kind, scope, status, json_extract(data, '$.billing') AS billing
                FROM attempts
                WHERE kind IN ('image', 'llm', 'tts', 'asr') AND json_valid(data)
            """ + where, args)
            for row in rows:
                billing = json.loads(row["billing"]) if row["billing"] else None
                if billing:
                    state = billing.get("state")
                    if not state and row["status"] in {"waiting_remote", "uncertain", "interrupted"}:
                        state = "pending"
                    if not state:
                        continue
                    entity, owner, role = (billing[key] for key in ("entity", "owner", "purpose"))
                    source = billing.get("source")
                    amount = Decimal(billing["amount"]) if "amount" in billing else None
                else:
                    scope = row["scope"] or ""
                    entity = owner = scope.split("/", 1)[0]
                    if not ENTITY.fullmatch(entity) or row["status"] not in {
                        "succeeded", "waiting_remote", "uncertain", "interrupted",
                    }:
                        continue
                    role, source, amount, state = purpose(row["kind"], scope, ""), "", None, "historical"
                kind = row["kind"]
                _add_entry(self.total, kind, role, amount, state)
                _add_entry(self.entities.setdefault(entity, _summary()), kind, role, amount, state)
                _add_entry(self.owners.setdefault(owner, _summary()), kind, role, amount, state)
                if source:
                    by_source = self.sources.setdefault(entity, {})
                    _add(by_source.setdefault(source, _bucket()), amount, state)
                    refs_by_source = self.source_refs.setdefault(entity, {})
                    refs_by_source.setdefault(source, set()).update(clean_refs(billing.get("transcription_refs")))
                if role == "transcription":
                    self.transcriptions[row["id"]] = (kind, amount, state)

    def _transcription(self, entity, refs):
        if not refs:
            return self.entities.get(entity, _summary())["by_purpose"].get("transcription", _bucket())
        selected = _bucket()
        for attempt_id in set(refs):
            entry = self.transcriptions.get(attempt_id)
            if entry:
                _, amount, state = entry
                _add(selected, amount, state)
        return selected

    def project(self, entity, *, transcription_refs=(), linked_document="", linked_origin="", linked_refs=()):
        owned = self.owners.get(entity, _summary())
        direct = self.entities.get(entity, _summary())
        transcription = self._transcription(entity, transcription_refs)
        related = None
        if linked_document and linked_origin != entity:
            related = _bucket()
            _merge_bucket(related, self.entities.get(linked_document, _summary()))
            if linked_refs:
                _merge_bucket(related, self._transcription(linked_document, linked_refs))
        main = owned
        if entity.startswith("copy-"):
            main = deepcopy(direct)
            for attempt_id in set(transcription_refs):
                entry = self.transcriptions.get(attempt_id)
                if entry:
                    kind, amount, state = entry
                    _add_entry(main, kind, "transcription", amount, state)
        refs_by_source = self.source_refs.get(entity, {})
        return _serialize({
            **main,
            "recreation": main["by_purpose"].get("recreation", _bucket()),
            "transcription": transcription,
            "recreation_sources": self.sources.get(entity, {}),
            "source_transcription": {
                source: self._transcription("", list(refs)) for source, refs in refs_by_source.items()
            },
            "related": related,
        })

    def overall(self):
        return _serialize(self.total)
