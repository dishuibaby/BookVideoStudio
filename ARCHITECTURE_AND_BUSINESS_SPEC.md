# BingVBox 2.0（AI 图书带货工作台）架构、业务逻辑与 UI 规范文档

> 逐项确认后的实施与验证见 [agy 修复交接](docs/studio-confirmed-workflow-handoff.md)。本机 EXE 保持工作台启动入口，新增应用身份健康检查。项目 API 先建立本机会话，任务及候选产物记录保存在新版独立数据目录下。

> 2026-11-27 最新系统复核见 [修复报告](docs/studio-systematic-review.md) 和 [回归矩阵](docs/studio-systematic-test-plan.md)。无音频字幕匹配以既有镜头时轴为准；导出 none 模式忽略旧 BGM 引用但保留项目设置；对齐新旧入口共同校验真实录音边界。当前仍有开放问题，规格描述不等于全部验收通过。

> **文档用途**：供 Codex 及开发者对本项目进行全量代码审计、业务逻辑核验与 Debug 排查。  
> **工作区路径**：`d:\Projects\AI图书带货工作台\`  
> **原版参考软件路径**：`C:\Users\m1368\Documents\deepseek-harness\default-workspace\bingvbox-src\`  
> **新版独立数据目录**：`%USERPROFILE%\Documents\BingVBox Studio\data\`（SQLite `state.sqlite3` + 项目素材）。旧版仍使用其原有目录。通过首页「导入项目副本」读取旧项目的 `project.json` 和同目录素材。

---

## 一、整体技术架构与运行链路

### 1.1 技术栈
- **前端**：React 18 + Vite 5 + Tailwind CSS 3 + Lucide Icons（`frontend/`），生产构建产物输出到 `frontend/dist/`，由 FastAPI 直接作为 SPA 静态托管。
- **后端**：Python 3.13 + FastAPI + Uvicorn（`backend/server.py`、`backend/core_bridge.py`、`backend/start_backend.py`），默认监听 `http://127.0.0.1:8765`。
- **内核复用法**：`backend/core_bridge.py` 从本机原版源码和依赖环境加载核心组件。新版使用独立 Store；显式导入会更换项目身份并复制当前素材和可用历史。旧版安装、配置及导出历史需各自管理。
- **本地 GPU 语音识别**：Docker 容器 `bingvbox-whisper`（`fedirz/faster-whisper-server:latest-cuda`，RTX 3060 12GB CUDA，`http://127.0.0.1:8000`，默认模型 `Systran/faster-whisper-large-v3`）。
- **桌面外壳与一键包**：
  - Tauri v2 工程位于 `src-tauri/`（`Cargo.toml`、`tauri.conf.json`、`src/main.rs`）。
  - 单文件启动器 `BingVBoxStudio.exe`（由 `launcher_studio.py` 通过 PyInstaller 打包）：静默拉起 FastAPI 后端并等待 `/api/health` 就绪后，以 `1180×780` Edge App Mode 打开 `http://127.0.0.1:8765`。

### 1.2 目录结构
```text
d:\Projects\AI图书带货工作台\
├── backend/
│   ├── core_bridge.py        # 桥接原版 bingvbox-src 内核、Store 单例、Profile 清洗与 TaskManager 异步任务池
│   ├── server.py             # FastAPI 全量 REST API + 异步任务调度 + 前端 dist/ 静态托管
│   └── start_backend.py      # Uvicorn 启动入口（127.0.0.1:8765）
├── frontend/
│   ├── src/
│   │   ├── App.jsx           # 全局状态、ErrorBoundary、左侧紧凑导航、模型按能力智能过滤
│   │   ├── api.js            # fetch 封装、mediaUrl、pollTask 异步任务轮询器
│   │   ├── index.css         # Tailwind 主题变量与按钮/卡片原子类（配色组合二）
│   │   ├── components/
│   │   │   └── UiKit.jsx     # SegGroup、ProgressBanner、Toast、CoverModal、HistoryGalleryModal、AlignConfirmModal
│   │   └── pages/
│   │       ├── HomePage.jsx          # 项目列表、进度条、搜索、新建/打开/删除
│   │       ├── StudioPage.jsx        # 5 步核心工作台（创建/文案/分镜生图/配音/剪辑）
│   │       ├── SubtitleToolPage.jsx  # 独立音频转字幕（本地 GPU Whisper + 本地/LLM 双校准 + 匹配项目）
│   │       ├── SettingsPage.jsx      # 5 标签系统设置（模型/供应商/剪映配置/评论区引导/本地路径与密钥）
│   │       └── ExtraPages.jsx        # 独立生图、独立配音、内置提示词与画风库、运行任务与近期记录
│   └── dist/                 # Vite 生产构建输出
├── src-tauri/                # Tauri v2 桌面壳源码
├── tests/
│   └── test_api_alignment.py # 52 项前后端接口对齐自动化回归测试
├── launcher_studio.py        # 一键启动器源码
└── BingVBoxStudio.exe        # 一键启动可执行文件
```

