# 我独自保底
# 交流反馈群1047408517
import json
import os
import random
import asyncio
import hashlib
import time
import sys
import csv
from pathlib import Path
import aiohttp
from datetime import datetime, date, timedelta
import re

shared_dir = str(Path(__file__).resolve().parent.parent.parent / "plugin_data")
if shared_dir not in sys.path:
    sys.path.insert(0, shared_dir)
from g8_paths import HEROES_DIR, SHARED_DIR, UNPACKED_DIR, hero_head_icon_path, load_bond_nickname_table, load_role_nickname_table

NICKNAME_DICT, NAME_TO_CODE, CODE_TO_NAME = load_role_nickname_table()
_HERO_DATA_MTIME = 0

def _reload_hero_data():
    global CODE_TO_NAME, NAME_TO_CODE, NICKNAME_DICT, _HERO_DATA_MTIME
    try:
        from g8_paths import ROLE_NICKNAME_TABLE
        mtime = os.path.getmtime(ROLE_NICKNAME_TABLE)
        if mtime > _HERO_DATA_MTIME:
            NICKNAME_DICT, NAME_TO_CODE, CODE_TO_NAME = load_role_nickname_table()
            _HERO_DATA_MTIME = mtime
    except Exception:
        pass

STRICT_HERO_CODE_RE = re.compile(r"^H\d{3}$")
STRICT_ARTIFACT_CODE_RE = re.compile(r"^A\d{4}$")

ROLE_CHS_TABLE = UNPACKED_DIR / "Tables" / "Important" / "Localized_CHS" / "Role_CHS.csv"
ROLE_TABLE = UNPACKED_DIR / "Tables" / "Important" / "CSV" / "Role.csv"
ARTIFACT_TABLE = UNPACKED_DIR / "Tables" / "Important" / "CSV" / "Artifact.csv"

TRICOLOR_ELEMENTS = {"Fire", "Ice", "Earth", "火", "水", "木"}
ML_ELEMENTS = {"Light", "Dark", "光", "暗"}

GACHA_POOL_KEYS = [
    "3_color_3_hero", "3_color_4_hero", "3_color_5_hero",
    "3_color_3_arti", "3_color_4_arti", "3_color_5_arti",
    "ml_3_hero", "ml_4_hero", "ml_5_hero",
    "ltd_3_color_5_hero", "ltd_3_color_5_arti",
]

def _read_csv_dicts(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))

