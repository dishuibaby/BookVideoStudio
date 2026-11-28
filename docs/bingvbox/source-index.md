# BingVBox 来源索引与定位

核对日期：2026-11-21（Asia/Shanghai）。本文件只保存路径、最小定位信息与 SHA-256，不复制完整会话、私人作品和凭证。返回 [主报告](report.md)。

## 1. 完整会话与读取口径

压缩文件通过当前 Node.js 内置 zstd 解压后逐行 JSON 解析；未运行任何历史命令。L 是原始解压 JSONL 的 1-based 行号，seq 是事件原值，二者不同；无需保存会话明文即可再次定位。空白尾行不算事件。主会话中的用户正文、助手可见正文按时序阅读，关键工具结果选择性核对；工具流、模型内部推理和所有旧会话并未逐字审计。

### T1：主会话

- 会话 ID：`session-674ba406-d865-4f2b-8ffe-fe5784e8e68d`。
- 原始事件：[session.v4.jsonl.zstd](C:/Users/m1368/.dsh/sessions/--C-Users-m1368-Documents-deepseek-harness-default-workspace--/session-674ba406-d865-4f2b-8ffe-fe5784e8e68d/session.v4.jsonl.zstd)。
- 压缩原文件 SHA-256：`629f695d0291e8c4beeef5ee4200edf780de7f1a107b2d49965b537040b59399`。

### T2：UI reviewer

- 会话 ID：`00a652b5-f51c-4a00-aa42-41582c11e016`。
- 原始事件：[session.v4.jsonl.zstd](C:/Users/m1368/.dsh/sessions/--C-Users-m1368-Documents-deepseek-harness-default-workspace--/00a652b5-f51c-4a00-aa42-41582c11e016/session.v4.jsonl.zstd)。
- 压缩原文件 SHA-256：`259d69713ce103a6ec40e4c40375e1b2a86f260b6a88ebf13b7c2dcce3c32f29`。

### T3：brand audit

- 会话 ID：`63e320d9-5dff-460d-9e47-d69f6bd0569e`。
- 原始事件：[session.v4.jsonl.zstd](C:/Users/m1368/.dsh/sessions/--C-Users-m1368-Documents-deepseek-harness-default-workspace--/63e320d9-5dff-460d-9e47-d69f6bd0569e/session.v4.jsonl.zstd)。
- 压缩原文件 SHA-256：`9aec80390917e905297c151ee34d3ade4b869e478ac32d678e788a8f79d7720e`。

### 关键事件定位

| 来源 | 解压行 / seq | 事项 |
| --- | --- | --- |
| T1 | L11 / 9 | 用户初始完整改造需求；2026-11-19 20:21:55 |
| T1 | L51、L76、L107、L118、L129 | 发现旧构建，逐步修正授权和安装器判断 |
| T1 | L250 / 248；L267–349 | 建立 BingVBox 源码分支与打包 |
| T1 | L431 / 429 | 早期静默安装退出0 |
| T1 | L434 / 432；L440 / 438；L443 / 441；L449 / 447 | 两次完整性CLI未传清单参数，返回2 |
| T1 | L534 / 532；L547 / 545 | 单文件安装器运行失败，EXIT=-1 |
| T1 | L550 / 548 | 最终采用目录式安装器 |
| T1 | L582 / 580 | 用户允许多个agent同步进行 |
| T1 | L609 / 607；L619–650 | 原画布约768px；真实Windows平台1280×840重拍与预览替换 |
| T1 | L638 / 636 | 高分辨率历史自检：8页、11画风、19提示词、零网络 |
| T1 | L674 / 672；L679 / 677；L690 / 688 | 航海授权配置清空、传播到payload、再次安装退出0 |
| T1 | L711 / 709；L742 / 740 | 两次交付回复、限制与未自动安装声明 |
| T1 | L725 / 723 | 最终交付EXE自检退出0；不是付费模型验收 |
| T1 | L749 / 747 | 用户要求直接运行并建快捷方式；尚未确认功能无误 |
| T1 | L774 / 772；L781 / 779；L788 / 786 | 历史安装、快捷方式、进程与全屏截图文件证据 |
| T1 | L796 / 794 | 最后回复已运行；没有后续用户签收 |
| T2 | L11 / 9；L46 / 44 | UI任务及最终评审；浅色/按钮通过，布局问题另列 |
| T3 | L11 / 9；L133 / 131 | 品牌任务及最终审计；发现航海配置和旧发布脚本 |

## 2. 缓存来源（仅作辅助）

