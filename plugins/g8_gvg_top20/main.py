# 我独自保底
# 交流反馈群1047408517
import os
import json
import uuid
import itertools
import random
import asyncio
import aiohttp
import math  
import re
import sys
from pathlib import Path
import traceback
from datetime import datetime, timedelta
from pypinyin import pinyin, Style
from PIL import Image as PILImage, ImageDraw, ImageFont
import PIL.PngImagePlugin 

from astrbot.api.all import *
from astrbot.api.event import filter
from astrbot.api.message_components import Image as AstrImage, Plain
from astrbot.api.all import logger

shared_dir = str(Path(__file__).resolve().parent.parent.parent / "plugin_data")
if shared_dir not in sys.path:
    sys.path.insert(0, shared_dir)
from g8_paths import SHARED_DIR, hero_head_icon_path, load_role_nickname_table

NICKNAME_DICT, NAME_TO_CODE, CODE_TO_NAME = load_role_nickname_table()

_HERO_DATA_MTIME = 0
_plugin_instance = None

def _reload_hero_data():
    global CODE_TO_NAME, NAME_TO_CODE, NICKNAME_DICT, _HERO_DATA_MTIME
    try:
        from g8_paths import ROLE_NICKNAME_TABLE
        mtime = os.path.getmtime(ROLE_NICKNAME_TABLE)
        if mtime > _HERO_DATA_MTIME:
            NICKNAME_DICT, NAME_TO_CODE, CODE_TO_NAME = load_role_nickname_table()
            _HERO_DATA_MTIME = mtime
            if _plugin_instance:
                _plugin_instance.alias_to_code = _plugin_instance._build_alias_mapping()
                _plugin_instance.pinyin_to_code = _plugin_instance._build_pinyin_mapping()
    except Exception:
        pass

_CODENORM_RE = re.compile(r"^([HMB]\d{3})(\d)$", re.IGNORECASE)
_DENORM_RE = re.compile(r"^([HMB]\d{3})[-_](\d)$", re.IGNORECASE)

def _normalize_code(code):
    m = _CODENORM_RE.match(code)
    if m:
        base, form = m.group(1).upper(), m.group(2)
        sep = "-" if base[0] == "H" else "_"
        return f"{base}{sep}{form}"
    m = _DENORM_RE.match(code)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    return code

def _code_aliases(code):
    norm = _normalize_code(code)
    if norm == code:
        return [code]
    return [code, norm]

def _safe_code_name(code):
    if code in CODE_TO_NAME:
        return CODE_TO_NAME[code]
    norm = _normalize_code(code)
    if norm != code and norm in CODE_TO_NAME:
        return CODE_TO_NAME[norm]
    return code

def _find_avatar_path(code):
    unpacked_path = hero_head_icon_path(code)
    if unpacked_path:
        return str(unpacked_path)
    return None

def _code_in_collection(code, collection):
    if not collection:
        return False
    if isinstance(collection, (list, tuple, set)):
        for variant in _code_aliases(code):
            if variant in collection:
                return True
    return False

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

