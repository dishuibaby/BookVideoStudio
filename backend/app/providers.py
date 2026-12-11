from __future__ import annotations
import asyncio,base64,copy,io,json,mimetypes,os,re,time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
import httpx
from .core import Secrets,Shot,digest,uid,now,chunk_text,subtitle_from_provider,normal_text,validate_subtitles,atomic_json
from .media import save_image,audio_duration,concat_audio
from .image_quality import require_picture,BlankImageError
from .image_prompt_safety import enforce_no_readable_text
from .jobs import Cancelled
from .network import read_with_retry, NETWORK_FAILURES, physical_https_source
from .diagnostics import register_secret, log_exception, redact
from .stepfun_compat import (stepfun_audible_text, supports_stepfun_json_schema,
                             supports_stepfun_reasoning, validate_tts_voice)
from .config_readiness import invalidate_profile_test
from .neko_image import (NEKO_PROFILE, NEKO_BASE_URL, NEKO_MODEL, NEKO_QUALITY_OPTIONS,
                         request_size as neko_size, request_quality as neko_quality)
from .codex_image import (CODEX_PROFILE, CODEX_MODEL, check_codex_available, generate_codex_image)

DEFAULT_PROFILES=[
 {"id":"llm-default","kind":"llm","provider":"chat-completions","name":"文案模型","base_url":"https://api.deepseek.com/v1","model":"deepseek-chat","secret_ref":"llm-default"},
 {"id":"image-ark","kind":"image","provider":"ark","name":"火山 Seedream","base_url":"https://ark.cn-beijing.volcengine.com/api/v3","model":"doubao-seedream-4-0-250828","secret_ref":"image-ark"},
 {"id":"tts-minimax","kind":"tts","provider":"minimax","name":"MiniMax 配音与克隆","base_url":"https://api.minimax.cn/v1","model":"speech-2.8-turbo","secret_ref":"tts-minimax"},
 {"id":"tts-doubao","kind":"tts","provider":"doubao","name":"豆包语音 V3","base_url":"https://openspeech.bytedance.com/api/v3","model":"seed-tts-2.0","secret_ref":"tts-doubao","app_id":""},
 {"id":"image-ark-seedream5","kind":"image","provider":"ark","name":"火山方舟 Seedream 5.0（国内推荐）","base_url":"https://ark.cn-beijing.volces.com/api/v3","model":"doubao-seedream-5-0-260128","secret_ref":"image-ark-seedream5"},
 {"id":"llm-stepfun","kind":"llm","provider":"stepfun","protocol":"chat-completions","name":"阶跃 Step Plan 文案（已停用）","base_url":"https://api.stepfun.com/step_plan/v1","model":"step-3.5-flash-2603","reasoning_effort":"low","manual_alternatives":["step-3.7-flash"],"not_recommended_models":["step-router-v1"],"unverified_models":["step-3.5-flashv"],"secret_ref":"stepfun","proxy_mode":"direct"},
 {"id":"tts-stepfun","kind":"tts","provider":"stepfun","name":"阶跃 StepAudio 2.5 TTS","base_url":"https://api.stepfun.com/step_plan/v1","model":"stepaudio-2.5-tts","secret_ref":"stepfun","response_format":"mp3","asr_enabled":False,"asr_model":"stepaudio-2.5-asr","asr_enable_itn":False,"proxy_mode":"direct"}
 ,{"id":"tts-aurastd","kind":"tts","provider":"aurastd","name":"Aura Studio 配音（推荐）","base_url":"https://tts.aurastd.com/api/v1","model":"minimax-speech-2.8-turbo","secret_ref":"tts-aurastd"}
 ,{"id":"llm-apimart-deepseek-v4-flash","kind":"llm","provider":"apimart","name":"APIMart · DeepSeek V4 Flash（推荐）","base_url":"https://api.apib.ai/v1","model":"deepseek-v4-flash","secret_ref":"apimart-quickstart","proxy_mode":"system"}
 ,{"id":"image-apimart-sunburst","kind":"image","provider":"apimart","name":"APIMart · GPT Image 2.5 Sunburst（主力）","base_url":"https://api.apib.ai/v1","model":"gpt-image-2.5-sunburst","secret_ref":"apimart-image","quality":"medium","proxy_mode":"direct"}
 ,{"id":"image-apimart-flare","kind":"image","provider":"apimart","name":"APIMart · GPT Image 2.5 Flare（备选）","base_url":"https://api.apib.ai/v1","model":"gpt-image-2.5-flare","secret_ref":"apimart-image","quality":"medium","proxy_mode":"direct"}
]
DEFAULT_PROFILES.append(copy.deepcopy(NEKO_PROFILE))
DEFAULT_PROFILES.append(copy.deepcopy(CODEX_PROFILE))
STEPFUN_ASR_PROFILE={"id":"asr-stepfun","kind":"asr","provider":"stepfun","name":"阶跃 StepAudio 2.5 ASR（默认关闭）","base_url":"https://api.stepfun.com/step_plan/v1","model":"stepaudio-2.5-asr","secret_ref":"stepfun","endpoint":"audio/asr/sse","enabled":False,"proxy_mode":"direct"}
TTS_DISPLAY_ORDER=("tts-aurastd","tts-stepfun","tts-minimax","tts-doubao")

def profile_kinds(profile):
    """Return ordered list of usages ('llm'/'image'/'tts') supported by a profile."""
    if not isinstance(profile,dict):return []
    raw=profile.get("kinds")
    if isinstance(raw,list) and raw:
        valid=[k for k in ("llm","image","tts") if k in raw]
        if valid:return valid
    k=profile.get("kind")
    return [k] if k in ("llm","image","tts") else []

def profile_supports_kind(profile,kind):
    return kind in profile_kinds(profile)

def profile_for_kind(profile,kind):
    """Return a copy of profile resolved for a specific usage ('llm'/'image'/'tts')."""
    out=copy.deepcopy(profile)
    if not kind:return out
    out["kind"]=kind
    models=out.get("models")
    if isinstance(models,dict) and str(models.get(kind) or "").strip():
        out["model"]=str(models[kind]).strip()
    return out

def ordered_tts_profiles(profiles):
    """Keep the recommended Aura TTS first while retaining every optional service."""
    positions={profile_id:index for index,profile_id in enumerate(TTS_DISPLAY_ORDER)}
    rows=[profile_for_kind(profile,"tts") for profile in profiles if profile_supports_kind(profile,"tts")]
    return [profile for _,profile in sorted(enumerate(rows),
        key=lambda row:(positions.get(row[1].get("id"),len(positions)),row[0]))]
RATIOS=["21:9","16:9","3:2","4:3","1:1","3:4","2:3","9:16"]
SIZE_2K={"21:9":(3024,1296),"16:9":(2560,1440),"3:2":(2496,1664),"4:3":(2304,1728),"1:1":(2048,2048),"3:4":(1728,2304),"2:3":(1664,2496),"9:16":(1440,2560)}
STEPFUN_IMAGE_SIZES={"9:16":"1360x768","3:4":"1184x896","1:1":"1024x1024","4:3":"896x1184","16:9":"768x1360"}
STEPFUN_IMAGE_SHUTDOWN=date(2026,10,10)
RETIRED_STEPFUN_IMAGE_PROFILE={"id":"image-stepfun","kind":"image","provider":"stepfun",
    "name":"阶跃 Step Image（模型已下线）","base_url":"https://api.stepfun.com/step_plan/v1",
    "model":"step-image-edit-2","secret_ref":"stepfun","response_format":"url",
    "cfg_scale":1.0,"steps":8,"text_mode":False,"proxy_mode":"direct"}

def ensure_stepfun_image_available(today=None):
    if (today or date.today())>=STEPFUN_IMAGE_SHUTDOWN:
        error=ProviderError("阶跃 Step Image 已下线，不能再提交生图请求；请在系统设置中选择可用的生图模型。已有图片和历史记录不受影响")
        error.stop_batch=True
        raise error

def is_retired_stepfun_text(profile):
    return profile.get("kind")=="llm" and profile.get("id")=="llm-stepfun"


def retired_profile_reason(profile):
    """Keep old records readable while excluding retired models from new choices."""
    if is_retired_stepfun_text(profile):
        return "文案服务已停用"
    if profile.get("kind")=="image" and (profile.get("id")=="image-stepfun" or
            profile.get("provider")=="stepfun" and profile.get("model")=="step-image-edit-2"):
        return "模型已下线"
    if profile.get("kind")=="llm" and ("easyrouter" in str(profile.get("id","")).casefold() or
            "easyrouter" in str(profile.get("name","")).casefold()):
        return "旧配置，不可新选"
    return ""

def new_selectable_profile(profile):
    return profile.get("provider")!="modelscope" and not retired_profile_reason(profile)

def size_for(config,ratio,resolution):
    if ratio not in RATIOS:raise ValueError("不支持的画面比例")
    provider=config["provider"];model=config["model"].lower()
    if provider=="neko":return neko_size(ratio,resolution)
    if provider=="modelscope":
        if resolution!="1K":raise ValueError("魔搭适配器目前只开放 1K 档；2K/4K 请使用支持该尺寸的 Seedream 配置")
        w,h=SIZE_2K[ratio];return f"{round(w/2/16)*16}x{round(h/2/16)*16}"
    if provider=="ark":
        if "seedream-4-0" not in model and resolution=="1K":
            raise ValueError("此模型的 1K 能力尚未验证，请选择 2K 或 4K")
        w,h=SIZE_2K[ratio];factor={"1K":.55,"2K":1,"4K":2}[resolution]
        return f"{round(w*factor/16)*16}x{round(h*factor/16)*16}"
    if provider=="stepfun":
        if resolution!="1K":raise ValueError("StepFun 图片只支持官方固定 1K 尺寸；不能伪装成 2K/4K")
        if ratio not in STEPFUN_IMAGE_SIZES:raise ValueError("StepFun 图片没有此精确比例；请选择 9:16、3:4、1:1、4:3 或 16:9")
        return STEPFUN_IMAGE_SIZES[ratio]
    if provider=="apimart":
        if resolution not in ("1K","2K","4K"):raise ValueError("APIMart 仅支持 1K、2K、4K")
        return ratio
    if provider=="openai":
        if resolution not in ("1K","2K","4K"):raise ValueError("自定义生图接口仅支持 1K、2K、4K")
        w,h=SIZE_2K[ratio];factor={"1K":.55,"2K":1,"4K":2}[resolution]
        return f"{round(w*factor/16)*16}x{round(h*factor/16)*16}"
    if provider=="codex-cli":
        if resolution not in ("1K","2K","4K"):raise ValueError("Codex CLI 生图仅支持 1K、2K、4K")
        return ratio
    raise ValueError("尚不支持此图片协议")

class ProviderError(ValueError):
    def __init__(self,message,status=None):
        super().__init__(message);self.status=status;self.stop_batch=status in (401,402,403,429)

class ContentReviewRejected(ProviderError):
    """A terminal content-review rejection for one image request only."""
    def __init__(self,message,detail="",status=400):
        super().__init__(message,status=status)
        self.stop_batch=False
        self.skippable_image=True
        self.failure_kind="content_review"
        # This exception is created only after the image provider returned an
        # explicit moderation result.  Placeholder eligibility must never be
        # inferred for requests that were stopped locally before submission.
        self.request_submitted=True
        self.detail=detail

