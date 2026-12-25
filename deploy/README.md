# JiETNG 账号迁移与容器部署

当前玩家平台版本使用 [平台部署说明](./PLATFORM.md)。本页保留第一阶段账号迁移的部署记录。

## 数据归属

- `accounts.account_id` 为 UUID v4，`accounts.user_id` 指向原有存储键。新原生账号直接用 UUID 作为存储键。现有成绩、授权、背景、导入令牌和事件保留原键。
- `account_identities` 对平台与外部 ID 的组合、账号与平台的组合分别设置唯一约束。旧账号只有在 ID 符合 LINE 格式且不是由开发者 Token 创建时才自动关联。Discord 的本地链接和原授权继续有效。
- LINE 事件验签或 LIFF 验证后才解析身份。取消关注保留数据。原来的删除账号操作仍会删除账号及成绩。第三方关联须先由客户端确认两侧身份，再使用内核的 `link_verified_identity`。没有向外开放任意绑定接口。
- 首次启动新建两张表，按每批 250 个缺失账号写入。失败时停止启动，修复后可重复执行。启动和周期任务不再清除未绑定账号。日常备份应包含两张新表。

## 运行

请按 [部署说明](./PLATFORM.md) 生成内核和独立网关各自的配置，校验发布包并启动对应 Compose 服务。仓库中的 compose.yaml 引用 compose.platform.yaml。发布目录中的 compose.yaml 是可直接使用的完整配置。