---

## 二、原版参考软件（`bingvbox-src`）核心业务逻辑与约束

新版工作台必须严格保留并兼容原版软件的以下核心规则，**禁止私自篡改或发明不兼容配置**：

### 2.1 数据存储与密钥安全（`app/core.py`）
- **项目与配置存储**：新版 SQLite 使用独立的数据目录 `state.sqlite3`。测试可通过进程环境变量 `BINGVBOX_STUDIO_DATA_DIR` 指向独立样本目录。
  - `projects(id, title, updated, data)`：`data` 为 `Project` dataclass 的 JSON 序列化。
  - `settings(key, value)`：存储 `profiles`、`active_llm`、`active_image`、`active_tts`、`draft_root`、`whisper_url`、`whisper_model`、`prompt_overrides`、`custom_styles`、`comment_guide_templates`、`jianying_presets`、`deleted_profile_ids`、`cloned_voices`。
  - `attempts(id, kind, scope, status, provider, created, updated, data)`：API 调用记录表（新版 `/api/records` 默认只展示最近 3 天，可切 7 天）。
- **密钥隔离**：所有 API Key（LLM/Image/TTS、哼哼猫 Key、豆包 ASR Key）存储在 Windows Credential Manager / `Secrets`，**严禁**在接口响应或前端状态中返回明文 Key，仅返回 `has_key` / `has_hhm_key` / `has_doubao_key` 布尔值。
- **密钥读取与导入**：新版凭证使用独立的 `BingVBoxStudio` 服务名。普通设置读取和采集流程只读取该槽；本机密钥导入由设置页的专门按钮触发，接口仅返回布尔状态。

### 2.2 内置提示词、赛道与视觉画风（`app/prompts.py`）
- **9 大内置业务赛道（`CATEGORIES`）**：
  - `general`（通用口播，改写#12 / 绘图#11）
  - `person`（人物故事，改写#9 / 绘图#8）
  - `health`（健康科普，改写#6 / 绘图#5）
  - `culture`（国学文化，改写#16 / 绘图#15）
  - `commerce`（商品口播，改写#19 / 绘图#18）
  - `folk`（民间故事，改写#22 / 绘图#21）
  - `inspiration`（励志情感，改写#25 / 绘图#24）
  - `picturebook`（绘本故事，改写#28 / 绘图#27）
  - `emotion_books`（情绪管理，改写#38 / 绘图#24）
- **19 条内置系统提示词**：存储于原版 `prompts.json`，核心正文为 `raw_text` 字段；用户修改写入 `settings.prompt_overrides`。
- **11 种内置视觉画风**：存储于原版 `styles.json`，字段包含 `id`、`name`、`tag`、`shortName`、`prefix`、`suffix`、`negativePrompt`、`description`。
  - **关键约束**：`Project.style_id` 必须存储画风 `id`（如 `realistic`、`black-white`），不能存中文名（后端 `_resolve_style_id` 已做中文名自动兜底映射）。
  - **关键约束（封面 vs 分镜）**：分镜生图调用 `prompts.compose(shot.prompt, style)` 并携带 `style.negativePrompt`（内含「禁止文字、标题文字、海报文字」）；**封面生图严禁携带 `style.negativePrompt` 的禁字词**，只能取 `style.prefix` 作为画面质感参考，否则图像模型会把封面主副标题全部抹掉！

