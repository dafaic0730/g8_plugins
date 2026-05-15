# 星陨计划(G8) AstrBot 插件合集

这是星陨计划(G8)相关的 AstrBot 插件公开整理版，包含抽卡模拟、团战查询、测速、角色查询等常用功能。

## 插件列表

| 插件 | 功能 |
| --- | --- |
| `g8_gacha` | 抽卡模拟、签到、团长信息和群内排行。 |
| `g8_speed` | 通过行动值截图和角色速度，计算双方行动速度。 |
| `g8_gear_analyzer` | 识别装备截图，生成装备评分和角色适配报告。 这个项目还未做完。|
| `g8_gvg_monthly_report` | 查询玩家近 30 天 GVG 进攻/防守战报。 |
| `g8_gvg_top20` | 查询前二十团 GVG 数据、热门阵容和团战作业。 |
| `g8_intro` | 查询角色、羁绊和版本前瞻相关图片资料。 |
| `g8_jjc` | 统计竞技场热门防守角色和阵容。 |
| `g8_keyword_reply` | 关键词菜单和功能说明回复。 |
| `g8_vote` | 查询角色投票榜单和指定角色排名。 |
| `g8_web_unpack` | 监控并执行 G8 Web 解包流程。 |

## 安装方法

1. 安装 AstrBot，并确认机器人可以正常启动。
2. 安装依赖：

```bash
pip install -r requirements.txt
```

3. 将 `plugins/` 下需要使用的插件目录复制到 AstrBot 插件目录。
4. 准备共享资源目录 `plugin_data/g8_shared`，其中需要包含角色别名、头像、解包资源等插件运行所需文件。
5. 需要访问游戏接口的插件请自行配置账号凭证。公开版默认使用环境变量占位，例如：

```bash
G8_JJC_AID=YOUR_AID
G8_JJC_SESSION_ID=YOUR_SESSION_ID
G8_GVG_AID=YOUR_AID
G8_GVG_SESSION_ID=YOUR_SESSION_ID
G8_GVG_MONTHLY_AID=YOUR_AID
G8_GVG_MONTHLY_SESSION_ID=YOUR_SESSION_ID
G8_KEYWORD_BOT_QQ=YOUR_BOT_QQ
G8_UNPACKED_DIR=path/to/g8unpacked
```

也可以按插件原有逻辑放置本地配置文件，例如 `accounts.json`、`admin_config.json` 等。

## 作者

作者：我独自保底  
交流反馈群：1047408517

如果这个项目对你有帮助，欢迎点个 ⭐ 支持一下～


