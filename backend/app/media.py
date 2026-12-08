from __future__ import annotations
import hashlib,io,json,math,os,re,shutil,subprocess,sys
from functools import lru_cache
from pathlib import Path
from PIL import Image,ImageOps
from .core import uid
from .dynamics import resolve_dynamics,preview_values

def executable(name,configured=""):
    if configured and Path(configured).is_file():return configured
    bundled=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parent.parent))/"bin"/(name+".exe")
    if bundled.is_file():return str(bundled)
    found=shutil.which(name)
    if found:return found
    if name=="ffmpeg":
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:pass
    raise ValueError(f"没有找到 {name}，请在设置中选择路径")
def process(args):
    r=subprocess.run([str(x) for x in args],capture_output=True,stdin=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),timeout=300)
    if r.returncode:raise ValueError("媒体处理失败："+r.stderr.decode("utf-8",errors="replace")[-800:])
    return r
def audio_duration(path):
    path=Path(path)
    stat=path.stat()
    return _audio_duration_cached(str(path.resolve()),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns,stat.st_ino)

@lru_cache(maxsize=512)
def _audio_duration_cached(path,size,mtime_ns,ctime_ns,inode):
    import wave
    try:
        with wave.open(str(path),"rb") as f:return round(f.getnframes()/f.getframerate()*1_000_000)
    except (wave.Error,EOFError):pass
    # Decode to the null muxer. MP3 container duration includes encoder padding;
    # using it for every chunk would accumulate subtitle drift after concatenation.
    r=process([executable("ffmpeg"),"-nostdin","-v","error","-i",str(path),"-map","0:a:0","-vn","-ar","32000","-ac","1","-f","null","-","-progress","pipe:1","-nostats"])
    values=[int(line.split("=",1)[1]) for line in r.stdout.decode("utf-8",errors="replace").splitlines() if line.startswith("out_time_us=") and line.split("=",1)[1].lstrip("-").isdigit()]
    if not values or values[-1]<=0:raise ValueError("无法确定音频解码后的实际时长")
    return values[-1]


_PEAK_PATTERN=re.compile(r"Peak:\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)|-?inf)\s*dBFS",re.I)
_MAX_VOLUME_PATTERN=re.compile(r"max_volume:\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)|-?inf)\s*dB",re.I)


def _parse_db(value):
    return -math.inf if value.casefold() in ("inf","-inf") else float(value)


@lru_cache(maxsize=512)
def _audio_true_peak_cached(path,size,mtime_ns,ffmpeg_path):
    # ebur128 oversamples for a true-peak estimate.  Older FFmpeg builds may
    # lack peak mode, in which case sample peak is a conservative fallback.
    output=""
    try:
        result=process([ffmpeg_path,"-nostdin","-hide_banner","-v","info","-i",path,
            "-map","0:a:0","-vn","-af","ebur128=peak=true","-f","null","-"])
        output=result.stderr.decode("utf-8",errors="replace")
    except ValueError:
        pass
    values=_PEAK_PATTERN.findall(output)
    if values:return _parse_db(values[-1])
    result=process([ffmpeg_path,"-nostdin","-hide_banner","-v","info","-i",path,
        "-map","0:a:0","-vn","-af","volumedetect","-f","null","-"])
    values=_MAX_VOLUME_PATTERN.findall(result.stderr.decode("utf-8",errors="replace"))
    if not values:raise ValueError("无法检测音频峰值")
    return _parse_db(values[-1])


def audio_true_peak_dbfs(path,ffmpeg=""):
    """Return decoded true peak in dBFS without modifying the source file."""

    source=Path(path)
    if not source.is_file():raise ValueError("音频文件不存在")
    stat=source.stat();ffmpeg_path=executable("ffmpeg",ffmpeg)
    return _audio_true_peak_cached(str(source.resolve()),stat.st_size,stat.st_mtime_ns,ffmpeg_path)


