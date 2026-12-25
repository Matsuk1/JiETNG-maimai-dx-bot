# JiETNG 三端命令表

LINE、QQ 官方机器人、Discord 共用以下命令。Discord 频道可使用 `/bind`，回复仅本人可见。QQ 群内可使用本人专属绑定按钮，其他账号操作请私聊。QQ 群聊和 Discord 服务器频道发送文字命令时，先 @机器人。Discord 还可以选择斜杠命令，进阶文字命令可填入 `/jietng`。

## 常用操作

| 命令或例子 | 用途 |
| --- | --- |
| `bind` | 关联当前客户端。已关联时可继续绑定游戏，已绑定游戏则打开账号设置 |
| `settings` | 打开账号设置，调整偏好、更换绑定、解绑或管理客户端 |
| `sync` | 同步本人已绑定的游戏成绩。支持私聊和群聊，群聊仅显示同步状态 |
| `recent` | 最近游玩，发 `recent 2` 查看第 2 页 |
| `song L9` | 按曲名搜索，群聊无需注册 |
| `rcd Last Samurai` | 查自己的单曲成绩 |
| `rand 14+` | 随机选一首 14+ 级谱面，也可只发 `rand` |
| `prog 14 sss` | 查 14 级 SSS 达成进度 |
| `plate 真極` | 查姓名框进度 |
| `friends` | 查游戏好友 |
| `ocr` | 群聊无需注册。优先识别同一会话中你在命令前 30 秒内发的最后一张图。没有图片时，自动识别你在命令后 30 秒内发的第一张图。QQ 群和 Discord 频道发图时请 @机器人。Discord 也可直接在 /ocr 中附图。 |
| `notice` | 查看最新公告。开启投票时可通过按钮或输入 `vote 公告ID support`、`vote 公告ID oppose` 投票 |
| `help` | 打开官网命令列表 |

在 QQ 群里 @机器人发送 `bind`，点绑定按钮，在官网确认后，5 分钟内回到原群 @机器人发送页面生成的验证命令。请勿发送他人提供的命令。如果 QQ 无法显示按钮，可改用私聊。

首次在 QQ 私聊发送 `bind` 后，点开专属链接，在官网登录或注册并确认关联。链接限本人使用，15 分钟内有效，不能重复使用。LINE 和 Discord 从各自的授权页进入。Discord 也可在频道里 @机器人发送 `bind`，频道内显示按钮，仅发起人点击后会收到授权入口。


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

示例 `b50 -diff mas -lv 13+ -pg 2` 按难度和等级筛选并取第 2 页。Discord 把筛选条件填进 options。

## 进阶文字命令

| 功能 | 示例 |
| --- | --- |
| 成绩摘要、等级成绩 | `scores`、`rcds 14+ 2` |
| 谱面详情、等级列表、版本 | `info Last Samurai`、`lv 13+`、`ver PRiSM` |
| 按曲师、谱师、BPM 查歌 | `artist Nanahira`、`designer Jack`、`bpm 120-180` |
| 进度筛选 | `prog 14 sss -uc`、`plate 真極 -up`。在末尾三选一，省略显示全部。`-uc` 未达成（含未游玩）、`-up` 未游玩、`-c` 已完成 |
| 好友成绩和排名 | `fr 12345654321`、`rank`、`rank jp`、`rank intl` |
| Rating 和判定分值 | `rc 13.6`、`calc 500 50 80 20 30`，数字依次为 TAP、HOLD、SLIDE、TOUCH、BREAK |
| 图片工具 | `ocr -details`、`info`。校正使用机器人返回的 `fix-ocr` 模板 |
| 服务状态 | `status` |
| 私聊导出 | `export json`、`export xml` |

## 旧入口如何处理

- `link` 合并到 `bind`，`rebind` 和 `unbind` 转到 `settings`。发命令本身不会解除绑定或删除成绩。
- `account` 归入 `settings`，`update` 和 `maimai update` 归入 `sync`。统一使用前缀，例如 `info L9`、`record L9`、`prog 14 sss`、`plate 真極`。截图识别改用 `ocr`。
- 文字缩写包括 `rcd`（record）、`rcds`（records）、`rand`（random）、`fr`（friend-rcd）。Discord 可通过 `/jietng` 使用这些缩写。

## LINE 专属

- `menu` 刷新当前账号的菜单。
- 发送位置消息即可查询附近机厅。
