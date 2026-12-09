"""Subtitle appearance shared by project defaults, previews and draft export."""
import copy,math,os,re
from pathlib import Path

SUBTITLE_FONT_OPTIONS=(
    ("剪映默认字体","default"),
    ("庞门正道粗书体（推荐）","庞门正道粗书体"),
    ("优设标题黑","优设标题黑"),
    ("庞门正道标题体","庞门正道标题体"),
    ("优设标题圆","优设标题圆"),
    ("俪金黑","俪金黑"),
    ("挥墨体","挥墨体"),
    ("后现代体","后现代体"),
    ("悠然体","悠然体"),
    ("新青年体","新青年体"),
    ("霞鹜文楷","霞鹜文楷"),
)
SUBTITLE_FONT_KEYS=frozenset(value for _name,value in SUBTITLE_FONT_OPTIONS)

LOCAL_FONT_PATTERNS = {
    "霞鹜文楷": ("LXGWWenKai*.ttf", "LXGWWenKai*.otf", "*WenKai*.ttf", "*霞鹜文楷*.ttf"),
}


def find_local_font_path(name: str) -> str:
    patterns = LOCAL_FONT_PATTERNS.get(str(name or "").strip())
    if not patterns:
        return ""
    roots = []
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        roots.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
    roots.append(Path(r"C:\Windows\Fonts"))
    for folder in roots:
        if not folder.is_dir():
            continue
        for pat in patterns:
            matches = sorted(folder.glob(pat))
            if matches and matches[0].is_file():
                return str(matches[0])
    return ""

# Measured from the reference video's original, readable Jianying draft_info.
# No font resource is specified there: Jianying's default font is used.
REFERENCE_STYLE={
    "subtitle_preset":"reference", "subtitle_size":12.0,
    "subtitle_y":-0.21510416666666668, "subtitle_color":"#FFDE00",
    "subtitle_font":"default", "subtitle_bold":False, "subtitle_border_width":0.0,
    "subtitle_background":True, "subtitle_background_color":"#000000",
    "subtitle_background_alpha":0.5, "subtitle_background_round":0.3,
    "subtitle_background_width":0.14, "subtitle_background_height":0.14,
    "subtitle_max_width":1.0,"subtitle_single_line":True,"subtitle_max_chars":9,
}
LEGACY_STYLE={**REFERENCE_STYLE,"subtitle_preset":"legacy","subtitle_size":7.0,
    "subtitle_y":-.78,"subtitle_color":"#FFFFFF","subtitle_border_width":18.0,
    "subtitle_background":False,"subtitle_max_width":.82,"subtitle_single_line":False}

def apply_subtitle_style(project,preset="reference"):
    if preset not in ("reference","legacy"):raise ValueError("未知字幕样式")
    for key,value in (REFERENCE_STYLE if preset=="reference" else LEGACY_STYLE).items():
        setattr(project,key,value)
    project.subtitle_layout_version=2 if preset=="reference" else 1

def validate_subtitle_style(project):
    for key in ("subtitle_color","subtitle_background_color"):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}",getattr(project,key)):
            raise ValueError("字幕和底板颜色需为 #FFFFFF 这样的格式")
    ranges={"subtitle_size":(2,20),"subtitle_y":(-.95,.95),"subtitle_border_width":(0,100),
        "subtitle_background_alpha":(0,1),"subtitle_background_round":(0,1),
        "subtitle_background_width":(0,1),"subtitle_background_height":(0,1),"subtitle_max_width":(.2,1)}
    for key,(lo,hi) in ranges.items():
        value=getattr(project,key)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not lo<=value<=hi:
            raise ValueError("字幕样式参数超出范围："+key)
    if project.subtitle_font not in SUBTITLE_FONT_KEYS:raise ValueError("请选择受支持的剪映字体")
    if not isinstance(project.subtitle_single_line,bool):raise ValueError("单行字幕开关无效")
    if type(project.subtitle_max_chars) is not int or not 4<=project.subtitle_max_chars<=12:
        raise ValueError("每屏字幕上限需为 4～12 个字符")

def caption_limit(project):
    """Leave room for native font variation and the plate, including custom sizes."""
    validate_subtitle_style(project)
    em=project.subtitle_size*6/1080
    padding=6*project.subtitle_background_width if project.subtitle_background else 0
    by_width=math.floor(min(.9,project.subtitle_max_width*.9)/em-padding)
    return max(1,min(project.subtitle_max_chars,by_width))

