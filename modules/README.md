# 模块组织

优先把代码放进已有的业务目录。只服务于一个模块的转换、格式化和组装函数留在使用处，避免新增 `helper`、`utils` 或转发文件。

## 入口和调用顺序

`python main.py` 和 Gunicorn 的 `main:app` 共用同一个入口。导入 `main` 会启动运行服务。脚本应直接导入业务模块，HTTP 测试用 `modules.application.create_app()` 创建应用，再调用 `app.test_client()`。工厂会注册插件和 HTTP 服务，后台线程、定时任务、模型预热由 `runtime/lifecycle.py` 单独启动。

| 需要修改的功能 | 对应文件 |
| --- | --- |
| Flask 初始化、路由、CSRF、安全响应头及服务注入 | `application.py` |
| LINE Webhook 签名校验及事件注册 | `../gateways/line.py` |
| 文本、位置和退订 | `platform/commands.py`、`messages/events.py` |
| 按钮操作、公告投票 | `messages/actions.py` |
| 新增命令、别名、优先级、队列和 @ 查询策略 | `commands/registry.py` |
| 命令上下文、帮助、访问控制、限流和派发 | `commands/dispatch.py` |
| 同步回复与图片命令 | `commands/handlers.py` |
| 成绩识别、裁切和手动校正 | `commands/recognition.py` |
| 好友、单曲成绩、用户及后台同步任务 | `commands/web_tasks.py` |
| SEGA 账号验证和 各平台与 OAuth API 共用的成绩同步 | `maimai_sync.py` |
| LINE 素材下载、已读、加载动画和昵称 | `../gateways/line.py`、`clients/line/delivery.py`、`clients/line/profile.py` |
| 页面入口、绑定、设置、文件下载 | `../gateways/line.py`、`platform/actions.py`、`api/account.py`、`api/settings.py`、`api/public_files.py` |

文本先处理提及过滤和空白字符，再尝试手动校正、识图和插件会话。其余文本去掉可选的前导斜杠后进入通用派发。按钮先处理投票及专用操作，未命中时进入同一个命令派发器。帮助优先于普通命令，注册顺序为前置插件、内置命令、后置插件。第一条匹配的命令决定是否允许执行，权限拒绝时停止匹配。

## 队列与生命周期

`runtime/workers.py` 管理三条独立队列，每条最多等待 10 项。图片生成使用 5 个工作线程，成绩识别与裁切默认 1 个（由 `IMAGE_QUERY_MAX_CONCURRENT_TASKS` 控制），网络请求使用 2 个。后台同步与 LINE 同步共用网络队列。

`task_runtime.py` 负责限流、跟踪入队、执行超时和完成记录。队列已满时撤销该次跟踪。任务超过 120 秒会记为超时，实际执行线程退出后才释放并发名额。`runtime/status.py` 为状态命令和后台概览读取同一组队列及计数器。队列、插件、API 服务配置和统计按进程共享，多次创建 Flask 应用不会创建新的工作线程。

`tests/test_application.py` 用本地签名请求覆盖 独立网关到内核队列的调用路径，并验证 CSRF、队列回退、入口和启动顺序。修改入口或分发规则后可先运行 `.venv/bin/python -m pytest -q tests/test_application.py tests/test_command_access.py`。

## 图片：`images/`

| 文件 | 职责 |
| --- | --- |
| `renderer.py` | HTML 模板、素材内嵌、共享 Chromium 渲染线程 |
| `skins.py` | 皮肤注册、模板选择、用户皮肤上下文 |
| `records.py` | 成绩卡、封面、缩略图和成绩列表 |
| `progress.py` | 等级进度、牌子和谱面列表 |
| `recognition.py` | 识图结果和裁切预览 |
| `songs.py` | 歌曲信息、谱面表和版本歌曲列表 |
| `composition.py` | 资料卡、图标、背景、页脚和图片拼接 |
| `cache.py` | 封面及图标下载缓存 |
| `upload.py` | 图片编码、上传和过期清理 |

难度颜色统一来自 `../shared/score_rules.py`。模板仍在仓库根目录的 `templates/images/`，图片资源路径没有迁移。

## 成绩识别：`score_recognition/`

| 阶段 | 负责的模块 |
| --- | --- |
| 入口、引擎生命周期、并发锁和回退 | `recognizer.py` |
| 格式校验、解码和预处理 | `image_input.py` |
| YOLO 模型和裁切策略 | `cropper.py` |
| 透视变换、网页截图定位、实拍定位 | `crop_geometry.py`、`dxnet_fields.py`、`photo_fields.py` |
| 字段识别、PaddleOCR 调用、文本解析 | `ocr.py`、`ocr_engine.py`、`ocr_text.py` |
| 判定表网格定位与读取 | `judgement_grid.py`、`judgement_reader.py` |
| 判定候选推算、谱面匹配与校验修复 | `judgement_inference.py`、`judgement_validation.py` |
| 结果变体、错误类型和对外展示 | `results.py`、`../messages/results.py` |

