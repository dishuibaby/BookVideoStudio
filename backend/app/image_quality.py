"""Conservative content checks: a decodable file can still be a blank result."""
import math
from functools import lru_cache
from pathlib import Path
from PIL import Image,ImageOps,ImageStat

class BlankImageError(ValueError):
    # A blank result is terminal for this one image, not evidence that later
    # shots or narration will fail. Keep the rest of the batch moving.
    stop_batch=False
    skippable_image=True
    failure_kind="blank_image"

@lru_cache(maxsize=512)
def _issue(path,size,mtime,ctime,inode):
    with Image.open(path) as source:
        # App-created fallback frames are deliberately flat; unmarked blank
        # provider output must still fail quality checks.
        if source.info.get("hu_buddy_placeholder") in ("black", "emergency"):return ''
        im=ImageOps.exif_transpose(source).convert('RGB')
        im.thumbnail((256,256))
        # Measure spatial variation per channel: a flat blue image can have a
        # large combined RGB standard deviation despite containing no scene.
        if max(ImageStat.Stat(im).stddev)<2.5:
            return '图片近乎纯色，疑似空白出图；请检查并重画本镜'
    return ''

def image_quality_issue(path):
    p=Path(path);stat=p.stat()
    return _issue(str(p.resolve()),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns,stat.st_ino)

def require_picture(path):
    issue=image_quality_issue(path)
    if issue:raise BlankImageError(issue+'。原始文件已保留，未自动重复生图')

def usable_picture(path):
    if not path:return False
    try:return not image_quality_issue(path)
    except (OSError,ValueError):return False


@lru_cache(maxsize=512)
def _dimensions(path,size,mtime):
    with Image.open(path) as source:
        return ImageOps.exif_transpose(source).size


def image_dimensions(path):
    """Read orientation-corrected raster dimensions with replacement-safe caching."""

    p=Path(path);stat=p.stat()
    return _dimensions(str(p.resolve()),stat.st_size,stat.st_mtime_ns)


def image_upscale_report(path,target_width,target_height,*,crop=(0,0,1,1),fit="cover",scale=1.0):
    """Describe whether a source raster must be enlarged for the project canvas.

    This deliberately remains separate from :func:`image_quality_issue`: a
    lower-resolution but valid image is usable and must not trigger another
    paid generation request.
    """

    if any(isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value)
           for value in (target_width,target_height,scale,*crop)):
        raise ValueError("图片清晰度参数无效")
    if target_width<=0 or target_height<=0 or scale<=0:
        raise ValueError("图片清晰度参数必须为正数")
    x,y,w,h=(float(value) for value in crop)
    if min(x,y)<0 or min(w,h)<=0 or x+w>1.000001 or y+h>1.000001:
        raise ValueError("裁剪范围超出图片")
    if fit not in ("cover","contain"):
        raise ValueError("图片适配方式无效")
    source_width,source_height=image_dimensions(path)
    cropped_width=max(1,round(source_width*(x+w))-round(source_width*x))
    cropped_height=max(1,round(source_height*(y+h))-round(source_height*y))
    ratio=(max if fit=="cover" else min)(
        float(target_width)/cropped_width,float(target_height)/cropped_height
    )*float(scale)
    will_upscale=ratio>1.000001
    message=""
    if will_upscale:
        message=(f"图片为 {source_width}×{source_height}，导入 "
                 f"{int(target_width)}×{int(target_height)} 草稿时将被放大约 {ratio:.2f} 倍")
    return {
        "source_width":source_width,"source_height":source_height,
        "cropped_width":cropped_width,"cropped_height":cropped_height,
        "target_width":int(target_width),"target_height":int(target_height),
        "scale":round(ratio,4),"will_upscale":will_upscale,"message":message,
    }


def image_upscale_warning(path,target_width,target_height,*,crop=(0,0,1,1),fit="cover",scale=1.0):
    """Return a non-fatal Chinese warning, or an empty string when native size suffices."""

    return image_upscale_report(path,target_width,target_height,crop=crop,fit=fit,scale=scale)["message"]
