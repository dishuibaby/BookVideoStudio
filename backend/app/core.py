from __future__ import annotations
import copy, hashlib, json, os, re, sqlite3, threading, uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from .subtitle_style import REFERENCE_STYLE,LEGACY_STYLE
from .dynamics import default_dynamics
from . import APP_ID

DEFAULT_DISCLAIMER_TEXT = "图片由AI生成与网络下载\n科普视频，无不良引导"
CURRENT_DATABASE_VERSION = 6

def uid(): return uuid.uuid4().hex
def now(): return datetime.now(timezone.utc).isoformat()
def digest(value):
    data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()
def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uid() + ".part")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
from .paths import candidates as data_home_candidates, data_home as _resolve_data_home

def data_home():
    root = _resolve_data_home()
    if not os.environ.get("HU_BUDDY_NO_LEGACY_IMPORT"):
        try:
            from .legacy_import import import_legacy_data
            import_legacy_data(root)
        except Exception:
            # An import failure must never block the first launch.
            pass
    return root
def resource(name):
    import sys
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "resources" / name

@dataclass
class Subtitle:
    text: str
    start_us: int
    end_us: int
    id: str = field(default_factory=uid)
    provenance: str = "manual"
@dataclass
class Shot:
    text: str = ""
    id: str = field(default_factory=uid)
    description: str = ""
    prompt: str = ""
    image: str = ""
    audio: str = ""
    reference: str = ""
    duration_us: int = 4_000_000
    timeline_speed: float = 1.0
    motion: str = "none"
    dynamics_override: dict | None = None
    fit: str = "cover"
    scale: float = 1.0
    x: float = 0.0
    y: float = 0.0
    crop: list[float] = field(default_factory=lambda: [0,0,1,1])
    subtitles: list[dict] = field(default_factory=list)
    image_history: list[dict] = field(default_factory=list)
    image_candidate: dict = field(default_factory=dict)
    audio_history: list[dict] = field(default_factory=list)
    image_hash: str = ""
    audio_hash: str = ""
    style_snapshot: dict = field(default_factory=dict)
    source_range: list[int] = field(default_factory=list)
    status: str = "待制作"