@register("g8_gvg_top20", "我独自保底", "星陨计划GVG前二十团数据查询", "8.3.0")
class GVGQueryPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        global _plugin_instance
        _plugin_instance = self
        self.alias_to_code = self._build_alias_mapping()
        self.pinyin_to_code = self._build_pinyin_mapping()
        
        self.last_update_date_str = "暂无数据"
        self.raw_battles = self._load_all_battles_and_clean()

        self.api_url = "https://game-arkre-labs.ecchi.xxx/Router/RouterHandler.ashx"
        self.headers = {
            "accept": "*/*", 
            "content-type": "application/octet-stream",
            "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        
        acc_path = os.path.join(os.path.dirname(__file__), "accounts.json")
        if os.path.exists(acc_path):
            with open(acc_path, "r", encoding="utf-8") as f:
                self.account_pool = AccountPool(json.load(f))
        else:
            self.account_pool = AccountPool([{"name": "默认节点", "aid": os.getenv("G8_GVG_AID", "YOUR_AID"), "session_id": os.getenv("G8_GVG_SESSION_ID", "YOUR_SESSION_ID")}])

        self.admin_file = os.path.join(os.path.dirname(__file__), "admin_config.json")
        self.admin_id = self._load_admin()
        
        self.semaphore = asyncio.Semaphore(3)

        asyncio.create_task(self._auto_crawler_loop())

    def _load_admin(self):
        if os.path.exists(self.admin_file):
            try:
                with open(self.admin_file, "r", encoding="utf-8") as f:
                    return json.load(f).get("admin_id")
            except: pass
        return None

    def _save_admin(self, admin_id):
        try:
            with open(self.admin_file, "w", encoding="utf-8") as f:
                json.dump({"admin_id": admin_id}, f)
        except Exception as e:
            print(f"保存管理员ID失败: {e}")

    async def _delay_remove_image(self, path, delay=15):
        await asyncio.sleep(delay)
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception: pass

    async def safe_request(self, account, payload, max_retries=10):
        payload['data']['AID'] = account.aid
        payload['data']['SessionID'] = account.session_id
        
        async with self.semaphore:
            timeout = aiohttp.ClientTimeout(total=15)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                for attempt in range(max_retries):
                    try:
                        async with session.put(self.api_url, headers=self.headers, json=payload) as resp:
                            text = await resp.text()
                            text_lower = text.lower()
                            
                            try:
                                data = json.loads(text)

                                
                                if "Duplicate Login" in text:
                                    return None, "🚨 致命错误：SessionID 已过期！"
                                
                                if text.startswith('{"E') or text.startswith('{"error'):
                                    return None, f"游戏服业务拦截: {text[:100]}"
                                
                                return data, None
                                
                            except json.JSONDecodeError:
                                if any(k in text_lower for k in ["too many", "frequent", "limit", "invalid request"]):
                                    logger.warning(f"⚠️ [限速] 服务器拦截了请求，正在假死 60 秒避风头... 响应: {text[:50]}")
                                    await asyncio.sleep(60)
                                    continue
                                
                                logger.debug(f"🤔 收到非JSON回复，重试中... 响应内容: {text[:50]}")
                                await asyncio.sleep(2)
                                continue
                                
                    except asyncio.TimeoutError:
                        await asyncio.sleep(2)
                        continue
                    except Exception as e:
                        await asyncio.sleep(2)
                        continue
                        
        return None, "已达到最大重试次数"

    async def _get_guild_members(self, account, guild_id):
        routes_to_try = [
            ({"GuildID": guild_id}, "GuildHandler.QueryPartialGuildDataForGuildWar"),
            ({"TargetID": guild_id}, "GuildHandler.QueryGuildMemberList"),
            ({"GuildID": guild_id}, "GuildHandler.QueryGuildMemberList"),
            ({"GuildID": guild_id}, "GuildWarHandler.QueryGuildWarGuildDetail")
        ]
        last_data = None
        
        for payload_data, route in routes_to_try:
            logger.info(f"      🔀 正在对接接口: {route.split('.')[-1]}...")
            
            data, err = await self.safe_request(account, {"data": payload_data, "route": route}, max_retries=2)
            
            if data:
                last_data = data
                found = self._extract_uids_from_json(data)
                if found: 
                    logger.info(f"对接成功！拿到 {len(found)} 个成员 UID。")
                    return found, data
                else:
                    raw_str = json.dumps(data, ensure_ascii=False)
                    logger.warning(f"接口通了，但出了点问题，服务器原话: {raw_str[:80]}...")
            else:
                logger.warning(f"接口被墙，原因: {err}")
            
            await asyncio.sleep(1.0)
            
        return [], last_data

    async def _auto_crawler_loop(self):
        last_export_date = None
        while True:
            now = datetime.now()
            if now.weekday() in [1, 3, 5] and now.hour == 8 and now.minute == 10:
                print(f"[GVG爬虫]定时任务触发！")
                account = await self.account_pool.acquire()
                asyncio.create_task(self._background_spider_task(account))
                await asyncio.sleep(65) 
            
            elif now.hour == 10 and now.minute == 0 and last_export_date != now.date():
                print(f"[GVG任务] ⏰ 每天10点定时导出排行任务触发！")
                self._export_rank_list_to_json()
                last_export_date = now.date()
                await asyncio.sleep(65)
                
            else:
                await asyncio.sleep(30)

    async def fetch_minimal_logs(self, account, cuid):
        logger.info(f"      🔍 [查刀] 正在请求 UID: {cuid} 的战绩目录...")
        data_list, err = await self.safe_request(account, {"data": {"TargetCUID": cuid}, "route": "GuildWarHandler.QueryGuildWarBattleLogListByAccount"})
        
        if err:
            logger.error(f"      ❌ [查刀] UID: {cuid} 目录请求失败: {err}")
            return [], err
        if not data_list or "SubLogs" not in data_list: 
            logger.info(f"      ⚪ [查刀] UID: {cuid} 暂无战绩记录。")
            return [], None

        battle_ids = []
        for s in data_list["SubLogs"]:
            attacker_cuid = str(s.get("AttackerPlayerInfo", {}).get("CUID", ""))
            if attacker_cuid == str(cuid):
                bid = s["_id"]["$oid"] if isinstance(s.get("_id"), dict) else s.get("_id")
                if bid and bid not in battle_ids:
                    battle_ids.append(bid)
        
        battle_ids = battle_ids[:3]
        if not battle_ids: 
            logger.info(f"      ⚪ [查刀] UID: {cuid} 有记录但不是主动进攻的刀。")
            return [], None

        logger.info(f"      🎯 [查刀] UID: {cuid} 找到 {len(battle_ids)} 场进攻对局，准备并发拉取战况详情...")
        clean_battles = []
        pending_ids = list(battle_ids)
        
        while pending_ids:
            chunk = pending_ids[:3]
            pending_ids = pending_ids[3:]
            
            logger.info(f"        🔄 正在并发拉取 {len(chunk)} 个详情包 (剩余 {len(pending_ids)} 个)...")
            tasks = [self.safe_request(account, {"data": {"TargetCUID": cuid, "TargetID": bid}, "route": "GuildWarHandler.QueryGuildWarBattleLogByID"}) for bid in chunk]
            results = await asyncio.gather(*tasks)
            
            for detail, detail_err in results:
                if not detail_err and detail and "Logs" in detail:
                    for log in detail["Logs"]:
                        ts = log.get("StartTime", {}).get("$date") if isinstance(log.get("StartTime"), dict) else log.get("StartTime")
                        formatted_time = datetime.fromtimestamp(ts/1000).strftime("%Y/%m/%d %H:%M:%S") if ts else str(datetime.now())

                        for r in log.get("EndDatas", []):
                            c1 = sorted([_normalize_code(char.get("StaticID")) for char in r.get("StartBattleInfo", {}).get("CampData1", {}).get("PositionRoleMap", {}).values() if char.get("StaticID")])
                            c2 = sorted([_normalize_code(char.get("StaticID")) for char in r.get("StartBattleInfo", {}).get("CampData2", {}).get("PositionRoleMap", {}).values() if char.get("StaticID")])
                            
                            if not c1 or not c2: continue
                            clean_battles.append({"date": formatted_time, "off_team": c1, "def_team": c2, "result": r.get("Result")})
            
            if pending_ids:
                await asyncio.sleep(random.uniform(1.0, 2.0))
        
        logger.info(f"      ✅ [查刀] UID: {cuid} 解析完毕，共提取出 {len(clean_battles)} 条有效小局记录。")
        return clean_battles, None

    async def _background_spider_task(self, account):
        logger.info("\n" + "="*60)
        logger.info("🚀 [GVG后台爬虫] 启动！开始执行前20公会深度摸排...")
        logger.info("="*60 + "\n")
        
        try:
            logger.info("⏳ 正在获取当前全服公会战排行榜...")
            rank_data, err = await self.safe_request(account, {"data": {}, "route": "GuildWarHandler.QueryNowGuildWarRank"})
            if err or not rank_data:
                logger.error(f"❌ [GVG爬虫] 获取排行榜失败: {err or '空'}")
                return

            guild_list = []
            for key, value in rank_data.items():
                if isinstance(value, list):
                    guild_list = value
                    break
            
            if not guild_list:
                logger.warning(f"⚠️ [GVG爬虫] 排行榜无内容，接口可能变更。")
                return

            top_guilds = guild_list[:20]
            logger.info(f"✅ [GVG爬虫] 成功锁定榜单前 {len(top_guilds)} 名公会！开始逐个清查：\n")

            all_flat_battles = []
            is_token_dead = False

            for index, g_info in enumerate(top_guilds):
                if is_token_dead: break
                
                guild_id, guild_name = self._extract_guild_info(g_info)
                if not guild_id: 
                    continue
                
                logger.info(f"🏢 [{index+1}/20] 正在潜入公会【{guild_name}】获取成员名单...")
                found_uids, last_data = await self._get_guild_members(account, guild_id)
                if not found_uids:
                    logger.warning(f"   ⚠️ 获取成员失败或该公会为空，跳过。")
                    continue
                
                logger.info(f"   ✅ 成功获取【{guild_name}】成员名单，共 {len(found_uids)} 人。开始查战绩：")
                
                guild_battles_count = 0
                for i, cuid in enumerate(found_uids):
                    logger.info(f"\n   ▶️ 开始清查 [{i+1}/{len(found_uids)}] ...")
                    battles, err = await self.fetch_minimal_logs(account, cuid)
                    
                    if err and "Duplicate Login" in err:
                        logger.error(f"💥 [GVG爬虫] 遭遇 SessionID 过期，立刻熔断！停止后续所有抓取！")
                        is_token_dead = True
                        break
                        
                    if not err:
                        all_flat_battles.extend(battles)
                        guild_battles_count += len(battles)
                    
                    if i < len(found_uids) - 1:
                        await asyncio.sleep(random.uniform(2.0, 3.5))

                if is_token_dead: break

                logger.info(f"\n✅ 公会【{guild_name}】清查大捷！本团总计贡献 {guild_battles_count} 刀记录。")
                
                if index < len(top_guilds) - 1:
                    logger.info(f"💤 [GVG爬虫] 准备前往下一个公会，安全防刷冷却 5~10 秒...\n")
                    await asyncio.sleep(random.uniform(5.0, 10.0))
            
            logger.info("\n" + "="*60)
            if all_flat_battles:
                file_name = f"GVG_Auto_Minimal_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
                save_path = os.path.join(os.path.dirname(__file__), file_name)
                
                logger.info(f"💾 正在将 {len(all_flat_battles)} 条有效记录写入硬盘...")
                with open(save_path, "w", encoding="utf-8") as f:
                    json.dump({"MinimalBattles": all_flat_battles}, f, ensure_ascii=False, indent=2)
                
                logger.info("🔄 正在触发本地数据热重载与 30 天旧数据清理...")
                self.raw_battles = self._load_all_battles_and_clean()
                logger.info(f"🎉 [GVG爬虫] 摸排全部圆满结束！新数据与水印已全服生效！")
            else:
                if is_token_dead:
                    logger.warning("⚠️ [GVG爬虫] 因令牌失效中途熔断，本次未写入任何新数据。请更换账号/Token！")
                else:
                    logger.warning("⚠️ [GVG爬虫] 摸排结束，但全服竟然没有产生任何新数据入库。")
            logger.info("="*60 + "\n")

        except Exception as e:
            logger.error(f"💥 [GVG爬虫] 发生未预料异常：{e}\n{traceback.format_exc()[:500]}")
        finally:
            self.account_pool.release(account)
            logger.info("[GVG爬虫] 线程任务结束，账号资源已释放。")

    def _extract_guild_info(self, g_info):
        guild_sub = g_info.get("GuildSubInfo", {})
        
        g_id = guild_sub.get("GuildID") or guild_sub.get("ID")
        if not g_id:
            _id_f = guild_sub.get("_id")
            g_id = _id_f.get("$oid") if isinstance(_id_f, dict) else _id_f
            
        if not g_id:
            g_id = g_info.get("GuildID")
            
        g_name = guild_sub.get("Name") or g_info.get("GuildName") or g_info.get("Name") or "未知公会"
        return g_id, g_name

    def _extract_uids_from_json(self, data):
        if not data: return []
        data_str = json.dumps(data)
        uids = []
        patterns = [
            r'"[cC][uU][iI][dD]"\s*:\s*"?(\d+)"?',
            r'"[pP]layer[iI][dD]"\s*:\s*"?(\d+)"?',
            r'"[uU][iI][dD]"\s*:\s*"?(\d+)"?'
        ]
        for p in patterns:
            uids.extend(re.findall(p, data_str))
        valid_uids = [u for u in uids if 6 <= len(u) <= 12]
        return list(set(valid_uids))

    @filter.command("更新数据")
    async def manual_update(self, event: AstrMessageEvent):
        sender_id = event.get_sender_id()
        if not self.admin_id:
            self.admin_id = sender_id
            self._save_admin(sender_id)
            yield event.plain_result(f"🔑 已永久绑定管理员账号：{sender_id}")
        elif str(self.admin_id) != str(sender_id):
            yield event.plain_result("❌ 权限不足。")
            return

        account = await self.account_pool.acquire()
        asyncio.create_task(self._background_spider_task(account))
        
        yield event.plain_result(
            "🚀爬虫已在后台隐蔽启动！\n"
            "👉 在机器人的【控制台(Console)】中查看实时摸排进度！\n"
        )

    def _load_all_battles_and_clean(self):
        current_dir = os.path.dirname(os.path.abspath(__file__))
        battles = []
        cutoff_date = datetime.now() - timedelta(days=60)
        
        files_to_delete = []
        file_count = 0 
        processed_oids = set()  
        processed_sigs = set()  
        
        for filename in os.listdir(current_dir):
            if "GVG" in filename and filename.endswith(".json"):
                json_path = os.path.join(current_dir, filename)
                file_count += 1
                has_recent_data = False
                
                with open(json_path, 'r', encoding='utf-8') as f:
                    try:
                        raw_json = json.load(f)
                        if "MinimalBattles" in raw_json:
                            for b in raw_json["MinimalBattles"]:
                                try:
                                    match_date = datetime.strptime(b["date"], "%Y/%m/%d %H:%M:%S")
                                except ValueError: continue
                                
                                off_t, def_t = tuple(_normalize_code(x) for x in b["off_team"]), tuple(_normalize_code(x) for x in b["def_team"])
                                sig = (b["date"], off_t, def_t, b["result"])
                                if sig in processed_sigs: continue  
                                processed_sigs.add(sig)
                                
                                if match_date >= cutoff_date:
                                    has_recent_data = True
                                    battles.append({"date": match_date, "off_team": off_t, "def_team": def_t, "result": b["result"]})
                                    
                        elif "Logs" in raw_json:
                            for log in raw_json["Logs"]:
                                oid = log.get("_id", {}).get("$oid", "")
                                if oid and oid in processed_oids: continue 
                                if oid: processed_oids.add(oid)

                                start_time_str = log.get("StartTime", "")
                                try: match_date = datetime.strptime(start_time_str, "%Y/%m/%d %H:%M:%S")
                                except ValueError: continue
                                
                                if match_date >= cutoff_date:
                                    has_recent_data = True
                                    for round_data in log.get("Rounds", []):
                                        c1, c2 = sorted([_normalize_code(x) for x in round_data.get("Attacker", [])]), sorted([_normalize_code(x) for x in round_data.get("Defender", [])])
                                        if not c1 or not c2: continue
                                        battles.append({"date": match_date, "off_team": tuple(c1), "def_team": tuple(c2), "result": round_data.get("Result", "")})
                    except Exception: pass
                        
                if not has_recent_data: files_to_delete.append(json_path)

        for old_file in files_to_delete:
            try: os.remove(old_file)
            except: pass

        if battles:
            weekday_map = ["一", "二", "三", "四", "五", "六", "日"]
            latest_battle_time = max(b["date"] for b in battles)
            
            adjusted_latest_time = latest_battle_time - timedelta(hours=8)
            latest_gvg_date = adjusted_latest_time.date()
            
            latest_gvg_count = 0
            for b in battles:
                adj_date = (b["date"] - timedelta(hours=8)).date()
                if adj_date == latest_gvg_date:
                    latest_gvg_count += 1
            
            wd_index = latest_gvg_date.weekday()
            while wd_index not in [0, 2, 4]:
                latest_gvg_date -= timedelta(days=1)
                wd_index = latest_gvg_date.weekday()

            date_str = f"{latest_gvg_date.year}年{latest_gvg_date.month}月{latest_gvg_date.day}日"
            self.last_update_date_str = f"最近一次 {date_str} 团战已更新 {latest_gvg_count} 条不重复记录"
        else:
            self.last_update_date_str = "暂无数据"

        print(f"✅ GVG 数据加载完毕！读取了 {file_count} 个文件，去重后共 {len(battles)} 场有效对局。水印已更新！")
        return battles

    def _to_pinyin_str(self, text: str) -> str:
        py_list = pinyin(text, style=Style.NORMAL, errors='ignore')
        return "".join([i[0].lower() for i in py_list])

    def _build_alias_mapping(self):
        mapping = {}
        name_to_code = {v: k for k, v in CODE_TO_NAME.items()}
        for code, name in CODE_TO_NAME.items():
            mapping[name.lower()] = code
            mapping[code.lower()] = code 
            norm = _normalize_code(code)
            if norm != code:
                mapping[norm.lower()] = code
                mapping[code.lower()] = code
        for standard_name, aliases in NICKNAME_DICT.items():
            code = name_to_code.get(standard_name)
            if code:
                mapping[standard_name.lower()] = code 
                for alias in aliases: mapping[alias.lower()] = code
        return mapping

    def _build_pinyin_mapping(self):
        pinyin_map = {}
        for name, code in self.alias_to_code.items():
            pinyin_map[self._to_pinyin_str(name)] = code
        return pinyin_map

    def _get_char_code(self, user_input: str):
        lower_input = user_input.lower()
        if code := self.alias_to_code.get(lower_input): return code
        return self.pinyin_to_code.get(self._to_pinyin_str(lower_input))

    def _split_exact_role_text(self, text: str, count: int = 3):
        compact = re.sub(r"\s+", "", str(text or "").strip())
        if not compact:
            return None
        direct_parts = str(text or "").split()
        if len(direct_parts) == count and all(self._get_char_code(p) for p in direct_parts):
            return direct_parts

        aliases = sorted(
            ((alias, code) for alias, code in self.alias_to_code.items() if alias),
            key=lambda item: len(item[0]),
            reverse=True
        )
        lower_text = compact.lower()

        def dfs(pos, picked):
            if len(picked) == count:
                return picked if pos == len(lower_text) else None
            remaining = count - len(picked)
            if pos >= len(lower_text) or len(lower_text) - pos < remaining:
                return None
            for alias, code in aliases:
                if lower_text.startswith(alias, pos):
                    result = dfs(pos + len(alias), picked + [(compact[pos:pos + len(alias)], code)])
                    if result:
                        return result
            return None

        result = dfs(0, [])
        return [name for name, _ in result] if result else None

    def _split_prefixed_args(self, tail: str):
        tail = str(tail or "").strip()
        if not tail:
            return []
        if re.search(r"\s", tail):
            return tail.split()
        return self._split_exact_role_text(tail, 3) or [tail]

    def _parse_args(self, args_list):
        includes = []
        excludes = []
        for arg in args_list:
            if not arg: continue
            arg = str(arg).strip()
            if arg.startswith('-') or arg.startswith('—') or arg.startswith('－'):
                cleaned = arg.lstrip('-—－').strip()
                if cleaned:
                    excludes.append(cleaned)
            else:
                includes.append(arg)
        return includes, excludes

    def _get_homework_stats(self):
        def_stats = {}
        for b in self.raw_battles:
            dt, ot, res = b["def_team"], b["off_team"], b["result"]
            if dt not in def_stats: def_stats[dt] = {"total_matches": 0, "def_wins": 0, "def_draws": 0, "offense_records": {}}
            def_stats[dt]["total_matches"] += 1
            if res == "Lose": def_stats[dt]["def_wins"] += 1
            elif res == "Draw": def_stats[dt]["def_draws"] += 1

            if ot not in def_stats[dt]["offense_records"]: def_stats[dt]["offense_records"][ot] = {"matches": 0, "wins": 0, "draws": 0}
            def_stats[dt]["offense_records"][ot]["matches"] += 1
            if res == "Win": def_stats[dt]["offense_records"][ot]["wins"] += 1
            elif res == "Draw": def_stats[dt]["offense_records"][ot]["draws"] += 1
        return def_stats

    def _get_combo_stats(self, side="def", exclude_codes=None):
        if exclude_codes is None: exclude_codes = set()
        else: exclude_codes = set(exclude_codes)

        stats = {1: {}, 2: {}, 3: {}}
        for b in self.raw_battles:
            team, res = (b["def_team"], b["result"]) if side == "def" else (b["off_team"], b["result"])
            
            if exclude_codes and any(_code_in_collection(c, exclude_codes) for c in team):
                continue
                
            is_win, is_draw = (res == "Lose", res == "Draw") if side == "def" else (res == "Win", res == "Draw")
            for k in [1, 2, 3]:
                if len(team) < k: continue
                for combo in itertools.combinations(sorted(team), k):
                    if combo not in stats[k]: stats[k][combo] = {"matches": 0, "wins": 0, "draws": 0}
                    stats[k][combo]["matches"] += 1
                    if is_win: stats[k][combo]["wins"] += 1
                    elif is_draw: stats[k][combo]["draws"] += 1
        
        ranked_lists = {1: [], 2: [], 3: []}
        for k in [1, 2, 3]:
            combo_list = []
            for combo, data in stats[k].items():
                win_rate = (data["wins"] / data["matches"]) * 100 if data["matches"] else 0
                combo_list.append({"team": combo, "matches": data["matches"], "wins": data["wins"], "draws": data["draws"], "win_rate": win_rate})
            combo_list.sort(key=lambda x: (x["matches"], x["win_rate"]), reverse=True)
            for i, item in enumerate(combo_list): item["rank"] = i + 1
            ranked_lists[k] = combo_list
        return ranked_lists

    def _draw_image_panel(self, title, subtitle, sections, filename, side="def", title_codes=None, title_prefix="", title_suffix=""):
        current_dir = os.path.dirname(os.path.abspath(__file__))
        font_path = os.path.join(SHARED_DIR, "font.ttf")
        if not os.path.exists(font_path): raise FileNotFoundError("Font missing")

        title_font, sub_font, section_font, text_font, small_font = [ImageFont.truetype(font_path, s) for s in (28, 20, 24, 24, 16)]
        def get_text_width(text, font):
            if not text: return 0
            try: return int(draw.textlength(text, font=font))
            except AttributeError:
                try: return draw.textbbox((0, 0), text, font=font)[2]
                except AttributeError: return draw.textsize(text, font=font)[0]

        width, header_h, row_h, section_title_h, footer_h = 700, 140, 90, 50, 50
        height = header_h + footer_h
        for sec in sections:
            if sec.get("title"): height += section_title_h
            height += len(sec["data"]) * row_h
            
        img = PILImage.new("RGB", (width, height), (28, 28, 32))
        draw = ImageDraw.Draw(img)
        
        if title_codes:
            x_title = 40
            if title_prefix:
                draw.text((x_title, 30), title_prefix, font=title_font, fill=(255, 255, 255))
                x_title += get_text_width(title_prefix, title_font) + 10
            for code in title_codes:
                target_path = _find_avatar_path(code)
                if target_path:
                    try:
                        av = PILImage.open(target_path).convert("RGBA").resize((44, 44))
                        img.paste(av, (x_title, 22), av)
                    except: pass
                else:
                    draw.rectangle([(x_title, 22), (x_title+44, 66)], fill=(70, 70, 80))
                    draw.text((x_title+2, 35), _safe_code_name(code)[:2], font=small_font, fill=(200, 200, 200))
                x_title += 52 
            if title_suffix: draw.text((x_title, 30), title_suffix, font=title_font, fill=(255, 255, 255))
        else: draw.text((40, 30), title, font=title_font, fill=(255, 255, 255))
            
        draw.text((40, 75), subtitle, font=sub_font, fill=(170, 170, 180), spacing=6)
        
        y = header_h
        for sec in sections:
            if sec.get("title"):
                draw.text((40, y + 10), sec["title"], font=section_font, fill=(100, 200, 255))
                y += section_title_h
            for i, item in enumerate(sec["data"]):
                draw.rounded_rectangle([(30, y + 5), (width - 30, y + row_h - 5)], radius=8, fill=(42, 42, 48))
                rank = item.get("rank", i + 1)
                rank_color = (255, 215, 0) if rank == 1 else (192, 192, 192) if rank == 2 else (205, 127, 50) if rank == 3 else (130, 130, 140)
                draw.text((50, y + 30), f"#{rank}", font=title_font, fill=rank_color)
                
                codes = item.get("team")
                x_start, avatar_spacing, num_avatars = 140, 75, len(codes)
                text_block_x = x_start + (num_avatars * avatar_spacing) + 20 
                for offset_idx, code in enumerate(codes):
                    x_offset = x_start + offset_idx * avatar_spacing
                    target_path = _find_avatar_path(code)
                    if target_path:
                        try:
                            av = PILImage.open(target_path).convert("RGBA").resize((60, 60))
                            img.paste(av, (x_offset, y + 15), av)
                        except: pass
                    else:
                        draw.rectangle([(x_offset, y+15), (x_offset+60, y+75)], fill=(70, 70, 80))
                        draw.text((x_offset+5, y+35), _safe_code_name(code)[:3], font=small_font, fill=(200, 200, 200))
                    if num_avatars == 1:
                        draw.text((x_offset + 80, y + 30), _safe_code_name(code), font=text_font, fill=(255, 255, 255))
                        text_block_x += 120 
                    
                matches, wins, draws = item.get("matches", 0), item.get("wins", 0), item.get("draws", 0)
                win_rate, losses = item.get("win_rate", 0), matches - wins - draws
                is_def_view = (side == "def") or item.get("_force_def_view", False)
                win_text, type_text = ("防守胜率", "挨打") if is_def_view else ("胜率", "出战")
                
                if is_def_view:
                    wr_color = (80, 250, 120) if win_rate >= 30 else (250, 200, 80) if win_rate >= 20 else (250, 80, 80)
                else:
                    wr_color = (80, 250, 120) if win_rate >= 85 else (250, 200, 80) if win_rate >= 70 else (250, 80, 80)
                final_text_x = max(text_block_x, 370) 
                
                draw.text((final_text_x + 30, y + 20), f"{win_text}: {win_rate:.1f}%", font=text_font, fill=wr_color)
                draw.text((final_text_x, y + 55), f"战绩: {wins}胜 {draws}平 {losses}负 | {type_text} {matches}次", font=small_font, fill=(160, 160, 170))
                y += row_h

        footer_text = f"数据来源：GVG前二十名   |   {self.last_update_date_str}"
        fw = get_text_width(footer_text, small_font)
        draw.text(((width - fw) / 2, height - 35), footer_text, font=small_font, fill=(100, 100, 110))

        out_path = os.path.join(current_dir, filename)
        img.save(out_path)
        return out_path

    def _calculate_tiers(self, side="def"):
        stats = {}
        for b in self.raw_battles:
            team, res = (b["def_team"], b["result"]) if side == "def" else (b["off_team"], b["result"])
            is_win = (side == "def" and res == "Lose") or (side == "off" and res == "Win")
            for char in team:
                if char not in stats: stats[char] = {"matches": 0, "wins": 0}
                stats[char]["matches"] += 1
                if is_win: stats[char]["wins"] += 1
                    
        valid_chars = []
        for char, data in stats.items():
            if data["matches"] >= 50:  
                win_rate = data["wins"] / data["matches"]
                valid_chars.append({"code": char, "matches": data["matches"], "win_rate": win_rate * 100, "score": win_rate * 100 * math.pow(data["matches"], 0.3)})
                
        valid_chars.sort(key=lambda x: x["score"], reverse=True)
        N = len(valid_chars)
        if N == 0: return []
            
        t0_idx, t1_idx = max(1, int(N * 0.10)), max(max(1, int(N * 0.10)) + 1, int(N * 0.25))
        t2_idx, t3_idx = max(t1_idx + 1, int(N * 0.50)), max(max(t1_idx + 1, int(N * 0.50)) + 1, int(N * 0.80))
        
        return [
            {"tier": "T0", "color": (255, 80, 80), "chars": valid_chars[:t0_idx]},
            {"tier": "T1", "color": (255, 165, 0), "chars": valid_chars[t0_idx:t1_idx]},
            {"tier": "T2", "color": (255, 215, 0), "chars": valid_chars[t1_idx:t2_idx]},
            {"tier": "T3", "color": (150, 200, 255), "chars": valid_chars[t2_idx:t3_idx]}
        ]

    def _draw_tier_panel(self, def_tiers, off_tiers, filename):
        current_dir = os.path.dirname(os.path.abspath(__file__))
        font_path = os.path.join(SHARED_DIR, "font.ttf")
        if not os.path.exists(font_path): raise FileNotFoundError("Font missing")

        title_font, sub_font, section_font, small_font = [ImageFont.truetype(font_path, s) for s in (36, 20, 28, 16)]
        tier_font = ImageFont.truetype(font_path, 32)
        
        width, x_start, avatar_size, spacing, max_per_row = 850, 130, 60, 12, 10
        
        def calc_section_height(tiers):
            h = 0
            for t in tiers:
                if not t["chars"]: continue
                h += max(math.ceil(len(t["chars"]) / max_per_row) * (avatar_size + spacing) + spacing, 80)
            return h
            
        header_h, section_title_h, footer_h = 130, 60, 60
        height = header_h + section_title_h * 2 + calc_section_height(def_tiers) + calc_section_height(off_tiers) + footer_h
        img = PILImage.new("RGB", (width, height), (28, 28, 32))
        draw = ImageDraw.Draw(img)
        
        draw.text((40, 30), " 星陨计划 GVG 团战梯度榜", font=title_font, fill=(255, 255, 255))
        draw.text((40, 80), "基于实战数据生成，计算公式：胜率*场次^0.3，结果仅供参考，并不代表真实强度", font=sub_font, fill=(170, 170, 180))
        
        def draw_tiers(tiers, start_y, title):
            draw.text((40, start_y), title, font=section_font, fill=(100, 200, 255))
            y = start_y + section_title_h
            for t in tiers:
                if not t["chars"]: continue
                tier_h = max(math.ceil(len(t["chars"]) / max_per_row) * (avatar_size + spacing) + spacing, 80)
                draw.rounded_rectangle([(30, y), (110, y + tier_h - spacing)], radius=8, fill=t["color"])
                
                try: tw = int(draw.textlength(t["tier"], font=tier_font))
                except: tw = draw.textsize(t["tier"], font=tier_font)[0]
                draw.text((30 + (80 - tw)/2, y + (tier_h - spacing)/2 - 18), t["tier"], font=tier_font, fill=(30, 30, 30))
                
                for i, char_data in enumerate(t["chars"]):
                    ax, ay = x_start + (i % max_per_row) * (avatar_size + spacing), y + spacing + (i // max_per_row) * (avatar_size + spacing)
                    code = char_data["code"]
                    target_path = _find_avatar_path(code)
                    if target_path:
                        try:
                            av = PILImage.open(target_path).convert("RGBA").resize((avatar_size, avatar_size))
                            img.paste(av, (ax, ay), av)
                        except: pass
                    else:
                        draw.rectangle([(ax, ay), (ax+avatar_size, ay+avatar_size)], fill=(70, 70, 80))
                        draw.text((ax+2, ay+20), _safe_code_name(code)[:3], font=small_font, fill=(200, 200, 200))
                y += tier_h
            return y
            
        draw_tiers(off_tiers, draw_tiers(def_tiers, header_h, " 防守梯度") + 20, " 进攻梯度")
        
        footer_text = f"注: 出场次数及表现靠后的角色不纳入本排行   |   {self.last_update_date_str}"
        try: fw = int(draw.textlength(footer_text, font=small_font))
        except: fw = draw.textsize(footer_text, font=small_font)[0]
        draw.text(((width - fw) / 2, height - 40), footer_text, font=small_font, fill=(100, 100, 110))

        out_path = os.path.join(current_dir, filename)
        img.save(out_path)
        return out_path

    async def _handle_tier_list(self, event: AstrMessageEvent):
        def_tiers, off_tiers = self._calculate_tiers(side="def"), self._calculate_tiers(side="off")
        if not def_tiers and not off_tiers:
            yield event.plain_result("⚠️ 当前有效对局数据不足，无法生成强度梯度。")
            return
            
        temp_filename = f"gvg_tier_{uuid.uuid4().hex}.png"
        try:
            img_path = self._draw_tier_panel(def_tiers, off_tiers, temp_filename)
            yield event.chain_result([AstrImage.fromFileSystem(img_path)])
            asyncio.create_task(self._delay_remove_image(img_path))
        except FileNotFoundError:
            yield event.plain_result("⚠️ 无法生成图片：请在插件目录中放入 font.ttf 字体文件！")

    @filter.event_message_type(filter.EventMessageType.ALL, priority=10)
    async def _on_compact_gvg_query(self, event: AstrMessageEvent):
        raw = (event.message_str or "").strip()
        if not raw:
            return
        _reload_hero_data()

        command_map = (
            ("团战作业", self.gvg_homework),
            ("团战防守", self.hot_defense),
            ("团战进攻", self.hot_offense),
            ("热门防守", self.hot_defense),
            ("热门进攻", self.hot_offense),
        )
        for command, handler in command_map:
            if raw == command or not raw.startswith(command):
                continue
            if command.startswith("热门") and len(raw) > len(command) and raw[len(command)].isspace():
                return
            tail = raw[len(command):].strip()
            if not tail:
                return
            parts = self._split_prefixed_args(tail)
            async for result in handler(event, *parts):
                yield result
            return

        if raw.startswith(("团战", "热门", "更新数据", "生成排行", "梯度", "排行")):
            return
        parts = self._split_exact_role_text(raw, 3)
        if not parts:
            return
        async for result in self.gvg_homework(event, *parts):
            yield result

    async def _handle_hot_query(self, event: AstrMessageEvent, side, req_chars_raw):
        includes, excludes = self._parse_args(req_chars_raw)
        req_codes = [self._get_char_code(c) for c in includes]
        exclude_codes = [self._get_char_code(c) for c in excludes]
        
        if missing := [c for c, code in zip(includes + excludes, req_codes + exclude_codes) if not code]:
            yield event.plain_result(f"⚠️ 找不到角色：{', '.join(missing)}")
            return

        ranked_lists = self._get_combo_stats(side=side, exclude_codes=exclude_codes)
        k = len(req_codes)

        if k == 0:
            top_10_chars = ranked_lists[1][:10]
            full_team_stats = {}
            for b in self.raw_battles:
                team, res = (b["def_team"], b["result"]) if side == "def" else (b["off_team"], b["result"])
                
                if exclude_codes and any(_code_in_collection(c, exclude_codes) for c in team): continue
                
                if team not in full_team_stats: full_team_stats[team] = {"matches": 0, "wins": 0, "draws": 0}
                full_team_stats[team]["matches"] += 1
                if (side == "def" and res == "Lose") or (side == "off" and res == "Win"): full_team_stats[team]["wins"] += 1
                elif res == "Draw": full_team_stats[team]["draws"] += 1
                    
            all_full_teams = [{"team": t, "matches": d["matches"], "wins": d["wins"], "draws": d["draws"], "win_rate": (d["wins"]/d["matches"])*100} for t, d in full_team_stats.items()]
            all_full_teams.sort(key=lambda x: (x["matches"], x["win_rate"]), reverse=True)
            for i, item in enumerate(all_full_teams): item["rank"] = i + 1
            
            try:
                t_type = "防守" if side == "def" else "进攻"
                subtitle = f"按出场频次与{t_type}胜率排行，实时生成最新数据榜单"
                if exclude_codes: subtitle += f"\n已排除: [{' + '.join([_safe_code_name(c) for c in exclude_codes])}]"
                
                img_path = self._draw_image_panel(f" 近两月热门{t_type}数据", subtitle, [{"title": f" 单角色出场率 Top 10", "data": top_10_chars}, {"title": f" 完整{t_type}阵容 Top 10", "data": all_full_teams[:10]}], f"gvg_temp_{uuid.uuid4().hex}.png", side)
                yield event.chain_result([AstrImage.fromFileSystem(img_path)])
                asyncio.create_task(self._delay_remove_image(img_path))
            except FileNotFoundError: yield event.plain_result("⚠️ 缺少 font.ttf 字体文件。")
            return

        target_combo = tuple(sorted(req_codes))
        target_list = ranked_lists[k]
        target_idx = next((idx for idx, item in enumerate(target_list) if item["team"] == target_combo), -1)
        
        if target_idx == -1:
            try:
                t_type = "防守" if side == "def" else "进攻"
                subtitle = f"近两个月暂无包含该组合的战报。"
                if exclude_codes: subtitle += f"\n(已应用排除条件)"
                
                img_path = self._draw_image_panel("", subtitle, [], f"gvg_temp_{uuid.uuid4().hex}.png", side, title_codes=target_combo, title_prefix=" " if side == "off" else " ", title_suffix=f" | 热门{t_type}分析")
                yield event.chain_result([AstrImage.fromFileSystem(img_path)])
                asyncio.create_task(self._delay_remove_image(img_path))
            except FileNotFoundError: yield event.plain_result("⚠️ 缺少 font.ttf 字体文件。")
            return

        target_data = target_list[target_idx]
        total_combos = len(target_list)
        window_data = target_list[max(0, target_idx - 4):min(total_combos, target_idx + 5)]

        top_10_full_teams = []
        if k < 3:
            req_set = set(target_combo)
            full_team_stats = {}
            for b in self.raw_battles:
                team = b["def_team"] if side == "def" else b["off_team"]
                
                if exclude_codes and any(_code_in_collection(c, exclude_codes) for c in team): continue
                
                if req_set.issubset(set(team)):
                    if team not in full_team_stats: full_team_stats[team] = {"matches": 0, "wins": 0, "draws": 0}
                    full_team_stats[team]["matches"] += 1
                    if (side == "def" and b["result"] == "Lose") or (side == "off" and b["result"] == "Win"): full_team_stats[team]["wins"] += 1
                    elif b["result"] == "Draw": full_team_stats[team]["draws"] += 1
                        
            top_10_full_teams = [{"team": t, "matches": d["matches"], "wins": d["wins"], "draws": d["draws"], "win_rate": (d["wins"]/d["matches"])*100} for t, d in full_team_stats.items()]
            top_10_full_teams.sort(key=lambda x: (x["matches"], x["win_rate"]), reverse=True)
            for i, item in enumerate(top_10_full_teams[:10]): item["rank"] = i + 1
            top_10_full_teams = top_10_full_teams[:10]

        beaten_defs = []
        if k == 3 and side == "off":
            target_def_stats = {}
            for b in self.raw_battles:
                if b["off_team"] == target_combo:
                    dt, res = b["def_team"], b["result"]
                    if dt not in target_def_stats: target_def_stats[dt] = {"matches": 0, "wins": 0, "draws": 0}
                    target_def_stats[dt]["matches"] += 1
                    if res == "Win": target_def_stats[dt]["wins"] += 1
                    elif res == "Draw": target_def_stats[dt]["draws"] += 1
                        
            beaten_defs = [{"team": t, "matches": d["matches"], "wins": d["wins"], "draws": d["draws"], "win_rate": (d["wins"]/d["matches"])*100 if d["matches"] else 0, "_force_def_view": False} for t, d in target_def_stats.items()]
            beaten_defs.sort(key=lambda x: (x["matches"], x["win_rate"]), reverse=True)
            for i, item in enumerate(beaten_defs[:10]): item["rank"] = i + 1

        t_type = "防守" if side == "def" else "进攻"
        subtitle = f" 组合总场次: {target_data['matches']}次 | 综合胜率: {target_data['win_rate']:.1f}%\n 在所有的 {k}人组合 中，热度居第 {target_data['rank']} 名 (共 {total_combos} 种)"
        if exclude_codes: subtitle += f"\n 已排除: [{' + '.join([_safe_code_name(c) for c in exclude_codes])}]"
        
        sections = [{"title": f" 同规模({k}人组合) 附近热度排名情况", "data": window_data}]
        if k < 3: sections.append({"title": f" 包含所选角色的实际出战阵容 Top 10", "data": top_10_full_teams})
        elif k == 3 and side == "off" and beaten_defs: sections.append({"title": f" 这套进攻阵容最常打的防守队 Top 10", "data": beaten_defs[:10]})

        try:
            img_path = self._draw_image_panel("", subtitle, sections, f"gvg_temp_{uuid.uuid4().hex}.png", side, title_codes=target_combo, title_prefix=" ", title_suffix=f" | 热门{t_type}分析")
            yield event.chain_result([AstrImage.fromFileSystem(img_path)])
            asyncio.create_task(self._delay_remove_image(img_path))
            if side == "def" and k == 3: yield event.plain_result("\n💡 提示：输入“团战作业 角色1 角色2 角色3”来查看针对此阵容的推荐进攻方案。")
        except FileNotFoundError:
            yield event.plain_result("⚠️ 无法生成图片：请在插件目录中放入 font.ttf 字体文件！")

    @filter.command("团战作业")
    async def gvg_homework(self, event: AstrMessageEvent, 
                           char1: str = "", char2: str = "", char3: str = "", char4: str = "", char5: str = "", 
                           char6: str = "", char7: str = "", char8: str = "", char9: str = "", char10: str = "", 
                           char11: str = "", char12: str = "", char13: str = "", char14: str = "", char15: str = "", 
                           char16: str = "", char17: str = "", char18: str = "", char19: str = "", char20: str = "", 
                           char21: str = "", char22: str = "", char23: str = "", char24: str = "", char25: str = "", 
                           char26: str = "", char27: str = "", char28: str = "", char29: str = "", char30: str = ""):
        _reload_hero_data()
        args = [char1, char2, char3, char4, char5, char6, char7, char8, char9, char10, 
                char11, char12, char13, char14, char15, char16, char17, char18, char19, char20, 
                char21, char22, char23, char24, char25, char26, char27, char28, char29, char30]
        includes, excludes = self._parse_args(args)
        
        if len(includes) < 3:
            yield event.plain_result("识别错误，输入格式：团战作业[空格]防守角色1[空格]防守角色2[空格]防守角色3[空格][-排除进攻角色]")
            return

        def_chars = includes[:3]
        off_chars = includes[3:]
        
        def_codes = [self._get_char_code(c) for c in def_chars]
        off_codes = [self._get_char_code(c) for c in off_chars]
        exclude_codes = [self._get_char_code(c) for c in excludes]

        if missing := [c for c, code in zip(def_chars + off_chars + excludes, def_codes + off_codes + exclude_codes) if not code]:
            yield event.plain_result(f"⚠️ 找不到角色：{', '.join(missing)}")
            return

        def_team, def_stats = tuple(sorted(def_codes)), self._get_homework_stats()
        
        if def_team not in def_stats:
            try:
                img_path = self._draw_image_panel("", "近两个月暂无该防守阵容的交互数据。", [], f"gvg_temp_{uuid.uuid4().hex}.png", side="off", title_codes=def_team, title_prefix="防守: ")
                yield event.chain_result([AstrImage.fromFileSystem(img_path)])
                asyncio.create_task(self._delay_remove_image(img_path))
            except FileNotFoundError: yield event.plain_result("⚠️ 缺少 font.ttf 字体文件。")
            return

        stats_data = def_stats[def_team]
        global_def_win_rate = (stats_data["def_wins"] / stats_data["total_matches"]) * 100 if stats_data["total_matches"] else 0
        offense_list = []
        
        for off_team, stats in stats_data["offense_records"].items():
            if off_codes and not all(_code_in_collection(req_code, off_team) for req_code in off_codes): continue
            
            if exclude_codes and any(_code_in_collection(ex_code, off_team) for ex_code in exclude_codes): continue
                
            offense_list.append({"team": off_team, "matches": stats["matches"], "wins": stats["wins"], "draws": stats["draws"], "win_rate": (stats["wins"] / stats["matches"]) * 100, "score": stats["wins"] / (stats["matches"] + 50)})
            
        if not offense_list:
            subtitle = "未找到符合条件的进攻作业数据。"
            if off_codes: subtitle += f"\n指定包含的进攻角色: [{' + '.join([_safe_code_name(c) for c in off_codes])}]"
            if exclude_codes: subtitle += f"\n已排除的进攻角色: [{' + '.join([_safe_code_name(c) for c in exclude_codes])}]"
            try:
                img_path = self._draw_image_panel("", subtitle, [], f"gvg_temp_{uuid.uuid4().hex}.png", side="off", title_codes=def_team, title_prefix="防守: ")
                yield event.chain_result([AstrImage.fromFileSystem(img_path)])
                asyncio.create_task(self._delay_remove_image(img_path))
            except FileNotFoundError: yield event.plain_result("⚠️ 缺少 font.ttf 字体文件。")
            return
            
        offense_list.sort(key=lambda x: (x["score"], x["win_rate"], x["matches"]), reverse=True)
        top_10_offense = offense_list[:10]
        for i, item in enumerate(top_10_offense): item["rank"] = i + 1

        subtitle = f" 防守被击总数: {stats_data['total_matches']}次 | 宏观防守胜率: {global_def_win_rate:.1f}%"
        if off_codes: subtitle += f"\n 进攻指定包含: [{' + '.join([_safe_code_name(c) for c in off_codes])}]"
        if exclude_codes: subtitle += f"\n 进攻已排除: [{' + '.join([_safe_code_name(c) for c in exclude_codes])}]"
            
        try:
            img_path = self._draw_image_panel("", subtitle, [{"title": " 推荐进攻阵容 Top 10", "data": top_10_offense}], f"gvg_temp_{uuid.uuid4().hex}.png", side="off", title_codes=def_team, title_prefix="防守: ")
            yield event.chain_result([AstrImage.fromFileSystem(img_path)])
            asyncio.create_task(self._delay_remove_image(img_path))
        except FileNotFoundError: yield event.plain_result("⚠️ 无法生成图片：请在插件目录中放入 font.ttf 字体文件！")

    def _get_top_names(self, tiers):
        names = []
        for t in tiers:
            if t["tier"] in ["T0", "T1", "T2", "T3"]:
                for char in t["chars"]:
                    code = char["code"]
                    names.append(_safe_code_name(code))
        return names

    def _export_rank_list_to_json(self):
        try:
            def_tiers = self._calculate_tiers(side="def")
            off_tiers = self._calculate_tiers(side="off")

            def_top = self._get_top_names(def_tiers)
            off_top = self._get_top_names(off_tiers)

            output_data = {
                "attack_top": off_top,
                "defense_top": def_top
            }

            file_path = os.path.join(SHARED_DIR, "rank_list.json")
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(output_data, f, ensure_ascii=False, indent=2)
            
            print(f"✅ 排行榜已成功覆盖导出至: {file_path}")
            return True, file_path
        except Exception as e:
            print(f"❌ 排行榜导出失败: {e}")
            return False, str(e)

    @filter.command("生成排行")
    async def cmd_generate_rank(self, event: AstrMessageEvent):
        _reload_hero_data()
        success, msg = self._export_rank_list_to_json()
        if success:
            yield event.plain_result(f"✅ 成功生成排行数据！\n文件已覆盖至：{msg}")
        else:
            yield event.plain_result(f"❌ 生成排行失败：{msg}")

    @filter.command("热门防守")
    async def hot_defense(self, event: AstrMessageEvent, 
                          char1: str = "", char2: str = "", char3: str = "", char4: str = "", char5: str = "", 
                          char6: str = "", char7: str = "", char8: str = "", char9: str = "", char10: str = "", 
                          char11: str = "", char12: str = "", char13: str = "", char14: str = "", char15: str = "", 
                          char16: str = "", char17: str = "", char18: str = "", char19: str = "", char20: str = "", 
                          char21: str = "", char22: str = "", char23: str = "", char24: str = "", char25: str = "", 
                          char26: str = "", char27: str = "", char28: str = "", char29: str = "", char30: str = ""):
        _reload_hero_data()
        args_list = [char1, char2, char3, char4, char5, char6, char7, char8, char9, char10, 
                     char11, char12, char13, char14, char15, char16, char17, char18, char19, char20, 
                     char21, char22, char23, char24, char25, char26, char27, char28, char29, char30]
        async for r in self._handle_hot_query(event, side="def", req_chars_raw=args_list): yield r

    @filter.command("热门进攻")
    async def hot_offense(self, event: AstrMessageEvent, 
                          char1: str = "", char2: str = "", char3: str = "", char4: str = "", char5: str = "", 
                          char6: str = "", char7: str = "", char8: str = "", char9: str = "", char10: str = "", 
                          char11: str = "", char12: str = "", char13: str = "", char14: str = "", char15: str = "", 
                          char16: str = "", char17: str = "", char18: str = "", char19: str = "", char20: str = "", 
                          char21: str = "", char22: str = "", char23: str = "", char24: str = "", char25: str = "", 
                          char26: str = "", char27: str = "", char28: str = "", char29: str = "", char30: str = ""):
        _reload_hero_data()
        args_list = [char1, char2, char3, char4, char5, char6, char7, char8, char9, char10, 
                     char11, char12, char13, char14, char15, char16, char17, char18, char19, char20, 
                     char21, char22, char23, char24, char25, char26, char27, char28, char29, char30]
        async for r in self._handle_hot_query(event, side="off", req_chars_raw=args_list): yield r

    @filter.command("团战梯度")
    async def cmd_tier_1(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_tier_list(event): yield r
        
    @filter.command("梯度")
    async def cmd_tier_2(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_tier_list(event): yield r
        
    @filter.command("团战榜单")
    async def cmd_tier_3(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_tier_list(event): yield r
        
    @filter.command("团战排行")
    async def cmd_tier_4(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_tier_list(event): yield r

    @filter.command("排行")
    async def cmd_tier_5(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_tier_list(event): yield r