_BOUNDARY_STARTERS=frozenset("向把被在对从给跟同与和但而却又也若因所再才就将并让使由还可这那其")
_BOUNDARY_ENDERS=frozenset("的了着过吗呢吧啊呀哦后时中上下里外来去完掉住出到")
_COMMON_WORDS=frozenset({
    "一个","一些","一样","已经","不是","不要","不能","不会","可以","可能",
    "因为","所以","但是","如果","然后","而且","终于","愿意","发现","打开",
    "时候","自己","这个","那个","其中","我们","你们","他们","她们","人们",
    "中国","世界","故事","生活","画面","字幕","视频","声音","开始","结束",
})


_JIEBA_MOD=False


def _jieba_boundaries(value):
    global _JIEBA_MOD
    if _JIEBA_MOD is False:
        try:
            import logging
            import jieba
            jieba.setLogLevel(logging.WARNING)
            _JIEBA_MOD=jieba
        except Exception:
            _JIEBA_MOD=None
    if _JIEBA_MOD is None:
        return set()
    blocked=set()
    for word,start,end in _JIEBA_MOD.tokenize(value):
        if len(word.strip())>=2:
            blocked.update(range(start+1,end))
    return blocked


def _protected_boundaries(value,protected_terms):
    """Return character boundaries that must not split names, years or words."""
    blocked=_jieba_boundaries(value)
    terms=set(_COMMON_WORDS)
    terms.update(term for term in protected_terms if isinstance(term,str) and len(term)>1)
    terms.update(match.group(0) for match in re.finditer(r"(?<![A-Za-z0-9])(?:18|19|20)\d{2}年?(?!\d)",value))
    terms.update(match.group(0) for match in re.finditer(r"[A-Za-z]+(?:[ ._-][A-Za-z0-9]+)*|\d+(?:\.\d+)?(?:万|亿|年|岁|%|％)?",value))
    for term in terms:
        start=0
        while term and (found:=value.find(term,start))>=0:
            blocked.update(range(found+1,found+len(term)))
            start=found+len(term)
    return blocked


def _split_clause(value,limit,protected_terms):
    """Split spoken phrases naturally (4-8 chars preferred) without cutting words."""
    if len(value)<=limit:return [value] if value else []
    min_chunk=min(4,limit);result=[]
    while len(value)>limit:
        high=min(limit,len(value)-1)
        low=min_chunk if min_chunk<=high else 1
        target=round(len(value)/2) if len(value)<=limit*2 else min(limit,max(min_chunk,round(limit*0.72)))
        blocked=_protected_boundaries(value,protected_terms)
        candidates=range(low,high+1)
        if all(c in blocked for c in candidates):
            candidates=range(1,high+1)
        def score(cut):
            value_score=abs(cut-target)*1.5
            if cut<min_chunk:value_score+=50+(min_chunk-cut)*10
            if cut in blocked:value_score+=100
            if value[cut-1].isspace() or value[cut].isspace():value_score-=12
            if value[cut] in _BOUNDARY_STARTERS:value_score-=10
            if value[cut-1] in _BOUNDARY_ENDERS:value_score-=8
            tail=len(value)-cut
            if 0<tail<min_chunk:value_score+=50+(min_chunk-tail)*10
            return value_score,abs(cut-target),cut
        cut=min(candidates,key=score)
        result.append(value[:cut].strip());value=value[cut:].strip()
    if value:result.append(value)
    result=[part for part in result if part]
    if len(result)>=2 and len(result[-1].replace(" ",""))<=3:
        prev,last=result[-2],result[-1]
        sep=" " if (prev[-1].isascii() and prev[-1].isalnum() and last[0].isascii() and last[0].isalnum()) else ""
        combined=prev+sep+last
        if len(combined)<=limit:
            result[-2:]=[combined]
    return result


def split_caption_text(text,limit,protected_terms=()):
    # Punctuation marks the same kind of short spoken phrases observed in the
    # reference. Keep decimal points, English word spaces and all spoken text.
    # Merge adjacent ultra-short clauses (<=3 chars) back when they fit in limit.
    out=[]
    for line in re.split(r"[\r\n]+",text):
        raw_clauses=re.split(r"[，。！？；、!?;]+|(?<!\d)[,.]|[,.](?!\d)",line)
        clauses=[re.sub(r"\s+"," ",c).strip() for c in raw_clauses if c and c.strip()]
        merged_clauses=[]
        for clause in clauses:
            if merged_clauses:
                prev=merged_clauses[-1]
                if len(prev.replace(" ",""))<=3 or len(clause.replace(" ",""))<=3:
                    sep=" " if (prev[-1].isascii() and prev[-1].isalnum() and clause[0].isascii() and clause[0].isalnum()) else ""
                    combined=prev+sep+clause
                    if len(combined)<=limit:
                        merged_clauses[-1]=combined
                        continue
            merged_clauses.append(clause)
        for clause in merged_clauses:
            out.extend(_split_clause(clause,limit,protected_terms))
    return out

