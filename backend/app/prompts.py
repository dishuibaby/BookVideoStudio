import copy,json,re
from .core import resource,digest
from .image_prompt_safety import UPSTREAM_NO_READABLE_TEXT_GUIDANCE
CATEGORIES={"general":("通用口播",12,11),"person":("人物故事",9,8),"health":("健康科普",6,5),"culture":("国学文化",16,15),"commerce":("商品口播",19,18),"folk":("民间故事",22,21),"inspiration":("励志情感",25,24),"picturebook":("绘本故事",28,27),"emotion_books":("情绪管理",38,24)}
LEGACY_CATEGORIES={"food":("美食探店V2（历史项目）",12,11)}

def category_entry(category):
    return CATEGORIES.get(category) or LEGACY_CATEGORIES.get(category) or CATEGORIES["general"]

def category_name(category):return category_entry(category)[0]
class PromptLibrary:
    def __init__(self, store=None):
        self.store=store
        self.builtin_data=json.loads(resource("prompts.json").read_text(encoding="utf-8"))
        self.data=copy.deepcopy(self.builtin_data)
        self.styles=json.loads(resource("styles.json").read_text(encoding="utf-8"))["styles"]
        self.sync_overrides()
    def sync_overrides(self):
        self.data=copy.deepcopy(self.builtin_data)
        if not self.store:return
        overrides=self.store.setting("prompt_overrides",{})
        if isinstance(overrides,dict):
            for key,entry in overrides.items():
                if isinstance(entry,dict):
                    merged=copy.deepcopy(self.data.get(str(key),{}))
                    merged.update(entry)
                    self.data[str(key)]=merged
    def get(self,pid,**variables):
        self.sync_overrides()
        item=self.data[str(pid)]
        text=item["raw_text"]
        for key,value in variables.items():text=text.replace("{{"+key+"}}",str(value))
        if re.search(r"\$\{|\{\{[A-Z_]+\}\}",text):
            raise ValueError("提示词含未绑定变量，已阻止发送")
        return text
    def role(self,category,role):
        entry=category_entry(category);text=self.get(entry[1 if role=="rewrite" else 2])
        if role=="image":text += "\n\n"+UPSTREAM_NO_READABLE_TEXT_GUIDANCE
        return text
    def style(self,sid,custom=None):
        sid=str(sid or "").strip()
        if not sid or sid=="none":return {"id":"none","name":"不添加画风","prefix":"","suffix":"","negativePrompt":"","allowColor":True}
        styles=(custom or [])+self.styles
        for style in styles:
            if style["id"]==sid:return copy.deepcopy(style)
        for style in styles:
            if style.get("name")==sid:return copy.deepcopy(style)
        raise ValueError("画风不存在")
    def compose(self,description,style):
        return "\n".join(v for v in [style.get("prefix",""),description,style.get("suffix","")] if v)