@dataclass
class Project:
    title: str = "未命名作品"
    # New projects may use a temporary title until copy is available. Existing
    # and manually renamed projects must never be silently renamed.
    auto_title: bool = False
    id: str = field(default_factory=uid)
    source_url: str = ""
    book_name: str = ""
    book_author: str = ""
    parent_project_id: str = ""
    video_description: str = ""
    video_tags: list[str] = field(default_factory=list)
    comment_guide: str = ""
    comment_template_id: str = "book_guide_1"
    intake_info: dict = field(default_factory=dict)
    original_text: str = ""
    working_text: str = ""
    voice_script: str = ""
    pronunciation_map: dict[str, str] = field(default_factory=dict)
    preflight_input_hash: str = ""
    preflight_output_hash: str = ""
    preflight_report: dict = field(default_factory=dict)
    auto_rewrite: bool = True
    rewrite_input_hash: str = ""
    rewrite_output_hash: str = ""
    rewrite_report: dict = field(default_factory=dict)
    category: str = "general"
    width: int = 1080
    height: int = 1920
    fps: int = 30
    style_id: str = "realistic"
    ratio: str = "9:16"
    resolution: str = "2K"
    # Empty follows the current system image default. A non-empty ID is an
    # explicit project choice and must never be silently rewritten on load.
    image_profile_id: str = ""
    # Empty only for projects created before per-project TTS selection existed.
    tts_profile_id: str = ""
    voice_id: str = "male-qn-qingse"
    speed: float = 1.0
    timeline_speed: float = 1.0
    shots: list[Shot] = field(default_factory=list)
    dynamics_template: dict | None = field(default_factory=default_dynamics)
    bgm: str = ""
    # 0.1.19 keeps the reference 10:3 track ratio in Jianying while applying
    # one shared safety attenuation to draft-only audio copies when required.
    bgm_mode: str = "auto_reference"
    audio_mix_preset: str = "reference_safe_10_3"
    narration_volume: float = 10.0
    bgm_volume: float = 3.0
    bgm_fade: float = 2.0
    audio_peak_limit_dbfs: float = -1.0
    subtitle_size: float = REFERENCE_STYLE["subtitle_size"]
    subtitle_y: float = REFERENCE_STYLE["subtitle_y"]
    subtitle_color: str = REFERENCE_STYLE["subtitle_color"]
    subtitle_preset: str = "reference"
    subtitle_font: str = "default"
    subtitle_intro: str = ""
    subtitle_outro: str = ""
    subtitle_loop: str = ""
    subtitle_bold: bool = False
    subtitle_border_width: float = 0.0
    subtitle_background: bool = True
    subtitle_background_color: str = "#000000"
    subtitle_background_alpha: float = .5
    subtitle_background_round: float = .3
    subtitle_background_width: float = .14
    subtitle_background_height: float = .14
    subtitle_max_width: float = 1.0
    subtitle_single_line: bool = True
    subtitle_max_chars: int = 9
    # Version 2 uses 7-9 character semantic phrases and exports each caption
    # as an independent, non-wrapping Jianying text item.
    subtitle_layout_version: int = 2
    cover_title: str = ""
    # Version 1 is the three-layer 0.1.19 title template.  ``cover_title`` is
    # retained for projects created by older versions and remains exportable.
    title_template_version: int = 1
    hook_title: str = ""
    hook_title_enabled: bool = True
    person_name: str = ""
    person_name_enabled: bool = True
    disclaimer_text: str = DEFAULT_DISCLAIMER_TEXT
    disclaimer_enabled: bool = True
    title_source_hash: str = ""
    revision: int = 0
    reviewed_revision: int = -1
    split_mode: str = "ai"
    auto_black_placeholder: bool = False
    storyboard_text_hash: str = ""
    storyboard_mode: str = ""
    storyboard_shot_min_chars: int = 0
    storyboard_shot_max_chars: int = 0
    paragraph_budget: dict = field(default_factory=dict)
    generation_review_hash: str = ""
    created: str = field(default_factory=now)
    updated: str = field(default_factory=now)
    exports: list[dict] = field(default_factory=list)
    @classmethod
    def from_dict(cls, value, *, copy_nested=True):
        value = copy.deepcopy(value) if copy_nested else dict(value)
        value["shots"] = [Shot(**s) for s in value.get("shots", [])]
        value.setdefault("auto_title", False)
        if "bgm_mode" not in value:
            # 0.1.17/0.1.18 stored only an optional path. Preserve a chosen
            # custom track; an empty legacy value adopts the approved default
            # BGM on the next *new* export. Existing export folders are never
            # rewritten.
            value["bgm_mode"] = "custom" if value.get("bgm") else "auto_reference"
            value["bgm_volume"] = 3.0
            value["bgm_fade"] = 2.0
        value.setdefault("audio_mix_preset", "reference_safe_10_3")
        value.setdefault("narration_volume", 10.0)
        value.setdefault("audio_peak_limit_dbfs", -1.0)
        if "title_template_version" not in value:
            # Existing projects must retain their exact old appearance.  The
            # new template becomes active only for a new project or an explicit
            # upgrade initiated by the user/AI-title workflow.
            value["title_template_version"] = 0
            value.setdefault("hook_title", "")
            value["hook_title_enabled"] = False
            value.setdefault("person_name", "")
            value["person_name_enabled"] = False
            value.setdefault("disclaimer_text", DEFAULT_DISCLAIMER_TEXT)
            value["disclaimer_enabled"] = False
            value.setdefault("title_source_hash", "")
        else:
            enabled = bool(value.get("title_template_version", 0))
            value.setdefault("hook_title", "")
            value.setdefault("hook_title_enabled", enabled)
            value.setdefault("person_name", "")
            value.setdefault("person_name_enabled", enabled)
            value.setdefault("disclaimer_text", DEFAULT_DISCLAIMER_TEXT)
            value.setdefault("disclaimer_enabled", enabled)
            value.setdefault("title_source_hash", "")
        value.setdefault('dynamics_template', None)
        value.setdefault("auto_black_placeholder", False)
        if value["shots"] and not value.get("storyboard_text_hash"):
            value["storyboard_text_hash"] = digest(value.get("working_text", ""))
        if "subtitle_preset" not in value:
            # Opening an older project must not silently change its appearance.
            for key,default in LEGACY_STYLE.items():value.setdefault(key,default)
        elif "subtitle_single_line" not in value:
            # Upgrade the reference preset's missing short-caption rule. A
            # deliberately custom/legacy layout remains unchanged.
            value["subtitle_single_line"]=value["subtitle_preset"]=="reference"
        if "subtitle_layout_version" not in value:
            # Upgrade the old reference default (12 characters) to the safer
            # single-line layout.  Custom and legacy presets keep their exact
            # saved choice.
            if value.get("subtitle_preset")=="reference":
                if value.get("subtitle_max_chars",12)==12:value["subtitle_max_chars"]=9
                value["subtitle_layout_version"]=2
            else:value["subtitle_layout_version"]=1
        return cls(**value)
    def snapshot(self): return asdict(self)
    def touch(self):
        self.revision += 1; self.updated = now(); self.reviewed_revision = -1

