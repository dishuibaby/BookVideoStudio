# 图书二创工作台 V2 阶段改版总结

## 1. 核心目标与业务对齐
本次迭代围绕「原版《短视频文案二创 Skill》1:1 严格对齐」「小白零门槛流畅操作」与「二创到视频制作全链路无缝衔接」三项核心原则推进，消除手工搬运与模型误判阻塞。

## 2. 主要改动清单

### 2.1 二创引擎 1:1 对齐 Skill 与质量提升
- **原版 Skill 规则直载**：将 `ai-book-video-script-recreator` 规范文件（核心准则、二创方法论、听觉节奏与去 AI 味、合规边界、质量门槛）直接纳入 [backend/skills/book_recreation/source_skill/](file:///d:/Projects/AI图书带货工作台/backend/skills/book_recreation/source_skill) 并由 [studio_book_recreation.py](file:///d:/Projects/AI图书带货工作台/backend/studio_book_recreation.py) 加载。
- **消除干瘪电报体与提示词泄露**：
  - 严禁正文中出现免责声明、化名/演绎声明或「稿里/原稿/不往外添」等后台说明，相关信息统一归入发布备注 `questions`。
  - 年份与日常数量保留阿拉伯数字，要求自然口语转折与情绪承接；平衡修饰语规则，仅禁用空洞装饰性状语补语。
- **纯内容（不带货）模式**：新增 `content_goal = pure_content` 开关，明确非带货视频不纠结书名、作者、商品证据与购买入口。
- **流程缓存与防重复计费**：原稿未变化时自动复用 `source_review`、`analyze`、`outline` 阶段结果，避免重复调用大模型。

### 2.2 合规体检、微调队列与交互体验
- **待修改队列与定点局部修订**：合规与节奏体检发现的问题支持勾选/输入自定义答复并加入待修改队列，点击批量修改后以 `previous_draft` 为基准定点修订，出错时保留队列不丢失。
- **自动滚动与批量操作**：处理或切换核实项时自动滚动锚点定位，支持批量确认与快捷微调按钮（`仅重写正文`、`仅复查体检`、`重查原稿`）。
- **默认选中最近版本 & 解耦模型切换**：文案库自动选中最后操作版本；切换大模型不再误触发「资料已更新」强制重跑提示。

### 2.3 封面标题独立重生成与全链路同步
- **专题大标风格升级**：调整 `WRITE_DRAFT` 与 `REGENERATE_COVER_TITLES` 提示词，封面主标题定位为 4–10 字短小精悍的「专题大标 / 纪录片片名 / 盘点榜单」风格（如「北大荒的燕子」「知青一家两地」「中国十大……」），副标题承接具体冲突与悬念。
- **独立重生成与封面提取（统一采用二创检查模型）**：
  - 新增 `POST /api/projects/{pid}/copy/regenerate-cover-titles`（[server.py](file:///d:/Projects/AI图书带货工作台/backend/server.py)），与封面副标题/画面提取（`POST /api/projects/{pid}/cover/extract`）统一使用 `recreation_review`（二创·检查与复查 LLM，如 DeepSeek 等中低价模型）执行，节省高价写稿模型额度；重生成后同步更新任务缓存与 `LATEST_REPORT` 持久化数据。
  - [BookRecreationPanel.jsx](file:///d:/Projects/AI图书带货工作台/frontend/src/components/BookRecreationPanel.jsx) 封面卡片头部优化为单行不换行按钮布局：高辨识度靛蓝主按钮 **「换一批」** 与浅灰次按钮 **「复制」**。
- **确认/采用稿件自动同步项目主标题与封面图主副标题**：
  - 新增共享函数 `apply_cover_titles_to_project`（[studio_copy_library.py](file:///d:/Projects/AI图书带货工作台/backend/studio_copy_library.py)），在二创「采用到工作稿」（`/copy/apply`）、同步关联视频项目（`/copy-library/adopt`）及视频制作「确认文案」（`/copy/confirm`）时，自动将封面主副标题同步写入 `project.hook_title`、`project.cover_title`、`project.intake_info` 与 `studio_cover_draft:{pid}`。
  - 修复 [UiKit.jsx](file:///d:/Projects/AI图书带货工作台/frontend/src/components/UiKit.jsx) 中 `CoverModal` 重开时未重置状态的问题，打开封面图弹窗即可直接展示最新主副标题。

### 2.4 一键采用直达视频制作与操作审计日志
- 采用二创定稿后自动同步到关联视频项目并跳转至视频制作页（`StudioPage`）；支持确认强行采用（`force_adopt`）与 `data/logs/operations.log` 轮转审计日志。

## 3. 涉及主要文件
- `backend/studio_book_recreation.py`
- `backend/studio_copy_library.py`
- `backend/routers/copy_library.py`
- `backend/server.py`
- `frontend/src/components/BookRecreationPanel.jsx`
- `frontend/src/pages/CopyLibraryPage.jsx`
- `frontend/src/components/UiKit.jsx`
