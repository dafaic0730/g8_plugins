# 我独自保底
# 交流反馈群1047408517
import json
import asyncio
import sys
from pathlib import Path
import aiohttp
import time
import os
from datetime import datetime
from collections import Counter
from jinja2 import Template
from html2image import Html2Image
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register

shared_dir = str(Path(__file__).resolve().parent.parent.parent / "plugin_data" )
if shared_dir not in sys.path:
    sys.path.insert(0, shared_dir)
from g8_paths import SHARED_DIR, hero_head_icon_file_uri, load_role_nickname_table

_, _, CODE_TO_NAME = load_role_nickname_table()
_HERO_DATA_MTIME = 0

def _reload_hero_data():
    global CODE_TO_NAME, _HERO_DATA_MTIME
    try:
        from g8_paths import ROLE_NICKNAME_TABLE
        mtime = os.path.getmtime(ROLE_NICKNAME_TABLE)
        if mtime > _HERO_DATA_MTIME:
            _, _, CODE_TO_NAME = load_role_nickname_table()
            _HERO_DATA_MTIME = mtime
    except Exception:
        pass

import re
_CODENORM_RE = re.compile(r"^([HMB]\d{3})(\d)$", re.IGNORECASE)

def _safe_code_name(code):
    if code in CODE_TO_NAME:
        return CODE_TO_NAME[code]
    m = _CODENORM_RE.match(code)
    if m:
        base, form = m.group(1).upper(), m.group(2)
        sep = "-" if base[0] == "H" else "_"
        return CODE_TO_NAME.get(f"{base}{sep}{form}", code)
    return code

def get_hero_name(hero_id):
    return _safe_code_name(hero_id)

def get_hero_avatar_url(hero_id):
    url = hero_head_icon_file_uri(hero_id)
    if url:
        return url
    return ""

class GameAccount:
    def __init__(self, name, aid, session_id):
        self.name = name
        self.aid = aid
        self.session_id = session_id
        self.is_busy = False