class UnchangedImageReviewInput(ProviderError):
    """Local guard for an image input already rejected by moderation.

    A provider-confirmed review failure is a terminal result for the exact
    request inputs.  Re-submitting those inputs would be a new paid request,
    so automatic/project resume must stop before creating another attempt.
    Explicit single-image redraws can still opt in with ``force=True``.
    """
    def __init__(self):
        super().__init__(
            "本镜上次提交相同画面输入时已被平台审核拒绝。提示词、参考图、画风、"
            "比例、清晰度和绘图模型都没有变化；本次已在本机阻止提交，不会产生新费用。"
            "请先修改失败镜头的画面输入后再继续。"
        )
        self.stop_batch=True
        self.skippable_image=False
        self.failure_kind="unchanged_image_review_input"
        self.request_submitted=False


def image_request_inputs(config,prompt,negative,ratio,resolution,reference=""):
    """Return the canonical, secret-free input object used for image billing.

    Keeping this construction in one place lets the provider boundary and the
    recovery UI compare exactly the same prompt/reference/style/model request.
    """
    prompt=enforce_no_readable_text(prompt)
    size=size_for(config,ratio,resolution)
    inputs={
        "prompt":prompt,
        "negative":negative,
        "size":size,
        "model":config["model"],
        "config":config["id"],
        "reference_hash":digest(Path(reference).read_bytes()) if reference else "",
        "account":config.get("account",""),
    }
    if config.get("provider")=="stepfun":
        inputs.update({key:config.get(key,default) for key,default in (
            ("cfg_scale",1.0),("steps",8),("text_mode",False),("seed",None),
            ("response_format","url"),
        )})
    if config.get("provider")=="apimart":
        inputs.update(resolution=resolution.lower(),quality=config.get("quality","medium"),base_url=config["base_url"])
    if config.get("provider")=="neko":
        inputs.update(base_url=config["base_url"], response_format="b64_json")
        if quality := neko_quality(config):inputs["quality"]=quality
    return inputs


def image_request_signature(config,prompt,negative,ratio,resolution,reference=""):
    """Stable signature for every field that can change an image submission."""
    return digest(image_request_inputs(
        config,prompt,negative,ratio,resolution,reference
    ))

class SpeechContentReviewRejected(ProviderError):
    """A provider-confirmed review rejection for one narration request."""
    def __init__(self,message,detail="",status=451):
        super().__init__(message,status=status)
        self.stop_batch=False
        self.failure_kind="tts_content_review"
        self.request_submitted=True
        self.detail=detail

class ImageAssetUnavailable(ProviderError):
    """The provider completed an image request but its media URL is unusable."""
    def __init__(self,message,status=None):
        super().__init__(message,status=status)
        self.stop_batch=False
        self.failure_kind="image_asset_unavailable"
        self.request_submitted=True
        self.skippable_image=True

class Uncertain(ProviderError):
    def __init__(self,message):
        super().__init__(message)
        self.stop_batch=True

class SafeConnectionFailure(ProviderError):
    """A transport failure that happened before an HTTP request was submitted."""
    def __init__(self,message,detail=""):
        super().__init__(message)
        self.stop_batch=True
        self.detail=detail

def sanitize(text,key=""):
    text=redact(text,(key,))
    if key:text=text.replace(key,"[密钥已隐藏]")
    return re.sub(r"(?i)(Bearer\s+|sk-)[A-Za-z0-9._-]+",r"\1[已隐藏]",text)[:700]

def _content_review_text(value):
    if not isinstance(value,str):
        try:value=json.dumps(value,ensure_ascii=False)
        except (TypeError,ValueError):value=str(value)
    lowered=value.casefold()
    return any(marker in lowered for marker in (
        "inappropriate","content_filtered","content filter","content policy",
        "safety policy","safety","moderation","risk_control","sensitive content",
        "censorship_blocked","内容审核","审核拦截","敏感内容",
    ))

def _content_review_failure(detail,key=""):
    if not isinstance(detail,str):detail=json.dumps(detail,ensure_ascii=False)
    return ContentReviewRejected(
        "本镜图片未通过平台内容审核。已保留该镜旁白，并继续生成后续图片和全部配音；"
        "可修改本镜画面描述后重试、导入图片，或明确选择黑色占位后导出。",
        sanitize(detail,key),
    )

def _speech_content_review_failure(detail,key=""):
    if not isinstance(detail,str):detail=json.dumps(detail,ensure_ascii=False)
    return SpeechContentReviewRejected(
        "本镜旁白未通过配音平台内容审核。图片和已有配音均已保留；"
        "请修改本镜旁白，或切换配音模型/音色后，只补这一镜配音。",
        sanitize(detail,key),
    )

def _is_image_path(path):
    return path in ('images/generations','images/edits')

def _is_speech_path(path):
    return path in ('t2a_v2','audio/speech','tts')

def _apimart_result_image(task):
    """Find a generated image in known result wrappers, never in request metadata."""
    result=task.get("result") if isinstance(task,dict) else None
    stack=[(result,None,0)]
    inspected=0
    keys=("images","image_urls","imageUrls","output_images","outputs",
          "output","data","url","image_url","imageUrl")
    while stack and inspected<256:
        node,expires,depth=stack.pop()
        inspected+=1
        if isinstance(node,str):
            if node.startswith(("https://","http://")):
                return node,expires
        elif depth<8 and isinstance(node,list):
            stack.extend((item,expires,depth+1) for item in reversed(node))
        elif depth<8 and isinstance(node,dict):
            expires=node.get("expires_at",expires)
            stack.extend((node[key],expires,depth+1) for key in reversed(keys) if key in node)
    return "",None

def _httpx_client_kwargs(config,transport):
    """Keep proxy selection consistent across every HTTP path for a provider."""
    options={"transport":transport}
    if config.get("provider")=="stepfun":
        mode=config.get("proxy_mode") or "direct"
        if mode=="direct":options["trust_env"]=False
        elif mode!="system":raise ValueError("StepFun 网络方式只能是直连或系统代理")
    if config.get("provider") in ("apimart","neko","openai"):
        mode=config.get("proxy_mode") or "direct"
        if mode=="direct":options["trust_env"]=False
        elif mode!="system":raise ValueError("APIMart 网络方式只能是直连或系统代理")
    return options