def layout_subtitles(project,cues):
    """Shared preview/editor/export layout. Never mutate provider or audio history.

    Old sentence-only timestamps cannot supply exact word boundaries. Splits
    retain each original cue's outer boundaries and distribute its duration by
    character count; provenance explicitly labels these *estimated* boundaries.
    Already-short/manual cues retain their timing, including pauses between cues.
    """
    validate_subtitle_style(project)
    if not project.subtitle_single_line:return copy.deepcopy(cues)
    result=[];limit=caption_limit(project)
    protected=[]
    for field in ("person_name","book_name"):
        raw_val=str(getattr(project,field,"") or "")
        protected.extend(part for part in re.split(r"[、，,和与及《》\s]+",raw_val) if len(part)>1)
    for source in cues:
        parts=split_caption_text(source["text"],limit,protected)
        if not parts:
            # A punctuation-only manual cue must not silently disappear.
            parts=[re.sub(r"\s+"," ",source["text"]).strip()]
            if len(parts[0])>limit:parts=[parts[0][i:i+limit] for i in range(0,len(parts[0]),limit)]
        start,end=source["start_us"],source["end_us"]
        total=sum(max(1,len(t.replace(" ",""))) for t in parts);used=0
        for index,text in enumerate(parts):
            cue=copy.deepcopy(source)
            cue["text"]=text;cue["start_us"]=start+round((end-start)*used/total)
            used+=max(1,len(text.replace(" ","")))
            cue["end_us"]=end if index==len(parts)-1 else start+round((end-start)*used/total)
            if len(parts)>1:
                cue.update(id=f"{source.get('id','caption')}-part{index+1}",provenance="estimated_split",
                    source_start_us=start,source_end_us=end,source_provenance=source.get("provenance","manual"))
            result.append(cue)
    return result

def overlay_subtitle(frame,project,text):
    """Local approximation; the editable draft uses native Jianying parameters."""
    from PIL import Image,ImageDraw,ImageFont
    validate_subtitle_style(project)
    if not text:return frame.copy()
    width,height=frame.size;size=max(8,round(project.subtitle_size*6*width/1080))
    font=None
    for name in ("C:/Windows/Fonts/simhei.ttf","C:/Windows/Fonts/msyh.ttc"):
        try:font=ImageFont.truetype(name,size);break
        except OSError:pass
    if font is None:font=ImageFont.load_default(size=size)
    layer=Image.new("RGBA",frame.size);draw=ImageDraw.Draw(layer)
    pad_x=round(size*project.subtitle_background_width*3) if project.subtitle_background else 0
    pad_y=round(size*project.subtitle_background_height*3) if project.subtitle_background else 0
    max_width=min(width-2*pad_x-16,width*project.subtitle_max_width)
    lines=[]
    if project.subtitle_single_line:
        # Callers select one laid-out cue. Fitting is a final preview safeguard,
        # not a substitute for splitting long sentences in the shared layout.
        text=re.sub(r"\s+"," ",text).strip()
        while draw.textlength(text,font=font)>max_width and size>2:
            size-=1;font=font.font_variant(size=size) if hasattr(font,"font_variant") else font
        lines=[text]
    for paragraph in ([] if project.subtitle_single_line else text.splitlines()):
        current=""
        for char in paragraph:
            if current and draw.textlength(current+char,font=font)>max_width:
                lines.append(current);current=""
            current+=char
        if current:lines.append(current)
    if not lines:return frame.copy()
    value="\n".join(lines);spacing=max(1,round(size*.16))
    outline=round(size*.09*project.subtitle_border_width/18)
    box=draw.multiline_textbbox((0,0),value,font=font,spacing=spacing,align="center",stroke_width=outline)
    text_w,text_h=box[2]-box[0],box[3]-box[1]
    cx,cy=width/2,(1-project.subtitle_y)*height/2
    x,y=cx-text_w/2,cy-text_h/2
    if project.subtitle_background:
        color=tuple(int(project.subtitle_background_color[i:i+2],16) for i in (1,3,5))
        draw.rounded_rectangle((x-pad_x,y-pad_y,x+text_w+pad_x,y+text_h+pad_y),
            radius=round((text_h+2*pad_y)*project.subtitle_background_round/2),
            fill=(*color,round(project.subtitle_background_alpha*255)))
    # Composite the plate before opaque text, so its alpha affects only the plate.
    result=Image.alpha_composite(frame.convert("RGBA"),layer)
    ink=ImageDraw.Draw(result)
    ink.multiline_text((x-box[0],y-box[1]),value,font=font,spacing=spacing,align="center",
        fill=project.subtitle_color,stroke_width=outline,stroke_fill="black")
    if project.subtitle_bold:
        ink.multiline_text((x-box[0]+max(1,size//35),y-box[1]),value,font=font,spacing=spacing,
            align="center",fill=project.subtitle_color)
    return result.convert("RGB")