缓存路径：`C:/Users/m1368/.dsh/storages/session_projcache/sessions/`。主文件为 [session-674ba406-d865-4f2b-8ffe-fe5784e8e68d.json](C:/Users/m1368/.dsh/storages/session_projcache/sessions/session-674ba406-d865-4f2b-8ffe-fe5784e8e68d.json)（C1）；标题约 L153，初始需求投影约 L228，历史子代理目录约 L270 起。缓存不是完整消息正文的替代，文件行号会随缓存刷新改变。

## 3. 当前文件证据

下列指纹是本次读取时文件快照。文件存在不证明行为成功。行号引用对应这一快照；代码更新后应重新核对。

| ID | 可点击来源 | 重点位置 / 用途 | 文本行数或字节数 |
| --- | --- | --- | --- |
| S1 | [bingvbox-src/app/bootstrap.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/bootstrap.py) | L99–112；永久授权启动入口 | 146行 |
| S2 | [bingvbox-src/app/main.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/main.py) | L86–132：首页；L330–466：主窗与八页；L582–672：授权/更新守卫 | 1542行 |
| S3 | [bingvbox-src/app/theme.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/theme.py) | L18–58：颜色、普通按钮、主按钮；L87–116：选中与提示 | 155行 |
| S4 | [bingvbox-src/app/prompts.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/prompts.py) | L4–32：九赛道、模板取用与画风组合 | 32行 |
| S5 | [bingvbox-src/app/ui_project.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/ui_project.py) | L78–122、L225–247：赛道与默认改写；镜头/素材/导出交互 | 1699行 |
| S6 | [bingvbox-src/app/ui_settings.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/ui_settings.py) | L134–353：三行与三页签；L407–454：保存/测试；L1040–1051：URL校验 | 1177行 |
| S7 | [bingvbox-src/app/providers.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/providers.py) | L563–579：连接测试；L633：文案；L861–887：自定义图片；L1204–1213：自定义配音 | 1327行 |
| S8 | [bingvbox-src/app/paths.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/paths.py) | L21–68：目录优先级、可写探针与缓存 | 69行 |
| S9 | [bingvbox-src/app/legacy_import.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/legacy_import.py) | L17–69：导入来源与目录；L72–88：旧库连接；L127–168：凭证复制 | 168行 |
| S10 | [bingvbox-src/docs/需求基线.md](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/docs/需求基线.md) | L1–55：旧基线/边界；L57–185：流程/功能；L187–218：技术/非功能/验收 | 218行 |
| S11 | [bingvbox-src/README.md](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/README.md) | L3–5：混合品牌/授权；L11–14：版本；L22–52：授权和功能演变 | 145行 |
| S12 | [bingvbox-src/docs/4.0.5-浅色主题与自定义OpenAI接口.md](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/docs/4.0.5-浅色主题与自定义OpenAI接口.md) | L7–31：外观/接口；L34–85：改名/授权/数据；L88–120：设置页和体验迭代 | 120行 |
| S13 | [BingVBox-1.0.0/自检报告.json](C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/自检报告.json) | 保存的历史 frozen 自检；network_calls=0；credential_store_mode=offline-memory；styles=11；prompts=19 | 258行 |
| S14 | [_dev/installer_bingvbox/installer.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/_dev/installer_bingvbox/installer.py) | L39–88：目录；L120–136：权限；L175–231：卸载；L244–268：解压；L365–487：安装流程 | 487行 |
| S15 | [bingvbox-src/docs/验收状态.md](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/docs/验收状态.md) | 顶部各版本的源码/Mock/真实验证界限；L153起：旧版局部实测与待验证 | 219行 |
| S16 | [bingvbox-src/app/core.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/core.py) | L12：数据库版本6；L30–40：启动导入；L151、L196：占位默认关闭；L562起：Secrets | 734行 |
| S17 | [BingVBox-1.0.0/预览图/图文创作.png](C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/预览图/图文创作.png) | 本次实际查看的历史截图，1280×840；不是本次操作截图 | 111160字节 |
| S17b | [BingVBox-1.0.0/预览图/安装程序.png](C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/预览图/安装程序.png) | 本次实际查看的历史安装界面截图，620×366 | 24565字节 |
| S18 | [bingvbox-src/resources/license-config.json](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/resources/license-config.json) | 当前授权开关关闭，服务地址等中性化；不复制字段历史值 | 9行 |
| S18b | [bingvbox-src/resources/hanghai-config.json](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/resources/hanghai-config.json) | 当前航海配置服务地址/公钥为空 | 5行 |
| S19 | [bingvbox-src/packaging/hu-buddy.iss](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/packaging/hu-buddy.iss) | 遗留旧品牌安装器，非本次 BingVBox 自定义安装器 | 262行 |
| S19b | [bingvbox-src/packaging/build.ps1](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/packaging/build.ps1) | 遗留旧构建入口，仅阅读/定位，不执行 | 162行 |
| S19c | [bingvbox-src/packaging/deploy_verified.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/packaging/deploy_verified.py) | 遗留旧发布入口，仅阅读/定位，不执行 | 309行 |
| S20 | [bingvbox-src/app/selftest.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/selftest.py) | L130–154：离线授权/更新逻辑；L252–263：内存凭证；L326、L352：Mock；L745：计数 | 751行 |
| S21 | [bingvbox-src/pyproject.toml](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/pyproject.toml) | L1–8：hu-buddy/4.0.5/Python<3.13 与依赖声明 | 11行 |
| S22 | [bingvbox-src/app/install_verify.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/install_verify.py) | L110–128：CLI；缺清单参数返回2 | 128行 |
| S23 | [bingvbox-src/resources/styles.json](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/resources/styles.json) | 当前11条画风；与旧基线13条不一致 | 142行 |
| S24 | [bingvbox-src/resources/prompts.json](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/resources/prompts.json) | 当前运行期19个模板ID；不在报告转储原文 | 309行 |
| S25 | [bingvbox-src/docs/提示词来源与接入规范.md](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/docs/提示词来源与接入规范.md) | 原始资料与启用范围、变量/输出契约、适配边界 | 84行 |
| S26 | [BingVBox-1.0.0/更新说明.md](C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/更新说明.md) | 交付声明、安装器形态、数据目录冲突和未跑pytest限制 | 65行 |
| S27 | [BingVBox-1.0.0/首次使用.md](C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/首次使用.md) | 目录安装包、自备接口、数据目录及使用说明 | 55行 |
| S28 | [bingvbox-src/app/__init__.py](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/app/__init__.py) | 当前BingVBox/1.0.0/bingvbox身份 | 3行 |
| S29 | [bingvbox-src/bingvbox.spec](C:/Users/m1368/Documents/deepseek-harness/default-workspace/bingvbox-src/bingvbox.spec) | 新PyInstaller规格，区别于遗留hu-buddy规格 | 72行 |

