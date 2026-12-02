# 视频号采集与豆包转写接入清单

核对日期 2026-11-26。面向新建的 AI 图书带货工作台。

**哼哼猫和豆包 API Key 都已在本机配置。** 已安装技能与维护源各有一份，两个服务的值分别一致。旧实现使用「哼哼猫 v1 解析下载 → 豆包录音文件识别 V3 标准版转写」。本次核对了本机配置、源码与官方协议，未发送真实请求，Key 的有效期、权限、额度和目标视频的可解析性仍待核实。

## 官方接入文档

| 服务 | 建议阅读 | 旧工作台实际使用 |
| --- | --- | --- |
| 哼哼猫 | [v1 快速开始](https://docs.henghengmao.com/developer/quickstart) · [单帖提取与返回字段](https://docs.henghengmao.com/developer/media-downloader-api) · [老版本迁移说明](https://docs.henghengmao.com/developer/migration) | `POST https://api.meowload.net/openapi/v1/extract/post` |
| 豆包语音 ASR | [大模型录音文件识别标准版 HTTP](https://docs.volcengine.com/docs/doubao-voice/large-model-recording-file-recognition-standard-version-api?lang=zh) · [接入必读与资源 ID](https://docs.volcengine.com/docs/doubao-voice/access-must-read-1?lang=zh) | `POST https://openspeech.bytedance.com/api/v3/auc/bigmodel/submit` 提交，`POST https://openspeech.bytedance.com/api/v3/auc/bigmodel/query` 查询 |

### 哼哼猫 v1

- 请求头为 `Authorization: Bearer <HENGHENGMAO_API_KEY>`、`Content-Type: application/json`，旧实现带 `Accept-Language: zh`。请求体为 `{"url":"视频号原始分享链接"}`。
- 取 `medias[]` 中的 `video`，优先选择 `variants[]` 中标记 `is_default` 的项，下载 `video_url` 或 `resource_url`，下载时传回服务返回的媒体 `headers`。独立音轨查看 `variants[].audio_url`，图片或封面和发布元数据分别保存。
- 哼哼猫返回短效地址。拿到后尽快下载，有独立音轨时尽快提交转写。下载后检查视频可以读取、确有音轨，必要时用 FFmpeg 合并独立轨道或提取原音。旧实现用项目内的 DPAPI 缓存记录解析结果，恢复时优先复用。
- 按状态区分无效 Key、积分耗尽、限流和提取失败。请求结果不明时先查当次记录，尽量避免重复产生积分消耗。 [哼哼猫单帖提取](https://docs.henghengmao.com/developer/media-downloader-api)

### 豆包 V3 录音文件识别标准版

- 当前旧代码使用新版控制台的 `X-Api-Key` 单 Key 鉴权。官方也列有旧版控制台的 APP ID 和 Access Token 鉴权。新软件按现有单 Key 路线设计即可，资源 ID 默认 `volc.seedasr.auc`（2.0 标准版）。`volc.bigasr.auc` 是 1.0 标准版。
- 提交头包含 `Content-Type: application/json`、`X-Api-Key`、`X-Api-Resource-Id`、`X-Api-Request-Id`（UUID）、`X-Api-Sequence: -1`。旧请求使用 `model_name=bigmodel`，开启 `enable_itn`、`enable_punc`、`show_utterances`，关闭 `enable_ddc`。原视频路径按音轨后缀填 `audio.format`。
- 查询发送空 JSON 对象，沿用提交时的资源 ID 和同一个请求 ID。看服务响应头 `X-Api-Status-Code`：`20000000` 代表相应操作成功，查询阶段 `20000001`、`20000002` 继续等待。只有查询返回非空 `result.text` 才算转写完成。保存 `result.utterances` 的分句与毫秒时间戳，以及供应商日志 ID 供故障定位。
- `audio.url` 必须是豆包服务可访问的音频地址。旧实现可使用哼哼猫的独立音轨直链，或者经授权并验证可匿名读取的飞书文件地址。本地存在 FFmpeg 提取的音轨，并不等于豆包已经拿得到它。原片转写和最终整段配音的字幕对齐应各用自己的音频与时间轴。 [豆包标准版协议](https://docs.volcengine.com/docs/doubao-voice/large-model-recording-file-recognition-standard-version-api?lang=zh)

## 旧项目与当前安装入口

| 入口 | 用途 |
| --- | --- |
| [本机已安装采集技能](<C:/Users/m1368/.codex/skills/wechat-book-intake-v1/SKILL.md>) | 当前哼哼猫、豆包、音轨托管与恢复操作 |
| [已安装统一引擎 services.py](<C:/Users/m1368/.codex/skills/wechat-book-commerce-v1/scripts/services.py:124>) | `intake` 124 行，`available_audio_url` 206 行，`transcribe` 222 行，`host_audio_feishu` 836 行 |
| [已安装统一引擎 core.py](<C:/Users/m1368/.codex/skills/wechat-book-commerce-v1/scripts/core.py:78>) | 78 行定位配置，222 行起是 Key 读取，后续有 DPAPI 和媒体工具查找 |
| [旧项目技能索引](<D:/0.搞钱/Agent/视频号图书带货/SKILLS-INDEX.md>) | 视频号图书带货的正式技能及维护目录 |
| [图书 All In One 共享服务](<D:/0.搞钱/Agent/视频号图书工作台/shared/book_video_service/README.md:12>) | 二创工作台副本会用 `BOOK_WORKBENCH_CREDENTIAL_ROOT` 读取维护源配置和凭据，共享目录自身未找到同名配置和 Key |
| [历史调研和会话索引](report.md) | 历史讨论已经切回「哼哼猫解析 + 豆包读取音轨」，另有旧版下载器和飞书转写路径 |

## 已有凭据与配置

主参考目录是 [已安装统一技能目录](<C:/Users/m1368/.codex/skills/wechat-book-commerce-v1>)。其中 `secrets/api-key.txt` 是带服务标签的本机明文凭据文件，`local/config.json` 是运行配置。对应的 [维护源目录](<D:/0.搞钱/Agent/视频号图书带货/skill-v1.0/wechat-book-commerce-v1>) 采用相同目录结构。建议从当前已安装统一技能识别服务和配置归属，避免在更老的副本间挑选。

| 项目 | 本机核对结果 |
| --- | --- |
| 哼哼猫 API Key | 已安装、维护源各有一个非空值，比对一致 |
| 豆包 ASR API Key | 已安装、维护源各有一个非空值，比对一致。代码走 `X-Api-Key` |
| 豆包资源 ID | 两个 `local/config.json` 都未覆盖 `asr_resource`，因此实际采用源码默认 `volc.seedasr.auc` |
| 飞书音轨托管 | 两个配置均有非空 `feishu_folder_token`。目前只确认配置存在，飞书身份、文件夹权限和豆包能否取到附件仍需实测 |
| OpenLux API Key | 同一凭据文件中也已配置，已安装与维护源一致。相应配置为 `text_provider=openlux`、`text_model=gemini-3.8-flash`、`body_provider=openlux`。用于旧工作台改写与图片阶段 |
| 旧项目输出 | `output_root` 为 [skill-demo](<D:/0.搞钱/视频号/skill-demo>)，目录存在。`workspace_root` 为 [视频号图书带货](<D:/0.搞钱/Agent/视频号图书带货>) |
| FFmpeg / FFprobe | 当前配置文件未指定绝对路径，旧引擎按运行环境查找，FFmpeg 还有 `imageio_ffmpeg` 兜底。两个技能目录下均未找到预期 `.runtime/tools/ffmpeg.exe` 和 `ffprobe.exe` |
| 其他副本 | 维护树较上层 `skill-v1.0/api-key.txt`、已安装爆款研究技能及其维护源各有同一组三个 Key。维护源额外有 `fallback-provider-keys.dpapi`，与这两条调用直接读取的文本 Key 不是同一入口 |

本清单只保留 Key 是否存在、是否相同与所在位置，未将凭据写入新工作台配置。也未解密额外的 DPAPI 文件。

## 接入前的最小验收

1. 新工作台给哼哼猫、豆包各设独立凭据项。默认填入公开接口参数和资源 ID，实际 Key 在后续配置时通过本机凭据存储处理。
2. 用一条授权的真实视频号链接验证 v1 能返回可下载视频，检查下载视频能播放及是否有独立音轨。若只有需要请求头的媒体链接，单独验证授权托管路径。
3. 保存豆包请求 ID 后提交一次。同 ID 查询到非空逐字稿与分句，再模拟重开软件，确认通过已有记录恢复而不是重复提交。

目前具备公开文档、本机源码及已填写的凭据。旧输出根目录直下查到的项目清单只支持部分历史下载和原稿证据，未在这些清单中找到带请求 ID 的豆包完成状态，本次未把它计为当前连通验证。