### 2.3 剪映草稿导出与原版字幕/动态/配乐配置（`app/draft.py`, `app/subtitle_style.py`）
- **5 款原版内置字体（`SUBTITLE_FONT_OPTIONS`，禁止私自编造字体）**：
  1. `default`（剪映默认字体）
  2. `庞门正道粗书体`（推荐）
  3. `优设标题黑`
  4. `庞门正道标题体`
  5. `优设标题圆`
- **2 套原版字幕样式基线**：
  - `REFERENCE_STYLE`（原版推荐）：`subtitle_preset='reference'`、`subtitle_size=12.0`、`subtitle_y=-0.215`、`subtitle_color='#FFDE00'`、`subtitle_border_width=0.0`、`subtitle_background=True`（黑底 50% 透明）、`subtitle_single_line=True`、`subtitle_max_chars=9`。
  - `LEGACY_STYLE`（原版经典）：`subtitle_preset='legacy'`、`subtitle_size=7.0`、`subtitle_y=-0.78`、`subtitle_color='#FFFFFF'`、`subtitle_border_width=18.0`、`subtitle_background=False`、`subtitle_single_line=False`。
- **原版画面动态（`dynamics_template`）**：`{"animation": ["缩放"], "motion": [], "strength": 1.0}`，可选动效为 `缩放 / 放大 / 缩小 / 左移 / 右移 / 上移 / 下移 / 无`。
- **原版背景音乐（`bgm_mode`）**：`auto_reference`（自动参考配乐，默认音量 `3.0%`，淡入淡出 `2.0s`）或 `none`（不加音乐）。
- **原版配音音色（`app/hanghai_voices.py` + 内置音色）**：
  - `立群`（`moss_audio_6b1797c8-2329-11f1-8c29-36c83b29da67`）
  - `guoli`（`voice_1a8a7fb6-e110-4130-9688-96827a7c13e0`）
  - `male-qn-qingse` / `male-qn-jingying` / `female-yujie` / `female-shaonv` / `zh_female_vv_uranus_bigtts` + 用户克隆音色（`cloned_voices`）。
- **导出前置校验（`validate_project`）**：导出剪映草稿前要求所有分镜均已具备图片、音频与字幕。

---

## 三、新版工作台 5 步完整业务流程

### 第 1 步：创建（视频号抓取 + 封面标题识别 + 语音转写 + 引导文案）
1. **视频号链接抓取与语音转写（`POST /api/projects/{pid}/intake`）**：
   - 支持 **一键执行（`step="all"`）** 与 **单步独立执行**：
     - `step="fetch"`：仅调用哼哼猫解析视频元数据（标题、简介、标签、直链、封面图），**若 `proj.intake_info` 已存在同链接缓存且 `force_fetch=false`，直接复用缓存不重调接口**；若存在 `cover_url`，下载封面图并调用视觉 LLM 识别 `cover_main_title` 与 `cover_sub_title`。
     - `step="asr"`：支持两种语音转写引擎：
       - `local_whisper`（默认推荐）：下载音轨缓存到 `source/source_media.mp4` → 调用本机 GPU `faster-whisper-large-v3` 秒级转写。
       - `doubao`：调用豆包 V3 云端 ASR 接口。
     - `step="calibrate"`：结合视频标题、封面主副标题、简介、标签，调用 LLM **仅修正同音错别字、专有名词与标点**（严禁改写或删减原意）。
   - 自动分类：`classify_video_category()` 返回建议赛道。项目已选赛道保留。已有文案或分镜时，新转写作为候选，确认后应用到原文，已有工作稿保留。
2. **评论区引导文案（纯本地规则，无需 AI）**：
   - 默认提供 3 个常用样式一键按钮 + 下拉框选择全部 8 套预置模板（含带书名/不带书名，保留 `\n` 多行换行）。
   - 支持动态变量：`{book_name}`、`{book_name_dot}`（字间加 `·` 防屏蔽）、`{book_name_dash}`（字间加 `-`）、`{title}`、`{person_name}`。
3. **画面与配音设置**：
   - 画布方向（竖屏/横屏）、比例（`9:16` / `3:4` / `16:9` / `4:3`）、清晰度（`1K` / `2K`）、视觉画风（11 种）、**LLM 文本模型**、生图模型、配音模型、原项目配音音色、语速。