def audio_mix_safety(narration_paths,bgm_path="",*,narration_volume=10.0,bgm_volume=3.0,
                     peak_limit_dbfs=-1.0,ffmpeg=""):
    """Compute one shared pre-gain for a Jianying narration/BGM mix.

    The sum of linear peak bounds is intentionally conservative.  A negative
    gain is returned only when the configured 10:3 mix could cross the safety
    ceiling, and the same gain can then be baked into every draft-only copy.
    """

    values=(narration_volume,bgm_volume,peak_limit_dbfs)
    if any(isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value)
           for value in values):raise ValueError("音频混音参数无效")
    if narration_volume<=0 or bgm_volume<0:raise ValueError("音频轨道音量必须有效")
    if peak_limit_dbfs>0:raise ValueError("安全峰值上限不能高于 0 dBFS")
    narration_peaks=[audio_true_peak_dbfs(path,ffmpeg) for path in narration_paths]
    narration_peak=max(narration_peaks,default=-math.inf)
    bgm_peak=audio_true_peak_dbfs(bgm_path,ffmpeg) if bgm_path else -math.inf
    linear=[]
    if math.isfinite(narration_peak):linear.append(10**(narration_peak/20)*float(narration_volume))
    if math.isfinite(bgm_peak) and bgm_volume>0:linear.append(10**(bgm_peak/20)*float(bgm_volume))
    bound=20*math.log10(sum(linear)) if linear and sum(linear)>0 else -math.inf
    attenuation=min(0.0,float(peak_limit_dbfs)-bound) if math.isfinite(bound) else 0.0
    clean=lambda value:round(value,4) if math.isfinite(value) else None
    return {
        "narration_peak_dbfs":clean(narration_peak),
        "bgm_peak_dbfs":clean(bgm_peak),
        "source_bound_dbfs":clean(bound),
        "peak_limit_dbfs":float(peak_limit_dbfs),
        "common_attenuation_db":round(attenuation,4),
    }


def _render_audio(source,destination,filters,*,channels,sample_rate,ffmpeg="",loop=False):
    source=Path(source);destination=Path(destination)
    if not source.is_file():raise ValueError("音频文件不存在")
    if source.resolve()==destination.resolve():raise ValueError("不能覆盖原始音频")
    destination.parent.mkdir(parents=True,exist_ok=True)
    tmp=destination.with_name(destination.stem+".part"+destination.suffix)
    args=[executable("ffmpeg",ffmpeg),"-nostdin","-hide_banner","-v","error","-y"]
    if loop:args+=["-stream_loop","-1"]
    args+=["-i",str(source),"-map","0:a:0","-vn","-af",filters,"-ar",str(sample_rate),
           "-ac",str(channels),"-c:a","pcm_s16le","-map_metadata","-1",str(tmp)]
    try:process(args);os.replace(tmp,destination)
    finally:tmp.unlink(missing_ok=True)
    return audio_duration(destination)


def render_gained_audio(source,destination,duration_us,gain_db,*,channels=1,sample_rate=32000,ffmpeg=""):
    """Create an exact-length draft-only WAV with a shared safety gain."""

    if type(duration_us) is not int or duration_us<=0:raise ValueError("音频目标时长无效")
    if isinstance(gain_db,bool) or not isinstance(gain_db,(int,float)) or not math.isfinite(gain_db):
        raise ValueError("音频增益无效")
    frames=max(1,math.ceil(duration_us*sample_rate/1_000_000))
    filters=(f"aresample={sample_rate},volume={float(gain_db):.8f}dB,"
             f"apad,atrim=end_sample={frames},asetpts=N/SR/TB")
    return _render_audio(source,destination,filters,channels=channels,
                         sample_rate=sample_rate,ffmpeg=ffmpeg)


def render_looped_bgm(source,destination,duration_us,*,gain_db=0.0,fade_out_us=2_000_000,
                      channels=2,sample_rate=32000,ffmpeg=""):
    """Loop BGM into one full-timeline WAV and bake only a tail fade."""

    if type(duration_us) is not int or duration_us<=0:raise ValueError("背景音乐目标时长无效")
    if type(fade_out_us) is not int or fade_out_us<0:raise ValueError("背景音乐淡出时长无效")
    if isinstance(gain_db,bool) or not isinstance(gain_db,(int,float)) or not math.isfinite(gain_db):
        raise ValueError("背景音乐增益无效")
    if audio_duration(source)<=0:raise ValueError("背景音乐时长无效")
    frames=max(1,math.ceil(duration_us*sample_rate/1_000_000))
    fade_frames=min(frames,math.ceil(fade_out_us*sample_rate/1_000_000))
    filters=(f"aresample={sample_rate},volume={float(gain_db):.8f}dB,"
             f"atrim=end_sample={frames},asetpts=N/SR/TB")
    if fade_frames:
        filters+=f",afade=t=out:ss={frames-fade_frames}:ns={fade_frames}"
    return _render_audio(source,destination,filters,channels=channels,
                         sample_rate=sample_rate,ffmpeg=ffmpeg,loop=True)
