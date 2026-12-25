# JiETNG 玩家平台候选版

适用 Linux amd64。发布包只包含程序、曲库资源和文档。业务数据沿用服务器的 MySQL、data 目录、背景和配置。不要将本地演练数据库写回服务器。

## 身份与授权

- 每个旧用户建立随机 UUID v4。游戏数据沿用原存储键，保留旧记录、背景文件和个人导入令牌。每个 JiETNG 账号只有一份游戏数据，profile_id 与 account_id 相同。映射写入数据库后保持稳定。不同演练数据库分配的 UUID 不会带到生产环境。
- accounts 与 account_identities 分别保存统一账号和已验证的平台身份。每个平台身份只绑定一个账号。只有存量 LINE 格式且未由开发者代建的账号自动关联。在官网使用原 LINE 账号登录即可访问原档案。用 bind 关联客户端，用 settings 管理账号。详见[三端命令表](CHAT_COMMANDS.md)。不会按昵称合并。
- v2 仅保留个人导入，使用开发者令牌的客户端需迁移。新应用按 oauth-v3.md 重新申请授权。连接新平台可访问整个账号，OAuth 应用只能访问玩家授权的档案及权限。
- 新建的表随原数据库一起备份。不要单独丢弃 accounts、account_identities、game_profiles、player_logins、player_tickets、channel_locales、player_limits、player_history、player_friends、oauth_apps、oauth_sessions 和 oauth_used_refresh。
- 取消关注保留账号。保留网页登录或第三方授权的账号受到删除保护。解除游戏绑定只移除当前档案的登录信息、导入令牌和 OAuth 权限。

## 运行

内核、LINE、QQ 和 Discord 使用同一镜像，分别在独立容器中运行。Discord 主动连接网关，无需开放额外端口。全新安装时将 DISCORD_BOT_TOKEN 提供给 configure.py，在 --enable 后列出 line qq discord。已有安装保留 private/discord.env 和内核中对应的独立密钥。启动 Discord 容器前停止同一机器人的宿主机进程。出现 Discord gateway ready 并核实命令数量后再停用旧进程自启。

1. 确认 Docker Engine 和 Compose 可用。将独立域名指向候选反向代理，双域部署按 [官网与玩家中心](SITE.md) 分流，单域部署参考 nginx.platform.conf。网关监听 5010、5011、5012，分别用于 LINE、QQ 和微信，内核监听 5000。全部只绑定本机。代理须覆盖客户端转发头并拒绝外部访问 /internal/。配置 HTTPS，关闭含凭据路径的访问日志。
2. 在发布目录核对校验和、加载本地镜像并解包曲库。web/base.css 挂载到内核，简中首选苹方。管理密钥和私有配置必须与程序分开保存。
3. 在原服务器运行 configure.py。origin 填入实际公开服务的 HTTPS 根地址。默认从已有 config.json 读 LINE 凭据。生成的 private 目录权限为 0700，程序不会覆盖已存在的目录。使用不同项目根路径时要同时设置 JIETNG_ROOT 和 --root。
4. 下方最后一条命令仅在维护窗口内执行。先停止旧版写入，重新备份数据库与用户文件，核对快照可恢复性、权限和容量。确保原端口已释放并保留旧服务配置。

```sh
sha256sum -c SHA256SUMS
docker load -i platform-amd64.tar.gz
tar -xzf noteshub.tar.gz
python3 configure.py --origin https://jietng.org --api-origin https://endpoint.jietng.org --site --enable line qq discord
docker compose --profile line --profile qq --profile discord config --format json | python3 check_channels.py
docker compose --profile line --profile qq --profile discord up -d
```

切换端口前先执行上面的配置检查，确保所有网关都指向新内核，且内核的 JIETNG_LINE_GATEWAY_URL 指向同一版本的 LINE 网关。检查失败时停止切换。Compose 展开后的配置含有密钥，只通过管道传给检查脚本。

核心会在接收请求前补齐映射。重复执行不会给已有账号重新编号。检查以下查询，另核对成绩、角色权限、LINE 旧入口、LIFF、网站登录、同步和导入。若在开放写入前失败，停止新服务并恢复旧服务。开放写入后必须先核对新账号和新增写入，不能直接覆盖数据库。

```sql
SELECT COUNT(*) AS missing_profiles FROM users u LEFT JOIN game_profiles p ON u.user_id=p.user_id WHERE p.profile_id IS NULL;
SELECT COUNT(*) AS accounts FROM accounts;
SELECT provider, COUNT(*) FROM account_identities GROUP BY provider;
SELECT COUNT(*) AS best FROM best_records;
SELECT COUNT(*) AS recent FROM recent_records;
```

## 客户端