### 文件 SHA-256

| ID | SHA-256 |
| --- | --- |
| S1 | `478d94ab0a805210c3905930cc62a379052dbbe9183161e84c6a850b33229d17` |
| S2 | `212dc7c64f49c694c4f3054ab31c89a2df9013cf283b6e0d5d89f1c4cdb20fd3` |
| S3 | `197f6ca8a548ed1068801f204862b19c88d58d389aa20764455513ea8c527ae5` |
| S4 | `da1f416808364db3ed9c2dc7c3b2b0b1d67a92259fa632aa931bf622dd392e59` |
| S5 | `79e43e318d57a2cd8022499c5edd1abb23da7fcecad80b28b15b0d29ca7a1dd4` |
| S6 | `4de516f1ba7c23f602aa219204501948304aadae37d255929b8c5a6fd23a515b` |
| S7 | `7df406bb0add28d4484d41fb0500a5f3d645aa31dbb1c841faab426540fd1bd6` |
| S8 | `598a15679e7c0b7c766abb2efd96c5ed83a7cf84142f60b18e3137a2b9bc5413` |
| S9 | `36e60ac070919d949ae1d2f39b6312e2dddab6bbe146299cf6d971ecafdfff41` |
| S10 | `c01f64c65b41cecde5eedf5ffea50dfeb3b53f9a7dcfb98b1deb952654ce9ed9` |
| S11 | `4e0691e64eade603785abd2fb4ffb8550b6b5f7e3e97f34bf04339b275a79736` |
| S12 | `7216fd6f8da56dbe4fd49fbd1de6026cc26ebdf1d277b85ba85974992d6eabea` |
| S13 | `89d18ac6730aaca64e029d22c2d1fa839f19f985e86d5775969cfa996e236181` |
| S14 | `84cb48c25fb7fec0fde7b15975356715522f622fe75d4b235b5cd27aa7a5315e` |
| S15 | `8be7ebc9f6278a7efdef18107de4d4011c322abe92577ebd63b03b765495aaa2` |
| S16 | `f7101e3405ce27e5d103d040cceaa4c537dd7ffedee83f8a9efa21ff63932756` |
| S17 | `09cd858e818b82d2c54d016f3c3b18d7f1000a1b35fff89021e6f4bc619c592b` |
| S17b | `5dab0f9faf1e0b7ab37dfa47bff4578307628d9d2b82376b095b612bf91c1d9d` |
| S18 | `0f94aa64cacc3d1f66a8a4a16fe6c14026cd5e605f2449846ad096c4cdb4c5c0` |
| S18b | `7eedf85b11b971435a8f7075d3d20aa292177c2d8671c505cdf359a24e31572e` |
| S19 | `fada70335675b272931560ce7d705374414acc137451dce4528f3a93c6689cc3` |
| S19b | `9e0447861a10c49b1e99e915a54da3877337ea98bf6a0e6cfdf103fb9ead3d16` |
| S19c | `18c2d329f2a8355d5b5b9c03a80886d8e4530bc7dc4800d5fea70c8295edf118` |
| S20 | `5a062a4c2bbe54b85fee64cea36727fac9798b2a766ed5143f46d49dc1d3b918` |
| S21 | `2c56787c52a1547d225d778c132e163efbbbbd0eb5e04d3a3f41a921c49c3708` |
| S22 | `1e05d0bdbb02264762a7f870ef52cf790349c49aa4e75412e3ed32c3cdbd01ee` |
| S23 | `7caba2f42a7dde062d6277c50e2c91821ab9e8b8482fce2541d9348617daa8ff` |
| S24 | `3b865e6ec785ffca6552a0f592a8138f25e8dabf1914137fb122f268824f4ac5` |
| S25 | `a8c3adb9779c97efb963f451e5ddb14806f42a09f3ea42686854afdfe2789c6f` |
| S26 | `01704205484bca92247e85a76a3580c6d4600588af06d50b4e82c9eac4399a6e` |
| S27 | `89eb89956087f1f649911a9928ae87905328a4a58b2df30ff45e7f386eb3d057` |
| S28 | `e2af8cd4afb4ca77603e3ab99fd815a1e089c84086ed0f34b37d8df2e2b9634c` |
| S29 | `e9a4e04b9217922b3f933b0f9e6c002ef9206dcab56cf97d383d6ae9940eaae7` |

