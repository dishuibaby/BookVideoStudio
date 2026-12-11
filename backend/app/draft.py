from __future__ import annotations
import json,os,re,shutil,math
from datetime import datetime
from pathlib import Path
from functools import lru_cache
from PIL import Image
from .storyboard_state import require_current_storyboard
from .core import atomic_json,digest,uid,validate_subtitles
from .media import (cropped_image,motion_values,audio_duration,audio_mix_safety,media_file_digest,
    render_gained_audio,render_looped_bgm)
from .subtitle_style import find_local_font_path,validate_subtitle_style,layout_subtitles
from .image_quality import image_quality_issue,image_upscale_report
from .dynamics import normalize_dynamics,resolve_dynamics,apply_dynamics
from .windows_paths import normalize_windows_path
from .bgm_library import resolve_project_bgm
from .draft_state import draft_content_hash
from .timeline import timed_shots,timeline_position

def frame_boundary(us,fps):return round(round(us*fps/1_000_000)*1_000_000/fps)

def exact_audio_material(path):
    import pyJianYingDraft as d
    material=d.AudioMaterial(str(path))
    # MediaInfo can round WAV duration to whole milliseconds and includes MP3
    # padding. Use the same sample/decoded duration as the project timeline.
    material.duration=audio_duration(path)
    return material


def _rgb(value):
    color=str(value).lstrip("#")
    if len(color)!=6 or not re.fullmatch(r"[0-9a-fA-F]{6}",color):raise ValueError("标题颜色无效")
    return tuple(int(color[index:index+2],16)/255 for index in (0,2,4))

def _draft_font(d,name):
    if not name or name=="default":return None
    return getattr(d.FontType,name,None)


def add_script_track(script,d,track_type,name):
    if hasattr(script,"add_track"):
        return script.add_track(track_type,name)
    return script.append_track(d.TrackSpec(track_type,name))


# The title position and colours are measured from the user's Jianying
# reference edit (2026-09-11): two centred lines in the portrait top safe area,
# with a high-contrast yellow fill and red outline.  Keep these values here,
# rather than in the project model, because this is the single approved default
# and the user does not want another settings panel for it.
HOOK_TITLE_COLOR = "#FFE200"
HOOK_TITLE_BORDER_COLOR = "#E60000"
HOOK_TITLE_TRANSFORM_Y = .82
DEFAULT_DISCLAIMER_OPACITY = 0.26


