# JiETNG 官网与玩家中心

| 主机 | 内容 |
| --- | --- |
| `jietng.org` | 未登录访问根路径直接进入登录页，登录后显示个人主页。旧版首页地址统一回到根路径。指南、命令、书签、`/player/apps`、`/player/api`、`/oauth/authorize` 和 `/linebot/liff` 同源。 |
| `endpoint.jietng.org` | `/linebot/webhook`、OAuth 服务发现、令牌交换和撤销、v3 API、个人导入及书签图片接口。 |

## 构建与切换

1. 在仓库根目录执行 `npm --prefix docs ci` 、`python3 bookmarklet/build.py`、`npm --prefix docs run docs:build` 和 `python3 -m deploy.build_errors docs/.vitepress/dist`。将 `docs/.vitepress/dist/` 发布到独立目录，核对后将 `/var/www/jietng/site` 指向该目录。只发布构建结果，使用全新目录，避免遗留旧命令页。使用指南、隐私政策和书签安装页由内核提供，静态目录只保留书签脚本、错误页、许可证和 OAuth 文档等资源。Logo 和字体由内核的 `/static/` 供应。
2. 为两个主机配置有效 HTTPS。分别在对应的 Nginx server 块内引入 `nginx.site.conf` 和 `nginx.endpoint.conf`。模板中的 5000 和 5010 分别是内核与 LINE 网关端口，使用候选容器时改成它们的本机监听端口。仅对静态资源缓存。根路径、登录、授权、回调、玩家数据和 API 不得使用共享缓存。
3. 在新容器的现有 core.env 中设置以下三项。保留数据库、密钥、绑定数据和原有客户端注册。新安装可用 `configure.py --origin https://jietng.org --api-origin https://endpoint.jietng.org --site --enable line`。旧部署请勿重新生成凭据。

```dotenv
JIETNG_PUBLIC_URL=https://jietng.org
JIETNG_API_URL=https://endpoint.jietng.org
JIETNG_SITE_ENABLED=1
```

已有安装要将 core.json 中的 domain 设为 jietng.org，urls.support_page、LINE 网关 SUPPORT_PAGE 和 LINE_MENUS 里的 support_url 指向 https://jietng.org/guide/getting-started 。保留已发布的菜单 ID、LIFF ID 和独立的对象存储地址。修改挂载文件或环境变量后重建对应容器。

4. 在候选环境核对官网三语言路径、登录后根路径、账号页返回、API 发现和权限。API 主机的 `/api/v3/me` 未认证返回 401，`/player/security`、`/admin` 和 `/internal/` 返回 404。授权端点在官网，旧 SDK 从 API 主机发起的授权 GET 会保留查询参数并跳转。所有代码交换和刷新都发到 API 主机。
5. 在 LINE 控制台将 LIFF 入口设为 `https://jietng.org/linebot/liff`，Webhook 设为 `https://endpoint.jietng.org/linebot/webhook`。验证真实登录和回调后再替换旧入口。不同主域名无法共用登录 Cookie，旧会话在原域名继续使用。保留旧域名和原实例以支持已签发链接与回退。
6. 回退时恢复原反向代理和 LINE 入口，停用新的主机分流。单域部署保留原 JIETNG_PUBLIC_URL，移除 JIETNG_API_URL 和 JIETNG_SITE_ENABLED。不要覆盖数据库。

## OAuth 写入权限

用户在 `/player/developer` 填写开发目的，管理员在 Dashboard 的开发者审核页面批准后成为开发者，随后可直接创建只读应用。`/player/apps` 仅管理对第三方应用的授权。向内核的私有环境文件添加 JIETNG_RESEND_KEY 和 JIETNG_MAIL_FROM（仅地址）。不向网关或前端提供密钥。仅在登录用户在账号设置中主动绑定邮箱并点击发送时发信，验证码十分钟后失效。初始化模块通过 modules.accounts.init_accounts() 创建审核表。运维人员在内核容器内检查申请，以 client_id 和单个权限为单位操作。

```sh
python -m modules.platform.review list
python -m modules.platform.review approved CLIENT_ID records.write
python -m modules.platform.review rejected CLIENT_ID sync
```

拒绝已通过的权限也会撤销持有该权限的应用会话。玩家仍需亲自授权应用。

## 内核控制台

部署 nginx.dashboard.conf 并将上游端口对齐当前内核。内核设置 JIETNG_DASHBOARD_HOST=dashboard.jietng.org，内核和网关设置 JIETNG_DASHBOARD=1。分配独立的 JIETNG_DISCORD_KEY，在同机 Discord 服务中用 CHANNEL_KEY 引用。所有实例使用统一数据库。切换网关时避免并行启动两个 Discord 会话。仅在首次迁移时向 deploy/migrate_discord.py 的标准输入提供可信的旧机器人记录，核对结果仅显示数量。备份排除 channel_messages，会话在七天后自动清理。