class Store:
    """One SQLite connection per operation; no connection crosses a Qt thread."""
    def __init__(self, root=None):
        self.root = Path(root) if root else data_home()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / "state.sqlite3"
        with self.connect() as c:
            version=c.execute("PRAGMA user_version").fetchone()[0]
            if version>CURRENT_DATABASE_VERSION:raise ValueError("项目数据来自更高版本的 BingVBox，请更新程序后再打开；没有修改旧数据库。")
            if 0<version<CURRENT_DATABASE_VERSION:
                self._backup_before_migration(c,version)
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,title TEXT,updated TEXT,data TEXT);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY,kind TEXT,scope TEXT,input_hash TEXT,
              status TEXT,remote_id TEXT DEFAULT '',provider TEXT,data TEXT,created TEXT,updated TEXT);
            CREATE TABLE IF NOT EXISTS lab(id TEXT PRIMARY KEY,kind TEXT,path TEXT,data TEXT,created TEXT);
            CREATE TABLE IF NOT EXISTS lab_jobs(
              id TEXT PRIMARY KEY,
              kind TEXT NOT NULL,
              batch_id TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL DEFAULT 'pending',
              label TEXT NOT NULL DEFAULT '',
              path TEXT NOT NULL DEFAULT '',
              data TEXT NOT NULL DEFAULT '{}',
              error TEXT NOT NULL DEFAULT '',
              created TEXT NOT NULL,
              updated TEXT NOT NULL,
              finished TEXT NOT NULL DEFAULT '',
              CHECK(status IN ('pending','running','waiting_remote','succeeded','failed','cancelled'))
            );
            CREATE INDEX IF NOT EXISTS lab_jobs_kind_created ON lab_jobs(kind,created DESC);
            CREATE INDEX IF NOT EXISTS lab_jobs_batch ON lab_jobs(batch_id,created);
            CREATE TABLE IF NOT EXISTS voices(account TEXT,voice_id TEXT,data TEXT,PRIMARY KEY(account,voice_id));
            CREATE TABLE IF NOT EXISTS production_jobs(
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL,
              project_title TEXT NOT NULL,
              project_revision INTEGER NOT NULL DEFAULT 0,
              mode TEXT NOT NULL DEFAULT 'automatic',
              status TEXT NOT NULL DEFAULT 'queued',
              stage TEXT NOT NULL DEFAULT '等待开始',
              shot_current INTEGER NOT NULL DEFAULT 0,
              shot_total INTEGER NOT NULL DEFAULT 0,
              estimated_requests INTEGER NOT NULL DEFAULT 0,
              failure_reason TEXT NOT NULL DEFAULT '',
              position INTEGER NOT NULL DEFAULT 0,
              snapshot TEXT NOT NULL DEFAULT '{}',
              metadata TEXT NOT NULL DEFAULT '{}',
              created TEXT NOT NULL,
              updated TEXT NOT NULL,
              started TEXT NOT NULL DEFAULT '',
              completed TEXT NOT NULL DEFAULT '',
              CHECK(status IN ('queued','running','needs_attention','failed','completed','cancelled'))
            );
            CREATE INDEX IF NOT EXISTS production_jobs_status_position
              ON production_jobs(status,position,created);
            CREATE UNIQUE INDEX IF NOT EXISTS production_jobs_one_active_project
              ON production_jobs(project_id)
              WHERE status IN ('queued','running','needs_attention');
            CREATE TABLE IF NOT EXISTS production_events(
              seq INTEGER PRIMARY KEY AUTOINCREMENT,
              job_id TEXT NOT NULL,
              project_id TEXT NOT NULL DEFAULT '',
              type TEXT NOT NULL,
              stage TEXT NOT NULL DEFAULT '',
              detail TEXT NOT NULL DEFAULT '',
              data TEXT NOT NULL DEFAULT '{}',
              created TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS production_events_job_seq
              ON production_events(job_id,seq);
            PRAGMA user_version=6;
            """)
            for row in c.execute("SELECT id,kind,remote_id,data FROM attempts WHERE status IN ('running','waiting_remote')").fetchall():
                try:
                    data=json.loads(row['data'] or "{}")
                    if not isinstance(data,dict):raise ValueError("attempt data is not an object")
                except (TypeError,ValueError,json.JSONDecodeError) as error:
                    # A single truncated row must never make the whole desktop
                    # application unstartable.  Preserve the exact local value
                    # inside a valid envelope, mark the remote outcome as
                    # uncertain, and require an explicit user decision before
                    # any new paid submission is possible.
                    raw=row['data']
                    if isinstance(raw,bytes):raw=raw.decode("utf-8",errors="replace")
                    repaired={
                        "data_corrupt":True,
                        "error_detail":"本地任务记录 JSON 已损坏；为避免重复付费，已暂停并等待人工核对。",
                        "corrupt_data":str(raw or ""),
                        "parse_error":str(error),
                    }
                    c.execute(
                        "UPDATE attempts SET status='uncertain',data=?,updated=? WHERE id=?",
                        (json.dumps(repaired,ensure_ascii=False),now(),row['id']),
                    )
                    continue
                resumable=row['kind']=='image' and (row['remote_id'] or data.get('media_url'))
                c.execute("UPDATE attempts SET status=?,updated=? WHERE id=?",('interrupted' if resumable else 'uncertain',now(),row['id']))
    def _backup_before_migration(self,source,version):
        """Create a consistent rollback database before raising user_version.

        New project fields live in JSON, but an older executable deliberately
        refuses a newer ``user_version``.  Keep an untouched SQLite snapshot so
        a full-installer upgrade remains recoverable without copying a live WAL
        file or modifying any project material directory.
        """
        backup_root=self.root/"migration-backups";backup_root.mkdir(parents=True,exist_ok=True)
        stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup=backup_root/f"state-v{version}-before-v{CURRENT_DATABASE_VERSION}-{stamp}-{uid()[:8]}.sqlite3"
        temporary=backup.with_suffix(".part")
        try:
            destination=sqlite3.connect(temporary)
            try:
                source.backup(destination);destination.commit()
            finally:
                destination.close()
            os.replace(temporary,backup)
        finally:temporary.unlink(missing_ok=True)
    def connect(self):
        c = sqlite3.connect(self.db, timeout=15); c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON"); return c
    def project_dir(self, p):
        d=self.root/"projects"/(p.id if isinstance(p,Project) else p)
        d.mkdir(parents=True,exist_ok=True);return d
    def save(self,p):
        p.updated=now(); data=p.snapshot()
        with self.connect() as c:
            c.execute("INSERT OR REPLACE INTO projects VALUES(?,?,?,?)",(p.id,p.title,p.updated,json.dumps(data,ensure_ascii=False)))
        atomic_json(self.project_dir(p)/"project.json",data)
    def load(self, pid):
        with self.connect() as c: row=c.execute("SELECT data FROM projects WHERE id=?",(pid,)).fetchone()
        if not row: raise ValueError("项目不存在")
        return Project.from_dict(json.loads(row[0]))
    def projects(self):
        with self.connect() as c: return [dict(r) for r in c.execute("SELECT id,title,updated FROM projects ORDER BY updated DESC")]
    def setting(self,key,default=None):
        with self.connect() as c: r=c.execute("SELECT value FROM settings WHERE key=?",(key,)).fetchone()
        return json.loads(r[0]) if r else copy.deepcopy(default)
    def set_setting(self,key,value):
        with self.connect() as c: c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",(key,json.dumps(value,ensure_ascii=False)))
    def attempt(self,kind,scope,inputs,provider,*,billing=None):
        aid=uid()
        data = {"inputs": inputs}
        if billing is not None:
            data["billing"] = billing
        with self.connect() as c:
            c.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)",(aid,kind,scope,digest(inputs),"running","",provider,json.dumps(data,ensure_ascii=False),now(),now()))
        return aid
    def update_attempt(self,aid,status,remote_id=None,**extra):
        from .model_costs import update_charge

        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            r=c.execute("SELECT data,remote_id,kind,provider FROM attempts WHERE id=?",(aid,)).fetchone()
            if not r: raise ValueError("任务记录不存在")
            data=json.loads(r[0])
            if extra.get("usage") is None and data.get("billing_confirmed"):
                extra.pop("usage", None)
            if "billing_usage" in extra:
                extra["billing_usage"] = {**(data.get("billing_usage") or {}), **extra["billing_usage"]}
            data.update(extra)
            update_charge(r[2], data, status)
            c.execute("UPDATE attempts SET status=?,remote_id=?,data=?,updated=? WHERE id=?",(status,remote_id if remote_id is not None else r[1],json.dumps(data,ensure_ascii=False),now(),aid))
        # Optional diagnostic sink runs only after the production transaction commits.
        # It queues white-listed metadata; its failure must never alter this request.
        if status in {"failed", "uncertain", "interrupted"}:
            try:
                sink=getattr(self,"diagnostic_reporter",None)
                if sink:sink.record_attempt({"id":aid,"data":data,"remote_id":remote_id if remote_id is not None else r[1],
                                           "kind":r[2],"provider":r[3],"status":status})
            except Exception:pass
    def matching_attempts(self,kind,scope,input_hash):
        with self.connect() as c:return [dict(r) for r in c.execute("SELECT * FROM attempts WHERE kind=? AND scope=? AND input_hash=? ORDER BY created DESC",(kind,scope,input_hash))]
    def attempt_by_id(self,aid):
        with self.connect() as c:
            row=c.execute("SELECT * FROM attempts WHERE id=?",(str(aid),)).fetchone()
            return dict(row) if row else None
    def attempts_for_scope(self,kind,scope):
        with self.connect() as c:
            rows=c.execute("SELECT * FROM attempts WHERE kind=? AND scope=? ORDER BY rowid DESC",
                           (str(kind),str(scope))).fetchall()
        return [dict(row) for row in rows]
    def attempts(self):
        with self.connect() as c: return [dict(r) for r in c.execute("SELECT * FROM attempts ORDER BY created DESC LIMIT 200")]
    def unresolved_attempts(self, kind=None, scopes=None):
        """Return paid submissions which require a user decision.

        Unlike ``attempts()``, this query is not limited to the newest 200
        rows.  Production recovery must be able to find an older uncertain
        request for the exact shot it is about to retry.
        """
        clauses=["status IN ('uncertain','interrupted')"]
        values=[]
        if kind:
            clauses.append("kind=?");values.append(str(kind))
        normalized=[str(value) for value in (scopes or []) if str(value)]
        if scopes is not None:
            if not normalized:return []
            clauses.append("scope IN ("+",".join("?" for _ in normalized)+")")
            values.extend(normalized)
        sql="SELECT * FROM attempts WHERE "+" AND ".join(clauses)+" ORDER BY created"
        with self.connect() as c:return [dict(r) for r in c.execute(sql,values)]
    def acknowledge_attempts(self, attempt_ids, acknowledgement):
        """Atomically acknowledge only the selected unresolved submissions."""
        ids=list(dict.fromkeys(str(value) for value in attempt_ids if str(value)))
        if not ids:return 0
        stamp=now();changed=0
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            for aid in ids:
                row=c.execute("SELECT status,data FROM attempts WHERE id=?",(aid,)).fetchone()
                if not row or row["status"] not in ("uncertain","interrupted"):continue
                try:data=json.loads(row["data"] or "{}")
                except (TypeError,ValueError,json.JSONDecodeError):data={"data_corrupt":True}
                data.update({"acknowledged_at":stamp,"acknowledgement":str(acknowledgement)})
                c.execute("UPDATE attempts SET status='acknowledged',data=?,updated=? WHERE id=?",
                          (json.dumps(data,ensure_ascii=False),stamp,aid))
                changed+=1
        return changed
    def active_paid_work(self):
        """Describe work which makes installing an update unsafe."""
        result=[]
        with self.connect() as c:
            for row in c.execute("SELECT id,project_title,stage FROM production_jobs WHERE status='running'"):
                result.append({"type":"production","id":row["id"],"label":row["project_title"],"stage":row["stage"]})
            for row in c.execute("SELECT id,kind,scope,status FROM attempts WHERE status IN ('running','waiting_remote')"):
                result.append({"type":"attempt","id":row["id"],"label":row["kind"],"stage":row["status"],"scope":row["scope"]})
            for row in c.execute("SELECT id,label,status FROM lab_jobs WHERE status IN ('running','waiting_remote')"):
                result.append({"type":"lab","id":row["id"],"label":row["label"],"stage":row["status"]})
        return result
    def delete_attempt(self,aid):
        """Delete a settled local audit row without touching generated media."""
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT status FROM attempts WHERE id=?",(aid,)).fetchone()
            if not row:raise ValueError("任务记录不存在")
            if row[0] in ("running","waiting_remote","uncertain","interrupted"):
                raise ValueError("运行中、待恢复或结果不确定的任务记录不能删除；请先完成核对")
            c.execute("DELETE FROM attempts WHERE id=?",(aid,))
    def delete_project(self,project_id):
        """Delete a project record and its local media directory."""
        import shutil
        pid=str(project_id or "").strip()
        if not pid:raise ValueError("项目 ID 无效")
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM projects WHERE id=?",(pid,))
        proj_dir=self.root/"projects"/pid
        if proj_dir.is_dir():
            shutil.rmtree(proj_dir,ignore_errors=True)
    def lab_add(self,kind,path,info):
        with self.connect() as c: c.execute("INSERT INTO lab VALUES(?,?,?,?,?)",(uid(),kind,str(path),json.dumps(info,ensure_ascii=False),now()))
    def lab_has_path(self,kind,path):
        with self.connect() as c:
            return c.execute("SELECT 1 FROM lab WHERE kind=? AND path=? LIMIT 1",
                             (str(kind),str(path))).fetchone() is not None
    def lab_list(self,kind,*,limit=-1):
        with self.connect() as c:return [dict(r) for r in c.execute(
            "SELECT * FROM lab WHERE kind=? ORDER BY created DESC LIMIT ?",(kind,limit))]
    def lab_job_create(self,kind,label="",data=None,batch_id=""):
        job_id=uid();stamp=now()
        with self.connect() as c:
            c.execute(
                "INSERT INTO lab_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id,kind,str(batch_id or ""),"pending",str(label or ""),"",
                 json.dumps(data or {},ensure_ascii=False),"",stamp,stamp,""),
            )
        return job_id
    def lab_job_update(self,job_id,status=None,*,path=None,data_updates=None,error=None,label=None):
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT data,status FROM lab_jobs WHERE id=?",(job_id,)).fetchone()
            if not row:raise ValueError("工作室任务不存在")
            try:data=json.loads(row["data"] or "{}")
            except (TypeError,ValueError,json.JSONDecodeError):data={"data_corrupt":True}
            if data_updates:data.update(copy.deepcopy(data_updates))
            new_status=str(status or row["status"])
            finished=now() if new_status in ("succeeded","failed","cancelled") else ""
            fields=["status=?","data=?","updated=?"]
            values=[new_status,json.dumps(data,ensure_ascii=False),now()]
            if path is not None:fields.append("path=?");values.append(str(path or ""))
            if error is not None:fields.append("error=?");values.append(str(error or "")[:1000])
            if label is not None:fields.append("label=?");values.append(str(label or ""))
            if finished:fields.append("finished=?");values.append(finished)
            values.append(job_id)
            c.execute(f"UPDATE lab_jobs SET {','.join(fields)} WHERE id=?",values)
    def lab_jobs(self,kind=None,*,limit=200):
        try:limit=max(1,min(int(limit),1000))
        except (TypeError,ValueError):limit=200
        with self.connect() as c:
            if kind is None:
                rows=c.execute("SELECT * FROM lab_jobs ORDER BY created DESC LIMIT ?",(limit,)).fetchall()
            else:
                rows=c.execute("SELECT * FROM lab_jobs WHERE kind=? ORDER BY created DESC LIMIT ?",(kind,limit)).fetchall()
        return [dict(r) for r in rows]
    def lab_batch_jobs(self,kind,batch_id):
        if not batch_id:return []
        with self.connect() as c:
            rows=c.execute("SELECT * FROM lab_jobs WHERE kind=? AND batch_id=? ORDER BY created,id",
                           (str(kind),str(batch_id))).fetchall()
        return [dict(row) for row in rows]
    def lab_batches(self,kind,*,limit=100):
        with self.connect() as c:
            rows=c.execute("SELECT batch_id, MIN(created) AS created, COUNT(*) AS total "
                           "FROM lab_jobs WHERE kind=? AND batch_id!='' AND batch_id NOT LIKE 'single-%' "
                           "GROUP BY batch_id ORDER BY created DESC LIMIT ?",(str(kind),int(limit))).fetchall()
        return [dict(row) for row in rows]
    def production_event_add(self,job_id,event_type,detail,*,project_id="",stage="",data=None):
        payload=json.dumps(data or {},ensure_ascii=False)
        with self.connect() as c:
            c.execute(
                "INSERT INTO production_events(job_id,project_id,type,stage,detail,data,created) VALUES(?,?,?,?,?,?,?)",
                (str(job_id),str(project_id or ""),str(event_type),str(stage or ""),str(detail or ""),payload,now()),
            )
    def production_events(self,job_id,*,limit=500):
        try:limit=max(1,min(int(limit),2000))
        except (TypeError,ValueError):limit=500
        with self.connect() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM production_events WHERE job_id=? ORDER BY seq DESC LIMIT ?",
                (job_id,limit),
            )]
    def voice_save(self,account,voice_id,data):
        with self.connect() as c:c.execute("INSERT OR REPLACE INTO voices VALUES(?,?,?)",(account,voice_id,json.dumps(data,ensure_ascii=False)))
    def save_named_voice(self, account, voice_id, name):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT data FROM voices WHERE account=? AND voice_id=?", (account, voice_id)).fetchone()
            data = json.loads(row[0]) if row else {"kind": "用户添加", "lifecycle": "待验证"}
            data.update(name=name, local_name=name)
            connection.execute("INSERT OR REPLACE INTO voices VALUES(?,?,?)", (account, voice_id, json.dumps(data, ensure_ascii=False)))

    def delete_added_voice(self, account, voice_id):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT data FROM voices WHERE account=? AND voice_id=?", (account, voice_id)).fetchone()
            if not row or json.loads(row[0]).get("kind") != "用户添加":
                return False
            connection.execute("DELETE FROM voices WHERE account=? AND voice_id=?", (account, voice_id))
            key = "selected_voice_" + account
            selection = connection.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            if selection and json.loads(selection[0]) == voice_id:
                connection.execute("DELETE FROM settings WHERE key=?", (key,))
            return True

    def sync_voice(self,account,voice_id,remote_name,kind):
        # Platform lists may omit names. Keep local aliases and clone metadata.
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT data FROM voices WHERE account=? AND voice_id=?",(account,voice_id)).fetchone()
            old=json.loads(row[0]) if row else {}
            local_name=old.get("local_name","")
            if not local_name and old.get("kind")!="系统" and old.get("name") not in (None,"",voice_id):
                local_name=old["name"]  # Preserve names created by version 0.1.0.
            item={**old,"name":local_name or remote_name or voice_id,"kind":kind,
                  "provider_name":remote_name or "","synced":now(),"remote_available":True}
            if local_name:item["local_name"]=local_name
            item.setdefault("lifecycle","平台可用")
            c.execute("INSERT OR REPLACE INTO voices VALUES(?,?,?)",(account,voice_id,json.dumps(item,ensure_ascii=False)))
        return {"voice_id":voice_id,**item}
    def voices(self,account):
        with self.connect() as c:
            rows=[{"voice_id":r[0],**json.loads(r[1])} for r in c.execute("SELECT voice_id,data FROM voices WHERE account=?",(account,))]
        return sorted(rows,key=lambda v:(v.get("kind")=="系统",v.get("name",v["voice_id"]).casefold()))

class Secrets:
    SERVICE=APP_ID
    _backend=None
    @classmethod
    def _vault(cls):
        # Do not ask keyring to scan every installed Python entry point during
        # Windows startup.  Selecting Credential Manager directly is both
        # deterministic and much faster on machines with many Python packages.
        # The shared source package also runs on macOS, where Keychain must be
        # selected by keyring's platform backend instead.
        if cls._backend is None:
            import sys
            if sys.platform=="win32":
                from keyring.backends.Windows import WinVaultKeyring
                cls._backend=WinVaultKeyring()
            else:
                import keyring
                cls._backend=keyring.get_keyring()
        return cls._backend
    @classmethod
    def get(cls,ref):
        return cls._vault().get_password(cls.SERVICE,ref) or ""
    @classmethod
    def set(cls,ref,value):
        vault=cls._vault()
        if value: vault.set_password(cls.SERVICE,ref,value)
        else:
            try: vault.delete_password(cls.SERVICE,ref)
            except Exception: pass

def json_result(raw):
    raw=raw.strip()
    if raw.startswith("```"):
        raw=re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$","",raw)
    try: return json.loads(raw)
    except (ValueError,TypeError) as e: raise ValueError("模型没有返回完整有效的 JSON；结果已保留，请修改提示词后重试。") from e

def split_paragraphs(text):
    result=[]; start=0
    for m in re.finditer(r".*?(?:\n+|$)",text, re.S):
        if m.end()<=m.start():continue
        if m.group().strip():result.append(Shot(text=m.group(),source_range=[m.start(),m.end()]))
    if not result and text.strip():result=[Shot(text=text,source_range=[0,len(text)])]
    return result

def split_by_anchors(text,anchors):
    if not isinstance(anchors,list) or not anchors or not all(isinstance(a,str) and a for a in anchors):
        raise ValueError("分镜结果必须是非空结尾锚点数组")
    clean=[]; mapping=[]
    for i,ch in enumerate(text):
        if ch not in "“”":clean.append(ch);mapping.append(i)
    clean="".join(clean)
    normalized=[anchor.replace("“","").replace("”","") for anchor in anchors]
    if not all(normalized):raise ValueError("分镜锚点去除中文引号后不能为空")

    # Resolve the complete ordered anchor sequence, not each anchor in
    # isolation.  A phrase may legitimately occur twice while the anchors
    # before and after it leave only one monotonic, non-overlapping path.
    # Count at most two complete paths: one is safe, two means genuinely
    # ambiguous.  This keeps the lossless coverage check below as the final
    # authority and never silently chooses the first repeated phrase.
    occurrences=[]
    for n,anchor in enumerate(normalized):
        values=[];start=0
        while True:
            pos=clean.find(anchor,start)
            if pos<0:break
            values.append(pos);start=pos+1
        if not values:raise ValueError(f"第 {n+1} 个锚点无法对应原文")
        occurrences.append(values)

    from functools import lru_cache
    @lru_cache(maxsize=None)
    def paths(index,minimum):
        count=0;chosen=None;anchor=normalized[index]
        for pos in occurrences[index]:
            if pos<minimum:continue
            end=pos+len(anchor)
            if index==len(normalized)-1:
                # The final anchor must reach the textual end; closing Chinese
                # quotes and whitespace are restored through ``mapping``.
                original_end=mapping[end-1]+1
                if text[original_end:].replace("”","").strip():continue
                sub_count,sub_path=1,()
            else:
                sub_count,sub_path=paths(index+1,end)
            if not sub_count:continue
            if chosen is None:chosen=(pos,)+sub_path
            count=min(2,count+sub_count)
            if count>1:return count,chosen
        return count,chosen or ()

    count,positions=paths(0,0)
    if not count:raise ValueError("分镜锚点顺序或结尾无法完整对应原文")
    if count>1:
        repeated=next((n+1 for n,values in enumerate(occurrences[:-1]) if len(values)>1),1)
        raise ValueError(f"第 {repeated} 个锚点重复，整组仍有多种映射；请采用按段落分镜或手动调整")

    original_cursor=0;shots=[]
    for anchor,pos in zip(normalized,positions):
        end=pos+len(anchor);original_end=mapping[end-1]+1
        while original_end<len(text) and text[original_end] in "”":original_end+=1
        shots.append(Shot(text=text[original_cursor:original_end],source_range=[original_cursor,original_end]))
        original_cursor=original_end
    if text[original_cursor:].strip():
        raise ValueError("模型分镜没有覆盖文案末尾，未采用不完整结果")
    if original_cursor<len(text):
        shots[-1].text+=text[original_cursor:];shots[-1].source_range[1]=len(text)
    if "".join(s.text for s in shots)!=text:raise ValueError("分镜原文覆盖校验失败")
    return shots

def parse_image_prompts(raw,shots):
    from .prompt_results import image_prompt_json,caption_matches
    values=image_prompt_json(raw,[s.text for s in shots])
    if not isinstance(values,list) or len(values)!=len(shots):raise ValueError("镜头提示词数量不匹配")
    found={}
    for item in values:
        if not isinstance(item,dict):raise ValueError("镜头提示词条目必须包含编号、旁白和画面描述")
        sid=item.get("id")
        if isinstance(sid,bool) or not isinstance(sid,(int,str)):raise ValueError("镜头编号无效")
        if str(sid) in found:raise ValueError("模型返回了重复镜头编号")
        found[str(sid)]=item
    output=[]
    for i,shot in enumerate(shots,1):
        item=found.get(str(i))
        if (not item or ('cap' in item and not caption_matches(item['cap'],shot.text))
                or not isinstance(item.get("desc_prompt"),str) or not item["desc_prompt"].strip()):
            raise ValueError(f"第 {i} 镜字幕或编号被模型改动，未覆盖原分镜")
        output.append(item["desc_prompt"])
    return output

def chunk_text(text,limit=2500):
    if not text.strip():raise ValueError("请先输入配音文案")
    out=[];remain=text
    while len(remain)>limit:
        cut=max((remain.rfind(c,0,limit)+1 for c in "。！？；\n"),default=0)
        if cut<=0:cut=limit
        out.append(remain[:cut]);remain=remain[cut:]
    if remain:out.append(remain)
    return out

def validate_subtitles(shot):
    previous=0
    for s in shot.subtitles:
        a,b=int(s["start_us"]),int(s["end_us"])
        if a<previous or b<=a or b>shot.duration_us+40_000 or not s["text"].strip():
            raise ValueError("字幕时间必须有序、不重叠，且位于本镜头时长内")
        previous=b

def normal_text(text):
    return "".join(c for c in text if c.isalnum()).casefold()

def subtitle_from_provider(rows,spoken,duration_us):
    if not isinstance(rows,list):raise ValueError("平台字幕格式不是数组")
    out=[]
    for row in rows:
        # Observed MiniMax sentence subtitles use time_begin/time_end (ms).
        # text_begin/text_end are character offsets, never timestamps.
        if not isinstance(row,dict) or not isinstance(row.get("text"),str):
            raise ValueError("平台字幕缺少有效文字")
        fields=("time_begin","time_end") if "time_begin" in row or "time_end" in row else ("start","end")
        if not all(key in row for key in fields):raise ValueError("平台未返回已知的字幕时间字段")
        try:
            values=[row[key] for key in fields]
            if any(isinstance(v,bool) for v in values):raise ValueError()
            start,end=[round(float(v)*1000) for v in values]
        except (TypeError,ValueError,OverflowError):
            raise ValueError("平台字幕时间不是有效的毫秒数") from None
        out.append(asdict(Subtitle(row["text"],start,end,provenance="provider_ms")))
    if normal_text("".join(s["text"] for s in out))!=normal_text(spoken):
        raise ValueError("平台字幕与配音文案不同，需要人工校对")
    probe=Shot(text=spoken,duration_us=duration_us,subtitles=out);validate_subtitles(probe)
    return out
