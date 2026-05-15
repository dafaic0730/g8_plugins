# 我独自保底
# 交流反馈群1047408517
import os
import json
import uuid
import asyncio
import sys
from pathlib import Path
import aiohttp
from datetime import datetime
from pypinyin import pinyin, Style         
from PIL import Image as PILImage, ImageDraw, ImageFont  
from astrbot.api.all import *
from astrbot.api.event import filter
from astrbot.api.message_components import Image as AstrImage

shared_dir = str(Path(__file__).resolve().parent.parent.parent / "plugin_data" )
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

import re
_CODENORM_RE = re.compile(r"^([HMB]\d{3})(\d)$", re.IGNORECASE)

def _normalize_code(code):
    m = _CODENORM_RE.match(code)
    if m:
        base, form = m.group(1).upper(), m.group(2)
        sep = "-" if base[0] == "H" else "_"
        return f"{base}{sep}{form}"
    m = re.match(r"^([HMB]\d{3})[-_](\d)$", code, re.IGNORECASE)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    return code

def _safe_code_name(code):
    if code in CODE_TO_NAME:
        return CODE_TO_NAME[code]
    m = _CODENORM_RE.match(code)
    if m:
        base, form = m.group(1).upper(), m.group(2)
        sep = "-" if base[0] == "H" else "_"
        return CODE_TO_NAME.get(f"{base}{sep}{form}", code)
    return code