### 第 2 步：文案（左右 1:1 满高对照 + 二创改写）
- 9 大原版赛道切换，左右双栏满视口高度（`h-[calc(100vh-275px)]`）：左侧原始文案、右侧二创工作稿。
- 动作：`沿用原文到右侧`、`AI 检查`（`role="review"`，提示词 #37）、`AI 改写`（`role="rewrite"`，对应赛道改写提示词）、`复制二创文案并进入分镜 →`、`下一步：分镜生图 →`。

### 第 3 步：分镜生图（左文右图等高 + 批量/单镜生图 + 封面直出）
- **拆分分镜**（`POST /api/projects/{pid}/shots/split`）：支持 AI 拆分和按段落的省图预算。已有分镜时，任务先返回候选，通过 `POST .../shots/apply-split` 确认；提交时核对项目版本。
- **提示词生成**（批量 `POST .../shots/prompts` 或单镜 `POST .../shots/{id}/prompt`）：严格遵循原版 `prompts.role(proj.category, "image")` + `IMAGE_OUTPUT_CONTRACT`。
- **生图**（`③ 生首镜图`、`批量生图 (2并发)`、单镜 `生成本镜图`、`替换图`、`历史图片画廊`）：调用 `get_image_profile(proj)` + `prompts.compose(shot.prompt, style)`。
- **封面图直出**（`CoverModal` → `cover/suggest` + `cover/generate`）：
  - 打开弹窗自动带入封面识别出的 `cover_main_title` / `cover_sub_title`。
  - 6 种排版风格（撕纸书卷 / 立体金字 / 史诗冲击 / 人物纪实 / 山河红签 / 随项目画风）。
  - 点击「② 直接生成封面图」时，即使未填 `visual_prompt`，后端也自动根据排版风格 + 主副标题 + 分集标签拼装封面提示词并直出含中文字体的成品封面（**不注入分镜画风的禁字负向词**）。

### 第 4 步：配音（整段录音对齐校准 + AI 批量/单镜配音）
- **上传整段录音 / 转字幕并匹配**（`POST /api/projects/{pid}/audio/align-upload` → `AlignConfirmModal` → `POST .../audio/apply-alignment`）：
  - 弹窗选择校准方式：`本地校准` / `AI 大模型校准`（可选 LLM 模型） / `不校准`。
  - 本地 GPU Whisper 识别词级时间戳 → `build_ruled_cues` 规则断句 → 校准 → `plan_shot_alignment` 单调对齐各分镜 → `_enrich_alignment_plan` 补充前端字段（`start`, `end`, `duration`, `subtitle_text`, `shot_index`, `cues`）。
  - 用户在 `AlignConfirmModal` 核对每镜起止秒数与字幕后，点击一键切分音轨并写入全部分镜音频与精准字幕。
- **AI 配音**（批量/单镜）：调用 `get_tts_profile(proj)` 合成音频，若 TTS 未返回字幕则自动按 `split_caption_text` 均分生成字幕条。
- **试听控制**：点击「试听」播放音频并切换为「暂停」，再点即暂停；未配音镜头清晰显示 `未配音（占位 4.0s）`。

### 第 5 步：剪辑（左侧分类小卡片平铺 + 右侧实时预览 + 剪映导出）
- 左侧平铺 6 张紧凑卡片（无需点击页签切换）：
  1. **剪映预设方案**（一键套用后台「设置 → 剪映配置」中保存的预设）
  2. **画面动态（原版配置）**
  3. **字幕样式（原版配置：5 款原版字体、字号、颜色、描边、位置、黑底、单行）**
  4. **顶部标题、人物名称与免责声明**（支持多行长标题、人物名称开关与文本、免责声明开关与多行文本）
  5. **背景音乐（原版配置）**
  6. **一键生成剪映草稿**
- 右侧超大实时画面与字幕预览：调用 `POST /api/projects/{pid}/preview-frame` 实时叠加当前字幕参数并渲染 PNG。

---

## 四、异步任务与前后端对齐契约（Debug 关键规范）

### 4.1 异步任务协议（`TaskManager` + `pollTask`）
所有耗时操作（抓取、转写、改写、分镜、提示词、生图、配音、对齐、封面、导出）均返回 `{"task_id": "..."}`：
- 前端**必须**调用 `await pollTask(res.task_id, onProgress)` 轮询 `GET /api/tasks/{tid}`，直到 `status` 为 `succeeded` / `failed` / `cancelled`。
- 任务终态结构：`{ id, type, status, stage, percent, progress, message, result, error }`。

