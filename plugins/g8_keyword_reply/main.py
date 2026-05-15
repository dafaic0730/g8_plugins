# 我独自保底
# 交流反馈群1047408517
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api.message_components import Image as AstrImage
from pathlib import Path
import os

KEYWORD_RULES = {
    "【测速功能】当前为测试版，仅支持团战6人测速。 \n🤖@机器人 \n发送“测速”二字[空格]任意一个你的角色和对应速度，以及行动值截图，支持外号。确保测速和图片是同时发送的。\n📱 手机端无法同时发图和文字？\n请在【关闭简洁模式】后，进入【QQ设置 -> 通用 -> 图片、视频文件和通话 -> 发图方式】，修改为【半屏相册】。\n🧐有拉条、推条的情况请输入文字进行修正，括号内为可选项\n（我方/敌方）某某角色拉条x% \n（我方/敌方）某某角色推条x%\n🌰示例：\n测速[空格]暗llb160\n测速[空格]暗llb160[空格]暗llb拉条40%[空格]AOI被推条15%": 
    ["1001", "测速", "测速度", "1001.测速"],
    
    "【团战作业】\n使用说明：\n🤖@机器人 \n发送 “团战作业” 以及对应的三个角色，支持外号，机器人返回前二十团数据集里的团战作业 \n 也可以在三个角色之后再次添加 1-3 个角色作为进攻角色，系统会筛选只有这 1-3 个角色的阵容。\n添加“-角色名字”（减号）的话，将排除指定角色出现在推荐阵容中。 \n🌰示例：\n团战作业[空格]光代练[空格]AOI[空格]大哥 \n团战作业[空格]光代练[空格]AOI[空格]大哥[空格]异变\n团战作业[空格]光代练[空格]AOI[空格]大哥[空格]-大哥": 
    ["1002", "团战作业", "作业", "抄作业", "1002.团战作业"],
    
    "【热门防守】\n使用说明：\n🤖@机器人 \n发送 “热门防守”，获得前二十团最近两个月以内的前 10 热门防守角色和前 10 热门防守阵容。\n加上角色名字的话，获得该角色的防守热度排名和前 10 热门防守阵容，支持最多输入 3 名角色。\n添加“-角色名字”（减号）的话，将排除指定角色出现在推荐阵容中。\n🌰示例：\n热门防守 \n热门防守[空格]大哥\n热门防守[空格]大哥[空格]-aoi": 
    ["1003", "热门防守", "防守", "1003.热门防守"],
    
    "【热门进攻】\n使用说明：\n🤖@机器人 \n发送 “热门进攻”，获得前二十团最近两个月以内的前 10 热门进攻角色和前 10 热门进攻阵容。\n加上角色名字的话，获得该角色的进攻热度排名和前 10 热门进攻阵容，支持最多输入 3 名角色。满3名角色额外输出该阵容最经常打的阵容。\n添加“-角色名字”（减号）的话，将排除指定角色出现在推荐阵容中。\n🌰示例：\n热门进攻 \n热门进攻[空格]大哥\n热门进攻[空格]大哥[空格]-水琴\n热门进攻[空格]大哥[空格]AOI[空格]水琴": 
    ["1004", "热门进攻", "进攻", "1004.热门进攻"],
    
    "【月度战报】\n使用说明：\n🤖@机器人 \n发送 “月度战报”以及游戏名字或者UID（请勿同时发送名字和UID），等待60-100秒获取30天内的月度战报\n🌰示例：\n月度战报[空格]玩家名字\n月度战报[空格]玩家UID": 
    ["1005", "月度战报", "战绩查询", "1005.月度战报"],
    
    "【团战梯度】\n使用说明：\n🤖@机器人 \n发送 “团战梯度”，获取根据前二十团最近两个月以内的团战数据依据胜率和出场次数计算出来的榜单，结果仅供参考，并不代表真实强度。": 
    ["1006", "1006.团战梯度"],

    "【竞技场排行】\n使用说明：\n🤖@机器人 \n发送 “竞技场排行”，获取由前百玩家近一个月内防守角色数据，出场率表示当前时间段前百玩家有多少使用了这个角色上防守，近期胜率表示近30天内场次的防守成功率": 
    ["1011", "1011.竞技场排行"],

    "【查询角色、羁绊】\n使用说明：\n⚠️该功能为测试版，查询羁绊未完整暂未上线。\n🤖@机器人 \n发送角色名字或代号，获取对应角色的介绍\n发送羁绊名字或代号，或者xx羁绊（xx为角色名字或外号），获取对应羁绊的介绍\n🌰示例：\n扎哥\n扎哥羁绊\n怂证": 
    ["1012", "1012.查询角色、羁绊"],

    "【版本前瞻】\n使用说明：\n⚠️该功能为测试版。羁绊前瞻未上线\n🤖@机器人 \n发送 “角色前瞻”或 “羁绊前瞻”，获得未来即将登场的角色和羁绊。\n🌰示例：\n扎哥\n扎哥羁绊\n怂证": 
    ["1013", "1013.版本前瞻"],

    "【查询投票】\n使用说明：\n🤖@机器人 \n发送 “查询投票”，获取由前十投票数量排行。加上角色名字的话，获得该角色的排行。\n🌰示例：\n查询投票[空格]露比": 
    ["1014", "1014.查询投票"],

    "【抽卡模拟】\n使用说明：\n🤖@机器人 \n发送 “签到” 领取每日奖励 \n 发送 “普池/限定/黄票n连抽”进行对应的抽奖，支持1~100连抽，支持中文或阿拉伯数字 \n 发送 “团长信息” 查看当前累计 \n 发送 “团长排行” 查看当前群聊等级排行和欧气排行 \n 发送 “修改名字”和需要更改的名字，绑定成功则返利提升 \n 发送 “修改头像” 和图片，绑定成功则返利提升\n 发送 “绑定qq”  和qq号，可以与私聊版互通，绑定成功则返利提升 ": 
    ["1021", "抽卡模拟", "抽卡", "绿票十连", "1011.抽卡模拟"],

    "你好！我是星陨助手，很高兴为您服务！发送“帮助”获得教程列表。": 
    ["你好", "hello", "hi", "在吗"],
    
    "⚠️请在@时确保为手动@，复制@无法生效\n💬交流反馈群1047408517\n🤖@机器人后 发送对应的'数字'了解详细和指令\n①团战功能\n　1001.测速\n　1002.团战作业\n　1003.热门防守\n　1004.热门进攻\n　1005.月度战报\n　1006.团战梯度\n②查询功能\n　1011.竞技场排行　\n　1012.查询角色、羁绊\n　1013.版本前瞻\n　1014.查询投票\n③娱乐功能\n　1021.抽卡模拟": 
    ["菜单", "帮助", "help", "功能", "指令"]
}