def _two_line_disclaimer(value):
    """Keep the disclaimer complete by inserting one explicit Jianying line break."""
    raw=str(value or "").strip()
    lines=[line.strip() for line in raw.splitlines() if line.strip()]
    if len(lines)==2:
        return "\n".join(lines)
    text="".join(lines)
    if not text:
        return ""
    midpoint=len(text)/2
    breaks=[index+1 for index,char in enumerate(text[:-1]) if char in "，；。！？,;.!?"]
    split=min(breaks,key=lambda index:abs(index-midpoint)) if breaks else max(1,len(text)//2)
    return text[:split].strip()+"\n"+text[split:].strip()


def add_project_titles(script,d,project,duration_us,*,disclaimer_opacity=DEFAULT_DISCLAIMER_OPACITY,
                       opening_duration_us=2_000_000):
    """Add the v1 three-layer title contract, or the exact legacy fallback."""

    tracks=[]
    if int(getattr(project,"title_template_version",0) or 0)>=1:
        hook_text=str(getattr(project,"hook_title","") or "").strip()
        hook_lines=[line.strip() for line in hook_text.splitlines() if line.strip()]
        longest_hook=max((len(line) for line in hook_lines),default=1)
        # 14 Chinese characters at size 12 fit the portrait safe width.  Keep
        # older, longer titles complete by reducing the font instead of letting
        # Jianying create an unexpected third or fourth visual line.
        hook_size=max(6.0,min(12.0,12.0*14/max(14,longest_hook)))
        definitions=(
            ("顶部钩子标题",bool(getattr(project,"hook_title_enabled",False)),
             hook_text,duration_us,
             d.TextStyle(size=hook_size,bold=True,color=_rgb(HOOK_TITLE_COLOR),align=1,
                         auto_wrapping=False,max_line_width=.94),
             d.TextBorder(width=20,color=_rgb(HOOK_TITLE_BORDER_COLOR)),
             HOOK_TITLE_TRANSFORM_Y),
            ("开场人物名称",bool(getattr(project,"person_name_enabled",False)),
             str(getattr(project,"person_name","") or "").strip(),min(duration_us,opening_duration_us),
             d.TextStyle(size=25,bold=True,underline=False,color=_rgb("#FFDE00"),align=1,
                         auto_wrapping=False,max_line_width=.9),
             d.TextBorder(width=20),.0473958333),
            ("底部免责声明",bool(getattr(project,"disclaimer_enabled",False)),
             _two_line_disclaimer(getattr(project,"disclaimer_text","")),duration_us,
             d.TextStyle(size=8,color=_rgb("#FFFFFF"),alpha=disclaimer_opacity,align=1,
                         auto_wrapping=False,max_line_width=.9),
             d.TextBorder(width=20),-.903125),
        )
        for name,enabled,text,title_duration,style,border,y in definitions:
            if not enabled or not text or title_duration<=0:continue
            add_script_track(script,d,d.TrackType.text,name)
            script.add_segment(d.TextSegment(text,d.trange(0,title_duration),style=style,border=border,
                clip_settings=d.ClipSettings(transform_y=y)),name)
            tracks.append({"name":name,"text":text,"duration_us":title_duration})
        return {"template_version":1,"tracks":tracks}
    cover=str(getattr(project,"cover_title","") or "").strip()
    if cover:
        add_script_track(script,d,d.TrackType.text,"封面标题")
        title_duration=min(duration_us,opening_duration_us)
        script.add_segment(d.TextSegment(cover,d.trange(0,title_duration),
            style=d.TextStyle(size=12,bold=True,align=1,auto_wrapping=True),border=d.TextBorder(width=20),
            clip_settings=d.ClipSettings(transform_y=.6)),"封面标题")
        tracks.append({"name":"封面标题","text":cover,"duration_us":title_duration})
    return {"template_version":0,"tracks":tracks}

def prepare_draft_root(root):
    """Resolve Windows directory links before creating a Jianying draft."""
    if not str(root).strip():raise ValueError("请先设置剪映草稿根目录")
    try:
        physical=normalize_windows_path(root)
        physical.mkdir(parents=True,exist_ok=True)
    except OSError as error:
        if getattr(error,"winerror",None)==448:
            raise ValueError("剪映草稿目录经过 Windows 受保护的目录转接，无法写入。请在系统设置重新选择剪映草稿的真实目录；旧草稿没有被修改。") from error
        if getattr(error,"errno",None)==40:
            raise ValueError("剪映草稿目录包含循环的目录转接，无法安全写入；旧草稿没有被修改。") from error
        raise
    if not physical.is_dir():raise ValueError("剪映草稿根目录不是文件夹")
    return physical

@lru_cache(maxsize=512)
def _validate_draft_picture(path, crop, version):
    with cropped_image(path, crop) as image:
        if min(image.size) < 1:
            raise ValueError("裁剪后的图片尺寸为空")
    return image_quality_issue(path)


def draft_picture_issue(path, crop):
    path = Path(path)
    stat = path.stat()
    version = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return _validate_draft_picture(str(path.resolve()), crop, version)


def validate_project(project, *, file_exists=None, picture_issue=draft_picture_issue, duration_of=audio_duration):
    if file_exists is None:
        file_exists = lambda path: bool(path) and Path(path).is_file()
    validate_subtitle_style(project)
    if project.dynamics_template is not None:normalize_dynamics(project.dynamics_template)
    if not project.shots:raise ValueError("请先创建分镜")
    require_current_storyboard(project)
    if project.storyboard_text_hash and project.storyboard_text_hash!=digest(project.working_text):
        raise ValueError('文案已修改，请重新分镜或恢复原文后再导出，避免导出旧内容')
    if any(type(v) is not int or v<=0 for v in (project.width,project.height,project.fps)):
        raise ValueError('画布尺寸和帧率必须为正整数')
    mode=str(getattr(project,"bgm_mode","custom") or "custom")
    if mode not in ("auto_reference","custom","none"):raise ValueError("背景音乐模式无效")
    mix_values=(getattr(project,"narration_volume",10.0),getattr(project,"bgm_volume",3.0),
                getattr(project,"bgm_fade",2.0),getattr(project,"audio_peak_limit_dbfs",-1.0))
    if any(isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value)
           for value in mix_values):raise ValueError("音频混音参数无效")
    if mix_values[0]<=0 or mix_values[1]<0 or mix_values[2]<0 or mix_values[3]>0:
        raise ValueError("音频混音参数超出安全范围")
    for n,s in enumerate(project.shots,1):
        if s.dynamics_override is not None:normalize_dynamics(s.dynamics_override)
        for field,label in (("image","图片"),("audio","配音")):
            if not file_exists(getattr(s,field)):raise ValueError(f"第 {n} 镜缺少{label}")
        if type(s.duration_us) is not int or s.duration_us<round(1_000_000/project.fps):raise ValueError(f"第 {n} 镜时长不足一帧")
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in [s.scale,s.x,s.y,*s.crop]) or s.scale<=0:
            raise ValueError(f'第 {n} 镜构图参数无效')
        try:
            issue = picture_issue(s.image, tuple(s.crop))
        except (OSError,ValueError,TypeError,Image.DecompressionBombError) as e:raise ValueError(f'第 {n} 镜图片无法读取或裁剪无效：{e}') from e
        if issue:raise ValueError(f'第 {n} 镜：{issue}')
        try:
            duration = duration_of(s.audio)
        except (OSError, ValueError, RuntimeError) as error:
            raise ValueError(f"第 {n} 镜配音无法读取或解码") from error
        if duration <= 0 or abs(duration-s.duration_us)>80_000:raise ValueError(f"第 {n} 镜时长与音频不一致，请重新导入音频")
        if not s.subtitles:raise ValueError(f"第 {n} 镜没有字幕，请在字幕编辑中校对添加")
        validate_subtitles(s)
    if project.bgm and not file_exists(project.bgm):raise ValueError("背景音乐文件丢失")
    bgm = resolve_project_bgm(project)
    if mode=="auto_reference" and bgm is None:
        raise ValueError("安装包内置的对标草稿背景音乐缺失，请重新安装BingVBox")
    if bgm:
        try:
            if duration_of(bgm) <= 0:
                raise ValueError("空音频")
        except (OSError, ValueError, RuntimeError) as error:
            raise ValueError("背景音乐无法读取或解码") from error