## 4. 交付物与已安装文件的存在性

本次只确认文件存在，没有执行EXE、安装器或快捷方式；没有导出注册表或凭证库。

- [C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/bingvbox.exe](C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/bingvbox.exe)：存在。
- [C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/安装包/BingVBox-Setup.exe](C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/安装包/BingVBox-Setup.exe)：存在。
- [C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/安装包/_internal/payload.zip](C:/Users/m1368/Documents/deepseek-harness/default-workspace/BingVBox-1.0.0/安装包/_internal/payload.zip)：存在。
- [C:/Users/m1368/Documents/BingVBox/bingvbox.exe](C:/Users/m1368/Documents/BingVBox/bingvbox.exe)：存在。
- [C:/Users/m1368/Desktop/BingVBox.lnk](C:/Users/m1368/Desktop/BingVBox.lnk)：存在。

## 5. 当前官方文档核对

检索日期：2026-11-21。只核对协议和许可的有限事实，没有验证各网关可用性、价格和账户权限。

- [OpenAI Images](https://developers.openai.com/api/reference/resources/images)：图片参数及输出格式存在模型差异，不支持“同一套字段适配全部模型”的推导。
- [OpenAI Create speech](https://developers.openai.com/api/reference/resources/audio/subresources/speech/methods/create)：MP3输出参数形状；不代表当前网关实测。
- [Riverbank PyQt Introduction](https://www.riverbankcomputing.com/software/pyqt/intro)：PyQt为GPLv3/商业双许可，非LGPL；不在本报告中给出具体分发合法性结论。

## 6. 本次检查范围

源事件和旧源码只读；仅在本目录写Codex.md、report.md、source-index.md。报告中的问题均注明静态或历史证据，不执行删除、迁移、付费请求、安装、全局依赖或发布。

## 7. 文档验证结果

- 三个原始会话分别解析出 798、48、135 条非空事件；主会话真实用户消息 3 条，两个子会话各 1 条为历史委派任务，不作为新增用户需求。
- 索引中的 23 组主会话行号/seq 已与原始事件核对，无不匹配。
- 本目录 3 份 Markdown 的 44 个本地文件链接均存在，主报告使用的来源 ID 均可在本索引找到（共 33 个当前文件来源）。
- 已检查代码围栏配对、Unicode 替换字符和常见真实密钥格式；未发现问题。此检查不等于全面安全审计。
- 本次没有运行旧程序测试；验证对象是研究文档、来源定位、当前静态实现和保存证据。