### 4.2 双向字段别名映射（`backend/server.py`）
- **供应商能力**：后端 Store 存 `tts`，返回前端统一映射为 `audio`；接收前端 `audio` 自动存为 `tts`（`sanitize_profile_for_client` + `_normalize_profile_kinds`）。
- **多能力供应商模型过滤**（`App.jsx`）：若一个供应商同时勾选 `llm` + `image`，前端 `imageModels` 自动过滤掉纯文本 LLM 模型，避免独立生图页出现文本模型。
- **Project 字段别名**（`PROJECT_ALIAS_PAIRS`）：`name ↔ title`、`video_url ↔ source_url`、`source_text ↔ original_text`、`draft_text ↔ working_text`、`aspect_ratio ↔ ratio`、`intake ↔ intake_info`、`art_style ↔ style_id`、`track ↔ category`、`image_model ↔ image_profile_id`、`audio_model ↔ tts_profile_id`、`voice ↔ voice_id`、`speech_speed ↔ speed`、`show_person_name ↔ person_name_enabled`、`show_disclaimer ↔ disclaimer_enabled`。

---

## 五、UI 与视觉设计规范（配色组合二）

- **画布与卡片**：背景 `#F5F7FB`，卡片 `#FFFFFF`，边框 `#E5E9F2`，圆角 `12px–16px`。
- **主操作按钮（`.wb-btn-primary`）**：翠绿 `#0D9488`（Hover `#0F766E`）。
- **选中态 / 分段按钮 / 导航激活**：柔靛蓝底 `#EEF2FF` + 靛蓝框 `#6366F1` + 深靛蓝字 `#4338CA`（**严禁使用纯黑底选中态**）。
- **所有「下一步」推进按钮（`.wb-btn-next`）**：明快蓝 `#2563EB`（Hover `#1D4ED8`）。
- **左侧导航栏**：紧凑宽度 `116px`（可收起为 `62px` 图标栏），菜单精简为 2–3 字：`+ 项目`、`首页`、`工作台`、`生图`、`配音`、`转字幕`、`提示词`、`记录`、`设置`。
- **响应式关键断点**：
  - 桌面目标窗口 `1180×780`，分镜生图页竖屏左文右图使用 `md:grid-cols-12 items-stretch`（768px 即左右并排），左侧旁白与提示词均分右侧图片高度，右侧图片按 `aspect-[9/16]` / `aspect-[3/4]` 无留白铺满。

---

## 六、Codex 审计与 Debug 重点检查清单

建议 Codex 重点审阅以下 6 个边界点：
1. **并发写 `state.sqlite3`**：保存使用已读取的更新时间拒绝过期更新。同项目任务只允许一个在途操作，回归应覆盖任务期间手工保存、生成候选与应用之间的编辑，以及同时导出时的历史合并。
2. **项目模型持久化**：项目级 LLM 写到独立 Store 的项目设置键，随项目更新提交。项目生图和 TTS 保存完整的 `provider_id::model_name`，旧项目仅含供应商 ID 的值可回读。
3. **封面视觉 OCR 兼容性**：`_recognize_cover_titles_from_image` 向当前 LLM 发送 `image_url`（base64）多模态消息；若用户默认 LLM 为纯文本模型（不支持 vision），当前会静默降级返回空字符串，可考虑在配置中单独指定视觉模型或提示状态。
4. **独立生图和配音模型**：两工具的 `model` 字段由后端统一解析供应商与模型。具体协议和账号能力按供应商联调结果验收。
5. **剪映导出草稿参数同步**：`Step 5` 剪辑卡片修改 `subtitle_*`、`dynamics_template`、`bgm_*` 后，点击「一键生成剪映草稿」会先 `saveProject(null, true)` 再导出，核查 `ALLOWED_PROJECT_FIELDS` 是否已完整覆盖所有可编辑字段。
6. **测试覆盖**：运行 `tests/test_api_alignment.py`（52 项单路由检查）和 `tests/test_workflow_regressions.py <旧项目 project.json> <本地 WAV>`（任务终态和本地媒体回归）。供应商联调与剪映播放属于独立验收项。