def _package_shot_image(source, crop, destination):
    if tuple(crop) == (0, 0, 1, 1):
        with Image.open(source) as original:
            # Plain RGB PNGs already match the draft format without conversion.
            if original.format == "PNG" and original.mode == "RGB" and not original.info:
                original.load()
                shutil.copy2(source, destination)
                return original.size
    with cropped_image(source, crop) as rendered:
        rendered.save(destination)
        return rendered.size


def build_draft(project,root,progress=lambda _:None,*,disclaimer_opacity=DEFAULT_DISCLAIMER_OPACITY):
    import pyJianYingDraft as d
    validate_project(project)
    bgm_source=resolve_project_bgm(project)
    # Narration is the authoritative timeline.  Image cuts remain quantized to
    # video-frame boundaries, but the final still must end at the decoded audio
    # total instead of a rounded frame.  Otherwise rounding up makes the draft
    # look longer than its BGM, while rounding down leaves a black tail.
    shots_with_rates=timed_shots(project)
    timeline_end=sum(round(shot.duration_us/rate) for shot,rate in shots_with_rates)
    first_frame_end=round(1_000_000/project.fps)
    narration_volume=float(getattr(project,"narration_volume",10.0))
    bgm_volume=float(getattr(project,"bgm_volume",3.0))
    bgm_fade_us=round(float(getattr(project,"bgm_fade",2.0))*1_000_000)
    progress("检测配音与背景音乐峰值")
    audio_mix=audio_mix_safety(
        [shot.audio for shot in project.shots],str(bgm_source or ""),
        narration_volume=narration_volume,bgm_volume=bgm_volume,
        peak_limit_dbfs=float(getattr(project,"audio_peak_limit_dbfs",-1.0)))
    audio_mix.update({
        "preset":str(getattr(project,"audio_mix_preset","reference_safe_10_3")),
        "mode":str(getattr(project,"bgm_mode","custom") or "custom"),
        "narration_volume":narration_volume,"bgm_volume":bgm_volume,
        "bgm_tail_fade_us":bgm_fade_us,"bgm_segments":1 if bgm_source else 0,
    })
    common_gain=float(audio_mix["common_attenuation_db"])
    root=prepare_draft_root(root)
    safe=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",project.title).strip(" .")[:50] or "hu-buddy"
    name=f"{safe}_{datetime.now():%Y%m%d_%H%M%S}_{uid()[:6]}"
    stage=root/(".hu-buddy-"+uid());final=root/name
    stage.mkdir();assets=stage/"materials";assets.mkdir()
    manifest=[];cursor=0;caption_count=0;estimated_caption_count=0;image_warnings=[]
    try:
        script=d.DraftFolder(str(stage)).create_draft("draft",project.width,project.height,project.fps,maintrack_adsorb=False)
        add_script_track(script,d,d.TrackType.video,"画面")
        add_script_track(script,d,d.TrackType.audio,"配音")
        add_script_track(script,d,d.TrackType.text,"字幕")
        for n,(shot,rate) in enumerate(shots_with_rates):
            progress(f"打包第 {n+1}/{len(project.shots)} 镜")
            quality=image_upscale_report(shot.image,project.width,project.height,
                crop=shot.crop,fit=shot.fit,scale=shot.scale)
            if quality["will_upscale"]:
                image_warnings.append({"shot":n+1,"shot_id":shot.id,**quality})
            image_path=assets/f"{n+1:04d}_{shot.id[:8]}.png"
            image_width,image_height=_package_shot_image(shot.image,shot.crop,image_path)
            if common_gain<-.0001:
                audio_path=assets/f"{n+1:04d}_{shot.id[:8]}.wav"
                render_gained_audio(shot.audio,audio_path,shot.duration_us,common_gain)
            else:
                audio_path=assets/f"{n+1:04d}_{shot.id[:8]}{Path(shot.audio).suffix}"
                shutil.copy2(shot.audio,audio_path)
            start=frame_boundary(cursor,project.fps)
            shot_duration=round(shot.duration_us/rate)
            end=(timeline_end if n==len(project.shots)-1
                 else frame_boundary(cursor+shot_duration,project.fps))
            duration=end-start
            if duration<=0:
                raise ValueError(f"第 {n+1} 镜变速后不足一帧，请降低速度")
            # Jianying's native still image at scale=1 fits inside the canvas.
            fit=min(project.width/image_width,project.height/image_height)
            cover=max(project.width/image_width,project.height/image_height)
            base=(cover/fit if shot.fit=="cover" else 1)*shot.scale
            resolved=resolve_dynamics(shot,project,n)
            z0,z1,x0,x1,y0,y1=motion_values(shot) if resolved['legacy'] else (1,1,shot.x,shot.x,shot.y,shot.y)
            v=d.VideoSegment(str(image_path),d.trange(start,duration),
                clip_settings=d.ClipSettings(scale_x=base*z0,scale_y=base*z0,transform_x=x0,transform_y=y0))
            if apply_dynamics(v,shot,project,n,duration,base):
                pass
            elif shot.motion=="reference_zoom":
                v.add_animation(d.GroupAnimationType.缩放,duration=duration)
            elif shot.motion!="none":
                for prop,a,b in [(d.KeyframeProperty.uniform_scale,base*z0,base*z1),
                                  (d.KeyframeProperty.position_x,x0,x1),(d.KeyframeProperty.position_y,y0,y1)]:
                    v.add_keyframe(prop,0,a);v.add_keyframe(prop,max(1,duration-1_000_000//project.fps),b)
            script.add_segment(v,"画面")
            audio=exact_audio_material(audio_path)
            a=d.AudioSegment(audio,d.trange(cursor,shot_duration),
                source_timerange=d.trange(0,min(shot.duration_us,audio.duration)) if rate!=1 else None,
                volume=narration_volume)
            script.add_segment(a,"配音")
            color=project.subtitle_color.lstrip("#")
            rgb=tuple(int(color[i:i+2],16)/255 for i in (0,2,4))
            for sub in layout_subtitles(project,shot.subtitles):
                a=frame_boundary(cursor+round(sub["start_us"]/rate),project.fps)
                # A final subtitle ending with the narration must not round
                # past the one authoritative timeline endpoint.
                b=min(timeline_end,frame_boundary(cursor+round(sub["end_us"]/rate),project.fps))
                if b<=a:raise ValueError(f"第 {n+1} 镜短句字幕不足一帧，请在校对字幕中合并或调整时间")
                a=max(a,first_frame_end)
                if b<=a:continue
                caption_count+=1;estimated_caption_count+=sub.get("provenance")=="estimated_split"
                background=None
                if project.subtitle_background:
                    # The reference draft uses native background style 0 (a fitted plate).
                    background=d.TextBackground(style=0,color=project.subtitle_background_color,
                        alpha=project.subtitle_background_alpha,round_radius=project.subtitle_background_round,
                        width=project.subtitle_background_width,height=project.subtitle_background_height)
                seg=d.TextSegment(sub["text"],d.trange(a,b-a),font=_draft_font(d,project.subtitle_font),
                    style=d.TextStyle(size=project.subtitle_size,color=rgb,align=1,auto_wrapping=True,
                        bold=project.subtitle_bold,max_line_width=project.subtitle_max_width),
                    border=d.TextBorder(width=project.subtitle_border_width,alpha=1 if project.subtitle_border_width else 0),
                    background=background,
                    clip_settings=d.ClipSettings(transform_y=project.subtitle_y))
                for attr, enum_cls in (("subtitle_intro", d.TextIntro), ("subtitle_outro", d.TextOutro), ("subtitle_loop", d.TextLoopAnim)):
                    anim_name = str(getattr(project, attr, "") or "").strip()
                    if anim_name and hasattr(enum_cls, anim_name):
                        animation = getattr(enum_cls, anim_name)
                        seg.add_animation(animation, duration=round(animation.value.duration/rate) if rate!=1 else None)
                script.add_segment(seg,"字幕")
            cursor+=shot_duration
        title_summary=add_project_titles(script,d,project,timeline_end,disclaimer_opacity=disclaimer_opacity,
            opening_duration_us=timeline_position(shots_with_rates,2_000_000))
        if bgm_source:
            bgm_path=assets/"bgm.wav"
            music_duration=round(timeline_end*project.timeline_speed)
            render_looped_bgm(bgm_source,bgm_path,music_duration,gain_db=common_gain,fade_out_us=bgm_fade_us)
            bgm_material=exact_audio_material(bgm_path)
            add_script_track(script,d,d.TrackType.audio,"背景音乐")
            # The reference draft uses one full-timeline BGM segment.  Tail
            # fade is already baked into this draft-only WAV, so Jianying must
            # not add a second fade or split the music at loop boundaries.
            script.add_segment(d.AudioSegment(bgm_material,d.trange(0,timeline_end),
                source_timerange=d.trange(0,min(music_duration,bgm_material.duration)) if project.timeline_speed!=1 else None,
                volume=bgm_volume),"背景音乐")
        script.save()
        for filename in ("draft_content.json","draft_meta_info.json"):
            data=json.loads((stage/"draft"/filename).read_text(encoding="utf-8"))
            def relocate(value):
                if isinstance(value,str):return value.replace(str(stage),str(final)).replace(stage.as_posix(),final.as_posix())
                if isinstance(value,list):return [relocate(v) for v in value]
                if isinstance(value,dict):return {k:relocate(v) for k,v in value.items()}
                return value
            data=relocate(data)
            if filename=="draft_content.json" and project.subtitle_font and project.subtitle_font!="default" and not hasattr(d.FontType,project.subtitle_font):
                local_font=find_local_font_path(project.subtitle_font)
                for mat in data.get("materials",{}).get("texts",[]):
                    raw_content=mat.get("content")
                    if not isinstance(raw_content,str):
                        continue
                    try:
                        parsed=json.loads(raw_content)
                    except ValueError:
                        continue
                    if not isinstance(parsed,dict) or not isinstance(parsed.get("styles"),list):
                        continue
                    mat["font_title"]=project.subtitle_font
                    if local_font:
                        mat["font_path"]=local_font
                        for st in parsed["styles"]:
                            if isinstance(st,dict):
                                st["font"]={"id":"","path":local_font}
                        mat["content"]=json.dumps(parsed,ensure_ascii=False)
            if filename=="draft_meta_info.json":
                data.update(draft_name=name,draft_fold_path=str(final),draft_root_path=str(root),draft_id=uid().upper(),
                    tm_draft_create=int(datetime.now().timestamp()*1e6),tm_draft_modified=int(datetime.now().timestamp()*1e6),
                    tm_duration=timeline_end)
            atomic_json(stage/filename,data)
        for path in assets.iterdir():
            manifest.append({"path":"materials/"+path.name,"sha256":media_file_digest(path),"bytes":path.stat().st_size})
        audio_summary={"narration_count":len(project.shots),"narration_duration_us":timeline_end,
            "background_music_included":bool(bgm_source)}
        image_quality={"upscale_warning_count":len(image_warnings),"warnings":image_warnings}
        atomic_json(stage/"hu-buddy-manifest.json",{"project":project.id,"revision":project.revision,
            "library":"pyJianYingDraft 0.2.6","duration_us":timeline_end,**audio_summary,"materials":manifest,
            "image_dynamics":{"contract":"Storybound 1.21.0","shots":[resolve_dynamics(s,project,i) for i,s in enumerate(project.shots)]},
            "image_quality":image_quality,"audio_mix":audio_mix,"titles":title_summary,
            "subtitles":{"single_line":project.subtitle_single_line,"max_chars":project.subtitle_max_chars,
                "count":caption_count,"estimated_split_count":estimated_caption_count},
            "status":"结构已验证；剪映打开待实机验证"})
        # This nested folder only contains our temporary library outputs.
        shutil.rmtree(stage/"draft")
        validate_draft(stage,final)
        os.replace(stage,final)
        return {"path":str(final),"revision":project.revision,"content_hash":draft_content_hash(project),"name":name,"duration_us":timeline_end,
            **audio_summary,"warnings":[item["message"] for item in image_warnings],
            "image_quality":image_quality,"audio_mix":audio_mix,"titles":title_summary}
    except Exception:
        # Preserve diagnostic staging data without touching any previous user export.
        raise

def validate_draft(path,logical=None):
    path=Path(path);logical=Path(logical) if logical else path
    data=json.loads((path/"draft_content.json").read_text(encoding="utf-8"))
    paths=[]
    def walk(v,key=""):
        if isinstance(v,dict):
            for k,x in v.items():walk(x,k)
        elif isinstance(v,list):
            for x in v:walk(x,key)
        elif isinstance(v,str) and key=="path" and v:paths.append(v)
    walk(data)
    material_ids={kind:{m['id'] for m in data.get('materials',{}).get(kind,[])} for kind in ('videos','audios','texts')}
    timeline_end=data.get('duration')
    if type(timeline_end) is not int or timeline_end<=0:raise ValueError('草稿作品总时长无效')
    tracks=data.get('tracks',[])
    narration_tracks=[track for track in tracks if track.get('type')=='audio' and track.get('name')=='配音']
    if not narration_tracks:raise ValueError('草稿缺少配音轨')
    narration_segments=[segment for track in narration_tracks for segment in track.get('segments',[])]
    if not narration_segments:raise ValueError('草稿配音轨没有可用片段')
    for segment in narration_segments:
        volume=segment.get('volume',1)
        if (segment.get('visible',True) is False or isinstance(volume,bool)
                or not isinstance(volume,(int,float)) or not math.isfinite(volume) or volume<=0):
            raise ValueError('草稿配音片段被静音或隐藏')
    bgm_tracks=[track for track in tracks if track.get('type')=='audio' and track.get('name')=='背景音乐']
    for track in bgm_tracks:
        segments=track.get('segments',[])
        if len(segments)!=1:raise ValueError('草稿背景音乐必须是一条铺满全片的片段')
        timing=segments[0].get('target_timerange',{})
        if timing.get('start')!=0 or timing.get('duration')!=data.get('duration'):
            raise ValueError('草稿背景音乐没有铺满全片')
        volume=segments[0].get('volume',1)
        if isinstance(volume,bool) or not isinstance(volume,(int,float)) or not math.isfinite(volume) or volume<=0:
            raise ValueError('草稿背景音乐被静音')
    for track in tracks:
        kind={'video':'videos','audio':'audios','text':'texts'}.get(track.get('type'))
        if not kind:continue
        previous=0
        for segment in track.get('segments',[]):
            timing=segment.get('target_timerange',{});start=timing.get('start');duration=timing.get('duration')
            if type(start) is not int or type(duration) is not int or start<previous or duration<=0:
                raise ValueError('草稿轨道时间无效或重叠：'+track.get('name',kind))
            if segment.get('material_id') not in material_ids[kind]:raise ValueError('草稿片段未关联有效素材')
            previous=start+duration
            if previous>timeline_end:raise ValueError('草稿片段超出作品总时长')
    video_tracks=[track for track in tracks if track.get('type')=='video' and track.get('name')=='画面']
    if len(video_tracks)!=1:raise ValueError('草稿必须只有一条画面轨')
    video_segments=video_tracks[0].get('segments',[])
    if not video_segments:raise ValueError('草稿画面轨没有可用片段')
    expected_start=0
    for segment in video_segments:
        timing=segment.get('target_timerange',{})
        start=timing.get('start');duration=timing.get('duration')
        if start!=expected_start:raise ValueError('草稿画面没有从 0 秒连续铺满全片')
        expected_start=start+duration
    if expected_start!=timeline_end:raise ValueError('草稿画面没有从 0 秒连续铺满全片')
    for value in paths:
        p=Path(value)
        try:rel=p.relative_to(logical)
        except ValueError:raise ValueError("草稿引用了输出目录以外的素材："+p.name)
        if not (path/rel).is_file():raise ValueError("草稿素材丢失："+p.name)
    if not paths:raise ValueError("草稿没有可用媒体引用")
    return data