详见 [客户端接口 v3](channels-v3.md)。各平台独立持有自己的密钥。所有网关与内核应成套升级。内核单进程管理待领任务，升级前等待在途任务完成。

LINE 网关独占 Webhook、LIFF、加好友入口及 LINE API。内核镜像不含 LINE SDK。configure.py 将 Secret 和 Access Token 单独写入 private/line.env，从 private/core.json 中排除它们。网关不挂载数据库配置、素材目录或用户数据。禁用 LINE 时使用 --enable 后不传平台名，启动 Compose 时不附带 profile。

- 网关验签后逐条分发。私聊玩家中心、登录、关联、语言、档案、成绩和搜索使用 /internal/v3/channels/line。首次关注可选择登录或关联已有账号。
- 文字、操作和位置统一调用 /internal/v3/channels/line/commands。取消关注使用 disconnect，LIFF 换取临时链接使用 access。入群欢迎和已读由网关本地处理。
- scores 打开可翻页的 Best 50。直接发送 b50 或 best50 获取整张成绩图。update、maimai update 和同步按钮统一进入网络任务队列。回复图片发送 ocr、ocr -details、crop 或 info 使用引用图。
- 内核按绑定关系解析当前档案，处理命令、插件、权限和队列。网关从 result 一次性领取后台结果，用本地回复令牌发送消息。Flex、快捷回复和菜单选择都在网关完成。内核通过 /internal/line/ 下的 push、content、loading、profile、account、disconnect 回调获取素材或通知状态。双向接口只接受当前渠道的内部密钥，公网反代须屏蔽 /internal/。
- LINE 网关保持单个 Gunicorn worker。内存最多保留 10,000 个事件 ID，去重窗口一小时。在途事件会随网关重启丢失。升级前先暂停接入、等待任务完成。网关队列满时返回 503。LINE 侧应启用失败重投。
- LIFF ID Token 只交给网关验证。已有 LIFF URL 中的 token 不用于授权，网关按当前登录用户重新申请操作链接。绑定页、设置页、导出与图片地址仍由内核处理。
- 开放流量前确认内核 /linebot/webhook 和 /linebot/liff 均返回 404。网关对未签名的 Webhook 请求返回 401。LINE 控制台验证、正式菜单、真实 LIFF 登录和消息投递需在接入对应渠道后确认。

### LINE 快捷菜单

五种语言共用一套布局和操作，每种语言包含 start、main、extra 和 profile 四页。沿用已发布菜单时，从当前发布目录保留 `private/line.env` 中的 `LINE_MENUS` 和 `private/menus-*.json`，避免使用旧配置覆盖现有绑定。

更新菜单时，在包含 `scripts/setup_rich_menu.py`、`scripts/publish_line_locale.py` 和 `assets/richmenu/` 的目录中运行发布脚本。准备好受保护的 `private/` 目录、Pillow 和 requests，并通过环境变量提供 LINE_ACCESS_TOKEN 和 LIFF_ID。

1. 依次对 zh、zh-tw、ja、ko、en 运行 `python3 scripts/publish_line_locale.py <语言> stage`。全新一批菜单使用独立发布目录。脚本校验并上传图片，将新 ID 和先前别名保存到 `private/menus-<语言>.json`。同一目录重试会复用本批已有的 ID。
2. 将每份文件中的 `menus` 写入备用网关 `LINE_MENUS` 的对应 `menus[语言]`，保留其余配置。验证备用网关并切换入口后，依次执行同一脚本的 `activate` 操作并核对别名。
3. 更改别名后，已有用户仍可能保留旧菜单。按账号的语言和绑定状态分组，将每种语言的 JSON 对象 `{"main":[],"start":[]}` 填入相应 LINE 用户 ID，通过服务器本机管道送入 `link` 的标准输入。使用相同输入执行 `verify` 抽查每组前五名。不要在日志中记录用户 ID、令牌或环境文件。保留旧菜单以便回滚。


QQ 和微信按需启用。首次配置前通过安全环境提供 QQ_APP_ID、QQ_SECRET 和 WX_APP_ID、WX_SECRET，--enable 后添加 qq wechat，Compose 同时启用对应 profile。[QQ 机器人](QQ.md) 使用 /qq/webhook，微信小程序使用 /wechat/session 和 /wechat/command。微信项目位于 wechat.tar.gz，提交前配置实际小程序 AppID 和请求域名。上线前需验证官方回调、消息配额、可用链接域名和真实设备。客户端聊天文本字体由各平台控制。

## 构建

在源码目录执行以下命令。新发布目录还需复制 deploy/compose.platform.yaml 为 compose.yaml，复制 configure.py、nginx.platform.conf 和 assets/noteshub/base.css 至对应路径，后者位于 web/base.css。若要重新生成菜单，先用 `python -m playwright install chromium` 安装矢量图标渲染所需的浏览器，再在有苹方字体的 macOS 上运行 `python scripts/generate_rich_menu_assets.py`。其余语言使用仓库中的 NotesHub Sans。