@register("g8_vote", "我独自保底", "星陨计划投票实时查询插件", "1.0.0")
class VoteQueryPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        global _plugin_instance
        _plugin_instance = self

        self.alias_to_code = self._build_alias_mapping()
        self.pinyin_to_code = self._build_pinyin_mapping()

        self.api_url = "https://game-arkre-labs.ecchi.xxx/Router/RouterHandler.ashx"
        self.headers = {
            "accept": "*/*",
            "content-type": "application/octet-stream",
            "user-agent": ""
        }

        self.payload = {
            "data": {
                "AID": "",
                "SessionID": ""
            },
            "route": "VoteHandler.QueryAllVoteData"
        }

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
        for standard_name, aliases in NICKNAME_DICT.items():
            code = name_to_code.get(standard_name)
            if code:
                mapping[standard_name.lower()] = code 
                for alias in aliases: 
                    mapping[alias.lower()] = code
        return mapping

    def _build_pinyin_mapping(self):
        pinyin_map = {}
        for name, code in self.alias_to_code.items():
            pinyin_map[self._to_pinyin_str(name)] = code
        return pinyin_map

    def _get_char_code(self, user_input: str):
        if not user_input: return None
        lower_input = user_input.lower()
        if code := self.alias_to_code.get(lower_input): return code
        return self.pinyin_to_code.get(self._to_pinyin_str(lower_input))

    async def _delay_remove_image(self, path, delay=15):
        await asyncio.sleep(delay)
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception: pass

    def _draw_vote_panel(self, title, subtitle, target_list, filename, highlight_code=None):
        current_dir = os.path.dirname(os.path.abspath(__file__))
        font_path = os.path.join(SHARED_DIR, "font.ttf")
        if not os.path.exists(font_path): raise FileNotFoundError("Font missing")

        title_font = ImageFont.truetype(font_path, 28)
        sub_font = ImageFont.truetype(font_path, 20)
        text_font = ImageFont.truetype(font_path, 24)
        small_font = ImageFont.truetype(font_path, 16)

        def get_text_width(text, font):
            if not text: return 0
            try: return int(draw.textlength(text, font=font))
            except AttributeError:
                try: return draw.textbbox((0, 0), text, font=font)[2]
                except AttributeError: return draw.textsize(text, font=font)[0]

        width = 600
        header_h = 130
        row_h = 80
        footer_h = 60
        height = header_h + len(target_list) * row_h + footer_h

        img = PILImage.new("RGB", (width, height), (28, 28, 32))
        draw = ImageDraw.Draw(img)

        draw.text((40, 30), title, font=title_font, fill=(255, 255, 255))
        draw.text((40, 75), subtitle, font=sub_font, fill=(170, 170, 180))

        y = header_h
        for item in target_list:
            rank = item["rank"]
            code = item["RoleID"]
            votes = item["Value"]

            bg_color = (60, 60, 80) if code == highlight_code else (42, 42, 48)
            draw.rounded_rectangle([(30, y + 5), (width - 30, y + row_h - 5)], radius=8, fill=bg_color)

            rank_color = (255, 215, 0) if rank == 1 else (192, 192, 192) if rank == 2 else (205, 127, 50) if rank == 3 else (130, 130, 140)
            draw.text((50, y + 25), f"#{rank}", font=title_font, fill=rank_color)

            x_offset = 120
            target_path = hero_head_icon_path(code)
            if target_path:
                try:
                    av = PILImage.open(target_path).convert("RGBA").resize((50, 50))
                    img.paste(av, (x_offset, y + 15), av)
                except: pass
            else:
                draw.rectangle([(x_offset, y+15), (x_offset+50, y+65)], fill=(70, 70, 80))
                draw.text((x_offset+5, y+30), _safe_code_name(code)[:3], font=small_font, fill=(200, 200, 200))

            name = _safe_code_name(code)
            draw.text((x_offset + 70, y + 25), name, font=text_font, fill=(255, 255, 255))

            vote_text = f"{votes:,} 票"
            vw = get_text_width(vote_text, text_font)
            draw.text((width - 50 - vw, y + 25), vote_text, font=text_font, fill=(100, 200, 255))

            y += row_h

        time_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        footer_text = f"数据拉取时间：{time_str}"
        fw = get_text_width(footer_text, small_font)
        draw.text(((width - fw) / 2, height - 40), footer_text, font=small_font, fill=(100, 100, 110))

        out_path = os.path.join(current_dir, filename)
        img.save(out_path)
        return out_path

    async def _process_vote_query(self, event: AstrMessageEvent, char_name: str):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.put(self.api_url, headers=self.headers, data=json.dumps(self.payload)) as resp:
                    if resp.status != 200:
                        yield event.plain_result(f"⚠️ 服务器状态码异常: {resp.status}")
                        return

                    data = await resp.json(content_type=None)
        except Exception as e:
            yield event.plain_result(f"⚠️ 解析或请求失败: {str(e)}")
            return

        vote_list = data.get("VoteDataList", [])
        if not vote_list:
            yield event.plain_result("⚠️ 服务器未返回任何投票数据。")
            return

        vote_list.sort(key=lambda x: x.get("Value", 0), reverse=True)
        for i, item in enumerate(vote_list):
            item["rank"] = i + 1

        target_list = []
        highlight_code = None
        title = " 星陨计划 人气投票实时榜单"

        if not char_name.strip():
            subtitle = " 当前全服排名前 10 的角色数据"
            target_list = vote_list[:10]

        else:
            char_code = self._get_char_code(char_name)
            if not char_code:
                yield event.plain_result(f"❌ 查无此人：无法识别角色/外号【{char_name}】")
                return

            target_idx = next((idx for idx, item in enumerate(vote_list) if item["RoleID"] == char_code), -1)

            if target_idx == -1:
                yield event.plain_result(f"⚠️ 【{_safe_code_name(code)}】暂未进入本次投票榜单数据中。")
                return

            highlight_code = char_code
            name_real = _safe_code_name(code)
            subtitle = f" 包含【{name_real}】附近的动态排位数据"

            start_idx = max(0, target_idx - 4)
            end_idx = min(len(vote_list), target_idx + 5)
            target_list = vote_list[start_idx:end_idx]

        temp_filename = f"vote_temp_{uuid.uuid4().hex}.png"
        try:
            img_path = self._draw_vote_panel(title, subtitle, target_list, temp_filename, highlight_code)
            yield event.chain_result([AstrImage.fromFileSystem(img_path)])
            asyncio.create_task(self._delay_remove_image(img_path))
        except FileNotFoundError:
            yield event.plain_result("⚠️ 无法生成图片：请检查插件目录中是否缺少 font.ttf 字体文件！")

    @filter.command("投票")
    async def cmd_vote_1(self, event: AstrMessageEvent, char_name: str = ""):
        _reload_hero_data()
        async for res in self._process_vote_query(event, char_name): yield res

    @filter.command("查询投票")
    async def cmd_vote_2(self, event: AstrMessageEvent, char_name: str = ""):
        _reload_hero_data()
        async for res in self._process_vote_query(event, char_name): yield res

    @filter.command("投票活动")
    async def cmd_vote_3(self, event: AstrMessageEvent, char_name: str = ""):
        _reload_hero_data()
        async for res in self._process_vote_query(event, char_name): yield res

    @filter.event_message_type(filter.EventMessageType.ALL, priority=10)
    async def _on_compact_vote_query(self, event: AstrMessageEvent):
        raw = (event.message_str or "").strip()
        for command in ("查询投票", "投票活动", "投票"):
            if raw == command or not raw.startswith(command):
                continue
            if len(raw) > len(command) and raw[len(command)].isspace():
                return
            char_name = raw[len(command):].strip()
            if not char_name:
                return
            _reload_hero_data()
            async for res in self._process_vote_query(event, char_name):
                yield res
            return