class AccountPool:
    def __init__(self, accounts_data):
        self.pool = [GameAccount(a['name'], a['aid'], a['session_id']) for a in accounts_data]
        self.next_node_index = 0  
        self.lock = asyncio.Lock()  

    async def acquire(self):
        while True:
            async with self.lock:
                for _ in range(len(self.pool)):
                    acc = self.pool[self.next_node_index]
                    self.next_node_index = (self.next_node_index + 1) % len(self.pool)
                    if not acc.is_busy:
                        acc.is_busy = True 
                        return acc
            await asyncio.sleep(1) 

    def release(self, account):
        account.is_busy = False

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        body { background: #121212; color: #ffffff; font-family: 'Microsoft YaHei', sans-serif; padding: 30px; width: 800px; margin: 0; overflow: hidden; }
        ::-webkit-scrollbar { display: none; }
        
        .header { text-align: center; border-bottom: 2px solid #333; padding-bottom: 20px; margin-bottom: 20px; }
        .header h1 { margin: 0 0 10px 0; color: #fff; font-size: 36px; letter-spacing: 2px; }
        .highlight { color: #FFC107; }
        
        .player-profile { display: flex; align-items: center; justify-content: center; gap: 25px; margin-top: 15px; }
        .avatar { width: 105px; height: 105px; border-radius: 15px; border: 3px solid #FFC107; background: #222; box-shadow: 0 0 15px rgba(255, 193, 7, 0.2); object-fit: cover; }
        .profile-info { text-align: left; font-size: 18px; color: #ccc; line-height: 1.8; }
        .profile-info span { color: #fff; font-weight: bold; }
        
        .container { display: flex; gap: 20px; align-items: stretch; }
        .col { flex: 1; background: #1e1e1e; padding: 20px; border-radius: 12px; box-shadow: 0 4px 15px rgba(0,0,0,0.5); display: flex; flex-direction: column; }
        .col-title { font-size: 22px; font-weight: bold; text-align: center; margin-bottom: 20px; padding-bottom: 10px; border-bottom: 2px solid #333; }
        .atk-title { color: #ff5252; }
        .def-title { color: #448aff; }
        
        .stat-board { display: flex; justify-content: space-between; background: #2a2a2a; padding: 15px; border-radius: 8px; margin-bottom: 20px; text-align: center; }
        .stat-item { flex: 1; }
        .stat-num { font-size: 28px; font-weight: bold; margin-bottom: 5px; }
        .stat-label { font-size: 12px; color: #888; }
        
        .section-title { font-size: 16px; color: #ccc; margin-bottom: 15px; font-weight: bold; }
        
        .hero-row { display: flex; justify-content: space-between; align-items: center; background: #252525; padding: 10px 15px; border-radius: 6px; margin-bottom: 8px; }
        .hero-info { display: flex; align-items: center; gap: 12px; }
        .hero-info img { width: 40px; height: 40px; border-radius: 8px; border: 2px solid #444; object-fit: cover; }
        .hero-name { font-size: 15px; font-weight: bold; color: #ddd; }
        
        .hero-data { font-size: 14px; color: #888; text-align: right;}
        .hero-data span { color: #FFC107; font-weight: bold; display: block; margin-top: 3px;}
        
        .team-box { background: #252525; padding: 15px; border-radius: 8px; margin-bottom: 12px; text-align: center; border-left: 4px solid #555; }
        .team-box.atk { border-left-color: #ff5252; }
        .team-box.def { border-left-color: #448aff; border: 2px solid #448aff; }
        
        .team-heroes { display: flex; justify-content: center; gap: 8px; margin-bottom: 10px; }
        .team-heroes img { width: 55px; height: 55px; border-radius: 10px; border: 2px solid #555; object-fit: cover; }
        .team-data { font-size: 13px; color: #aaa; }
        .team-data span { color: #FFC107; font-weight: bold; font-size: 16px;}
        
        .footer { text-align: center; font-size: 12px; color: #555; margin-top: 30px; line-height: 1.6; }
    </style>
</head>
<body>
    <div class="header">
        <h1>GVG 月度战报 <span class="highlight">PRO</span></h1>
        <div class="player-profile">
            <img src="{{ stats.leader_avatar_url }}" class="avatar" alt="头像" onerror="this.style.display='none';">
            <div class="profile-info">
                玩家: <span>{{ stats.name }}</span><br>
                UID: <span>{{ cuid }}</span><br>
                等级: <span>{{ stats.level }}</span><br>
                公会: <span>{{ stats.guild }}</span>
            </div>
        </div>
    </div>

    <div class="container">
        <div class="col">
            <div class="col-title atk-title">⚔️ 进攻数据</div>
            <div class="stat-board">
                <div class="stat-item">
                    <div class="stat-num">{{ stats.atk_blades }}</div>
                    <div class="stat-label">出刀总数</div>
                </div>
                <div class="stat-item">
                    <div class="stat-num" style="color:#4CAF50">{{ stats.atk_win }}</div>
                    <div class="stat-label">胜</div>
                </div>
                <div class="stat-item">
                    <div class="stat-num" style="color:#FFC107">{{ stats.atk_draw }}</div>
                    <div class="stat-label">平</div>
                </div>
                <div class="stat-item">
                    <div class="stat-num" style="color:#F44336">{{ stats.atk_lose }}</div>
                    <div class="stat-label">负</div>
                </div>
            </div>
            <div style="text-align:center; font-size:18px; margin-bottom:20px; padding-bottom: 15px; border-bottom: 1px solid #333;">
                进攻胜率: <span class="highlight" style="font-size:26px;">{{ "%.1f"|format(stats.atk_win_rate) }}%</span>
            </div>

            <div class="section-title">🔥 前 5 常用角色</div>
            {% for hero in stats.top_heroes_data %}
            <div class="hero-row">
                <div class="hero-info">
                    <img src="{{ hero.avatar_url }}" onerror="this.style.display='none'">
                    <div class="hero-name">{{ hero.name }}</div>
                </div>
                <div class="hero-data">
                    出场 {{ hero.matches }} 次
                    <span>胜率 {{ "%.1f"|format(hero.rate) }}%</span>
                </div>
            </div>
            {% endfor %}

            <div class="section-title" style="margin-top:20px;">👊 前 3 进攻阵容</div>
            {% for team in stats.top_teams_data %}
            <div class="team-box atk">
                <div class="team-heroes">
                    {% for h in team.heroes %}
                    <img src="{{ h.avatar_url }}" title="{{ h.name }}" onerror="this.style.display='none'">
                    {% endfor %}
                </div>
                <div class="team-data">
                    共使用过 {{ team.matches }} 刀
                    <span>胜率 {{ "%.1f"|format(team.rate) }}%</span>
                </div>
            </div>
            {% endfor %}
        </div>

        <div class="col">
            <div class="col-title def-title">🛡️ 防守数据</div>
            <div class="stat-board">
                <div class="stat-item">
                    <div class="stat-num">{{ stats.def_blades }}</div>
                    <div class="stat-label">半场被击</div>
                </div>
                <div class="stat-item">
                    <div class="stat-num" style="color:#4CAF50">{{ stats.def_win }}</div>
                    <div class="stat-label">防守成功</div>
                </div>
                <div class="stat-item">
                    <div class="stat-num" style="color:#FFC107">{{ stats.def_draw }}</div>
                    <div class="stat-label">平局</div>
                </div>
                <div class="stat-item">
                    <div class="stat-num" style="color:#F44336">{{ stats.def_lose }}</div>
                    <div class="stat-label">防守失败</div>
                </div>
            </div>
            <div style="text-align:center; font-size:18px; margin-bottom:20px; padding-bottom: 15px; border-bottom: 1px solid #333;">
                半场防守率: <span class="highlight" style="font-size:26px;">{{ "%.1f"|format(stats.def_win_rate) }}%</span>
            </div>

            {% if stats.best_def_team_data %}
            <div class="section-title" style="color:#448aff;">👑 月度最强防守阵</div>
            <div class="team-box def">
                <div class="team-heroes" style="margin-top: 10px;">
                    {% for h in stats.best_def_team_data.heroes %}
                    <img src="{{ h.avatar_url }}" title="{{ h.name }}" onerror="this.style.display='none'">
                    {% endfor %}
                </div>
                <div class="team-data" style="margin-top:15px; line-height: 1.8;">
                    该阵共被击 <span>{{ stats.best_def_team_data.matches }}</span> 次半场<br>
                    防守成功率 <span style="font-size: 20px;">{{ "%.1f"|format(stats.best_def_team_data.rate * 100) }}%</span>
                </div>
            </div>
            {% else %}
            <div class="team-box def">
                <div class="team-data">近期无可用防守数据</div>
            </div>
            {% endif %}
        </div>
    </div>
    
    <div class="footer">
        星陨GVG查询系统 · By 我独自保底<br>
        生成时间: {{ gen_time }}
    </div>
</body>
</html>
"""

@register("g8_gvg_monthly_report", "我独自保底", "星陨计划GVG月度战报", "1.2.0")
class GVGQueryPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.api_url = "https://game-arkre-labs.ecchi.xxx/Router/RouterHandler.ashx"
        self.headers = {"accept": "*/*", "content-type": "application/octet-stream"}
        
        acc_path = os.path.join(os.path.dirname(__file__), "accounts.json")
        if os.path.exists(acc_path):
            with open(acc_path, "r", encoding="utf-8") as f:
                self.account_pool = AccountPool(json.load(f))
        else:
            self.account_pool = AccountPool([{"name": "默认账号(请配置accounts.json)", "aid": os.getenv("G8_GVG_MONTHLY_AID", "YOUR_AID"), "session_id": os.getenv("G8_GVG_MONTHLY_SESSION_ID", "YOUR_SESSION_ID")}])
            
        self.waiting_count = 0
        
        self.cache_file = os.path.join(os.path.dirname(__file__), "player_cache.json")
        self.player_cache = {}
        if os.path.exists(self.cache_file):
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    self.player_cache = json.load(f)
            except Exception:
                pass

    async def safe_request(self, account, payload, max_retries=5):
        payload['data']['AID'] = account.aid
        payload['data']['SessionID'] = account.session_id
        
        async with aiohttp.ClientSession() as session:
            for attempt in range(max_retries):
                try:
                    async with session.put(self.api_url, headers=self.headers, json=payload) as resp:
                        text = await resp.text()
                        
                        if "E0001_Unknown Error" in text or "Too many account requests" in text:
                            print(f"[集群引擎] 账号【{account.name}】触发风控，休眠 10 秒后重试... ({attempt+1}/{max_retries})")
                            await asyncio.sleep(10)
                            continue
                            
                        return json.loads(text)
                except Exception as e:
                    print(f"[集群引擎] 账号【{account.name}】网络异常: {e}，休眠 10 秒后重试...")
                    await asyncio.sleep(10)
                    continue
        return None

    @filter.command("月度战报")
    async def query_gvg(self, event: AstrMessageEvent, target: str = ""):
        _reload_hero_data()
        if not target.strip():
            yield event.plain_result("❌ 请输入名字或UID")
            return

        self.waiting_count += 1
        queue_pos = self.waiting_count - len(self.account_pool.pool)
        
        if queue_pos > 0:
            yield event.plain_result(f"⏳ 排队中，当前排第 {queue_pos} 位，请稍候...")
        else:
            yield event.plain_result(f"📡 正在调动集群节点为您查询【{target}】，请稍候...")

        account = await self.account_pool.acquire()
        try:
            self.waiting_count -= 1
            
            cuid = None
            if target.isdigit():
                cuid = int(target)
            else:
                players = await self.search_active_players(account, target)
                if not players:
                    yield event.plain_result(f"🔍 [节点:{account.name}] 寻找名为【{target}】且等级>60、7天内活跃的玩家失败，可能是节点不稳定请重新发送以切换节点或者检查是否输入正确，也可以选择只输入UID。")
                    return
                if len(players) > 1:
                    msg = f"🔍 发现多个同名活跃玩家，请重新输入 UID（不需要再输入名字） 进行精确查询：\n"
                    for p in players:
                        msg += f"🆔 {p['cuid']} | ⭐ LV.{p['level']} | 头像: {get_hero_name(p['leader'])} | 公会: {p['guild']} \n"
                    yield event.plain_result(msg.strip())
                    return
                cuid = players[0]['cuid']

            stats = await self.fetch_and_analyze_stats(account, cuid)
            
            if not stats:
                yield event.plain_result(f"❌ [节点:{account.name}] 未获得玩家 {cuid} 近期的公会战记录，可能是节点不稳定，可尝试重新输入或者检查输入是否正确")
                return

            str_cuid = str(cuid)
            cached_info = self.player_cache.get(str_cuid)
            if not cached_info or cached_info.get("name") != stats["name"] or cached_info.get("level") != stats["level"] or cached_info.get("leader") != stats["leader"] or cached_info.get("guild") != stats["guild"]:
                self.player_cache[str_cuid] = {
                    "name": stats["name"],
                    "cuid": cuid,
                    "level": stats["level"],
                    "leader": stats["leader"],
                    "guild": stats["guild"],
                    "login": "缓存记录"
                }
                try:
                    with open(self.cache_file, "w", encoding="utf-8") as f:
                        json.dump(self.player_cache, f, ensure_ascii=False, indent=2)
                except Exception:
                    pass

            yield event.plain_result(f"🎨 [节点:{account.name}] 数据抓取完毕！正在由前端引擎生成战报图...")

            stats['leader_avatar_url'] = get_hero_avatar_url(stats.get('leader'))
            stats['top_heroes_data'] = [{'id': h, 'name': get_hero_name(h), 'avatar_url': get_hero_avatar_url(h), 'matches': count, 'rate': rate} for h, count, rate in stats['top_heroes']]
            stats['top_teams_data'] = [{'heroes': [{'id': hid, 'name': get_hero_name(hid), 'avatar_url': get_hero_avatar_url(hid)} for hid in team], 'matches': count, 'rate': rate} for team, count, rate in stats['top_teams']]
            
            if stats['best_def_team']:
                stats['best_def_team_data'] = {
                    'heroes': [{'id': hid, 'name': get_hero_name(hid), 'avatar_url': get_hero_avatar_url(hid)} for hid in stats['best_def_team']['team']],
                    'matches': stats['best_def_team']['matches'],
                    'rate': stats['best_def_team']['rate']
                }
            else:
                stats['best_def_team_data'] = None

            img_path = await asyncio.to_thread(self._render_html_to_image, cuid, stats)
            
            if img_path and os.path.exists(img_path):
                yield event.image_result(img_path)
                asyncio.create_task(self._delay_remove_image(img_path))
            else:
                yield event.plain_result("❌ 图片生成失败，请检查环境配置。")
                
        finally:
            self.account_pool.release(account)

    @filter.event_message_type(filter.EventMessageType.ALL, priority=10)
    async def _on_compact_monthly_report(self, event: AstrMessageEvent):
        raw = (event.message_str or "").strip()
        command = "月度战报"
        if raw == command or not raw.startswith(command):
            return
        if len(raw) > len(command) and raw[len(command)].isspace():
            return
        target = raw[len(command):].strip()
        if not target:
            return
        async for result in self.query_gvg(event, target):
            yield result

    async def _delay_remove_image(self, path, delay=15):
        await asyncio.sleep(delay)
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass

    def _render_html_to_image(self, cuid, stats):
        try:
            img_base = ""
            
            gen_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            hti = Html2Image(output_path='.', custom_flags=['--no-sandbox', '--disable-gpu'])
            template = Template(HTML_TEMPLATE)
            html_content = template.render(cuid=cuid, stats=stats, img_base=img_base, gen_time=gen_time)
            
            filename = f"gvg_report_{cuid}.png"
            hti.screenshot(html_str=html_content, save_as=filename, size=(860, 1600))
            return filename
        except Exception as e:
            print(f"画图引擎报错: {e}")
            return None

    async def search_active_players(self, account, name):
        valid = []
        payload = {"data": {"Name": name}, "route": "FriendHandler.SearchFriendList"}
        data = await self.safe_request(account, payload)
        
        if data:
            raw_list = data.get("FriendInfos", [])
            if not raw_list and "FriendList" in data:
                raw_list = data["FriendList"]
            
            now = int(time.time() * 1000)
            for item in raw_list:
                p = item.get("PlayerInfo", item)
                raw_name = p.get("Name", "无名氏")
                try:
                    p_name = raw_name.encode('iso-8859-1').decode('utf-8')
                except Exception:
                    p_name = raw_name
                    
                guild_info = p.get("GuildSubInfo", {})
                raw_guild = guild_info.get("Name", "无公会") if isinstance(guild_info, dict) else "无公会"
                try:
                    p_guild = raw_guild.encode('iso-8859-1').decode('utf-8')
                except Exception:
                    p_guild = raw_guild

                lv = p.get("LV", 0)
                leader_sid = p.get("LeaderSID", "未知")
                login_ts = p.get("LoginTime", {}).get("$date", 0) if isinstance(p.get("LoginTime"), dict) else p.get("LoginTime", 0)
                
                if lv >= 60 and login_ts > 0 and abs(now - login_ts) <= (7 * 24 * 3600 * 1000):
                    days_ago = abs(now - login_ts) // 86400000
                    valid.append({
                        "name": p_name, "cuid": p.get("CUID"), "level": lv, 
                        "leader": leader_sid, "guild": p_guild, 
                        "login": "今天" if days_ago == 0 else f"{days_ago}天前"
                    })

        name_lower = name.lower()
        for c_data in self.player_cache.values():
            if name_lower in c_data["name"].lower():
                if not any(str(v["cuid"]) == str(c_data["cuid"]) for v in valid):
                    valid.append(c_data.copy())
                    
        return valid

    async def fetch_and_analyze_stats(self, account, cuid):
        payload_list = {"data": {"TargetCUID": cuid}, "route": "GuildWarHandler.QueryGuildWarBattleLogListByAccount"}
        data_list = await self.safe_request(account, payload_list)
        if not data_list: return None
        
        atk_bids = []
        def_bids = []
        for s in data_list.get("SubLogs", []):
            atk_cuid = str(s.get("AttackerPlayerInfo", {}).get("CUID", ""))
            def_cuid = str(s.get("DefenderPlayerInfo", {}).get("CUID", ""))
            bid = s["_id"]["$oid"] if isinstance(s["_id"], dict) else s["_id"]
            
            if str(cuid) == atk_cuid and bid not in atk_bids:
                atk_bids.append(bid)
            if str(cuid) == def_cuid and bid not in def_bids:
                def_bids.append(bid)

        if not atk_bids and not def_bids: return None
        
        all_bids_to_fetch = list(set(atk_bids + def_bids))
        
        p_name, p_lv, p_leader, p_guild = "未知", 0, "未知", "无公会"
        for s in data_list.get("SubLogs", []):
            info = s.get("AttackerPlayerInfo", {}) if str(s.get("AttackerPlayerInfo", {}).get("CUID")) == str(cuid) else s.get("DefenderPlayerInfo", {})
            if info.get("Name"):
                raw_name = info.get("Name", "")
                try:
                    p_name = raw_name.encode('iso-8859-1').decode('utf-8')
                except Exception:
                    p_name = raw_name
                
                guild_info = info.get("GuildSubInfo", {})
                raw_guild = guild_info.get("Name", "无公会") if isinstance(guild_info, dict) else "无公会"
                try:
                    p_guild = raw_guild.encode('iso-8859-1').decode('utf-8')
                except Exception:
                    p_guild = raw_guild

                p_lv = info.get("LV", 0)
                p_leader = info.get("LeaderSID", "未知") 
                break
        
        atk_win, atk_lose, atk_draw = 0, 0, 0
        def_win, def_lose, def_draw = 0, 0, 0
        atk_hero_stats = {}
        atk_team_stats = {}
        def_team_stats = {}
        
        actual_atk_blades = 0
        actual_def_blades = 0

        for bid in all_bids_to_fetch:
            is_atk = bid in atk_bids
            is_def = bid in def_bids
            
            payload_detail = {"data": {"TargetCUID": cuid, "TargetID": bid}, "route": "GuildWarHandler.QueryGuildWarBattleLogByID"}
            
            detail = await self.safe_request(account, payload_detail)
            if not detail: continue
            
            logs = detail.get("Logs", [])
            if not logs: continue
            
            if is_atk: actual_atk_blades += 1
            
            bid_atk_wins = 0
            bid_atk_loses = 0
            bid_atk_draws = 0
            
            for log in logs:
                for r in log.get("EndDatas", []):
                    res = r.get("Result")
                    c1 = [char.get("StaticID") for char in r.get("StartBattleInfo", {}).get("CampData1", {}).get("PositionRoleMap", {}).values() if char.get("StaticID")]
                    c2 = [char.get("StaticID") for char in r.get("StartBattleInfo", {}).get("CampData2", {}).get("PositionRoleMap", {}).values() if char.get("StaticID")]

                    if is_atk:
                        if res == "Win": 
                            bid_atk_wins += 1
                        elif res == "Lose": 
                            bid_atk_loses += 1
                        else:
                            bid_atk_draws += 1
                        
                        if c1:
                            team_tuple = tuple(sorted(c1))
                            if team_tuple not in atk_team_stats:
                                atk_team_stats[team_tuple] = {'matches': 0, 'wins': 0}
                            atk_team_stats[team_tuple]['matches'] += 1
                            atk_team_stats[team_tuple]['wins'] += (1 if res == "Win" else 0)
                            for hid in c1:
                                if hid not in atk_hero_stats:
                                    atk_hero_stats[hid] = {'matches': 0, 'wins': 0}
                                atk_hero_stats[hid]['matches'] += 1
                                atk_hero_stats[hid]['wins'] += (1 if res == "Win" else 0)
                             
                    if is_def:
                        actual_def_blades += 1
                        team_tuple = tuple(sorted(c2)) if c2 else None
                        is_def_win = 0
                        
                        if res == "Win":
                            def_lose += 1 
                        elif res == "Lose":
                            def_win += 1  
                            is_def_win = 1
                        else:
                            def_draw += 1
                            
                        if team_tuple:
                            if team_tuple not in def_team_stats:
                                def_team_stats[team_tuple] = {"matches": 0, "wins": 0}
                            def_team_stats[team_tuple]["matches"] += 1
                            def_team_stats[team_tuple]["wins"] += is_def_win
            
            if is_atk:
                if bid_atk_wins == 2 or (bid_atk_wins == 1 and bid_atk_draws == 1):
                    atk_win += 1
                elif bid_atk_loses == 2 or (bid_atk_loses == 1 and bid_atk_draws == 1):
                    atk_lose += 1
                else:
                    atk_draw += 1
                    
            await asyncio.sleep(0.1)
        
        sorted_heroes = sorted(atk_hero_stats.items(), key=lambda x: x[1]['matches'], reverse=True)[:5]
        top_heroes_final = []
        for hid, hstat in sorted_heroes:
            h_win_rate = (hstat['wins'] / hstat['matches'] * 100) if hstat['matches'] > 0 else 0
            top_heroes_final.append((hid, hstat['matches'], h_win_rate))

        sorted_teams = sorted(atk_team_stats.items(), key=lambda x: x[1]['matches'], reverse=True)[:3]
        top_teams_final = []
        for team, tstat in sorted_teams:
            t_win_rate = (tstat['wins'] / tstat['matches'] * 100) if tstat['matches'] > 0 else 0
            top_teams_final.append((team, tstat['matches'], t_win_rate))

        best_def_team = None
        if def_team_stats:
            best_team_key = max(def_team_stats.keys(), key=lambda t: (def_team_stats[t]["wins"]/def_team_stats[t]["matches"], def_team_stats[t]["matches"]))
            best_def_team = {
                "team": best_team_key,
                "matches": def_team_stats[best_team_key]["matches"],
                "rate": def_team_stats[best_team_key]["wins"] / def_team_stats[best_team_key]["matches"]
            }

        atk_calculated_rate = 0
        if actual_atk_blades > 0:
            atk_calculated_rate = ((atk_win + atk_draw / 2.0) / actual_atk_blades) * 100

        return {
            "name": p_name, "level": p_lv, "leader": p_leader, "guild": p_guild,
            "atk_blades": actual_atk_blades,
            "atk_win": atk_win, "atk_lose": atk_lose, "atk_draw": atk_draw,
            "atk_win_rate": atk_calculated_rate,
            "top_heroes": top_heroes_final,
            "top_teams": top_teams_final,
            "def_blades": actual_def_blades,
            "def_win": def_win, "def_lose": def_lose, "def_draw": def_draw,
            "def_win_rate": (def_win / actual_def_blades * 100) if actual_def_blades > 0 else 0,
            "best_def_team": best_def_team
        }