判定表先整表识别，再对缺失行执行分列或单元格重试。照片布局出现裁切、OCR 异常或最终校验失败时，用同一原图重试一次 DX NET 截图路径。已识别为 DX NET 的输入直接进入后续处理。修复只修改候选副本。

OAuth 识别接口通过 `platform/player_api.py` 处理。通用评分规则和计算继续由 `../shared/score_rules.py`、`score_calculator.py` 负责。

聊天中的成绩识别使用本地 OCR 和判定校验。校验失败时可按原始识别结果修正 `fix-ocr` 模板。API 的 AI 识别权限由 `JIETNG_AI_REC_ALLOWED_USERS` 控制。

歌名搜索、OCR 错字与滚动标题匹配统一放在 `song_matcher.py`，识别入口直接调用，不保留转发包装。

## 跨平台命令和展示

- [客户端接口](../docs/channels-v3.md) 定义命令、操作、位置、附件和任务领取协议。`platform/commands.py` 负责渠道认证、当前档案和请求校验。后台任务继承调用端和语言。
- `messages/results.py` 只投影展示所需的字段。`messages/replies.py` 处理私聊附加内容和一次性异步结果。内核不生成客户端卡片，不接收平台回复令牌。
- `../gateways/commands.py` 解析客户端操作并领取结果。`../gateways/cards/render.py` 将结构化结果渲染成 LINE Flex。玩家中心和菜单分别由 `line_ui.py`、`menus.py` 处理。QQ 键盘和图文降级使用 `qq_ui.py` 和 `qq.py`，通用文本使用 `plain.py`，启动时无需加载 LINE 代码。
- `clients/line/` 仅负责按账号映射调用可选的网关回调，例如昵称、头像、素材、加载状态和推送。语种目录和判定规则分别位于 `../shared/catalog.py`、`../shared/score_rules.py`。

## maimai 数据与曲库

`maimai_manager.py` 负责登录、Aime 选卡和操作超时。`maimai_sync.py` 编排账号验证与成绩同步。官网访问代码放在 `maimai/`。

| 场景 | 修改位置 |
| --- | --- |
| HTTP 会话、页面请求和维护状态 | `maimai/transport.py` |
| 玩家、好友和共用成绩字段 | `maimai/records.py`、`maimai/friends.py`、`maimai/charts.py` |
| 附近店铺 | `maimai/stores.py` |
| 官网版本列表 | `maimai/catalog.py` |
| 曲库下载、合并与每周更新 | `dxdata_manager.py` |
| 地区版本比对 | `catalog/audit.py` |
| 检查任务、报告保存和校正 | `catalog/checks.py` |

## 管理后台与诊断

`api/admin_api.py` 负责路由注册、管理员认证、会话和服务注入。用户编辑放在 `api/admin_users.py`，公告、投票和提示放在 `api/admin_content.py`，备份、背景和通知放在 `api/admin_operations.py`。诊断任务的所有权、取消和结果查询由 `api/admin_monitor.py` 管理。

`monitoring/codex_agent.py` 管理进程和会话。`codex_response.py` 解析回复，`codex_media.py` 管理图片。`mcp_server.py` 集中注册工具及其读写属性。运行诊断、文件处理和服务操作分别在 `diagnostics.py`、`file_tools.py`、`service_tools.py` 中实现，工具共用 `tool_policy.py` 的输出限制和脱敏逻辑。

`templates/admin_panel.html` 按顺序加载 `assets/admin-*.js`。导航和通用控件在 `admin-panel.js`。各标签页分别使用 `admin-overview.js`、`admin-users.js`、`admin-user-editor.js`、`admin-operations.js`、`admin-monitor.js`、`admin-content.js`、`admin-catalog.js` 和 `admin-assets.js`。模板内的按钮依赖这些脚本提供的全局函数，发布时需要同步模板与脚本。

## 更新与验证

迁移没有保留旧路径转发模块。部署时同步新增目录、调用文件和旧文件删除，并重启服务；仅覆盖上传新文件会留下旧模块。

运行 `.venv/bin/python -m pytest -q`。需要验证 Chromium 渲染时加上 `JIETNG_RENDER_TESTS=1`。离线预览和历史对比仍使用 `devtools/image_preview/server.py`、`scripts/preview_image_migration.py`。

### CPU OCR performance comparison

