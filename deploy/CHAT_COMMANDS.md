# JiETNG 三端命令表

LINE、QQ 官方机器人、Discord 共用以下命令。个人账号操作请私聊。QQ 群聊和 Discord 服务器频道发送文字命令时，先 @机器人。Discord 还可以选择斜杠命令，进阶文字命令可填入 `/jietng`。

## 常用操作

| 命令或例子 | 用途 |
| --- | --- |
| `bind` | 关联当前客户端。已关联时打开账号设置，可继续绑定游戏 |
| `settings` | 打开账号设置，调整偏好、更换绑定、解绑或管理客户端 |
| `login` | 打开官网登录。QQ 仅打开登录页，不能凭 QQ 身份登录网页 |
| `update` | 同步成绩 |
| `recent` | 最近游玩，发 `recent 2` 查看第 2 页 |
| `song L9` | 按曲名搜索 |
| `record Last Samurai` | 查自己的单曲成绩 |
| `random 14 mas` | 随机选一首 14 级 MASTER，也可只发 `random` |
| `prog 14 sss` | 查 14 级 SSS 达成进度 |
| `plate 真極` | 查姓名框进度 |
| `friends` | 查游戏好友 |
| `rec` | 识别成绩截图。LINE、QQ 回复自己的截图，Discord 使用 `/rec` 附图 |
| `help` | 查看帮助和可用命令 |

首次在 QQ 私聊发送 `bind` 后，点开专属链接，在官网登录或注册并确认关联。链接限本人使用，15 分钟内有效，不能重复使用。LINE 和 Discord 从各自的授权页进入。

**附近机厅**仅在 LINE 直接发送位置消息时触发。QQ 官方机器人和 Discord 没有公开的原生位置消息字段。无需输入经纬度。

## 成绩图

斜杠菜单按第一列展示。别名用于文字命令，查询结果及筛选逻辑相同。

| 命令 | 文字别名 | 成绩范围 |
| --- | --- | --- |
| `b50` | `best50` | 旧曲 35 ＋ 新曲 15 |
| `b40` | `best40` | 旧曲 25 ＋ 新曲 15 |
| `b35` | `best35` | 旧曲前 35 |
| `b15` | `best15` | 新曲前 15 |
| `ab50` | `allb50` | 不分版本前 50 |
| `ab35` | `allb35` | 不分版本前 35 |
| `ap50` | `apb50` | AP / AP+ |
| `fdx50` | `fdxb50` | FDX / FDX+ |
| `r50` | `rct50` | 最近 50 次游玩 |
| `idlb50` | `idealb50` | 理想 B50 |
| `s50` | `sun50`、`寸止め`、`寸50` | 接近 100% 或 100.5% 的成绩 |
| `unknown` | — | 版本未知的谱面成绩 |

示例 `b50 -diff master -lv 13+ -page 2` 按难度和等级筛选并取第 2 页。Discord 把筛选条件填进 options。

## 进阶文字命令

| 功能 | 示例 |
| --- | --- |
| 成绩摘要、等级成绩 | `scores`、`14+ records 2` |
| 谱面详情、指定定数、版本 | `Last Samurai info`、`13.6 levels`、`PRiSM ver` |
| 按曲师、谱师、BPM 查歌 | `artist Nanahira`、`designer Jack`、`bpm 120-180` |
| 进度筛选 | `prog 14 sss -uc`、`plate 真極 -up`。可选 `-uc` 未完成、`-up` 未游玩、`-c` 已完成 |
| 好友成绩和排名 | `friend-rcd 1 b50`、`rank`、`rank jp`、`rank intl` |
| Rating 和判定分值 | `rc 13.6`、`calc 500 50 80 20 30`，数字依次为 TAP、HOLD、SLIDE、TOUCH、BREAK |
| 图片工具 | `rec -details`、`ai-rec`（需权限）、`ai-rec -details`、`crop`、`info`。校正使用机器人返回的 `fix-rcd` 模板 |
| 资料、语言、服务状态 | `profile`、`lang zh`、`status`。语言另有 `zh-tw`、`ja`、`ko`、`en` |
| 私聊导出 | `export json`、`export xml` |

## 旧入口如何处理

- `link` 合并到 `bind`，`rebind` 和 `unbind` 转到 `settings`。发命令本身不会解除绑定或删除成绩。
- `account` 归入 `login`，`sync` 和 `maimai update` 归入 `update`。旧的 `曲名 record`、`14 sss prog`、`真極 plate` 仍可用。
- 查歌结果中的曲目 ID 操作和公告投票由按钮完成。LINE 的 `refreshmenu` 仅用于维护菜单。