def media_file_digest(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def managed_copy(source,directory,kind="source",*,sha256=None):
    source, directory = Path(source), Path(directory)
    if not source.is_file():
        raise ValueError("素材文件不存在")
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / f".{uid()}.part"
    try:
        checksum = hashlib.sha256()
        with source.open("rb") as reader, tmp.open("xb") as writer:
            for block in iter(lambda: reader.read(1024 * 1024), b""):
                writer.write(block)
                checksum.update(block)
        fingerprint = checksum.hexdigest()
        if sha256 is not None and sha256 != fingerprint:
            raise ValueError("素材在复制时发生变化，请重新选择")
        if kind == "image":
            with Image.open(tmp) as image:
                image.verify()
        dest = directory / (fingerprint[:20] + source.suffix.lower())
        if not dest.exists():
            os.replace(tmp,dest)
        return str(dest)
    finally:
        tmp.unlink(missing_ok=True)
def save_image(data,destination):
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    with Image.open(io.BytesIO(data)) as im:
        im=ImageOps.exif_transpose(im).convert("RGB");size=im.size
        tmp=destination.with_suffix(".part");im.save(tmp,format="PNG");os.replace(tmp,destination)
    return size
def cropped_image(path,crop):
    im=ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    x,y,w,h=crop
    if min(x,y)<0 or min(w,h)<=0 or x+w>1.000001 or y+h>1.000001:raise ValueError("裁剪范围超出图片")
    return im.crop((round(x*im.width),round(y*im.height),round((x+w)*im.width),round((y+h)*im.height)))
def motion_values(shot):
    z0=z1=1.;x0=x1=shot.x;y0=y1=shot.y
    if shot.motion=="zoom_in":z1=1.10
    elif shot.motion=="zoom_out":z0=1.10
    elif shot.motion in ("pan_left","pan_right"):
        z0=z1=1.12;sign=1 if shot.motion=="pan_left" else -1
        x0+=sign*.04;x1-=sign*.04
    elif shot.motion in ("kenburns_up","kenburns_down"):
        z0=z1=1.12;sign=1 if shot.motion=="kenburns_up" else -1
        y0-=sign*.04;y1+=sign*.04
    return z0,z1,x0,x1,y0,y1
def compose_frame(shot,canvas,t=0.,project=None,shot_index=0):
    im=cropped_image(shot.image,shot.crop)
    w,h=canvas
    base=(max if shot.fit=="cover" else min)(w/im.width,h/im.height)
    z0,z1,x0,x1,y0,y1=motion_values(shot);z=z0+(z1-z0)*t
    alpha=1.0
    if not resolve_dynamics(shot,project,shot_index)['legacy']:
        values=preview_values(shot,project,shot_index,t)
        z=values['uniform_scale'];x0=x1=values['position_x'];y0=y1=values['position_y'];alpha=values['alpha']
    scale=base*shot.scale*z; nw,nh=max(1,round(im.width*scale)),max(1,round(im.height*scale))
    im=im.resize((nw,nh),Image.Resampling.LANCZOS)
    x=x0+(x1-x0)*t;y=y0+(y1-y0)*t
    frame=Image.new("RGB",(w,h),"#10131a")
    frame.paste(im,(round((w-nw)/2+x*w/2),round((h-nh)/2-y*h/2)))
    if alpha<1:frame=Image.blend(Image.new('RGB',(w,h),'black'),frame,max(0,alpha))
    return frame
def concat_audio(paths,destination,ffmpeg=""):
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    args=[executable("ffmpeg",ffmpeg),"-nostdin","-y"]
    for path in paths:args+=["-i",str(path)]
    inputs="".join(f"[{i}:a]" for i in range(len(paths)))
    args+=["-filter_complex",inputs+f"concat=n={len(paths)}:v=0:a=1[out]","-map","[out]","-ar","32000","-ac","1","-codec:a","libmp3lame","-b:a","128k"]
    tmp=destination.with_name(destination.stem+".part.mp3")
    try:process(args+[str(tmp)]);os.replace(tmp,destination)
    finally:tmp.unlink(missing_ok=True)
    return audio_duration(destination)