`JIETNG_OCR_ENABLE_MKLDNN=1` enables oneDNN (default: disabled).
`JIETNG_OCR_CPU_THREADS` controls main OCR threads (default: 4).
Restart the service after changing these environment variables.

On the server, run a representative set of local photos through all four
oneDNN off/on × 4/8-thread configurations:

```sh
python3 scripts/benchmark_score_ocr.py /path/to/photo1.jpg /path/to/photo2.jpg --runs 3 --output /tmp/ocr-benchmark
```

This uses production OCR and local validation, never Codex. Each configuration
has a fresh process; later iterations show warm performance unless production
memory/request limits reset the engine. JSON includes parsed results,
validation, elapsed time and post-request parent/child RSS (not peak memory).
Compare accuracy as well as latency; a faster failed recognition is not a
successful optimization. Run during a quiet period: this loads another OCR
engine alongside the service.


## 模型常驻与内存回收

服务启动时默认预热主 OCR、机台判定数字识别、两套 YOLO 裁切模型和 Playwright。识别模型由同一个服务进程复用。整组模型的默认回收条件是可用内存低于 768 MiB。进程 RSS 包含网站、曲库和其他缓存，默认仅用于观测。

每次识别结束并关闭图片后检查一次内存，后台每 120 秒也检查一次。取主机可用内存与 Docker 容器剩余额度的较小值。容器设置了上限时，将非活跃文件缓存计入可回收空间。无法读取任何指标时跳过压力回收。

内存紧张时释放已加载的 PaddleOCR 和 YOLO 引用，执行一次垃圾回收，后续请求按需加载。后台清理跳过正在执行的识别和裁切。底层推理库可能保留已分配的内存，进程 RSS 不一定立即下降。

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `JIETNG_OCR_MIN_AVAILABLE_MB` | 768 | 可用内存保护阈值，单位为 MiB |
| `JIETNG_OCR_ENGINE_MAX_REQUESTS` | 0 | 达到指定识别次数后释放 PaddleOCR |
| `JIETNG_OCR_ENGINE_MAX_RSS_MB` | 0 | 识别结束时按进程 RSS 释放 PaddleOCR |
| `JIETNG_OCR_ENGINE_IDLE_RESET_RSS_MB` | 0 | 后台检查时按进程 RSS 释放 PaddleOCR |
| `JIETNG_OCR_IDLE_SECONDS` | 0 | 内存充足时定期重建空闲的主 OCR 引擎 |
| `JIETNG_CROPPER_IDLE_SECONDS` | 0 | 内存充足时定期重建已加载的空闲 YOLO 模型 |
| `JIETNG_RENDERER_IDLE_SECONDS` | 300，平台部署为 1800 | 在渲染线程内回收并重建空闲的 Playwright 浏览器 |

各项设为 `0` 可关闭该项。升级时同步更新 Compose 配置，移除旧的 `JIETNG_OCR_ENGINE_IDLE_RESET_RSS_MB=1800`，重新创建核心容器后生效。可通过 `OCR memory` 日志查看可用内存与连续请求计数，通过 `OCR engine reset` 查看回收原因和释放的模型。

## OCR 检测尺寸与日志

文字检测默认将长边限制为 1280 像素，避免判定表先放大 3 倍、列图再放大 5 倍后，以最高 4000 像素运行检测。PaddleOCR 仍使用传入的原图裁出文字供识别，坐标也返回原图坐标。

可在服务环境中设置 `JIETNG_OCR_DET_MAX_SIDE`（整数，至少 32），重启服务生效。默认 `1280`；如特定图片出现漏检，可设为 `4000` 对比。这个选项控制普通文字、整表和列补识别的检测器。

常规 INFO 日志包含：

- `Score OCR timing`：裁切、曲名、达成率、判定表分别耗时。判定表耗时包括必要的列/单元格补识别，不含请求排队、模型首次加载和后续成绩校验。
- `OCR lock wait`：等待共享 OCR 锁超过 1 秒时记录，区分排队与计算。

比较优化前后时，使用相同图片、相同服务器配置，先预热模型，再串行重复请求。比较判定数字和最终成绩校验结果，不能只看耗时。不要并行运行两组模型基准，以免 CPU 和内存争用干扰结果。

## 日志约定

使用模块级 logger 和 `[模块]` 标识。INFO 记录请求阶段、耗时和结果；
DEBUG 记录详细诊断；WARNING 记录重试和降级；ERROR 记录最终失败，
需要堆栈时使用 `logger.exception`。使用参数格式化（如
`logger.info("elapsed=%.3fs", elapsed)`），避免提前拼接被过滤的日志。
不输出密码、认证 token 或完整认证页面。