```sh
docker buildx build --platform linux/amd64 --load --provenance=false -t jietng:channels-20261225 .
docker save jietng:channels-20261225 | gzip -1 > platform-amd64.tar.gz
python3 scripts/package_noteshub.py ../NotesHub/web/public/data /tmp/jietng-catalog/noteshub
```

### NotesHub 曲库

生产环境由宿主机的 `jietng-noteshub-sync.timer` 每周检查一次 NotesHub 发布清单，按服务器本地时间在周一零点触发，随机延迟不超过两分钟，错过的任务在开机后补跑。控制台仍可手动更新。更新器使用独立的动态系统用户，只访问 NotesHub 的公开曲库。内核只读挂载整个版本目录。更新不需要重启 Docker、LINE 网关或数据库。

同步时将 `regionalSongs` 按原位置合并到 `songs`，再逐一核对谱面文件与曲目 ID。区域限定曲只在 `scoreRegions` 指定的服务器中显示。

在宿主机源码目录安装时，确保 `/usr/bin/python3` 能导入 requests 和支持 WebP 的 Pillow。首次运行可以把已有的 `index.json` 和 `covers/` 复制到 `/opt/jietng-noteshub/seed/` 复用封面。同步脚本按文件名复用已有封面，新增的封面会从发布站下载并解码校验。

```sh
install -d -m 0755 /opt/jietng-noteshub/scripts
install -m 0644 scripts/package_noteshub.py scripts/sync_noteshub.py /opt/jietng-noteshub/scripts/
install -m 0644 deploy/jietng-noteshub-sync.service deploy/jietng-noteshub-sync.timer /etc/systemd/system/
systemctl daemon-reload
systemctl start jietng-noteshub-sync.service
cat /var/lib/jietng-noteshub/current/release.json
systemctl enable jietng-noteshub-sync.timer
systemctl restart jietng-noteshub-sync.timer
```

在 Compose 项目的环境文件中保留 `JIETNG_NOTESHUB_ROOT=/var/lib/jietng-noteshub`，容器内保持 `JIETNG_NOTESHUB_DATA=/opt/noteshub`。挂载父目录，避免 Docker 固定到某一版的实际路径。每次读取先解析 `current`，同一次查询的索引和详情使用同一份数据。

脚本比较谱面包 SHA-256、别名和国际版定数。变更时先验证长度、摘要、索引、曲目 ID、详情和封面，再确认发布源没有变化并原子替换相对软链接。曲目数一次下降超过 10% 会中止更新。同步失败时原有曲库继续服务，下次定时任务重试。保留当前和上一版。通过以下命令检查运行情况或立即重新同步。

```sh
systemctl list-timers jietng-noteshub-sync.timer
journalctl -u jietng-noteshub-sync.service -n 30 --no-pager
systemctl start jietng-noteshub-sync.service
```

离线部署可继续使用上面的打包命令，将输出目录整体放到 Compose 项目的 `./noteshub`，并省略 `JIETNG_NOTESHUB_ROOT`。自动和离线两种方式都只保留曲目、谱面统计、别名、国际版定数和封面，不打包音频或逐个音符数据。

曲库按 NotesHub 原顺序展示。搜索和历史成绩链接也会补查 JiETNG 地区数据。成绩使用的旧 ID 与 NotesHub 数字 ID 分开解析，宴谱的不同版本和左右谱会保留各自的 ID。两边都没有对应谱面时仍保留成绩，不自动关联同名原曲。更新前可用隔离数据库运行 `tests/test_accounts.py` 和 `tests/test_platform.py` 核对链接和语言。

### 版本自动核对

手动更新和每周更新共用后台任务。日服读取 NotesHub AddVersion，国际服读取官方 MASTER 版本列表。仅当曲名、谱面类型和目标谱面都能唯一匹配时自动写入对应区服的版本文件。查询失败时保留原版本。

线上部署时给 core 叠加 `deploy/compose.catalog.yaml`。服务器上的 `/etc/jietng/catalog/account.json` 只包含字符串字段 `id` 和 `password`，属主 root，权限 0600。无需在网页输入凭据。未提供文件的离线部署只能使用 48 小时内的有效国际服缓存。

在已有 NotesHub 同步服务的主机创建 root 专用目录 `/var/lib/jietng-catalog-refresh`（0700），安装同目录下的 `jietng-catalog-refresh.path` 和 `.service`，启用 path 单元。更新时通过随机请求编号等待宿主机同步完成。每小时同步发现新曲包后，运行中的内核也会自动核对。