def _safe_int(value, default=0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default

def _valid_display_name(name: str, code_re: re.Pattern) -> bool:
    name = str(name or "").strip()
    return bool(name) and not code_re.fullmatch(name)

from jinja2 import Environment, FileSystemLoader
from html2image import Html2Image

from astrbot.api.all import *
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.message_components import Image as AstrImage
from astrbot.api.message_components import Image as AstrMsgImage

@register("g8_gacha", "我独自保底", "星陨模拟抽卡", "1.6.6")
class EpicGacha(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        
        self.plugin_dir = os.path.dirname(os.path.abspath(__file__))
        self.data_dir = os.path.join(self.plugin_dir, "data") 
        self.assets_dir = os.path.join(self.plugin_dir, "assets")  
        self.avatars_dir = os.path.join(SHARED_DIR, "avatars") 
        self.hero_icons_dir = HEROES_DIR
        
        self.data_path = os.path.join(self.data_dir, "gacha_user_data.json")
        self.toggles_path = os.path.join(self.data_dir, "gacha_toggles.json") 
        
        if not os.path.exists(self.data_dir): os.makedirs(self.data_dir)
        if not os.path.exists(self.assets_dir): os.makedirs(self.assets_dir)
            
        self.data = self._load_data()
        self.toggles = self._load_toggles()

        self.jinja_env = Environment(loader=FileSystemLoader(self.assets_dir))
        self.hti = Html2Image(output_path=self.data_dir)

        self.gacha_dict = self._load_dynamic_gacha_dict()

    def _load_dynamic_gacha_dict(self):
        pools = {key: [] for key in GACHA_POOL_KEYS}
        role_rows = {row.get("ID", "").strip(): row for row in _read_csv_dicts(ROLE_TABLE)}
        limited_role_codes = set()
        limited_artifact_codes = set()

        for code, row in role_rows.items():
            if not STRICT_HERO_CODE_RE.fullmatch(code):
                continue
            dynamic_field2 = row.get("DynamicField2", "")
            if "IsLimited#1" not in dynamic_field2:
                continue
            limited_role_codes.add(code)
            limited_artifact_codes.update(re.findall(r"ConnectArtifact#(A\d{4})", " ".join(row.values())))

        for row in _read_csv_dicts(ROLE_CHS_TABLE):
            code = row.get("ID", "").strip()
            if not STRICT_HERO_CODE_RE.fullmatch(code):
                continue
            name = row.get("NAME_CHS", "").strip()
            if not _valid_display_name(name, STRICT_HERO_CODE_RE):
                continue
            meta = role_rows.get(code, row)
            if meta.get("IsHero", "1").strip() not in ("", "1", "TRUE", "True", "true"):
                continue
            star = _safe_int(meta.get("InitStar", row.get("InitStar")))
            element = meta.get("Element", row.get("Element", "")).strip()
            if element in TRICOLOR_ELEMENTS and star in (3, 4, 5):
                key = "ltd_3_color_5_hero" if star == 5 and code in limited_role_codes else f"3_color_{star}_hero"
                pools[key].append(name)
            elif element in ML_ELEMENTS and star in (3, 4, 5):
                pools[f"ml_{star}_hero"].append(name)

        _, _, bond_code_to_name = load_bond_nickname_table()
        for row in _read_csv_dicts(ARTIFACT_TABLE):
            code = row.get("ID", "").strip()
            if not STRICT_ARTIFACT_CODE_RE.fullmatch(code):
                continue
            name = bond_code_to_name.get(code, "").strip()
            if not _valid_display_name(name, STRICT_ARTIFACT_CODE_RE):
                continue
            star = _safe_int(row.get("Star"))
            if star not in (3, 4, 5):
                continue
            if code in limited_artifact_codes and star == 5:
                pools["ltd_3_color_5_arti"].append(name)
            elif code not in limited_artifact_codes:
                pools[f"3_color_{star}_arti"].append(name)

        return {key: list(dict.fromkeys(values)) for key, values in pools.items()}

    def _pick_gacha_item(self, result_type: str) -> str:
        pool = self.gacha_dict.get(result_type) or []
        return random.choice(pool) if pool else "未知"

    def _load_data(self):
        if not os.path.exists(self.data_path):
            return {}
        with open(self.data_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self._migrate_data(data)
        self._startup_patch(data)
        return data

    def _save_data(self):
        self._migrate_data(self.data)
        with open(self.data_path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=4)

    def _migrate_data(self, data: dict):
        for qq, d in data.items():
            if "default_id" not in d:
                d["default_id"] = qq if not qq.isdigit() else None
            if "bound_qq" not in d:
                d["bound_qq"] = qq if qq.isdigit() else None

        by_name = {}
        for qq in list(data.keys()):
            name = data[qq].get("nickname", "")
            by_name.setdefault(name, []).append(qq)

        for name, keys in by_name.items():
            if len(keys) <= 1:
                continue
            primary = next((k for k in keys if not k.isdigit()), keys[0])
            pd = data[primary]
            for sk in keys:
                if sk == primary:
                    continue
                sd = data[sk]
                for field in ["green_tickets","yellow_tickets","total_green_earned","total_yellow_earned",
                              "pity_normal","pity_limited","pity_yellow",
                              "stats_pulls_total","stats_pulls_ml_related",
                              "stats_5star_count","stats_ml5star_count",
                              "sign_streak","ltd_draw_count_today",
                              "free_normal_10","free_yellow_10","cashback_bonus"]:
                    pd[field] = max(pd.get(field, 0), sd.get(field, 0))
                for field in ["last_sign_date","last_ltd_draw_date"]:
                    pd[field] = max(pd.get(field, ""), sd.get(field, ""))
                for field in ["name_bonus_claimed","avatar_bonus_claimed"]:
                    pd[field] = pd.get(field, False) or sd.get(field, False)
                inv_p = pd.get("inventory", {})
                for item, cnt in sd.get("inventory", {}).items():
                    inv_p[item] = max(inv_p.get(item, 0), cnt)
                for g in sd.get("groups", []):
                    if g not in pd.get("groups", []):
                        pd["groups"].append(g)
                if not pd.get("bound_qq"):
                    pd["bound_qq"] = sd.get("bound_qq") or (sk if sk.isdigit() else None)
                if pd["default_id"] is None and sd.get("default_id"):
                    pd["default_id"] = sd["default_id"]
                del data[sk]

    def _startup_patch(self, data: dict):
        avatar_files = []
        if self.hero_icons_dir.exists():
            avatar_files = [f"hero:{p.name[12:-4]}" for p in self.hero_icons_dir.glob("H*/Images/img/Sprites/Icon_Head_S_H*.png")]
        if not avatar_files:
            avatar_files = ["default.png"]
        
        for qq, d in data.items():
            if not d.get("avatar") or d.get("avatar") == "default.png":
                d["avatar"] = random.choice(avatar_files)
            did = d.get("default_id") or qq
            if d.get("nickname", "") == did:
                d["nickname"] = f"团长_{did[:5]}"

    def _save_data(self):
        with open(self.data_path, "w", encoding="utf-8") as f: json.dump(self.data, f, ensure_ascii=False, indent=4)

    def _load_toggles(self):
        if os.path.exists(self.toggles_path):
            with open(self.toggles_path, "r", encoding="utf-8") as f: return json.load(f)
        return {}

    def _save_toggles(self):
        with open(self.toggles_path, "w", encoding="utf-8") as f: json.dump(self.toggles, f, ensure_ascii=False, indent=4)

    def _get_safe_group_id(self, event: AstrMessageEvent):
        gid = getattr(event.message_obj, 'group_id', None)
        if not gid: gid = getattr(event.message_obj, 'session_id', None) 
        return gid

    def _is_enabled(self, event: AstrMessageEvent):
        group_id = self._get_safe_group_id(event)
        if not group_id: return True
        return self.toggles.get(str(group_id), False)

    def _get_current_otp_key(self):
        hour_str = datetime.now().strftime("%Y%m%d%H")
        salt = "epic_gacha_secret"
        return hashlib.md5(f"{salt}_{hour_str}".encode()).hexdigest()[:6].upper()

    @filter.command("查看密钥")
    async def cmd_view_key(self, event: AstrMessageEvent):
        _reload_hero_data()
        if event.get_sender_id() != "A2D95AA4FF8A25D67AB1CE5394F27AB4":
            return
        key = self._get_current_otp_key()
        res = f"在群内@机器人发送\u201c开启抽卡{key}\u201d或\u201c关闭抽卡{key}\u201d以管理状态。"
        yield event.plain_result(res)

    @filter.command("开启抽卡")
    async def cmd_enable_gacha(self, event: AstrMessageEvent, key: str = ""):
        _reload_hero_data()
        group_id = self._get_safe_group_id(event)
        if not group_id:
            yield event.plain_result("该指令只能在群聊中使用。")
            return
            
        if key.upper() != self._get_current_otp_key():
            yield event.plain_result("❌ 权限不足：请输入正确的密钥 (例如: 开启抽卡 8A2F9C)。添加群聊1047408517私聊群主获取（免费，仅为了限制刷屏）")
            return
            
        self.toggles[str(group_id)] = True
        self._save_toggles()
        yield event.plain_result("✅ 密钥校验通过！本群抽卡相关功能已全部开启。")

    @filter.command("关闭抽卡")
    async def cmd_disable_gacha(self, event: AstrMessageEvent, key: str = ""):
        _reload_hero_data()
        group_id = self._get_safe_group_id(event)
        if not group_id: return
            
        if key.upper() != self._get_current_otp_key():
            yield event.plain_result("❌ 权限不足：请输入正确的密钥 (例如: 关闭抽卡 8A2F9C)。")
            return
            
        self.toggles[str(group_id)] = False
        self._save_toggles()
        yield event.plain_result("📴 密钥校验通过！本群抽卡相关功能已全部关闭。")

    @filter.command("修改名字")
    async def cmd_change_name(self, event: AstrMessageEvent, new_name: str = ""):
        _reload_hero_data()
        if not self._is_enabled(event):
            yield event.plain_result("⚠️ 本群抽卡相关功能尚未开启。")
            return
            
        if not new_name:
            yield event.plain_result("❌ 请输入想要修改的名字，格式：修改名字 [新名字]")
            return
            
        user = self._get_user(event)
        safe_name = new_name[:12]
        if not user.get("name_bonus_claimed", False):
            user["name_bonus_claimed"] = True
            user["cashback_bonus"] = min(user.get("cashback_bonus", 0) + 5, 10)
            user["nickname"] = safe_name
            self._save_data()
            yield event.plain_result(f"✅ 名字已修改为：{safe_name}，首次改名获得永久返利+5%！")
            return
        user["nickname"] = safe_name
        self._save_data()
        yield event.plain_result(f"✅ 名字已成功修改为：{safe_name}")

    @filter.command("修改头像")
    async def cmd_change_avatar(self, event: AstrMessageEvent):
        _reload_hero_data()
        if not self._is_enabled(event):
            yield event.plain_result("⚠️ 本群抽卡相关功能尚未开启。")
            return
            
        img_url = None
        for comp in event.message_obj.message:
            if hasattr(comp, 'url') and getattr(comp, 'url'):
                img_url = getattr(comp, 'url')
                break
            elif hasattr(comp, 'file') and getattr(comp, 'file'):
                img_url = getattr(comp, 'file')
                break
                
        if not img_url:
            yield event.plain_result("❌ 请在发送指令时附带一张图片，格式：修改头像 [图片] \n(Tip: 发送时请将指令写在图片的\u201c附言/配文\u201d中)")
            return
            
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(img_url) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        filename = f"custom_{event.get_sender_id()}_{int(time.time())}.png"
                        filepath = os.path.join(self.avatars_dir, filename)
                        
                        with open(filepath, "wb") as f:
                            f.write(img_data)
                            
                        user = self._get_user(event)
                        if not user.get("avatar_bonus_claimed", False):
                            user["avatar_bonus_claimed"] = True
                            user["cashback_bonus"] = min(user.get("cashback_bonus", 0) + 5, 10)
                            user["avatar"] = filename
                            self._save_data()
                            yield event.plain_result("✅ 头像修改成功，首次修改头像获得永久返利+5%！")
                            return
                        user["avatar"] = filename
                        self._save_data()
                        yield event.plain_result("✅ 头像修改成功，将在下次出图时生效！")
                    else:
                        yield event.plain_result(f"❌ 图片下载失败 (状态码: {resp.status})")
        except Exception as e:
            yield event.plain_result(f"❌ 修改头像发生错误：{str(e)}")

    @filter.command("绑定qq")
    async def cmd_bind_qq(self, event: AstrMessageEvent, old_qq: str = ""):
        _reload_hero_data()
        if not self._is_enabled(event):
            yield event.plain_result("⚠️ 本群抽卡相关功能尚未开启。")
            return
            
        if not old_qq:
            yield event.plain_result("❌ 请输入要绑定的ID，格式：绑定qq [ID]")
            return
            
        new_id = event.get_sender_id()
        if old_qq == new_id:
            yield event.plain_result("❌ 无法绑定当前账号自身。")
            return
            
        if old_qq not in self.data:
            yield event.plain_result(f"❌ 未在系统中找到账号 {old_qq} 的记录。")
            return

        new_data = self._get_user(event)
        old_data = self.data[old_qq]

        if old_data is new_data:
            yield event.plain_result("❌ 两个账号已绑定，无需重复操作。")
            return
        if new_data.get("bound_qq"):
            yield event.plain_result(f"❌ 当前账号已绑定 QQ {new_data['bound_qq']}，无法重复绑定。")
            return
        
        g_added = old_data.get("green_tickets", 0)
        y_added = old_data.get("yellow_tickets", 0)
        
        for k in ["green_tickets", "yellow_tickets", "total_green_earned", "total_yellow_earned", 
                  "stats_pulls_total", "stats_pulls_ml_related", "stats_5star_count", "stats_ml5star_count",
                  "free_normal_10", "free_yellow_10"]:
            new_data[k] = new_data.get(k, 0) + old_data.get(k, 0)
        for k, v in old_data.get("inventory", {}).items():
            new_data["inventory"][k] = new_data["inventory"].get(k, 0) + v
        for k in ["pity_normal", "pity_limited", "pity_yellow"]:
            new_data[k] = max(new_data.get(k, 0), old_data.get(k, 0))
        for k in ["last_sign_date", "last_ltd_draw_date"]:
            new_data[k] = max(new_data.get(k, ""), old_data.get(k, ""))
        for k in ["name_bonus_claimed", "avatar_bonus_claimed"]:
            new_data[k] = new_data.get(k, False) or old_data.get(k, False)
        new_data["cashback_bonus"] = max(new_data.get("cashback_bonus", 0), old_data.get("cashback_bonus", 0))
        
        bound = new_id if new_id.isdigit() else old_qq if old_qq.isdigit() else new_id
        new_data["bound_qq"] = bound
        
        del self.data[old_qq]
        self._save_data()
        
        yield event.plain_result(f"✅ 绑定成功！已同步 {g_added} 绿票，{y_added} 黄票及所有历史数据。\n绑定QQ: {bound}")

    @filter.event_message_type(filter.EventMessageType.ALL, priority=10)
    async def _on_compact_profile_command(self, event: AstrMessageEvent):
        raw = (event.message_str or "").strip()
        command_map = (
            ("开启抽卡", self.cmd_enable_gacha),
            ("关闭抽卡", self.cmd_disable_gacha),
            ("修改名字", self.cmd_change_name),
            ("绑定qq", self.cmd_bind_qq),
        )
        for command, handler in command_map:
            if raw == command or not raw.startswith(command):
                continue
            if len(raw) > len(command) and raw[len(command)].isspace():
                return
            arg = raw[len(command):].strip()
            if not arg:
                return
            async for result in handler(event, arg):
                yield result
            return

    def _pick_random_local_avatar(self):
        if self.hero_icons_dir.exists():
            files = [f"hero:{p.name[12:-4]}" for p in self.hero_icons_dir.glob("H*/Images/img/Sprites/Icon_Head_S_H*.png")]
            if files:
                return random.choice(files)
        return "default.png"

    def _prepare_user_for_render(self, user, user_id=None):
        u_copy = user.copy()
        if user_id:
            u_copy["default_id"] = user_id
        if "bound_qq" not in u_copy:
            u_copy["bound_qq"] = None
        avatar_file = u_copy.get("avatar", "default.png")
        if avatar_file.startswith("http"):
            u_copy["avatar_url"] = avatar_file
        elif avatar_file.startswith("hero:"):
            path = hero_head_icon_path(avatar_file[5:])
            if path and os.path.exists(path):
                u_copy["avatar_url"] = path.resolve().as_uri()
            else:
                u_copy["avatar_url"] = "https://q1.qlogo.cn/g?b=qq&nk=10000&s=100"
        else:
            path = os.path.join(self.avatars_dir, avatar_file)
            if os.path.exists(path):
                u_copy["avatar_url"] = f"file:///{os.path.abspath(path).replace(os.sep, '/')}"
            else:
                u_copy["avatar_url"] = "https://q1.qlogo.cn/g?b=qq&nk=10000&s=100"
        return u_copy

    def _get_user(self, event: AstrMessageEvent):
        qq = event.get_sender_id()
        safe_nickname = f"团长_{qq[:5]}"
        group_id = self._get_safe_group_id(event)
        
        if qq not in self.data:
            found_entry = None
            if qq.isdigit():
                for key, entry in self.data.items():
                    if entry.get("bound_qq") == qq:
                        found_entry = entry
                        break
            if found_entry is not None:
                if group_id:
                    gid_str = str(group_id)
                    if "groups" not in found_entry:
                        found_entry["groups"] = []
                    if gid_str not in found_entry["groups"]:
                        found_entry["groups"].append(gid_str)
                return found_entry
            
            chosen_avatar = self._pick_random_local_avatar()
            self.data[qq] = {
                "nickname": safe_nickname,
                "avatar": chosen_avatar, 
                "groups": [str(group_id)] if group_id else [],
                "green_tickets": 0, "yellow_tickets": 0,
                "total_green_earned": 0, "total_yellow_earned": 0,
                "pity_normal": 0, "pity_limited": 0, "pity_yellow": 0,
                "stats_pulls_total": 0, "stats_pulls_ml_related": 0,
                "stats_5star_count": 0, "stats_ml5star_count": 0,
                "last_sign_date": "1970-01-01", "sign_streak": 0,
                "last_ltd_draw_date": "1970-01-01", "ltd_draw_count_today": 0,
                "free_normal_10": 0, "free_yellow_10": 0,
                "name_bonus_claimed": False,
                "avatar_bonus_claimed": False,
                "cashback_bonus": 0,
                "default_id": qq if not qq.isdigit() else None,
                "bound_qq": qq if qq.isdigit() else None,
                "inventory": { k: 0 for k in self.gacha_dict.keys() }
            }
        else:
            if not self.data[qq].get("nickname"):
                self.data[qq]["nickname"] = safe_nickname
            if "default_id" not in self.data[qq]:
                self.data[qq]["default_id"] = qq if not qq.isdigit() else None
            if "bound_qq" not in self.data[qq]:
                self.data[qq]["bound_qq"] = qq if qq.isdigit() else None
                
            if not self.data[qq].get("avatar") or self.data[qq]["avatar"].startswith("http"):
                self.data[qq]["avatar"] = self._pick_random_local_avatar()
            if group_id:
                gid_str = str(group_id)
                if "groups" not in self.data[qq]:
                    self.data[qq]["groups"] = []
                if gid_str not in self.data[qq]["groups"]:
                    self.data[qq]["groups"].append(gid_str)
                    
        return self.data[qq]

    def _generate_gacha_image_html(self, user_ready, pool_name, results, cb_g, cb_y):
        template = self.jinja_env.get_template("gacha.html")
        html_content = template.render(
            user=user_ready, pool_name=pool_name, results=results, cb_g=cb_g, cb_y=cb_y
        )
        save_name = f"temp_gacha_{random.randint(1000,9999)}.png"
        self.hti.screenshot(html_str=html_content, save_as=save_name, size=(700, 950))
        return os.path.join(self.data_dir, save_name)

    def _generate_info_image_html(self, user_ready, exp, title, r5, rml):
        template = self.jinja_env.get_template("info.html")
        html_content = template.render(
            user=user_ready, exp=exp, title=title, r5=r5, rml=rml, inv=user_ready["inventory"]
        )
        save_name = f"temp_info_{random.randint(1000,9999)}.png"
        self.hti.screenshot(html_str=html_content, save_as=save_name, size=(700, 1150))
        return os.path.join(self.data_dir, save_name)

    def _build_rank_display(self, ranked_list, user_id):
        display = []
        total = len(ranked_list)
        user_idx = next((i for i, x in enumerate(ranked_list) if x["id"] == user_id), -1)
        
        for i in range(min(5, total)):
            display.append({**ranked_list[i], "rank": i + 1, "is_self": i == user_idx})
        
        if user_idx > 4:
            display.append({"rank": "...", "is_ellipsis": True, "name": "..."})
            start = max(user_idx - 1, 5)
            end = min(user_idx + 2, total)
            for i in range(start, end):
                display.append({**ranked_list[i], "rank": i + 1, "is_self": i == user_idx})
        
        return display

    def _generate_rank_image_html(self, current_id, exp_display, luck_display):
        template = self.jinja_env.get_template("rank.html")
        html_content = template.render(
            exp_display=exp_display, luck_display=luck_display
        )
        save_name = f"temp_rank_{current_id}.png"
        def calc_section(items):
            return sum(85 if not d.get("is_ellipsis") else 40 for d in items) if items else 30
        height = 110 + 70 + 70 + 50
        height += calc_section(exp_display) + calc_section(luck_display)
        height = max(height, 500)
        self.hti.screenshot(html_str=html_content, save_as=save_name, size=(700, height))
        return os.path.join(self.data_dir, save_name)

    def _calculate_exp_and_title(self, user):
        exp = (user.get("total_green_earned", 0) * 1) + (user.get("total_yellow_earned", 0) * 2)
        if exp < 10000: title = "黄铜团长"
        elif exp < 50000: title = "白银团长"
        elif exp < 100000: title = "黄金团长"
        elif exp < 200000: title = "钻石团长"
        elif exp < 300000: title = "传说团长"
        else:
            level = (exp - 300000) // 100000 + 1
            title = f"传说{level}级团长"
        return exp, title

    def _add_assets(self, user, green, yellow):
        user["green_tickets"] += green
        user["yellow_tickets"] += yellow
        if green > 0: user["total_green_earned"] += green
        if yellow > 0: user["total_yellow_earned"] += yellow

    def _draw_single(self, pool_type):
        roll = random.uniform(0, 100)
        if pool_type == "normal":
            rates = [
                (41.0, "3_color_3_hero"), (45.5, "3_color_4_hero"), (46.75, "3_color_5_hero"),
                (86.75, "3_color_3_arti"), (93.25, "3_color_4_arti"), (95.0, "3_color_5_arti"),
                (99.35, "ml_3_hero"), (99.85, "ml_4_hero"), (100.0, "ml_5_hero")
            ]
        elif pool_type == "limited":
            rates = [
                (30.0, "3_color_3_hero"), (48.0, "3_color_4_hero"), (50.0, "ltd_3_color_5_hero"),
                (80.0, "3_color_3_arti"), (98.0, "3_color_4_arti"), (100.0, "ltd_3_color_5_arti")
            ]
        else:
            rates = [
                (10.0, "ml_3_hero"), (16.5, "ml_4_hero"), (17.0, "ml_5_hero"),
                (47.0, "3_color_3_hero"), (57.0, "3_color_4_hero"), (58.5, "3_color_5_hero"),
                (88.5, "3_color_3_arti"), (98.5, "3_color_4_arti"), (100.0, "3_color_5_arti")
            ]
        for limit, reward in rates:
            if roll <= limit: return reward
        return "3_color_3_hero"

    FIVESTAR_KEYS = {"3_color_5_hero", "3_color_5_arti", "ml_5_hero", "ltd_3_color_5_hero", "ltd_3_color_5_arti"}

    def _is_5star(self, result_type: str) -> bool:
        return result_type in self.FIVESTAR_KEYS

    def _process_cashback(self, user, result_type):
        green, yellow = 0, 0
        if result_type in ["3_color_4_hero", "3_color_4_arti"]: green, yellow = 3, 10
        elif result_type in ["3_color_5_hero", "3_color_5_arti"]: green, yellow = 10, 100
        elif result_type in ["ltd_3_color_5_hero", "ltd_3_color_5_arti"]: green, yellow = 20, 200 
        elif result_type == "ml_3_hero": yellow = 10
        elif result_type == "ml_4_hero": yellow = 100
        elif result_type == "ml_5_hero": yellow = 1000
        bonus = 1 + user.get("cashback_bonus", 0) / 100
        green = int(green * bonus)
        yellow = int(yellow * bonus)
        self._add_assets(user, green, yellow)
        return green, yellow

    async def _handle_sign_in_logic(self, event: AstrMessageEvent):
        if not self._is_enabled(event):
            yield event.plain_result("⚠️ 本群抽卡相关功能尚未开启，可使用密钥启用。添加群聊1047408517私聊群主获取（免费，仅为了限制刷屏）")
            return

        user = self._get_user(event)
        today = date.today().isoformat()
        
        if user["last_sign_date"] == today:
            yield event.plain_result("今天已经签到过了。")
            return
        last_date = datetime.strptime(user["last_sign_date"], "%Y-%m-%d").date()
        user["sign_streak"] = user["sign_streak"] + 1 if last_date == date.today() - timedelta(days=1) else 1
        user["last_sign_date"] = today
        
        base_green, base_yellow = random.randint(100, 200), random.randint(200, 400)
        multiplier = 1.0
        if user["sign_streak"] >= 30: multiplier += 0.5
        elif user["sign_streak"] >= 7: multiplier += 0.3
        elif user["sign_streak"] >= 3: multiplier += 0.2
        
        f_green, f_yellow = int(base_green * multiplier), int(base_yellow * multiplier)
        self._add_assets(user, f_green, f_yellow)
        msg = f"签到成功！连续第 {user['sign_streak']} 天。\n获得绿票 {f_green}，黄票 {f_yellow}。"
        
        luck = random.uniform(0, 100)
        if luck <= 0.01:
            user["free_yellow_10"] += 50
            msg += "\n极天之运：获得 50 次免费黄票十连！"
        elif luck <= 1.0:
            user["free_yellow_10"] += 1
            msg += "\n小有运气：获得 1 次免费黄票十连！"
        elif luck <= 50.0:
            user["free_normal_10"] += 1
            msg += "\n每日幸运：获得 1 次免费普池十连！"
            
        self._save_data()
        yield event.plain_result(msg)

    async def _handle_draw(self, event: AstrMessageEvent, pool_type: str, count: int = 10):
        if not self._is_enabled(event):
            yield event.plain_result("⚠️ 本群抽卡相关功能尚未开启，可使用密钥启用。添加群聊1047408517私聊群主获取（免费，仅为了限制刷屏）")
            return

        user = self._get_user(event)
        today = date.today().isoformat()
        
        has_signed = (user["last_sign_date"] == today)
        sign_hint = "换池子或者明天再签到吧" if has_signed else "今日还未签到"

        if pool_type == "normal":
            remaining = count
            free_to_use = min(user["free_normal_10"], remaining // 10)
            user["free_normal_10"] -= free_to_use
            remaining -= free_to_use * 10
            cost = remaining * 5
            if user["green_tickets"] >= cost:
                user["green_tickets"] -= cost
            else:
                max_possible = user["green_tickets"] // 5
                if max_possible <= 0:
                    yield event.plain_result(f"绿票不足 (需 {cost})\n当前剩余：绿票 {user['green_tickets']}，黄票 {user['yellow_tickets']}\n{sign_hint}")
                    return
                remaining = max_possible
                count = free_to_use * 10 + max_possible
                user["green_tickets"] -= max_possible * 5
                yield event.plain_result(f"⚠️ 绿票不足，已自动调整为 {count} 抽")
            pool_name = "普池"
            
        elif pool_type == "limited":
            if user["last_ltd_draw_date"] != today:
                user["last_ltd_draw_date"] = today
                user["ltd_draw_count_today"] = 0
            remaining_allowed = max(0, 30 - user["ltd_draw_count_today"] * 10)
            if remaining_allowed <= 0:
                yield event.plain_result("今日限定池已达上限 (30抽)")
                return
            if count > remaining_allowed:
                count = remaining_allowed
                yield event.plain_result(f"⚠️ 限定池每日上限30抽，已自动调整为 {count} 抽")
            cost = count * 5
            if user["green_tickets"] >= cost:
                user["green_tickets"] -= cost
            else:
                max_possible = min(user["green_tickets"] // 5, count)
                if max_possible <= 0:
                    yield event.plain_result(f"绿票不足 (需 {cost})\n当前剩余：绿票 {user['green_tickets']}，黄票 {user['yellow_tickets']}\n{sign_hint}")
                    return
                count = max_possible
                user["green_tickets"] -= count * 5
                yield event.plain_result(f"⚠️ 绿票不足，已自动调整为 {count} 抽")
            user["ltd_draw_count_today"] += (count + 9) // 10
            pool_name = "限定池"
            
        elif pool_type == "yellow":
            remaining = count
            free_to_use = min(user["free_yellow_10"], remaining // 10)
            user["free_yellow_10"] -= free_to_use
            remaining -= free_to_use * 10
            cost = remaining * 50
            if user["yellow_tickets"] >= cost:
                user["yellow_tickets"] -= cost
            else:
                max_possible = user["yellow_tickets"] // 50
                if max_possible <= 0:
                    yield event.plain_result(f"黄票不足 (需 {cost})\n当前剩余：绿票 {user['green_tickets']}，黄票 {user['yellow_tickets']}\n{sign_hint}")
                    return
                remaining = max_possible
                count = free_to_use * 10 + max_possible
                user["yellow_tickets"] -= max_possible * 50
                yield event.plain_result(f"⚠️ 黄票不足，已自动调整为 {count} 抽")
            pool_name = "黄票池"

        prefix_map = {
            "3_color_3_hero": "⭐⭐⭐", "3_color_4_hero": "⭐⭐⭐⭐", "3_color_5_hero": "⭐⭐⭐⭐⭐",
            "3_color_3_arti": "⭐⭐⭐", "3_color_4_arti": "⭐⭐⭐⭐", "3_color_5_arti": "⭐⭐⭐⭐⭐",
            "ml_3_hero": "🌙🌙🌙", "ml_4_hero": "🌙🌙🌙🌙", "ml_5_hero": "🌙🌙🌙🌙🌙",
            "ltd_3_color_5_hero": "⭐⭐⭐⭐⭐", "ltd_3_color_5_arti": "⭐⭐⭐⭐⭐"
        }

        results = []
        raw_types = []
        cb_g, cb_y = 0, 0
        for _ in range(count):
            user["stats_pulls_total"] += 1
            if pool_type in ["normal", "yellow"]: user["stats_pulls_ml_related"] += 1
            user[f"pity_{pool_type}"] += 1
            res = ""
            
            if pool_type == "normal" and user["pity_normal"] >= 180: res = "3_color_5_hero" if random.random() < 0.95 else "ml_5_hero"
            elif pool_type == "limited" and user["pity_limited"] >= 120: res = "ltd_3_color_5_hero"
            elif pool_type == "yellow" and user["pity_yellow"] >= 200: res = "ml_5_hero"
            else: res = self._draw_single(pool_type)

            if pool_type == "yellow":
                if res == "ml_5_hero":
                    user["pity_yellow"] = 0
            elif "5_hero" in res or "5_arti" in res:
                user[f"pity_{pool_type}"] = 0
            if "5_hero" in res: user["stats_5star_count"] += 1
            if "ml_5_hero" in res: user["stats_ml5star_count"] += 1
            
            user["inventory"][res] = user["inventory"].get(res, 0) + 1

            cg, cy = self._process_cashback(user, res)
            cb_g += cg
            cb_y += cy
            
            item_name = self._pick_gacha_item(res)
            display_str = f"{prefix_map.get(res, '❓')} {item_name}"
            results.append(display_str)
            raw_types.append(res)

        self._save_data()
        
        if count > 10:
            display_results = [r for r, t in zip(results, raw_types) if self._is_5star(t)]
            if not display_results:
                display_results = ["本次抽卡未获得五星"]
        else:
            display_results = results
        
        batches = [display_results[i:i+10] for i in range(0, len(display_results), 10)]
        
        user_ready = self._prepare_user_for_render(user)
        
        for batch_idx, batch in enumerate(batches):
            if count > 10:
                title = f"{pool_name} {count}连（仅显示五星）"
                if len(batches) > 1:
                    title += f" {batch_idx+1}/{len(batches)}"
            else:
                title = f"{pool_name} {count}连"
            
            batch_cb_g = cb_g if batch_idx == 0 else 0
            batch_cb_y = cb_y if batch_idx == 0 else 0
            
            img_path = self._generate_gacha_image_html(user_ready, title, batch, batch_cb_g, batch_cb_y)
            yield event.chain_result([AstrImage.fromFileSystem(img_path)])
            await asyncio.sleep(1)
            if os.path.exists(img_path): os.remove(img_path)

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def _on_custom_draw(self, event: AstrMessageEvent):
        raw = (event.message_str or '').strip()

        CN_NUM_MAP = {
            "一百": "100",  "百": "100", "九十九": "99", "九十八": "98", "九十七": "97", "九十六": "96",
            "九十五": "95", "九十四": "94", "九十三": "93", "九十二": "92", "九十一": "91",
            "九十": "90", "八十九": "89", "八十八": "88", "八十七": "87", "八十六": "86",
            "八十五": "85", "八十四": "84", "八十三": "83", "八十二": "82", "八十一": "81",
            "八十": "80", "七十九": "79", "七十八": "78", "七十七": "77", "七十六": "76",
            "七十五": "75", "七十四": "74", "七十三": "73", "七十二": "72", "七十一": "71",
            "七十": "70", "六十九": "69", "六十八": "68", "六十七": "67", "六十六": "66",
            "六十五": "65", "六十四": "64", "六十三": "63", "六十二": "62", "六十一": "61",
            "六十": "60", "五十九": "59", "五十八": "58", "五十七": "57", "五十六": "56",
            "五十五": "55", "五十四": "54", "五十三": "53", "五十二": "52", "五十一": "51",
            "五十": "50", "四十九": "49", "四十八": "48", "四十七": "47", "四十六": "46",
            "四十五": "45", "四十四": "44", "四十三": "43", "四十二": "42", "四十一": "41",
            "四十": "40", "三十九": "39", "三十八": "38", "三十七": "37", "三十六": "36",
            "三十五": "35", "三十四": "34", "三十三": "33", "三十二": "32", "三十一": "31",
            "三十": "30", "二十九": "29", "二十八": "28", "二十七": "27", "二十六": "26",
            "二十五": "25", "二十四": "24", "二十三": "23", "二十二": "22", "二十一": "21",
            "二十": "20", "十九": "19", "十八": "18", "十七": "17", "十六": "16",
            "十五": "15", "十四": "14", "十三": "13", "十二": "12", "十一": "11",
            "十": "10", "九": "9", "八": "8", "七": "7", "六": "6",
            "五": "5", "四": "4", "三": "3", "二": "2", "一": "1"
        }

        sorted_keys = sorted(CN_NUM_MAP.keys(), key=len, reverse=True)

        def _cn_to_arabic(text):
            for cn, ar in CN_NUM_MAP.items():
                text = text.replace(cn, ar)
            return text

        raw = re.sub(r'(普池|限定池|黄票池|限定|黄票|绿票|绿票池|光暗|光暗池)([\d一二三四五六七八九十百])', r'\1 \2', raw)

        raw = _cn_to_arabic(raw)

        match = re.match(r'^(普池|限定|黄票|限定池|黄票池|绿票|绿票池|光暗|光暗池)\s+(\d+)(连)?(抽)?$', raw)
        if not match:
            return

        _reload_hero_data()

        pool_map = {"普池": "normal", "限定池": "limited", "黄票池": "yellow", "限定": "limited", "黄票": "yellow", "绿票": "normal", "绿票池": "normal", "光暗": "yellow", "光暗池": "yellow"}
        pool_name = match.group(1)
        count = int(match.group(2))

        if count < 1 or count > 100:
            yield event.plain_result(f"\u26a0\ufe0f 抽卡次数需在1-100之间，你输入了 {count}")
            return

        pool_type = pool_map[pool_name]
        async for r in self._handle_draw(event, pool_type, count):
            yield r

    @filter.command("签到")
    async def cmd_sign_in_1(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_sign_in_logic(event): yield r

    @filter.command("今日签到")
    async def cmd_sign_in_2(self, event: AstrMessageEvent):
        _reload_hero_data()
        async for r in self._handle_sign_in_logic(event): yield r

    @filter.command("团长信息")
    async def commander_info(self, event: AstrMessageEvent):
        _reload_hero_data()
        if not self._is_enabled(event):
            yield event.plain_result("⚠️ 本群抽卡相关功能尚未开启，可使用密钥启用。添加群聊1047408517私聊群主获取（免费，仅为了限制刷屏）")
            return

        user = self._get_user(event)
        exp, title = self._calculate_exp_and_title(user)
        r5 = (user["stats_5star_count"] / user["stats_pulls_total"] * 100) if user["stats_pulls_total"] > 0 else 0
        rml = (user["stats_ml5star_count"] / user["stats_pulls_ml_related"] * 100) if user["stats_pulls_ml_related"] > 0 else 0

        user_ready = self._prepare_user_for_render(user, event.get_sender_id())
        img_path = self._generate_info_image_html(user_ready, exp, title, r5, rml)
        
        yield event.chain_result([AstrImage.fromFileSystem(img_path)])
        await asyncio.sleep(3)
        if os.path.exists(img_path): os.remove(img_path)

    @filter.command("团长排行")
    async def commander_rank(self, event: AstrMessageEvent):
        _reload_hero_data()
        if not self._is_enabled(event):
            yield event.plain_result("⚠️ 本群抽卡相关功能尚未开启，可使用密钥启用。添加群聊1047408517私聊群主获取（免费，仅为了限制刷屏）")
            return

        current_user_id = event.get_sender_id()
        self._get_user(event) 
        self._save_data()

        group_id = self._get_safe_group_id(event)
        if not group_id:
            yield event.plain_result("排行榜指令仅能在群聊中使用哦。")
            return
            
        gid_str = str(group_id)

        exp_list = []
        luck_list = []
        
        seen_ids = {}
        dupes_to_remove = []
        for q, u_data in list(self.data.items()):
            data_obj_id = id(u_data)
            if data_obj_id in seen_ids:
                dupes_to_remove.append(q)
                continue
            seen_ids[data_obj_id] = q
            if gid_str not in u_data.get("groups", []): continue
            
            exp, title = self._calculate_exp_and_title(u_data)
            nname = u_data.get("nickname", q)
            u_ready = self._prepare_user_for_render(u_data, q)
            avatar_safe = u_ready.get("avatar_url", "https://q1.qlogo.cn/g?b=qq&nk=10000&s=100")
            
            if exp > 0:
                exp_list.append({
                    "id": q, "name": nname, "avatar": avatar_safe, 
                    "exp": title, "raw_exp": exp, "title": title
                })
            
            pulls_total = u_data.get("stats_pulls_total", 0)
            if pulls_total > 0:
                pulls_ml = max(1, u_data.get("stats_pulls_ml_related", 0))
                r5 = u_data.get("stats_5star_count", 0) / pulls_total
                rml = u_data.get("stats_ml5star_count", 0) / pulls_ml
                luck_val = (r5 * 100) + (rml * 200)
                luck_list.append({
                    "id": q, "name": nname, "avatar": avatar_safe, "luck_val": f"{luck_val:.2f}"
                })
        
        if dupes_to_remove:
            for q in dupes_to_remove:
                del self.data[q]
            self._save_data()

        exp_list.sort(key=lambda x: x["raw_exp"], reverse=True)
        luck_list.sort(key=lambda x: float(x["luck_val"]), reverse=True)

        exp_display = self._build_rank_display(exp_list, current_user_id)
        luck_display = self._build_rank_display(luck_list, current_user_id)

        img_path = self._generate_rank_image_html(current_user_id, exp_display, luck_display)
        yield event.chain_result([AstrImage.fromFileSystem(img_path)])
        
        await asyncio.sleep(3)
        if os.path.exists(img_path): os.remove(img_path)
