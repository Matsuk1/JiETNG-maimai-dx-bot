# JiETNG

[简体中文](README.md) · [English](README_EN.md) · [日本語](README_JP.md)

JiETNG 为日服和国际服玩家提供查分、成绩同步、图片生成、好友查询、截图识别和导入导出。网页、LINE、Discord、QQ 共用账号 UUID 和成绩。微信适配器按需启用。

[玩家中心](https://jietng.org) · [使用指南](https://jietng.org/player/guide) · [API 文档](https://jietng.org/player/api) · [管理员控制台](https://dashboard.jietng.org)

## 项目结构

| 模块 | 职责 |
| --- | --- |
| [内核](modules/README.md) | 账号和平台身份、成绩、NotesHub 曲库、命令、后台任务和图片 |
| [消息网关](docs/channels-v3.md) | 验证事件、调用内部接口、生成平台消息。网关密钥按平台隔离 |
| [网页与控制台](deploy/SITE.md) | 邮箱或第三方登录、授权、命令管理、审核、会话和运维 |
| [OAuth API](docs/oauth-v3.md) | 外部应用使用授权码和 PKCE。另有 [Python SDK](client/README.md) 和 [接口速查](API_QUICK_REFERENCE.md) |

## 运行与部署

1. 按[部署说明](deploy/PLATFORM.md)准备数据库、曲库、私有配置和镜像。已有实例先备份数据库和用户文件，保留原有存储键及账号映射。
2. 内核使用 `main:app`。LINE、[QQ](deploy/QQ.md) 和 [Discord](discord_bot/README.md) 由独立进程处理。仅启用配置完成的平台。内部接口不对外开放。
3. 核对[域名和反向代理](deploy/SITE.md)，分别检查登录、Webhook、令牌交换与成绩导入。管理员从独立域名根路径进入控制台。

## 开发与测试

用 `modules.application.create_app()` 创建测试实例。直接导入 `main` 会启动服务。运行 `ruff check .` 和 `python -m pytest tests -q`。数据库用例需要独立的 `JIETNG_TEST_MYSQL_SOCKET`，浏览器用例需要 Chromium 和 `JIETNG_RENDER_TESTS=1`。见 [QQ 验证范围](deploy/QQ.md#本地验证)。

## 贡献指南

欢迎提交 Issue 和 Pull Request！

### 开发流程

1. Fork 本仓库
2. 创建特性分支：`git checkout -b feature/your-feature`
3. 提交更改：`git commit -am 'Add some feature'`
4. 推送分支：`git push origin feature/your-feature`
5. 提交 Pull Request

### 代码规范

- 遵循 PEP 8 编码规范
- 添加类型注解
- 编写文档字符串
- 提交前运行测试（如有）

---

## 许可证

**Copyright © 2025 - 2026 Matsuki. All Rights Reserved.**

本软件为专有软件，保留所有权利。未经版权所有者明确书面许可，严禁复制、修改、分发或使用本软件。

详见 [LICENSE](LICENSE) 文件。

---

## 致谢

- [LINE Messaging API](https://developers.line.biz/) - 消息平台
- [Maimai DX](https://maimai.sega.jp/) - SEGA 原版游戏
- [DXRating](https://github.com/gekichumai/dxrating) - 歌曲数据来源
- [arcade-songs](https://arcade-songs.zetaraku.dev) - 音游歌曲数据库
- 所有贡献者和用户

---

## 联系方式

- **项目地址**：https://github.com/Matsuk1/JiETNG
- **问题反馈**：https://github.com/Matsuk1/JiETNG/issues
- **LINE Bot**：[@299bylay](https://line.me/R/ti/p/@299bylay)

---

<div align="center">

**如果觉得这个项目有帮助，请给个 Star！**

由 [Matsuk1](https://github.com/Matsuk1) 制作

</div>

图片生成与部署说明：[HTML/CSS 图片渲染](IMAGE_RENDERING.md)。
