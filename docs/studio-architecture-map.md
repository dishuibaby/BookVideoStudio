# BingVBox Studio 架构地图

核对基线为 `e748d9c`。产品范围以 [已确认的工作流](studio-confirmed-workflow-handoff.md) 和当前测试为准。旧项目资料保留历史用途。仓外内核只核对调用边界。

## 运行链路

```mermaid
flowchart LR
  Launch["本机 EXE / BAT / Tauri"] --> Boot["backend/start_backend.py"]
  Boot --> HTTP["FastAPI server.py"]
  HTTP --> Web["构建后的 React 工作台"]
  Web --> Client["api.js 请求、会话、进度轮询"]
  Client --> HTTP
  HTTP --> Bridge["core_bridge.py"]
  HTTP --> Helpers["项目校验 / 副本导入 / 封面 / 分块识别"]
  HTTP --> Core["仓外 bingvbox-src/app"]
  Bridge --> Core
  Helpers --> Core
  Bridge --> Data["Studio SQLite、项目目录、任务与候选"]
  Core --> Provider["模型服务、Whisper、媒体工具、剪映草稿"]
```

开发模式下 Vite 代理本机 API。现有本机 EXE 使用 Python 启动器，BAT 通过 PowerShell，Tauri 使用 Rust。三个入口分别管理后端启动和就绪检查。FastAPI 只在 `frontend/dist` 存在时挂载打包后的前端。

## 模块、职责与公开入口

| 边界 | 当前实现 | 主要入口与依赖 |
| --- | --- | --- |
| 页面与共享界面 | `App.jsx` 管理导航、工作区、配置载入和任务队列。Home、Studio、SubtitleTool、Settings、ExtraPages 对应首页与各工具。UiKit 同时包含通用控件和业务弹窗 | `App` 挂载页面。页面经 `api.js` 访问后端。任务卡使用 `TaskProgress.jsx`，前端任务列表、进度和轮询使用 `taskStatus.js` 判定状态 |
| 项目和编辑 | `StudioPage.jsx` 持有编辑表单和工作流交互。 `projectMerge.js` 合并保存基线、本地编辑和后台结果 | 项目及单镜读写路由。镜头兼容稳定 ID 和历史数字下标。前端维护尚未保存的编辑 |
| 采集与确认 | `server.py` 编排视频号采集、转写、稿件检查与二创、文案确认、拆镜、标题生成 | 采集与各阶段应用接口。候选按项目及其输入失效条件校验。依赖内核的采集、提示词和解析器 |
| 素材与媒体 | 项目图片、配音、封面、整录音对齐、BGM、试听、预览、草稿导出。独立生图、配音和字幕工具 | `assets/cover-styles.json` 持有内置封面排版目录。封面弹窗在构建时打包该目录，`studio_cover.py` 启动时读取并解析样式标识。 `server.py` 调用该模块、`whisper_chunked.py` 和内核工作流、媒体、模型适配器与草稿生成器 |
| 接口与适配 | `server.py` 同时负责 HTTP、会话、参数兼容、响应和用例编排，当前注册 96 个 API 方法与路径。SPA 路由独立按构建产物挂载 | `api.js` 负责请求、续会话、上传和轮询。现有 `/api/providers`、`/api/tools` 等别名有前端调用 |
| 配置及凭证 | 内核提供供应商默认项、模型适配和系统凭证访问。Studio 合并配置、声明能力并输出可见字段 | 设置、供应商、提示词、画风及模板端点。凭证槽命名空间为 `BingVBoxStudio` |
| 持久化与任务 | `StudioStore` 扩展内核 Store，提供版本比较、校验、镜像和恢复。 `TaskManager` 处理单进程调度、进度、取消、重启标记 | 模块级 `store`、`prompts`、`tasks`。任务上下文经 `ContextVar` 记录副产物来源 |
| 开发与构建 | 前端 npm lockfile 和 Vite。后端依赖本机 Python、仓外源码和旧 venv。Tauri 为另一构建入口 | 统一离线入口为 `tests/run_offline.ps1`，运行架构检查、后端用例、前端测试和构建。业务脚本默认生成图文与 WAV 夹具，也可显式传入历史副本。仓内 Python 依赖锁待定 |

## 状态所有权

| 状态 | 权威来源 | 兼容或派生表示 |
| --- | --- | --- |
| 已提交项目、画面/音频/字幕路径、资产历史 | Studio SQLite `projects` 记录及项目目录下的受管媒体 | `project.json` 是镜像，也是显式导入副本的文件入口。工作台读写以 SQLite 为准 |
| 口播稿确认 | StudioStore 按项目在 SQLite 中保存稿件指纹、相似度和确认时间，经项目事务提交 | 工作台回显和拆镜任务以当前稿件与确认指纹相符为准 |
| 输入校验与素材有效性 | 项目校验、内核分镜版本约束、Studio 素材输入指纹 | 首页预检和界面状态来自服务端计算。旧数据保留可读和显式修复入口 |
| 未保存编辑与冲突选择 | 浏览器中的表单、保存基线及编辑合并 | 后端任务刷新带来新快照。镜头结构变化按整组报冲突 |
| 运行中任务、历史与候选媒体 | 运行中由 TaskManager 内存记录管理。重启读取 `studio-tasks`。未采纳素材由 `studio-candidates` 和受管文件保存 | 浏览器轮询。供应商尝试记录和本地任务状态含义不同 |
| 本地设置、用户模板和提示词版本 | SQLite 设置和版本记录。内置模板、模型与标准能力继承当前内核 | 前端持有最近成功载入的配置。设置失败时，界面保存门禁继续以现有规则处理 |
| 密钥、会话与访问边界 | 系统凭证存储、后端进程签名密钥、回环 Host 和 Origin 校验 | 前端依赖会话 Cookie。重启会触发续会话。既有边界继续保留 |
| 供应商执行、重试、缓存和成本 | 内核提供请求提交、重复请求识别、缓存和尝试记录。业务编排管理用户确认与本地重试 | UI 本地任务进度与供应商调用记录分别展示。费用缺失仍为未知 |
| 时间及画布 | 持久化时间以整数微秒为主。内核定义草稿布局、动效和字幕规则 | API 兼容秒、微秒和字段别名。绝对时间和镜内相对时间须保留各自语义 |

## 依赖检查和技术边界

Python AST 扫描了新版六个后端业务模块和启动入口。 `server` 依赖 `core_bridge`、`project_copy`、`project_validation`、`studio_cover`、`whisper_chunked`。 `core_bridge` 还依赖 `project_validation`。新版后端没有静态导入组成的环。项目校验、导入、封面和分块识别不能直接或间接导入运行时桥接或 HTTP 框架，运行时桥接同样不能依赖 HTTP 框架。检查覆盖函数内的静态导入。Python 动态导入、进程间依赖和仓外模块内部另行核验。

静态依赖方向清晰度主要受两处影响。 `server.py` 可直接调用仓外 24 个模块或命名空间。 `core_bridge.py` 在导入时修改 Python 搜索路径，初始化 Store 和 TaskManager。分离启动与运行时依赖之前，先补可独立运行的行为测试。原生运行与浏览器真机验收分别记录。