class API:
    def __init__(self,store,config,token,progress=lambda _:None,transport=None,api_key=None):
        self.store=store;self.config=copy.deepcopy(config);self.token=token;self.progress=progress;self.transport=transport
        self.connection_source=""
        if config.get("provider")=="codex-cli":
            self.key="codex-cli-local"
            return
        self.key=api_key or (Secrets.get(config["secret_ref"]) if transport is None else "test-secret")
        if not self.key:raise ValueError(f"请先在设置中保存 {config['name']} 的 API 密钥")
        register_secret(self.key)
        parsed=urlparse(config["base_url"])
        if config.get("provider")=="neko" and (config.get("kind")!="image" or config.get("model")!=NEKO_MODEL or config.get("base_url")!=NEKO_BASE_URL):
            raise ValueError("鑫旺 Neko 固定使用 https://api.790053500.com/v1 和 gpt-image-2")
        if parsed.scheme not in ("http","https"):
            raise ValueError("API 地址必须以 http:// 或 https:// 开头")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:raise ValueError("API 地址不应包含密码、查询密钥或片段")
        if config.get("provider")=="stepfun" and (parsed.scheme!="https" or (parsed.hostname or "").casefold()!="api.stepfun.com"
                or parsed.port not in (None,443) or parsed.path.rstrip("/")!="/step_plan/v1"):
            raise ValueError("StepFun Base URL 必须是官方地址 https://api.stepfun.com/step_plan/v1，已阻止向其他主机发送密钥")
        if config.get("provider")=="apimart" and (parsed.scheme!="https" or (parsed.hostname or "").casefold() not in {"api.apimart.ai","api.apib.ai"}
                or parsed.port not in (None,443) or parsed.path.rstrip("/")!="/v1"):
            raise ValueError("APIMart Base URL 必须是 https://api.apimart.ai/v1 或 https://api.apib.ai/v1，已阻止向登录网站发送密钥")
        if config.get("provider")=="aurastd" and (parsed.scheme!="https" or (parsed.hostname or "").casefold()!="tts.aurastd.com"
                or parsed.port not in (None,443) or parsed.path.rstrip("/")!="/api/v1"):
            raise ValueError("Aura Studio Base URL 必须是 https://tts.aurastd.com/api/v1，已阻止向其他网站发送密钥")
    def endpoint(self,path):return self.config["base_url"].rstrip("/")+"/"+path.lstrip("/")
    def _stepfun_client_kwargs(self,url):
        options=_httpx_client_kwargs(self.config,self.transport)
        if self.transport is None and (self.config.get("proxy_mode") or "direct")=="direct":
            parsed=urlparse(url);host=parsed.hostname or ""
            source=physical_https_source(host,parsed.port or 443) if host else ""
            if source:
                options["transport"]=httpx.HTTPTransport(local_address=source,retries=0)
                self.connection_source=source
            else:self.connection_source=""
        return options
    def _stepfun_sync_request(self,method,path,headers,timeout=None,**kwargs):
        """Use httpx's synchronous Windows TLS path for StepFun only.

        The async AnyIO TLS backend can time out during ``start_tls`` on some
        Windows installations even though the same host succeeds immediately
        through httpx's synchronous backend.  This helper always runs via
        ``asyncio.to_thread`` so it never blocks the Qt job loop.
        """
        timeout=timeout or httpx.Timeout(240,connect=20)
        url=self.endpoint(path)
        with httpx.Client(timeout=timeout,**self._stepfun_client_kwargs(url)) as client:
            return client.request(method,url,headers=headers,**kwargs)
    def _stepfun_transport_error(self,error,action,submitted_may_be_unknown=False):
        mode=self.config.get("proxy_mode") or "direct"
        route="直连" if mode=="direct" else "系统代理"
        detail=f"provider=stepfun; phase=connect; proxy_mode={mode}; transport={type(error).__name__}"
        if self.connection_source:detail+=f"; physical_source={self.connection_source}"
        if isinstance(error,(httpx.ConnectTimeout,httpx.ConnectError,httpx.ProxyError)):
            advice=("请检查网络后重试；若直连持续失败，可在系统设置切换为“系统代理”。"
                    if mode=="direct" else
                    "请确认代理软件已启动且代理端口可用；也可以切回“直连”重新测试。")
            return SafeConnectionFailure(
                f"StepFun {route}连接未建立（{type(error).__name__}），请求尚未提交到平台，可以安全重试。"
                +advice,
                detail,
            )
        if submitted_may_be_unknown:
            uncertain=Uncertain(f"{action}连接在发送后中断，平台是否接收尚不确定；未自动重试，请先查平台记录")
            uncertain.detail=detail.replace("phase=connect","phase=send_or_receive")
            return uncertain
        failure=ProviderError(f"{action}网络失败，请检查连接后重试")
        failure.stop_batch=True;failure.detail=detail.replace("phase=connect","phase=receive")
        return failure
    @staticmethod
    def _safe_pre_submit_failure(error):
        # These failures happen before an HTTP request body can be accepted by
        # the provider.  Read/Write timeouts are intentionally excluded: once
        # transmission starts, retrying could duplicate a paid request.
        return isinstance(error,(httpx.ConnectTimeout,httpx.ConnectError,
                                 httpx.ProxyError,httpx.PoolTimeout))
    async def request(self,method,path,**kwargs):
        self.token.check()
        method=method.upper()
        headers={"Authorization":"Bearer "+self.key}
        headers.update(kwargs.pop("headers",{}))
        try:
            if self.config.get("provider")=="stepfun":
                async def send():
                    response=await asyncio.to_thread(self._stepfun_sync_request,method,path,headers,**kwargs)
                    if method=='GET' and response.status_code>=500:response.raise_for_status()
                    return response
                if method=='GET':r=await read_with_retry(send,self.token,self.progress,'查询')
                else:
                    try:r=await send()
                    except NETWORK_FAILURES as first:
                        if not self._safe_pre_submit_failure(first):raise
                        self.progress("连接尚未建立，正在安全重试 1 次（不会重复提交）")
                        await asyncio.sleep(.6);self.token.check();r=await send()
            else:
                async with httpx.AsyncClient(timeout=httpx.Timeout(240,connect=20),**_httpx_client_kwargs(self.config,self.transport)) as c:
                    async def send():
                        response=await c.request(method,self.endpoint(path),headers=headers,**kwargs)
                        if method=='GET' and response.status_code>=500:response.raise_for_status()
                        return response
                    if method=='GET':r=await read_with_retry(send,self.token,self.progress,'查询')
                    else:
                        try:r=await send()
                        except NETWORK_FAILURES as first:
                            if not self._safe_pre_submit_failure(first):raise
                            self.progress("连接尚未建立，正在安全重试 1 次（不会重复提交）")
                            await asyncio.sleep(.6);self.token.check();r=await send()
        except NETWORK_FAILURES as e:
            if self.config.get("provider")=="stepfun":raise self._stepfun_transport_error(e,"提交" if method=="POST" else "查询",method=="POST") from e
            if method=="POST" and self._safe_pre_submit_failure(e):
                raise SafeConnectionFailure("连接未建立，请求尚未提交到平台，可以安全重试") from e
            if method=="POST":raise Uncertain("提交连接在发送后中断，平台是否接收尚不确定；未自动重试，请先查平台记录") from e
            raise ProviderError("查询网络失败，远端任务仍可稍后恢复") from e
        except httpx.HTTPStatusError as e:
            raise ProviderError(f'查询暂时不可用（HTTP {e.response.status_code}），远端任务已保留，可稍后恢复',status=e.response.status_code) from e
        if r.status_code>=400:
            if method=='POST' and r.status_code>=500:
                raise Uncertain(f'提交后平台返回 HTTP {r.status_code}，是否完成尚不确定；未自动重试，请先核对平台记录')
            if (self.config.get("provider")=="apimart" and self.config.get("kind")=="llm"
                    and method=="POST" and r.status_code==404):
                try:remote_error=r.json().get("error",{})
                except (ValueError,AttributeError):remote_error={}
                if isinstance(remote_error,dict) and remote_error.get("code")=="model_not_found":
                    error=ProviderError(
                        f"APIMart 文案模型 {self.config['model']} 本次无法调用（model_not_found，HTTP 404）。"
                        "模型目录显示可用也不能保证生成线路此刻正常。请稍后在原项目重试，"
                        "或在系统设置中手动换用其他文案模型；软件不会自动重试或切换付费模型。",
                        status=404,
                    )
                    error.detail=sanitize(r.text,self.key)
                    raise error
            if _is_image_path(path) and r.status_code in (400,422,451) and _content_review_text(r.text):
                raise _content_review_failure(r.text,self.key)
            if _is_speech_path(path) and r.status_code in (400,422,451) and _content_review_text(r.text):
                raise _speech_content_review_failure(r.text,self.key)
            label={401:"密钥无效",403:"权限不足",402:"余额不足",429:"限流或额度不足"}.get(r.status_code,"接口请求失败")
            raise ProviderError(f"{label}（HTTP {r.status_code}）："+sanitize(r.text,self.key),status=r.status_code)
        try:data=r.json()
        except ValueError as e:
            if method=="POST" and self.config.get("provider")=="neko" and _is_image_path(path):
                raise Uncertain("鑫旺 Neko 提交后返回非 JSON 内容；请先核对平台记录，未自动重提") from e
            raise ProviderError("平台返回了非 JSON 结果") from e
        if not isinstance(data,dict):raise ProviderError('平台返回结构不符合接口约定，请检查所选接口和模型')
        if data.get("error"):
            if _is_image_path(path) and _content_review_text(data["error"]):
                raise _content_review_failure(data["error"],self.key)
            if _is_speech_path(path) and _content_review_text(data["error"]):
                raise _speech_content_review_failure(data["error"],self.key)
            raise ProviderError(sanitize(data["error"],self.key))
        if data.get("base_resp",{}).get("status_code",0)!=0:
            if _is_speech_path(path) and _content_review_text(data["base_resp"]):
                raise _speech_content_review_failure(data["base_resp"],self.key)
            if self.config['provider']=='minimax' and data['base_resp'].get('status_code')==1008:
                error=ProviderError('MiniMax API 余额不足，已停止后续配音。补充该 API 账户余额后，可在原项目继续生成缺失配音。',status=402)
                error.detail=sanitize(data['base_resp'],self.key)
                raise error
            raise ProviderError(sanitize(data["base_resp"],self.key))
        return data
    async def post_media(self,path,**kwargs):
        """Submit one paid media request and return either JSON or raw bytes.

        POST is deliberately sent exactly once.  In particular, a timeout is an
        unknown remote outcome rather than permission to charge the user again.
        """
        self.token.check()
        headers={"Authorization":"Bearer "+self.key}
        headers.update(kwargs.pop("headers",{}))
        try:
            async def send_once():
                if self.config.get("provider")=="stepfun":
                    return await asyncio.to_thread(self._stepfun_sync_request,"POST",path,headers,**kwargs)
                async with httpx.AsyncClient(timeout=httpx.Timeout(240,connect=20),**_httpx_client_kwargs(self.config,self.transport)) as c:
                    return await c.request("POST",self.endpoint(path),headers=headers,**kwargs)
            try:r=await send_once()
            except NETWORK_FAILURES as first:
                if not self._safe_pre_submit_failure(first):raise
                self.progress("连接尚未建立，正在安全重试 1 次（不会重复提交）")
                await asyncio.sleep(.6);self.token.check();r=await send_once()
        except NETWORK_FAILURES as e:
            if self.config.get("provider")=="stepfun":raise self._stepfun_transport_error(e,"提交",True) from e
            if self._safe_pre_submit_failure(e):
                raise SafeConnectionFailure("连接未建立，请求尚未提交到平台，可以安全重试") from e
            raise Uncertain("提交连接中断，平台是否接收尚不确定；未自动重试，请先查平台记录") from e
        if r.status_code>=500:
            raise Uncertain(f"提交后平台返回 HTTP {r.status_code}，是否完成尚不确定；未自动重试，请先核对平台记录")
        if r.status_code>=400:
            if _is_image_path(path) and r.status_code in (400,422,451) and _content_review_text(r.text):
                raise _content_review_failure(r.text,self.key)
            if _is_speech_path(path) and r.status_code in (400,422,451) and _content_review_text(r.text):
                raise _speech_content_review_failure(r.text,self.key)
            label={401:"密钥无效",403:"权限不足",402:"余额不足",429:"限流或额度不足"}.get(r.status_code,"接口请求失败")
            raise ProviderError(f"{label}（HTTP {r.status_code}）："+sanitize(r.text,self.key),status=r.status_code)
        content_type=r.headers.get("content-type","").lower()
        looks_json="json" in content_type or r.content.lstrip()[:1] in (b"{",b"[")
        if not looks_json:
            if not r.content:raise ProviderError("平台没有返回音频数据")
            return r.content
        try:data=r.json()
        except ValueError as e:raise ProviderError("平台返回了无法解析的 JSON 音频结果") from e
        if not isinstance(data,dict):raise ProviderError("平台返回的音频结构不符合接口约定")
        if data.get("error"):
            if _is_image_path(path) and _content_review_text(data["error"]):
                raise _content_review_failure(data["error"],self.key)
            if _is_speech_path(path) and _content_review_text(data["error"]):
                raise _speech_content_review_failure(data["error"],self.key)
            raise ProviderError(sanitize(data["error"],self.key))
        return data
    async def download(self,url,limit=100*1024*1024):
        if not str(url).startswith(("https://","http://")):raise ProviderError("平台媒体下载地址无效")
        # A separate unauthenticated client prevents leaking API keys to a media CDN.
        if self.config.get("provider")=="stepfun":
            def read_sync():
                with httpx.Client(timeout=120,follow_redirects=True,**self._stepfun_client_kwargs(url)) as client:
                    with client.stream("GET",url) as response:
                        response.raise_for_status();parts=[];size=0
                        for piece in response.iter_bytes():
                            self.token.check();size+=len(piece)
                            if size>limit:raise ProviderError("平台返回文件超过允许大小")
                            parts.append(piece)
                        return b"".join(parts)
            async def read():return await asyncio.to_thread(read_sync)
            try:return await read_with_retry(read,self.token,self.progress,'素材下载')
            except NETWORK_FAILURES as e:raise self._stepfun_transport_error(e,"素材下载") from e
            except httpx.HTTPStatusError as e:raise ProviderError(f'素材下载失败（HTTP {e.response.status_code}），已保留生成记录',status=e.response.status_code) from e
        async with httpx.AsyncClient(timeout=120,follow_redirects=True,**_httpx_client_kwargs(self.config,self.transport)) as c:
            async def read():
                async with c.stream("GET",url) as r:
                    r.raise_for_status();parts=[];size=0
                    async for piece in r.aiter_bytes():
                        self.token.check();size+=len(piece)
                        if size>limit:raise ProviderError("平台返回文件超过允许大小")
                        parts.append(piece)
                    return b"".join(parts)
            try:return await read_with_retry(read,self.token,self.progress,'素材下载')
            except NETWORK_FAILURES as e:raise ProviderError('素材下载网络失败，已保留生成结果，可稍后恢复下载') from e
            except httpx.HTTPStatusError as e:raise ProviderError(f'素材下载失败（HTTP {e.response.status_code}），已保留生成记录',status=e.response.status_code) from e

    async def download_image_asset(self,url):
        """Classify an expired generated-image URL as a per-shot failure."""
        try:
            if self.config.get("provider")=="apimart":
                return await self._download_apimart_asset(url)
            return await self.download(url)
        except ProviderError as error:
            if error.status in (403,404,410):
                raise ImageAssetUnavailable(
                    f'图片已生成，但临时下载链接已失效（HTTP {error.status}）',
                    status=error.status,
                ) from error
            raise

    async def _download_apimart_asset(self,url,limit=100*1024*1024):
        """Fetch APIMart media without credentials, checking every redirect target."""
        allowed={"upload.apimart.ai","getapib.org"}
        def checked(value):
            parsed=urlparse(str(value))
            if (parsed.scheme!="https" or parsed.hostname not in allowed
                    or parsed.username or parsed.password or parsed.port not in (None,443)):
                raise ImageAssetUnavailable("APIMart 返回了未经验证的图片下载域名；已保留远端任务，未向该地址发送请求")
            return str(value)
        async with httpx.AsyncClient(timeout=120,follow_redirects=False,
                **_httpx_client_kwargs(self.config,self.transport)) as client:
            async def read():
                current=checked(url)
                for _ in range(6):
                    self.token.check()
                    async with client.stream("GET",current) as response:
                        if response.is_redirect:
                            location=response.headers.get("location")
                            if not location:raise ProviderError("APIMart 图片下载跳转缺少地址")
                            current=checked(str(response.url.join(location)))
                            continue
                        response.raise_for_status()
                        parts=[];size=0
                        async for piece in response.aiter_bytes():
                            self.token.check();size+=len(piece)
                            if size>limit:raise ProviderError("平台返回文件超过允许大小")
                            parts.append(piece)
                        return b"".join(parts)
                raise ProviderError("APIMart 图片下载跳转次数过多；已保留远端任务")
            try:return await read_with_retry(read,self.token,self.progress,'素材下载')
            except NETWORK_FAILURES as error:
                raise ProviderError("素材下载网络失败，已保留生成结果，可稍后恢复下载") from error
            except httpx.HTTPStatusError as error:
                raise ProviderError(f"素材下载失败（HTTP {error.response.status_code}），已保留生成记录",
                                    status=error.response.status_code) from error
    async def test_connection(self):
        """Verify authentication/model access without generating paid content."""
        provider=self.config.get("provider")
        if provider=="codex-cli":
            self.token.check()
            ver=await asyncio.to_thread(check_codex_available)
            return {"model":self.config.get("model",CODEX_MODEL),"model_available":True,"model_count":1,
                    "physical_source":f"本机 CLI 就绪（{ver}）"}
        if provider not in ("stepfun","ark","apimart","neko","openai","chat-completions"):raise ValueError("当前平台不支持免费连接测试")
        self.token.check();headers={"Authorization":"Bearer "+self.key}
        if provider in ("openai","chat-completions"):
            try:
                data=await self.request("GET","models")
            except ProviderError as error:
                # Many compatible gateways do not expose /models.  Reaching the
                # host at all still proves the address, TLS and key path work;
                # the first paid request remains the honest capability check.
                if error.status in (404,405,501):
                    return {"model":self.config.get("model",""),"model_available":None,"model_count":0,
                            "physical_source":"接口未提供 /models 列表，地址与密钥格式已通过检查"}
                raise
            rows=data.get("data",[]) if isinstance(data,dict) else []
            model_ids=[row.get("id") for row in rows if isinstance(row,dict) and isinstance(row.get("id"),str)]
            return {"model":self.config.get("model",""),"model_available":self.config.get("model","") in model_ids,
                    "model_count":len(model_ids),"physical_source":""}
        if provider=="ark":
            data=await self.request("GET","models")
            rows=data.get("data",[]) if isinstance(data,dict) else []
            model_ids=[row.get("id") for row in rows if isinstance(row,dict) and isinstance(row.get("id"),str)]
            return {"model":self.config.get("model",""),"model_available":self.config.get("model","") in model_ids,
                    "model_count":len(model_ids),"physical_source":""}
        if provider in ("apimart","neko"):
            data=await self.request("GET","models")
            rows=data.get("data",[]) if isinstance(data,dict) else []
            model_ids=[row.get("id") for row in rows if isinstance(row,dict) and isinstance(row.get("id"),str)]
            return {"model":self.config.get("model",""),"model_available":self.config.get("model","") in model_ids,
                    "model_count":len(model_ids),"physical_source":""}
        try:
            response=await asyncio.to_thread(
                self._stepfun_sync_request,"GET","models",headers,httpx.Timeout(30,connect=20)
            )
        except NETWORK_FAILURES as e:raise self._stepfun_transport_error(e,"连接测试") from e
        if response.status_code>=400:
            label={401:"密钥无效",403:"权限不足",402:"余额不足",429:"限流或额度不足"}.get(response.status_code,"连接测试失败")
            raise ProviderError(f"{label}（HTTP {response.status_code}）："+sanitize(response.text,self.key),status=response.status_code)
        try:data=response.json()
        except ValueError as e:raise ProviderError("StepFun 连接成功，但模型列表不是有效 JSON") from e
        rows=data.get("data",[]) if isinstance(data,dict) else []
        model_ids=[row.get("id") for row in rows if isinstance(row,dict) and isinstance(row.get("id"),str)]
        return {"model":self.config.get("model",""),"model_available":self.config.get("model","") in model_ids,
                "model_count":len(model_ids),"physical_source":self.connection_source}
    async def list_models(self):
        """Fetch available model IDs from /models without generating paid content."""
        provider=self.config.get("provider")
        if provider not in ("stepfun","ark","apimart","neko","openai","chat-completions"):
            raise ValueError("当前供应商接口不支持自动拉取模型列表，请手动填写模型名")
        self.token.check();headers={"Authorization":"Bearer "+self.key}
        if provider=="stepfun":
            try:
                response=await asyncio.to_thread(
                    self._stepfun_sync_request,"GET","models",headers,httpx.Timeout(30,connect=20)
                )
            except NETWORK_FAILURES as e:raise self._stepfun_transport_error(e,"获取模型列表") from e
            if response.status_code>=400:
                label={401:"密钥无效",403:"权限不足",402:"余额不足",429:"限流或额度不足"}.get(response.status_code,"获取模型列表失败")
                raise ProviderError(f"{label}（HTTP {response.status_code}）："+sanitize(response.text,self.key),status=response.status_code)
            try:data=response.json()
            except ValueError as e:raise ProviderError("接口返回的模型列表不是有效 JSON") from e
        else:
            data=await self.request("GET","models")
        rows=data.get("data",[]) if isinstance(data,dict) else (data if isinstance(data,list) else [])
        model_ids=[]
        for row in rows:
            if isinstance(row,dict) and isinstance(row.get("id"),str) and row["id"].strip():
                model_ids.append(row["id"].strip())
            elif isinstance(row,str) and row.strip():
                model_ids.append(row.strip())
        return sorted(dict.fromkeys(model_ids))
    def check_uncertain(self,kind,scope,inputs):
        for attempt in self.store.matching_attempts(kind,scope,digest(inputs)):
            if attempt["status"]=="uncertain" and attempt['provider']==self.config['id']:
                error=ProviderError("相同内容有一条提交结果不确定的请求。请在任务记录中核对平台账单，并手动标记允许重试后再生成。")
                error.stop_batch=True
                error.failure_kind="unresolved_uncertain"
                error.attempt_id=attempt["id"]
                raise error
    async def llm(self,system: str,user: str,scope: str="llm",response_format: dict[str,Any] | None=None) -> str:
        if response_format is not None and self.config.get("provider")=="stepfun" and not supports_stepfun_json_schema(self.config):
            raise ValueError("当前 StepFun 模型未确认支持严格 JSON Schema；请使用 step-3.5-flash-2603，或取消结构化输出")
        effort=self.config.get("reasoning_effort") if supports_stepfun_reasoning(self.config) else None
        if effort not in (None,"low","high"):raise ValueError("StepFun reasoning_effort 仅支持 low 或 high")
        inputs={"system_hash":digest(system),"user":user,"model":self.config["model"],"config":self.config["id"]}
        if effort is not None:inputs["reasoning_effort"]=effort
        if response_format is not None:inputs["response_format"]=response_format
        self.check_uncertain("llm",scope,inputs)
        aid=self.store.attempt("llm",scope,inputs,self.config["id"])
        try:
            body={"model":self.config["model"],"messages":[{"role":"system","content":system},{"role":"user","content":user}],"stream":False}
            if effort is not None:body["reasoning_effort"]=effort
            if response_format is not None:body["response_format"]=response_format
            # Long StepFun non-streaming completions have exceeded four minutes
            # in production.  Keep the single-submit guarantee, but allow the
            # already-submitted response more time to arrive before declaring
            # its outcome uncertain.
            data=await self.request(
                "POST", "chat/completions", json=body,
                timeout=httpx.Timeout(600, connect=20, write=60, pool=20),
            )
            if isinstance(data.get("usage"), dict) and data["usage"]:
                self.store.update_attempt(aid,"running",billing_confirmed=True,usage=data["usage"])
            text=data["choices"][0]["message"]["content"]
            if not isinstance(text,str) or not text.strip():raise ProviderError("模型没有返回正文")
            self.llm_finish_reason=data['choices'][0].get('finish_reason')
            self.store.update_attempt(aid,"succeeded",raw_output=text,usage=data.get("usage"),request_id=data.get("id"),finish_reason=data["choices"][0].get("finish_reason"))
            return text
        except Exception as e:self.record_error(aid,e);raise
    def record_error(self,aid,e):
        log_exception(self.store.root,e,'api',aid)
        if getattr(e,"status",None) in (401,402,403):
            invalidate_profile_test(self.store,self.config.get("kind",""))
        status="uncertain" if isinstance(e,Uncertain) else "cancelled" if isinstance(e,Cancelled) else "failed"
        e.attempt_id=aid
        if isinstance(e,Uncertain) and not getattr(e,"failure_kind",""):
            e.failure_kind="submission_uncertain"
        self.store.update_attempt(
            aid,
            status,
            error=sanitize(str(e),self.key),
            error_detail=getattr(e,'detail',''),
            error_type=type(e).__name__,
            failure_kind=getattr(e,'failure_kind',''),
            submitted=getattr(e,'request_submitted',None),
            http_status=getattr(e,'status',0) or getattr(e,'status_code',0),
        )
        if isinstance(e,BlankImageError):self.store.update_attempt(aid,'failed',remote_terminal=True,quality_issue=str(e))
    async def image(self,prompt,negative,ratio,resolution,directory,scope,reference="",resume=None,force=False):
        # This is the shared submission boundary for project generation, the
        # image lab, manual retries and the automatic queue.  Keep the rule
        # here so no caller can accidentally submit a text-bearing scene
        # without the positive constraint (including StepFun cfg_scale=1,
        # where a negative prompt is intentionally ineffective).
        prompt=enforce_no_readable_text(prompt)
        provider=self.config["provider"]
        if provider=="stepfun":
            ensure_stepfun_image_available()
            if len(prompt)>512:raise ValueError("StepFun 图片提示词最多 512 个字符，请先缩短本镜画面描述")
            if len(negative)>512:raise ValueError("StepFun 图片负面提示词最多 512 个字符，请先缩短画风附加词")
        size=size_for(self.config,ratio,resolution)
        if provider=="neko" and reference:
            raise ValueError("鑫旺 Neko 此接口仅支持文生图，请先清除参考图")
        if reference and self.config["provider"]=="modelscope" and "edit" not in self.config["model"].lower():
            raise ValueError("当前魔搭模型是文生图；参考图请选择 Seedream 或配置 Qwen-Image-Edit")
        inputs=image_request_inputs(
            self.config,prompt,negative,ratio,resolution,reference
        )
        if resume is None:
            candidates=self.store.matching_attempts("image",scope,digest(inputs))
            if not force:
                for attempt in candidates:
                    info=json.loads(attempt['data']).get('result',{})
                    if attempt['status']=='succeeded' and info.get('path') and Path(info['path']).is_file():
                        from PIL import Image
                        try:
                            with Image.open(info['path']) as im:im.verify()
                        except (OSError,ValueError):continue
                        try:require_picture(info['path'])
                        except BlankImageError as e:self.record_error(attempt['id'],e);continue
                        self.progress('复用已完成图片，不重新提交生图请求')
                        return {**info,'input_hash':digest(inputs),'attempt_id':attempt['id']}
                for attempt in candidates:
                    try:data=json.loads(attempt.get("data") or "{}")
                    except (TypeError,ValueError):continue
                    if (attempt.get("status")=="failed"
                            and data.get("failure_kind")=="content_review"
                            and data.get("submitted") is True):
                        # Do not even create a new attempt row: this is a local
                        # comparison and no provider request has been made.
                        raise UnchangedImageReviewInput()
                # An older known task cannot erase a newer submission whose
                # response was lost. Do not quietly resume the older row and
                # make the unaccounted paid request disappear from attention.
                if any(a["status"]=="uncertain" and a["provider"]==self.config["id"]
                       and not (a["remote_id"] or json.loads(a["data"]).get("media_url"))
                       for a in candidates):
                    self.check_uncertain("image",scope,inputs)
            resume=next((a for a in candidates if a["status"] in ("failed","cancelled","interrupted","waiting_remote","uncertain")
                         and not json.loads(a['data']).get('remote_terminal')
                         and (a["remote_id"] or json.loads(a["data"]).get("media_url"))),None)
        # ``force`` is the explicit, narrowly bounded decision to accept one
        # possible duplicate charge after an uncertain submission. Ordinary
        # calls still stop, while the recovery call can actually reach the
        # provider instead of being blocked by the record it is resolving.
        if resume is None and not force:
            self.check_uncertain("image",scope,inputs)
            if provider == "neko":
                for quality, _ in NEKO_QUALITY_OPTIONS:
                    if quality == inputs.get("quality", ""):
                        continue
                    previous = {key: value for key, value in inputs.items() if key != "quality"}
                    if quality:
                        previous["quality"] = quality
                    self.check_uncertain("image", scope, previous)
        aid=resume["id"] if resume else self.store.attempt("image",scope,inputs,self.config["id"])
        directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        target=directory/(aid+".png")
        try:
            cached_url=json.loads(resume["data"]).get("media_url") if resume else None
            if cached_url and not (provider=="apimart" and resume.get("remote_id")):
                media=await self.download_image_asset(cached_url);actual=save_image(media,target)
                require_picture(target)
                info={"path":str(target),"size":actual,"requested_size":size,"input_hash":digest(inputs),"attempt_id":aid,"created":now(),"config":self.config["id"]}
                self.store.update_attempt(aid,"succeeded",result=info)
                return info
            if resume and not resume.get("remote_id"):
                raise ProviderError("该请求没有远端任务 ID，不能自动查询；请先核对平台是否扣费")
            if provider=="modelscope":
                if resume:remote=resume["remote_id"]
                else:
                    body={"model":self.config["model"],"prompt":prompt,"size":size,"n":1}
                    if negative:body["negative_prompt"]=negative
                    if reference:
                        mime=mimetypes.guess_type(reference)[0] or "image/png"
                        body["image_url"]="data:"+mime+";base64,"+base64.b64encode(Path(reference).read_bytes()).decode()
                    data=await self.request("POST","images/generations",headers={"X-ModelScope-Async-Mode":"true"},json=body)
                    remote=data.get("task_id")
                    if not remote:raise ProviderError("魔搭没有返回任务 ID")
                    self.store.update_attempt(aid,"waiting_remote",remote_id=remote)
                data=await self.poll_image(remote,aid)
                usage=data.get("usage")
                self.store.update_attempt(aid,"waiting_remote",media_url=data["output_images"][0],phase="download",
                                          usage=usage,billing_confirmed=True,billing_usage={"images":len(data["output_images"])})
                media=await self.download_image_asset(data["output_images"][0])
            elif provider=="ark":
                if resume:raise ProviderError("Seedream 同步请求不能通过此入口查询")
                body={"model":self.config["model"],"prompt":prompt+("\n避免："+negative if negative else ""),
                      "size":size,"response_format":"url","stream":False,"sequential_image_generation":"disabled"}
                if reference:
                    mime=mimetypes.guess_type(reference)[0] or "image/png"
                    body["image"]="data:"+mime+";base64,"+base64.b64encode(Path(reference).read_bytes()).decode()
                data=await self.request("POST","images/generations",json=body)
                items=data.get("data") or []
                if not items:raise ProviderError("平台没有返回生成图片")
                item=items[0]
                if item.get("error"):
                    if _content_review_text(item["error"]):raise _content_review_failure(item["error"],self.key)
                    raise ProviderError(sanitize(item["error"],self.key))
                if item.get("url") or item.get("b64_json"):
                    self.store.update_attempt(aid,"running",usage=data.get("usage"),billing_confirmed=True,
                                              billing_usage={"images":1},**({"media_url":item["url"],"phase":"download"} if item.get("url") else {}))
                media=base64.b64decode(item["b64_json"]) if item.get("b64_json") else await self.download_image_asset(item["url"])
                usage=data.get("usage")
            elif provider=="stepfun":
                if resume:raise ProviderError("StepFun 图片同步请求不能通过此入口查询")
                fields={"model":self.config["model"],"prompt":prompt,
                        "response_format":self.config.get("response_format","url"),
                        "cfg_scale":self.config.get("cfg_scale",1.0),"steps":self.config.get("steps",8),
                        "text_mode":bool(self.config.get("text_mode",False))}
                if negative and float(fields["cfg_scale"])>1:fields["negative_prompt"]=negative
                if "seed" in self.config:fields["seed"]=self.config["seed"]
                if reference:
                    source=Path(reference);mime=mimetypes.guess_type(source.name)[0] or "image/png"
                    form={key:("true" if value is True else "false" if value is False else str(value)) for key,value in fields.items()}
                    data=await self.request("POST","images/edits",data=form,files={"image":(source.name,source.read_bytes(),mime)})
                else:
                    fields.update(size=size,n=1)
                    data=await self.request("POST","images/generations",json=fields)
                items=data.get("data") or []
                if not items or not isinstance(items[0],dict):raise ProviderError("StepFun 没有返回生成图片")
                item=items[0]
                if item.get("error"):
                    if _content_review_text(item["error"]):raise _content_review_failure(item["error"],self.key)
                    raise ProviderError(sanitize(item["error"],self.key))
                if item.get("finish_reason")=="content_filtered":
                    raise _content_review_failure(item,self.key)
                if item.get("finish_reason") not in (None,"success"):
                    if _content_review_text(item.get("finish_reason")):
                        raise _content_review_failure(item,self.key)
                    raise ProviderError("StepFun 图片生成未成功："+sanitize(item.get("finish_reason"),self.key))
                if item.get("url") or item.get("b64_json"):
                    self.store.update_attempt(aid,"running",usage=data.get("usage"),billing_confirmed=True,
                                              billing_usage={"images":1})
                if item.get("url"):
                    self.store.update_attempt(aid,"running",media_url=item["url"],phase="download")
                    media=await self.download_image_asset(item["url"])
                elif item.get("b64_json"):
                    try:media=base64.b64decode(item["b64_json"],validate=True)
                    except Exception as e:raise ProviderError("StepFun 返回的图片 Base64 无效") from e
                else:raise ProviderError("StepFun 成功响应中没有图片 URL 或 Base64 数据")
                usage=data.get("usage")
            elif provider=="apimart":
                if resume:remote=resume["remote_id"]
                else:
                    body={"model":self.config["model"],"prompt":prompt+("\n避免："+negative if negative else ""),
                          "size":size,"resolution":resolution.lower(),"quality":self.config.get("quality","medium"),"n":1}
                    if reference:
                        source=Path(reference)
                        if source.stat().st_size>20*1024*1024:raise ValueError("APIMart 参考图不得超过 20 MB")
                        mime=mimetypes.guess_type(source.name)[0] or "image/png"
                        upload=await self.request("POST","uploads/images",files={"file":(source.name,source.read_bytes(),mime)})
                        image_url=upload.get("url")
                        parsed=urlparse(str(image_url))
                        if (parsed.scheme!="https" or parsed.hostname not in ("upload.apimart.ai","getapib.org")
                                or parsed.username or parsed.password or parsed.port not in (None,443)):
                            raise ProviderError("参考图上传返回了未经验证的地址，未提交付费生图请求")
                        body["image_urls"]=[image_url]
                    data=await self.request("POST","images/generations",json=body)
                    if data.get("code")!=200:
                        raise Uncertain("APIMart 提交返回异常业务状态；是否接收尚不确定，请先核对平台记录")
                    items=data.get("data") or []
                    remote=items[0].get("task_id") if isinstance(items,list) and items and isinstance(items[0],dict) else None
                    if not remote:raise Uncertain("APIMart 未返回任务 ID；提交结果不确定，请先核对平台记录，勿重复扣费")
                    self.store.update_attempt(aid,"waiting_remote",remote_id=remote)
                task=await self.poll_apimart_image(remote,aid)
                url,expires_at=_apimart_result_image(task)
                if not url:raise ProviderError("APIMart 任务完成但没有图片地址；已保留任务 ID")
                usage={"cost_usd":task.get("cost"),"credits_cost":task.get("credits_cost"),"remote_id":remote}
                self.store.update_attempt(aid,"waiting_remote",media_url=url,phase="download",expires_at=expires_at,
                                          usage=usage,billing_confirmed=True,billing_usage={"images":1})
                media=await self.download_image_asset(url)
            elif provider=="neko":
                if resume:raise ProviderError("鑫旺 Neko 同步接口没有可查询的任务 ID；请先核对平台记录，不要重复提交")
                body={"model":NEKO_MODEL,"prompt":prompt+("\n避免："+negative if negative else ""),
                      "size":size,"n":1,"response_format":"b64_json"}
                if "quality" in inputs:
                    body["quality"] = inputs["quality"]
                data=await self.request("POST","images/generations",json=body)
                items=data.get("data")
                if not isinstance(items,list) or not items or not isinstance(items[0],dict):
                    raise Uncertain("鑫旺 Neko 返回中没有图片；请求可能已扣费，请先核对平台记录")
                item=items[0]
                if item.get("error"):
                    if _content_review_text(item["error"]):raise _content_review_failure(item["error"],self.key)
                    raise ProviderError(sanitize(item["error"],self.key))
                if item.get("url") or item.get("b64_json"):
                    self.store.update_attempt(aid,"running",usage=data.get("usage"),billing_confirmed=True,
                                              billing_usage={"images":1})
                if item.get("b64_json"):
                    try:media=base64.b64decode(item["b64_json"],validate=True)
                    except (ValueError,TypeError) as error:
                        raise Uncertain("鑫旺 Neko 返回的图片编码无效；请先核对平台记录，未自动重提") from error
                elif item.get("url"):
                    self.store.update_attempt(aid,"running",media_url=item["url"],phase="download")
                    media=await self.download_image_asset(item["url"])
                else:raise Uncertain("鑫旺 Neko 返回中没有图片数据；请先核对平台记录，未自动重提")
                usage=data.get("usage")
            elif provider=="openai":
                if resume:raise ProviderError("自定义 OpenAI 兼容生图是同步请求，没有可查询的任务 ID；请先核对接口方记录，不要重复提交")
                text=prompt+("\n避免："+negative if negative else "")
                common={"model":self.config["model"],"prompt":text,"n":1,"size":size}
                if self.config.get("quality"):common["quality"]=self.config["quality"]
                if reference:
                    source=Path(reference);mime=mimetypes.guess_type(source.name)[0] or "image/png"
                    form={**common,"response_format":"b64_json"}
                    data=await self.request("POST","images/edits",data=form,
                                            files={"image":(source.name,source.read_bytes(),mime)})
                else:
                    data=await self.request("POST","images/generations",json={**common,"response_format":"b64_json"})
                items=data.get("data") if isinstance(data,dict) else None
                if not isinstance(items,list) or not items or not isinstance(items[0],dict):
                    raise Uncertain("自定义生图接口返回中没有图片；请求可能已扣费，请先核对接口方记录")
                item=items[0]
                if item.get("error"):
                    if _content_review_text(item["error"]):raise _content_review_failure(item["error"],self.key)
                    raise ProviderError(sanitize(item["error"],self.key))
                if item.get("url") or item.get("b64_json"):
                    self.store.update_attempt(aid,"running",usage=data.get("usage"),billing_confirmed=True,
                                              billing_usage={"images":1})
                if item.get("b64_json"):
                    try:media=base64.b64decode(item["b64_json"],validate=True)
                    except (ValueError,TypeError) as error:
                        raise Uncertain("自定义生图接口返回的图片编码无效；请先核对接口方记录，未自动重提") from error
                elif item.get("url"):
                    self.store.update_attempt(aid,"running",media_url=item["url"],phase="download")
                    media=await self.download_image_asset(item["url"])
                else:raise Uncertain("自定义生图接口返回中没有图片数据；请先核对接口方记录，未自动重提")
                usage=data.get("usage")
            elif provider=="codex-cli":
                if resume:raise ProviderError("Codex CLI 生图是本地异步子进程，不支持远端任务恢复")
                media=await generate_codex_image(
                    prompt,negative,ratio,resolution,directory,self.token,self.progress,reference=reference
                )
                usage=None
            else:raise ProviderError("图片协议不支持")
            actual=save_image(media,target)
            require_picture(target)
            info={"path":str(target),"size":actual,"requested_size":size,"input_hash":digest(inputs),"attempt_id":aid,"usage":usage,"created":now(),"config":self.config["id"],"model":self.config["model"]}
            billing_usage={"images":1} if provider=="codex-cli" else {}
            self.store.update_attempt(aid,"succeeded",result=info,usage=usage,billing_usage=billing_usage)
            return info
        except Exception as e:
            self.record_error(aid,e)
            alternate=self.config.get("safe_fallback_profile")
            if (isinstance(e,SafeConnectionFailure) and not resume and not force
                    and isinstance(alternate,dict) and alternate.get("kind")=="image"
                    and alternate.get("id")!=self.config.get("id")):
                self.progress("主力请求明确未提交，按已保存方案切换备用生图模型一次")
                return await API(self.store,alternate,self.token,self.progress,self.transport).image(
                    prompt,negative,ratio,resolution,directory,scope,reference=reference,force=force)
            raise
    async def refresh_apimart_image_attempt(self,attempt,directory):
        """One GET of a known task, never a new paid image submission."""
        if self.config.get("provider")!="apimart" or attempt.get("provider")!=self.config.get("id"):
            raise ValueError("该平台任务与原生图配置不匹配，不能自动核查")
        remote=str(attempt.get("remote_id") or "")
        if not remote:raise ValueError("没有平台任务 ID，不能自动核查或重新提交")
        aid=attempt["id"]
        data=await self.request("GET","tasks/"+remote)
        if data.get("code")!=200:raise ProviderError("平台任务查询未成功；原任务 ID 已保留")
        task=data.get("data") or {}
        status=task.get("status")
        if status in ("failed","cancelled"):
            detail=task.get("error") or {}
            self.store.update_attempt(aid,"failed",remote_id=remote,remote_terminal=True,
                                      remote_status=status,remote_error=sanitize(detail,self.key),
                                      usage={"cost_usd":task.get("cost"),"credits_cost":task.get("credits_cost")})
            return {"status":"failed","error":sanitize(detail,self.key)}
        if status!="completed":
            self.store.update_attempt(aid,"waiting_remote",remote_id=remote,remote_status=status)
            return {"status":"waiting_remote"}
        url,expires_at=_apimart_result_image(task)
        if not url:raise ProviderError("平台任务已完成，但没有可下载图片；原任务 ID 已保留")
        usage={"cost_usd":task.get("cost"),"credits_cost":task.get("credits_cost"),"remote_id":remote}
        self.store.update_attempt(aid,"waiting_remote",remote_id=remote,media_url=url,
                                  phase="download",expires_at=expires_at,usage=usage,
                                  billing_confirmed=True,billing_usage={"images":1})
        target=Path(directory)/(aid+".png");target.parent.mkdir(parents=True,exist_ok=True)
        media=await self.download_image_asset(url)
        actual=save_image(media,target);require_picture(target)
        saved=json.loads(attempt.get("data") or "{}")
        inputs=saved.get("inputs") or {}
        info={"path":str(target),"size":actual,"requested_size":inputs.get("size",""),
              "input_hash":digest(inputs),"attempt_id":aid,"usage":usage,"created":now(),
              "config":self.config["id"],"model":self.config["model"]}
        self.store.update_attempt(aid,"succeeded",result=info,usage=usage)
        return {"status":"succeeded","info":info}
    async def poll_apimart_image(self,remote,aid):
        deadline=time.monotonic()+1200
        while time.monotonic()<deadline:
            self.token.check()
            data=await self.request("GET","tasks/"+remote)
            if data.get("code")!=200:raise ProviderError("APIMart 任务查询未成功；已保留任务 ID")
            task=data.get("data") or {}
            status=task.get("status")
            if status=="completed":return task
            if status in ("failed","cancelled"):
                detail=task.get("error") or {}
                self.store.update_attempt(aid,"failed",remote_id=remote,remote_terminal=True,
                                          remote_status=status,remote_error=sanitize(detail,self.key),
                                          usage={"cost_usd":task.get("cost"),"credits_cost":task.get("credits_cost")})
                if _content_review_text(detail):raise _content_review_failure(detail,self.key)
                raise ProviderError("APIMart 远端任务失败："+sanitize(detail,self.key))
            self.store.update_attempt(aid,"waiting_remote",remote_id=remote,remote_status=status)
            await asyncio.sleep(3)
        raise ProviderError("APIMart 图片仍在后台生成；任务 ID 已保留，可稍后恢复")
    async def poll_image(self,remote,aid):
        deadline=time.monotonic()+1200
        while time.monotonic()<deadline:
            self.token.check()
            data=await self.request("GET","tasks/"+remote,headers={"X-ModelScope-Task-Type":"image_generation"})
            status=data.get("task_status")
            if status=="SUCCEED":
                if not data.get("output_images"):raise ProviderError("远端成功但未提供图片地址")
                return data
            if status in ("FAILED","CANCELED","CANCELLED"):
                detail=sanitize(data.get('errors') or data.get('message',status),self.key)
                self.store.update_attempt(aid,'failed',remote_terminal=True,remote_error=detail)
                if _content_review_text(detail):raise _content_review_failure(detail,self.key)
                raise ProviderError("远端生成失败："+detail)
            self.progress("平台正在生图，任务 ID 已保存…")
            for _ in range(5):await asyncio.sleep(1);self.token.check()
        raise ProviderError("等待超过 20 分钟，已保存任务 ID，请在任务记录中恢复查询")

    async def stepfun_audio_bytes(self,payload,attempt_id=None):
        if isinstance(payload,(bytes,bytearray)):
            if not payload:raise ProviderError("StepFun 没有返回音频数据")
            return bytes(payload)
        if not isinstance(payload,dict):raise ProviderError("StepFun 音频响应结构不符合接口约定")
        containers=[payload]
        for key in ("data","output","result"):
            if isinstance(payload.get(key),dict):containers.append(payload[key])
        for content in containers:
            for key in ("url","audio_url"):
                value=content.get(key)
                if isinstance(value,str) and value.strip():
                    value=value.strip()
                    if attempt_id:self.store.update_attempt(attempt_id,"running",media_url=value,phase="download")
                    return await self.download(value)
        for content in containers:
            for key in ("audio","audio_base64","base64","b64_json"):
                value=content.get(key)
                if not isinstance(value,str) or not value.strip():continue
                value=value.strip()
                if value.startswith("data:"):
                    if "," not in value:raise ProviderError("StepFun 返回的音频 Data URL 无效")
                    value=value.split(",",1)[1]
                try:audio=base64.b64decode(value,validate=True)
                except Exception as e:raise ProviderError("StepFun 返回的音频 Base64 无效") from e
                if not audio:raise ProviderError("StepFun 返回了空音频")
                return audio
        raise ProviderError("StepFun 音频响应中没有二进制、URL 或 Base64 数据")

    async def stepfun_asr(self,audio_path,spoken,duration_us,scope="asr"):
        """Transcribe a completed local MP3/WAV through StepFun HTTP + SSE."""
        source=Path(audio_path);kind=source.suffix.lower().lstrip(".")
        if kind not in ("mp3","wav"):raise ValueError("StepFun ASR 当前只接收本工具生成的 MP3/WAV 音频")
        media=source.read_bytes()
        if not media:raise ValueError("待识别音频为空")
        if len(media)>100*1024*1024:raise ValueError("StepFun ASR 本地音频不能超过 100 MB")
        model=self.config.get("asr_model","stepaudio-2.5-asr");language=self.config.get("asr_language","zh")
        enable_itn=bool(self.config.get("asr_enable_itn",False));hotwords=self.config.get("asr_hotwords") or []
        if not isinstance(hotwords,list) or not all(isinstance(word,str) for word in hotwords):raise ValueError("StepFun ASR 热词必须是字符串数组")
        inputs={"audio_hash":digest(media),"spoken_hash":digest(spoken),"model":model,"language":language,
                "enable_itn":enable_itn,"hotwords":hotwords,"config":self.config["id"]}
        for previous in self.store.matching_attempts("asr",scope,digest(inputs)):
            if previous["status"]!="succeeded" or previous["provider"]!=self.config["id"]:continue
            try:
                result=json.loads(previous["data"]).get("result",{})
                if result.get("remote_terminal") and result.get("usable") is False:
                    reason=result.get("validation_error") or "识别结果未通过本地字幕校验"
                    raise ProviderError("此前的 StepFun ASR 已完成，但字幕不可采用；为避免重复计费，本工具不会自动再次提交："+reason)
                subtitles=copy.deepcopy(result.get("subtitles"))
                if not isinstance(subtitles,list) or normal_text("".join(row.get("text","") for row in subtitles))!=normal_text(spoken):continue
                validate_subtitles(Shot(text=spoken,duration_us=duration_us,subtitles=subtitles))
            except ProviderError:raise
            except (AttributeError,TypeError,ValueError,json.JSONDecodeError):continue
            self.progress("复用已完成的阶跃 ASR 字幕，不重新提交识别请求")
            return subtitles
        self.check_uncertain("asr",scope,inputs)
        aid=self.store.attempt("asr",scope,inputs,self.config["id"])
        transcription={"model":model,"language":language,"enable_itn":enable_itn,"enable_timestamp":True}
        if hotwords:transcription["hotwords"]=hotwords
        body={"audio":{"data":base64.b64encode(media).decode("ascii"),"input":{"transcription":transcription,"format":{"type":kind}}}}
        rows=[];done_text="";usage=None;request_id="";finished=False;remote_committed=False
        headers={"Authorization":"Bearer "+self.key,"Accept":"text/event-stream","Content-Type":"application/json"}
        try:
            self.token.check()
            try:
                def read_sse_sync():
                    local_rows=[];local_text="";local_usage=None;local_request_id="";local_finished=False
                    url=self.endpoint("audio/asr/sse")
                    with httpx.Client(timeout=httpx.Timeout(240,connect=20),**self._stepfun_client_kwargs(url)) as client:
                        with client.stream("POST",url,headers=headers,json=body) as response:
                            if response.status_code>=500:
                                raise Uncertain(f"ASR 提交后平台返回 HTTP {response.status_code}，是否完成尚不确定；未自动重试，请先核对平台记录")
                            if response.status_code>=400:
                                detail=response.read().decode("utf-8","replace")
                                label={401:"密钥无效",403:"权限不足",402:"余额不足",429:"限流或额度不足"}.get(response.status_code,"ASR 接口请求失败")
                                raise ProviderError(f"{label}（HTTP {response.status_code}）："+sanitize(detail,self.key),status=response.status_code)
                            for line in response.iter_lines():
                                self.token.check();line=line.strip()
                                if not line.startswith("data:"):continue
                                value=line[5:].strip()
                                if not value or value=="[DONE]":continue
                                try:event=json.loads(value)
                                except ValueError as e:raise ProviderError("StepFun ASR 返回了无效 SSE JSON") from e
                                if not isinstance(event,dict):raise ProviderError("StepFun ASR 事件结构不符合接口约定")
                                event_type=event.get("type","")
                                if event_type=="transcript.text.delta":
                                    delta=event.get("delta")
                                    if not isinstance(delta,str):raise ProviderError("StepFun ASR 增量事件缺少文字")
                                    if delta:local_rows.append({"text":delta,"start":event.get("start_time"),"end":event.get("end_time")})
                                elif event_type=="transcript.text.done":
                                    if not isinstance(event.get("text"),str):raise ProviderError("StepFun ASR 完成事件缺少全文")
                                    local_text=event["text"];local_usage=event.get("usage");local_request_id=event.get("meta",{}).get("session_id","");local_finished=True
                                    break
                                elif event_type=="error" or event_type.endswith(".error"):
                                    raise ProviderError("StepFun ASR 识别失败："+sanitize(event.get("message") or event,self.key))
                    return local_rows,local_text,local_usage,local_request_id,local_finished
                rows,done_text,usage,request_id,finished=await asyncio.to_thread(read_sse_sync)
            except NETWORK_FAILURES as e:
                raise self._stepfun_transport_error(e,"ASR 提交",True) from e
            if not finished:raise ProviderError("StepFun ASR 音频流未返回完成事件，未采用不完整字幕")
            terminal={"text":done_text,"subtitles":[],"audio_hash":inputs["audio_hash"],"model":model,
                      "remote_terminal":True,"usable":False}
            self.store.update_attempt(aid,"succeeded",result=terminal,raw_output=done_text,usage=usage,request_id=request_id,billing_usage={"duration_us":duration_us})
            remote_committed=True
            try:
                if normal_text(done_text)!=normal_text(spoken):raise ValueError("StepFun ASR 全文与配音文案不同，需要人工校对")
                subtitles=subtitle_from_provider(rows,spoken,duration_us)
            except ValueError as validation_error:
                terminal["validation_error"]=sanitize(str(validation_error),self.key)
                self.store.update_attempt(aid,"succeeded",result=terminal,raw_output=done_text,usage=usage,request_id=request_id,billing_usage={"duration_us":duration_us})
                raise ProviderError("StepFun ASR 已完成，但字幕未通过本地校验；音频已保留且不会自动重复提交："+terminal["validation_error"])
            result={**terminal,"subtitles":subtitles,"usable":True}
            self.store.update_attempt(aid,"succeeded",result=result,raw_output=done_text,usage=usage,request_id=request_id,billing_usage={"duration_us":duration_us})
            return subtitles
        except Exception as e:
            if not remote_committed:self.record_error(aid,e)
            raise

    async def synthesize(self,text,voice,speed,directory,scope,force=False,chunk_limit=None):
        if len(text)>10000:raise ValueError("单次配音文本最多 10000 字，请拆分")
        if not voice.strip():raise ValueError("请先选择或填写音色 ID")
        provider=self.config["provider"]
        validate_tts_voice(self.config,voice.strip())
        if provider=="stepfun":
            if not .5<=float(speed)<=2:raise ValueError("StepFun TTS 语速需在 0.5 到 2 之间")
            if self.config.get("response_format","mp3")!="mp3":raise ValueError("BingVBox 的 StepFun TTS 当前固定使用 MP3，以保证剪映和拼接兼容")
            if len(self.config.get("instruction","") or "")>200:raise ValueError("StepFun TTS 全局语气指令最多 200 个字符")
        directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        chunks=chunk_text(text,int(chunk_limit or 1000)) if provider=="stepfun" else chunk_text(text)
        paths=[];subtitles=[];offset=0;warnings=[]
        for i,chunk in enumerate(chunks):
            self.token.check();self.progress(f"配音 {i+1}/{len(chunks)} 段")
            audible_chunk=stepfun_audible_text(chunk) if provider=="stepfun" else chunk
            if provider=="stepfun" and not audible_chunk:raise ValueError("StepFun TTS 文本去除括号内指令后没有可朗读内容")
            inputs={"text":chunk,"voice":voice,"speed":speed,"model":self.config["model"],"config":self.config["id"],"account":self.config.get("account","")}
            if provider=="stepfun":
                inputs.update({key:self.config.get(key,default) for key,default in (("instruction",""),("volume",1.0),("sample_rate",24000),("pronunciation_map",None),("markdown_filter",False),("response_format","mp3"))})
            resume=None
            if not force:
                candidates=self.store.matching_attempts("tts",scope,digest(inputs))
                previous=next((a for a in candidates if a["status"]=="succeeded"),None)
                cached=json.loads(previous["data"]).get("result",{}) if previous else {}
                if cached.get("path") and Path(cached["path"]).is_file():
                    duration=audio_duration(cached["path"])
                    local=copy.deepcopy(cached.get("subtitles",[]));cached_warnings=list(cached.get("warnings",[]))
                    if provider=="stepfun" and self.config.get("asr_enabled",False) and not local:
                        try:
                            local=await self.stepfun_asr(cached["path"],audible_chunk,duration,f"{scope}:tts-{i+1}")
                            cached_warnings=[]
                            cached={**cached,"subtitles":local,"warnings":[]}
                            self.store.update_attempt(previous["id"],"succeeded",result=cached)
                        except Cancelled:raise
                        except Exception as e:cached_warnings=["阶跃 ASR 字幕失败，音频已保留："+sanitize(str(e),self.key)]
                    paths.append(cached["path"])
                    for cue in copy.deepcopy(local):
                        cue["start_us"]+=offset;cue["end_us"]+=offset;subtitles.append(cue)
                    warnings.extend(cached_warnings)
                    if not local and not cached_warnings:warnings.append("本段没有可信字幕时间戳")
                    offset+=duration;self.progress(f"复用已经完成的第 {i+1} 段配音");continue
                if provider in ("stepfun","aurastd"):
                    resume=next((a for a in candidates if a["provider"]==self.config["id"] and json.loads(a["data"]).get("media_url")),None)
            # force=True is reserved for an explicit user-approved retry.
            # Automatic recovery must use a saved media URL or stop safely.
            if resume is None and not force:self.check_uncertain("tts",scope,inputs)
            aid=resume["id"] if resume else self.store.attempt("tts",scope,inputs,self.config["id"])
            target=directory/(aid+".mp3")
            tts_committed=False
            try:
                if provider=="minimax":
                    data=await self.request("POST","t2a_v2",json={"model":self.config["model"],"text":chunk,"stream":False,
                        "voice_setting":{"voice_id":voice,"speed":speed,"vol":1,"pitch":0},
                        "audio_setting":{"sample_rate":32000,"bitrate":128000,"format":"mp3","channel":1},
                        "subtitle_enable":True,"subtitle_type":"sentence","output_format":"hex"})
                    content=data.get("data") or {}
                    if not content.get("audio"):raise ProviderError("MiniMax 没有返回音频")
                    self.store.update_attempt(aid,"running",billing_confirmed=True,usage=data.get("extra_info"))
                    audio=bytes.fromhex(content["audio"])
                    rows=None
                    if content.get("subtitle_file"):
                        try:
                            rows=json.loads(await self.download(content["subtitle_file"]))
                            subtitle_path=target.with_suffix(".subtitles.json")
                            atomic_json(subtitle_path,rows)
                            self.store.update_attempt(aid,"running",subtitle_path=str(subtitle_path))
                        except Exception as e:
                            log_exception(self.store.root,e,'subtitle_download',aid)
                            warnings.append("音频已生成，字幕下载失败，需要补充校对")
                    usage=data.get("extra_info")
                elif provider=="aurastd":
                    if resume:
                        saved=json.loads(resume["data"]);expires_at=saved.get("expires_at")
                        if isinstance(expires_at,(int,float)) and expires_at<=time.time():
                            error=ProviderError("Aura Studio 已生成音频的下载链接已超过 24 小时。为避免重复扣费，软件没有自动重新提交；请明确选择重新生成。")
                            error.stop_batch=True;error.failure_kind="media_url_expired";raise error
                        data={"audio":saved["media_url"]}
                        self.progress("恢复下载已生成的 Aura Studio 配音，不重新提交 TTS")
                    else:
                        data=await self.request("POST","tts",json={"model":self.config["model"],"text":chunk,"stream":False,
                            "voice_setting":{"voice_id":voice,"speed":float(speed),"vol":1,"pitch":0},
                            "audio_setting":{"sample_rate":32000,"bitrate":128000,"format":"mp3","channel":1},
                            "output_format":"url"})
                        expires_at=time.time()+24*60*60
                    media_url=data.get("audio")
                    if not isinstance(media_url,str) or not media_url.strip():raise ProviderError("Aura Studio 没有返回音频下载链接；请在平台核对本次请求")
                    media_url=media_url.strip()
                    if not media_url.startswith(("https://","http://")):raise ProviderError("Aura Studio 返回的音频下载链接无效，已停止下载")
                    self.store.update_attempt(aid,"running",media_url=media_url,media_url_received_at=now(),expires_at=expires_at,phase="download",billing_confirmed=True)
                    try:audio=await self.download(media_url)
                    except ProviderError as error:
                        if error.status in (403,404,410):
                            expired=ProviderError("Aura Studio 音频下载链接已失效。为避免重复扣费，软件没有自动重新提交；请明确选择重新生成。",status=error.status)
                            expired.stop_batch=True;expired.failure_kind="media_url_expired";raise expired from error
                        raise
                    rows=None;usage=None
                elif provider=="doubao":
                    audio=await self.doubao_audio(chunk,voice,speed);rows=None;usage=None
                    warnings.append("豆包当前适配器未取得可信时间戳，请导入 SRT 或手动校对字幕")
                elif provider=="stepfun":
                    if resume:
                        payload={"url":json.loads(resume["data"])["media_url"]};self.progress("恢复下载已生成的阶跃配音，不重新提交 TTS")
                    else:
                        body={"model":self.config["model"],"input":chunk,"voice":voice,"response_format":"mp3",
                              "speed":float(speed),"stream_format":"audio","return_url":bool(self.config.get("return_url",False))}
                        for key in ("volume","sample_rate","pronunciation_map","markdown_filter","instruction"):
                            if key in self.config and self.config[key] not in (None,""):body[key]=self.config[key]
                        payload=await self.post_media("audio/speech",json=body)
                    usage=payload.get("usage") if isinstance(payload,dict) else None
                    if payload:
                        self.store.update_attempt(aid,"running",usage=usage,billing_confirmed=True)
                    audio=await self.stepfun_audio_bytes(payload,aid);rows=None
                elif provider=="openai":
                    if resume:raise ProviderError("自定义 OpenAI 兼容配音是同步请求，没有可查询的任务 ID；请先核对接口方记录")
                    body={"model":self.config["model"],"input":chunk,"voice":voice,"response_format":"mp3","speed":float(speed)}
                    payload=await self.post_media("audio/speech",json=body)
                    audio=payload if isinstance(payload,(bytes,bytearray)) else (payload.get("audio") if isinstance(payload,dict) else None)
                    if isinstance(audio,str):
                        try:audio=bytes.fromhex(audio)
                        except ValueError:audio=None
                    if not audio:raise ProviderError("自定义配音接口没有返回音频数据；请在接口方核对本次请求")
                    rows=None;usage=None
                else:raise ProviderError("不支持的配音协议")
                if audio:
                    self.store.update_attempt(aid,"running",usage=usage,billing_confirmed=True)
                tmp=target.with_suffix(".part.mp3");tmp.write_bytes(audio)
                duration=audio_duration(tmp)
                if duration<=0:raise ProviderError("音频时长无效")
                self.store.update_attempt(aid,"running",billing_usage={"duration_us":duration})
                os.replace(tmp,target);paths.append(str(target))
                local=[];chunk_warnings=[]
                if rows:
                    try:
                        local=subtitle_from_provider(rows,chunk,duration)
                        for cue in copy.deepcopy(local):
                            cue["start_us"]+=offset;cue["end_us"]+=offset;subtitles.append(cue)
                    except ValueError as e:chunk_warnings.append(str(e))
                elif provider=="stepfun" and self.config.get("asr_enabled",False):
                    pending_warning="音频已生成，阶跃 ASR 字幕待完成"
                    self.store.update_attempt(aid,"succeeded",result={"path":str(target),"duration_us":duration,"subtitles":[],"warnings":[pending_warning]},usage=usage)
                    tts_committed=True
                    try:
                        local=await self.stepfun_asr(target,audible_chunk,duration,f"{scope}:tts-{i+1}")
                        for cue in copy.deepcopy(local):
                            cue["start_us"]+=offset;cue["end_us"]+=offset;subtitles.append(cue)
                    except Cancelled:raise
                    except Exception as e:
                        chunk_warnings.append("阶跃 ASR 字幕失败，音频已保留："+sanitize(str(e),self.key))
                else:chunk_warnings.append("本段没有可信字幕时间戳")
                warnings.extend(chunk_warnings)
                offset+=duration
                self.store.update_attempt(aid,"succeeded",result={"path":str(target),"duration_us":duration,"subtitles":local,"warnings":chunk_warnings},usage=usage)
                tts_committed=True
            except Exception as e:
                if not tts_committed:self.record_error(aid,e)
                raise
        result_path=paths[0]
        if len(paths)>1:
            result_path=str(directory/(uid()+".mp3"))
            offset=concat_audio(paths,result_path,self.store.setting("ffmpeg",""))
        if warnings:subtitles=[] # Never accept a partly aligned full recording.
        account=self.config.get("account",self.config["id"])
        existing=next((v for v in self.store.voices(account) if v["voice_id"]==voice),None)
        if existing:self.store.voice_save(account,voice,{**existing,"lifecycle":"正式使用","last_used":now()})
        return {"path":result_path,"duration_us":offset,"subtitles":subtitles,"warnings":list(dict.fromkeys(warnings)),
                "input_hash":digest({"text":text,"voice":voice,"speed":speed,"config":self.config}),"voice_id":voice,"config":self.config["id"],"created":now()}
    async def doubao_audio(self,text,voice,speed):
        headers={"X-Api-Resource-Id":self.config["model"],"X-Api-Request-Id":uid()}
        if self.config.get("app_id"):
            headers.update({"X-Api-App-Key":self.config["app_id"],"X-Api-Access-Key":self.key})
        else:headers["X-Api-Key"]=self.key
        body={"user":{"uid":"hu-buddy"},"req_params":{"text":text,"speaker":voice,"sample_rate":24000,
            "audio_params":{"format":"mp3","speech_rate":round((speed-1)*100),"bit_rate":128000}}}
        parts=[];finished=False
        try:
            async with httpx.AsyncClient(timeout=240,transport=self.transport) as c:
                async with c.stream("POST",self.endpoint("tts/unidirectional/sse"),headers=headers,json=body) as r:
                    if r.status_code>=500:raise Uncertain(f'豆包提交后返回 HTTP {r.status_code}，是否完成尚不确定；未自动重试，请先核对平台记录')
                    if r.status_code>=400:raise ProviderError(f"豆包接口 HTTP {r.status_code}，请核对密钥、资源 ID 和音色权限",status=r.status_code)
                    async for line in r.aiter_lines():
                        self.token.check()
                        if not line.startswith("data:"):continue
                        value=line[5:].strip()
                        if value=="[DONE]":finished=True;continue
                        data=json.loads(value);code=data.get("code",0)
                        if code not in (0,20000000):raise ProviderError(sanitize(data.get("message",code),self.key))
                        if data.get("data"):parts.append(base64.b64decode(data["data"]))
                        if code==20000000:finished=True
        except NETWORK_FAILURES as e:raise Uncertain("豆包连接中断，未自动重试；请核对平台记录") from e
        if not parts or not finished:raise ProviderError("豆包音频流未完整结束，未采用半成品")
        return b"".join(parts)
    async def list_voices(self):
        if self.config["provider"]!="minimax":raise ValueError("豆包音色请从平台复制音色 ID 添加")
        data=await self.request("POST","get_voice",json={"voice_type":"all"})
        rows=[]
        for field,kind in (("system_voice","系统"),("voice_cloning","克隆"),("voice_generation","生成")):
            for row in data.get(field) or []:
                vid=row.get("voice_id")
                if not vid:continue
                remote_name=row.get("voice_name") or row.get("name") or ""
                rows.append(self.store.sync_voice(self.config.get("account",self.config["id"]),vid,remote_name,kind))
        return rows
    async def clone(self,sample,voice_id,name,preview,directory):
        if self.config["provider"]!="minimax":raise ValueError("首版声音克隆使用 MiniMax；豆包已有音色可添加 ID")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{7,255}",voice_id):raise ValueError("音色 ID 需字母开头，8–256 位字母、数字、下划线或连字符")
        sample=Path(sample)
        if sample.suffix.lower() not in (".mp3",".wav",".m4a") or sample.stat().st_size>20*1024*1024:raise ValueError("样本需 MP3/WAV/M4A，大小不超过 20 MB")
        duration=audio_duration(sample)
        if not 10_000_000<=duration<=300_000_000:raise ValueError("克隆样本需 10 秒至 5 分钟")
        inputs={"sample_hash":digest(sample.read_bytes()),"voice_id":voice_id,"config":self.config['id']}
        self.check_uncertain('clone','voice-clone',inputs)
        self.check_uncertain('clone','voice-clone',{k:inputs[k] for k in ('sample_hash','voice_id')})
        aid=self.store.attempt("clone","voice-clone",inputs,self.config["id"])
        try:
            with sample.open("rb") as f:
                data=await self.request("POST","files/upload",data={"purpose":"voice_clone"},files={"file":(sample.name,f,mimetypes.guess_type(sample)[0] or "audio/wav")})
            file_id=data.get("file",{}).get("file_id")
            if not file_id:raise ProviderError("平台没有返回上传文件 ID")
            self.store.update_attempt(aid,"running",file_id=file_id,phase="uploaded")
            data=await self.request("POST","voice_clone",json={"file_id":file_id,"voice_id":voice_id,"text":preview,"model":self.config["model"]})
            if data.get("input_sensitive"):raise ProviderError("平台未通过样本或试听内容检查，未标记为可用克隆音色")
            info={"name":name.strip() or voice_id,"local_name":name.strip(),"kind":"克隆","created":now(),"lifecycle":"已创建，待正式使用","file_id":file_id,
                  "note":"平台提示：7 天内未正式调用可能删除"}
            # The remote voice already exists. A failed optional preview must not
            # discard it or make the UI invite a second clone request.
            self.store.voice_save(self.config.get("account",self.config["id"]),voice_id,info)
            self.store.update_attempt(aid,"succeeded",result={"voice_id":voice_id,**info})
            if data.get("demo_audio"):
                try:
                    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);path=directory/(aid+".mp3")
                    audio=await self.download(data["demo_audio"]);path.write_bytes(audio);audio_duration(path);info["preview"]=str(path)
                except Exception as e:
                    log_exception(self.store.root,e,'clone_preview',aid)
                    info['preview_warning']='音色已保存，试听下载未完成；可直接用此音色生成配音。'
                    info['preview_error']=sanitize(str(e),self.key)
            self.store.voice_save(self.config.get("account",self.config["id"]),voice_id,info)
            self.store.update_attempt(aid,"succeeded",result={"voice_id":voice_id,**info})
            return {"voice_id":voice_id,**info}
        except Exception as e:self.record_error(aid,e);raise