@register("g8_keyword_reply", "我独自保底", "大模型拦截与关键词回复", "1.3.0")
class DefaultMenuPlugin(Star):

    def __init__(self, context: Context):
        super().__init__(context)
        
        self.match_dict = {}
        for reply, keywords in KEYWORD_RULES.items():
            for kw in keywords:
                self.match_dict[kw] = reply

    @filter.event_message_type(filter.EventMessageType.ALL, priority=-10)
    async def on_unhandled_message(self, event: AstrMessageEvent):

        is_allowed = False

        if type(event).__name__ == 'QQOfficialMessageEvent':
            is_allowed = True

        elif hasattr(event, 'message_obj') and hasattr(event.message_obj, 'self_id'):
            if str(event.message_obj.self_id) == os.getenv("G8_KEYWORD_BOT_QQ", "YOUR_BOT_QQ"):
                is_allowed = True

        if not is_allowed:
            return

        if getattr(event, '_has_send_oper', False):
            return

        user_msg = event.message_obj.message_str.strip()

        if user_msg == "角色前瞻":
            preview_path = Path(__file__).resolve().parent.parent.parent / "plugin_data" / "g8_shared" / "intros" / "preview.png"
            event.stop_event()
            yield event.chain_result([AstrImage.fromFileSystem(str(preview_path))])
            return

        if user_msg in self.match_dict:
            reply_text = self.match_dict[user_msg]
            event.stop_event()
            yield event.plain_result(reply_text)
            return

        event.stop_event()
        menu_text = "指令错误，@机器人发送'帮助'查看教程列表"

        yield event.plain_result(menu_text)