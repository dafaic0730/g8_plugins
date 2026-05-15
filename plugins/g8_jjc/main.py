# 我独自保底
# 交流反馈群1047408517
import os
import json
import uuid
import asyncio
import sys
from pathlib import Path
import aiohttp
import traceback
from datetime import datetime, timedelta, date
from collections import defaultdict
from PIL import Image as PILImage, ImageDraw, ImageFont

from astrbot.api.all import *
from astrbot.api.event import filter
from astrbot.api.message_components import Image as AstrImage

shared_dir = str(Path(__file__).resolve().parent.parent.parent / "plugin_data" )
if shared_dir not in sys.path:
    sys.path.insert(0, shared_dir)
from g8_paths import SHARED_DIR, hero_head_icon_path, load_role_nickname_table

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

WEEK_EPOCH = date(2014, 1, 13)

def get_current_arena_week():
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    return (monday - WEEK_EPOCH).days // 7 + 1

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

@register("g8_jjc", "我独自保底", "星陨计划竞技场热门防守统计", "1.0.0")
class ArenaQueryPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.api_url = "https://game-arkre-labs.ecchi.xxx/Router/RouterHandler.ashx"
        self.stats_file = os.path.join(os.path.dirname(__file__), "arena_stats.json")
        
        self.file_lock = asyncio.Lock()
        
        self.account_pool = AccountPool([{"name": "默认节点", "aid": os.getenv("AID", "AID"), "session_id": os.getenv("SESSION_ID", "SESSION_ID")}])

        asyncio.create_task(self._hourly_crawler_loop())
        asyncio.create_task(self._weekly_settle_loop())

    async def _hourly_crawler_loop(self):
        while True:
            print(f"[Arena爬虫] ⏰ 开始执行每小时例行摸排...")
            account = None
            try:
                account = await self.account_pool.acquire()
                await self._update_arena_data(account)
            except Exception as e:
                print(f"[Arena爬虫] 例行任务发生严重异常:\n{traceback.format_exc()}")
            finally:
                if account:
                    self.account_pool.release(account)
            
            await asyncio.sleep(3600)

    async def _weekly_settle_loop(self):
        while True:
            now = datetime.now()
            days_until_monday = (0 - now.weekday()) % 7
            next_run = now.replace(hour=8, minute=1, second=0, microsecond=0) + timedelta(days=days_until_monday)
            
            if next_run <= now:
                next_run += timedelta(days=7)
                
            wait_seconds = (next_run - now).total_seconds()
            print(f"⏰ [Arena结算] 下次自动结算时间为: {next_run.strftime('%Y-%m-%d %H:%M:%S')} (休眠 {wait_seconds:.0f} 秒)")
            
            await asyncio.sleep(wait_seconds)
            
            account = None
            try:
                account = await self.account_pool.acquire()
                await self._force_settle_weekly_arena(account)
            except Exception as e:
                print(f"❌ [Arena结算] 定时结算发生严重异常:\n{traceback.format_exc()}")
            finally:
                if account:
                    self.account_pool.release(account)

    async def _force_settle_weekly_arena(self, account):
        print(f"🔧 [Arena结算] 正在为账号 {account.name} 执行周结算...")
        
        headers = {
            "accept": "*/*",
            "content-type": "application/octet-stream",
            "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        
        timeout = aiohttp.ClientTimeout(total=15)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                query_payload = {
                    "data": {"AID": account.aid, "SessionID": account.session_id},
                    "route": "PVPHandler.QueryPVPData"
                }
                async with session.put(self.api_url, json=query_payload, headers=headers) as resp1:
                    if resp1.status == 200:
                        print(f"   -> 1/2 QueryPVPData 成功 (进入待结算状态)")
                
                await asyncio.sleep(2)

                reward_payload = {
                    "data": {"ItemStaticID": "2", "AID": account.aid, "SessionID": account.session_id},
                    "route": "PVPHandler.ChoosePVPWeekReward"
                }
                async with session.put(self.api_url, json=reward_payload, headers=headers) as resp2:
                    if resp2.status == 200:
                        print(f"✅ [Arena结算] 2/2 ChoosePVPWeekReward 成功！账号已领奖并脱离结算期。")
                    else:
                        print(f"⚠️ [Arena结算] 领奖请求异常: HTTP {resp2.status}")

        except Exception as e:
            print(f"❌ [Arena结算] 网络异常: {e}")

    async def _update_arena_data(self, account):
        print(f"👉 [Arena爬虫] 开始使用账号 {account.name} 拉取官方接口...")
        payload = {
            "data": { "Week": get_current_arena_week(), "Page": 0, "AID": account.aid, "SessionID": account.session_id },
            "route": "PVPHandler.GetPVPRankList"
        }
        headers = {
            "accept": "*/*",
            "content-type": "application/octet-stream",
            "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        
        timeout = aiohttp.ClientTimeout(total=20)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.put(self.api_url, json=payload, headers=headers) as resp:
                    if resp.status != 200: return
                    data = json.loads(await resp.text())
                    rank_list = data.get("PVPRankInfoList", [])
        except Exception as e:
            print(f"❌ [Arena爬虫] 网络请求失败: {e}")
            return

        if not rank_list:
            print("⚠️ [Arena爬虫] 榜单完全为空，疑似结算中，放弃本次更新以保护旧数据。")
            return

        valid_team_count = sum(1 for p in rank_list if p.get("PVPInfo", {}).get("DefenceTeam", {}).get("PositionRoleMap"))

        if valid_team_count < 20:
            print(f"⚠️ [Arena爬虫] 当前前百名仅 {valid_team_count} 人有阵容(结算期未登录)，已拦截更新流程以保护旧数据！")
            return

        has_valid_team = False
        for p in rank_list:
            if p.get("PVPInfo", {}).get("DefenceTeam", {}).get("PositionRoleMap"):
                has_valid_team = True
                break
        
        if not has_valid_team:
            print("⚠️ [Arena爬虫] 榜单所有玩家阵容均为空（结算状态），拦截更新流程。")
            return

        async with self.file_lock:
            if os.path.exists(self.stats_file):
                try:
                    with open(self.stats_file, "r", encoding="utf-8") as f:
                        db = json.load(f)
                except: db = {}
            else: db = {}

            snapshots = db.get("player_snapshots", {})
            daily_deltas = db.get("daily_deltas", {})
            current_usage = defaultdict(int)
            
            today_str = datetime.now().strftime("%Y-%m-%d")
            if today_str not in daily_deltas:
                daily_deltas[today_str] = {}

            for player in rank_list:
                aid = player.get("PlayerInfo", {}).get("_id", {}).get("$oid", "")
                if not aid: continue

                pvp_info = player.get("PVPInfo", {})
                now_week = pvp_info.get("NowWeek", 0)
                def_count = pvp_info.get("DefenceCount", 0)
                def_win = pvp_info.get("DefenceWinCount", 0)

                defense_team = pvp_info.get("DefenceTeam", {}).get("PositionRoleMap", {})
                team_chars = []
                for pos, role in defense_team.items():
                    rid = role.get("StaticID")
                    if rid:
                        rid = str(rid)
                        team_chars.append(rid)
                        current_usage[rid] += 1

                if not team_chars: continue

                team_chars.sort()
                team_hash = "+".join(team_chars)
                prev = snapshots.get(aid)

                if not prev:
                    delta_b, delta_w = def_count, def_win
                elif prev.get("week") != now_week:
                    delta_b, delta_w = def_count, def_win
                elif prev.get("team") == team_hash:
                    delta_b = def_count - prev.get("battles", 0)
                    delta_w = def_win - prev.get("wins", 0)
                else:
                    delta_b, delta_w = def_count, def_win

                if delta_b > 0 and 0 <= delta_w <= delta_b:
                    for char_id in team_chars:
                        if char_id not in daily_deltas[today_str]:
                            daily_deltas[today_str][char_id] = {"battles": 0, "wins": 0}
                        daily_deltas[today_str][char_id]["battles"] += delta_b
                        daily_deltas[today_str][char_id]["wins"] += delta_w

                snapshots[aid] = {"week": now_week, "team": team_hash, "battles": def_count, "wins": def_win}

            cutoff_str = (date.today() - timedelta(days=30)).strftime("%Y-%m-%d")
            daily_deltas = {k: v for k, v in daily_deltas.items() if k >= cutoff_str}

            db.update({
                "update_time": datetime.now().strftime("%Y年%m月%d日 %H:%M"),
                "total_players": len(rank_list),
                "current_usage": dict(current_usage),
                "player_snapshots": snapshots,
                "daily_deltas": daily_deltas
            })
            
            with open(self.stats_file, "w", encoding="utf-8") as f:
                json.dump(db, f, ensure_ascii=False, indent=2)
            print(f"✅ [Arena爬虫] 数据更新成功。")

    def _draw_arena_img(self, filename, db):
        update_str = db.get("update_time", "未知时间")
        current_usage = db.get("current_usage", {})

        cumulative_battles = defaultdict(int)
        cumulative_wins = defaultdict(int)
        
        for d_str, day_data in db.get("daily_deltas", {}).items():
            for rid, stats in day_data.items():
                cumulative_battles[rid] += stats["battles"]
                cumulative_wins[rid] += stats["wins"]

        is_fallback = False
        if not current_usage or len(current_usage) < 10:
            print("⚠️ 瞬时出场数据异常(结算期)，启动历史旧数据回退显示机制...")
            is_fallback = True
            for rid, battles in cumulative_battles.items():
                if battles > 0:
                    current_usage[rid] = battles
            
        sorted_chars = sorted(current_usage.items(), key=lambda x: x[1], reverse=True)[:20]

        current_dir = os.path.dirname(os.path.abspath(__file__))
        font_path = os.path.join(SHARED_DIR, "font.ttf")
        
        width, row_h, header_h, footer_h = 840, 80, 120, 60
        height = header_h + len(sorted_chars) * row_h + footer_h
        
        img = PILImage.new("RGB", (width, height), (28, 28, 32))
        draw = ImageDraw.Draw(img)
        
        try:
            title_font = ImageFont.truetype(font_path, 32)
            text_font = ImageFont.truetype(font_path, 24)
            small_font = ImageFont.truetype(font_path, 16)
        except OSError:
            print("⚠️ [Arena绘图] 未找到 font.ttf，使用系统默认字体")
            title_font = ImageFont.load_default()
            text_font = ImageFont.load_default()
            small_font = ImageFont.load_default()

        draw.text((40, 40), "竞技场热门防守角色", font=title_font, fill=(255, 255, 255))
        draw.text((40, 85), f"统计范围：全服前百 | 胜率基于差分数据计算", font=small_font, fill=(170, 170, 180))

        y = header_h
        for i, (rid, usage_count) in enumerate(sorted_chars):
            bg_color = (42, 42, 48) if i % 2 == 0 else (35, 35, 40)
            draw.rectangle([(20, y), (width - 20, y + row_h)], fill=bg_color)
            
            rank_color = (255, 215, 0) if i < 3 else (200, 200, 200)
            draw.text((40, y + 25), f"#{i+1}", font=text_font, fill=rank_color)
            
            avatar_path = hero_head_icon_path(rid)
            if avatar_path and os.path.exists(avatar_path):
                try:
                    av = PILImage.open(avatar_path).convert("RGBA").resize((60, 60))
                    img.paste(av, (100, y + 10), av)
                except:
                    draw.rectangle([(100, y + 10), (160, y + 70)], fill=(60, 60, 70))
            else:
                draw.rectangle([(100, y + 10), (160, y + 70)], fill=(60, 60, 70))
            
            name = _safe_code_name(rid)
            draw.text((180, y + 25), name, font=text_font, fill=(255, 255, 255))
            
            b = cumulative_battles[rid]
            w = cumulative_wins[rid]
            win_rate = (w / b * 100) if b > 0 else 0

            if is_fallback:
                usage_text = "结算期"
            else:
                usage_text = f"当前出场率: {usage_count}%"
            draw.text((380, y + 25), usage_text, font=text_font, fill=(100, 200, 255))
            
            wr_color = (80, 250, 120) if win_rate >= 30 else (250, 200, 80) if win_rate >= 20 else (250, 80, 80)
            draw.text((620, y + 15), f"近期胜率: {win_rate:.1f}%", font=small_font, fill=wr_color)
            draw.text((620, y + 40), f"近30天防守：{b}场", font=small_font, fill=(130, 130, 140))

            y += row_h

        footer_text = f"【结算期使用历史数据】更新于：{update_str}" if is_fallback else f"数据更新时间：{update_str}"
        draw.text((width - 400 if is_fallback else width - 320, height - 40), footer_text, font=small_font, fill=(100, 100, 110))

        out_path = os.path.join(current_dir, filename)
        img.save(out_path)
        return out_path

    async def _handle_arena_query(self, event: AstrMessageEvent):
        print("\n👉 [Arena指令] 收到用户查询指令。")
        
        if not os.path.exists(self.stats_file):
            yield event.plain_result("⏳ 本地暂无近 30 天累计数据，正在为您立刻执行全服深潜摸排...\n(这需要大约 5~10 秒，如果长时间无响应，请管理员查看后台黑框日志)")
            print("👉 [Arena指令] 本地文件不存在，准备借用账号池发起主动拉取...")
            account = None
            try:
                account = await self.account_pool.acquire()
                print(f"👉 [Arena指令] 获取到空闲账号: {account.name}，开始执行全自动拉取...")
                await self._update_arena_data(account)
            except Exception as e:
                print(f"❌ [Arena指令] 拉取全过程发生严重崩溃:\n{traceback.format_exc()}")
                yield event.plain_result(f"❌ 抱歉，底层拉取崩溃，异常: {e}")
                return
            finally:
                if account:
                    self.account_pool.release(account)
                    print(f"👉 [Arena指令] 拉取结束，账号 {account.name} 已归还线程池。")
                
            if not os.path.exists(self.stats_file):
                print("❌ [Arena指令] 拉取代码明明跑完了，但不知为何 arena_stats.json 就是没生成出来！")
                yield event.plain_result("❌ 拉取失败。大概率是请求超时、游戏服务器维护，或者 SessionID 已被官方踢下线，请管理员打开终端查看红色报错！")
                return

        print("👉 [Arena指令] 数据文件确认存在，准备开始绘图...")
        
        async with self.file_lock:
            with open(self.stats_file, "r", encoding="utf-8") as f:
                db_data = json.load(f)
                
        temp_name = f"arena_rank_{uuid.uuid4().hex}.png"
        try:
            img_path = self._draw_arena_img(temp_name, db_data)
            if img_path:
                print(f"👉 [Arena指令] 绘图完美成功: {img_path}，已发送给用户。")
                yield event.chain_result([AstrImage.fromFileSystem(img_path)])
                await asyncio.sleep(10)
                if os.path.exists(img_path): 
                    try: os.remove(img_path)
                    except: pass
            else:
                yield event.plain_result("❌ 绘图函数异常，返回了空图片路径。")
        except Exception as e:
            print(f"❌ [Arena指令] 绘图过程发生崩溃:\n{traceback.format_exc()}")
            yield event.plain_result(f"❌ 绘图失败，后台遇到代码异常: {e}")

    @filter.command("竞技场热门防守")
    async def cmd_1(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_arena_query(event): yield r

    @filter.command("竞技场排行")
    async def cmd_2(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_arena_query(event): yield r

    @filter.command("jjc热门防守")
    async def cmd_3(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_arena_query(event): yield r

    @filter.command("jjc排行")
    async def cmd_4(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_arena_query(event): yield r
