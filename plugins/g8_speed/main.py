# 我独自保底
# 交流反馈群1047408517
import os

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api import logger
from astrbot.api.all import Image
import tempfile
import re
import traceback
import aiohttp
from typing import List

def install_dependencies():
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        raise RuntimeError("RapidOCR 未安装，请执行 pip install rapidocr-onnxruntime")

install_dependencies()

from .g8_core import SpeedTestEngine, CharacterMatcher

@register("g8_speed", "我独自保底", "星陨计划测速辅助插件", "5.0.0")
class G8SpeedPlugin(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.engine = SpeedTestEngine(debug=False)
        logger.info("✅ 星陨计划测速插件 已成功加载！")

    @filter.command("测速")
    async def speed_test(self, event: AstrMessageEvent):
        user_msg = event.message_str.strip()
        
        image_components = [c for c in event.message_obj.message if isinstance(c, Image)]

        if not image_components:
            yield event.plain_result(
                "⚠️ 请将【文字】和【图片】一起发送哦！\n\n"
                "📱 手机端无法同时发图和文字？\n"
                "请在【关闭简洁模式】后，进入【QQ设置 -> 通用 -> 图片、视频文件和通话 -> 发图方式】，修改为【半屏相册】。"
            )
            return

        parse_result = self._parse_user_input(user_msg)
        if not parse_result:
            yield event.plain_result("⚠️ 请提供已知角色的速度！\n例如：测速[空格]空260")
            return

        known_char_name, known_speed, adjustments = parse_result
        standard_name = CharacterMatcher.match_character(known_char_name)
        if not standard_name:
            yield event.plain_result(f"❌ 未识别到角色 '{known_char_name}'，请检查拼写。")
            return

        image_files = []
        temp_files_to_clean = []
        
        try:
            for img_component in image_components:
                file_path, is_temp = await self._download_image(img_component)
                if file_path:
                    image_files.append(file_path)
                    if is_temp:
                        temp_files_to_clean.append(file_path)

            if not image_files:
                yield event.plain_result("❌ 图片获取失败，请重试。")
                return

            recognition_result = self.engine.process_images(image_files)
            if "❌" in recognition_result:
                yield event.plain_result(recognition_result)
                return

            part1, part2 = self.engine.calculate_speeds(standard_name, known_speed, adjustments)
            yield event.plain_result(part1)
            yield event.plain_result(part2)

        except Exception as e:
            logger.error(f"测速出错: {e}", exc_info=True)
            yield event.plain_result(f"❌ 测速失败: {str(e)}")
        finally:
            for temp_file in temp_files_to_clean:
                if os.path.exists(temp_file):
                    os.unlink(temp_file)

    @filter.event_message_type(filter.EventMessageType.ALL, priority=10)
    async def _on_compact_speed_test(self, event: AstrMessageEvent):
        raw = (event.message_str or "").strip()
        command = "测速"
        if raw == command or not raw.startswith(command):
            return
        if len(raw) > len(command) and raw[len(command)].isspace():
            return
        async for result in self.speed_test(event):
            yield result

    async def _download_image(self, img_component: Image) -> tuple[str, bool]:
        url = None
        try:
            local_path = getattr(img_component, 'path', None)
            if isinstance(local_path, str) and os.path.exists(local_path): return local_path, False
            file_attr = getattr(img_component, 'file', None)
            if isinstance(file_attr, str):
                if file_attr.startswith("http") or file_attr.startswith("//"): url = file_attr
                elif os.path.exists(file_attr): return file_attr, False
            if not url: url = getattr(img_component, 'url', None)
            if not url: return None, False
            if isinstance(url, str) and url.startswith("//"): url = "https:" + url
            
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=15, ssl=False) as response:
                    response.raise_for_status()
                    content = await response.read()
                    suffix = '.jpg' if 'jpeg' in response.headers.get('content-type', '').lower() else '.png'
                    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
                    temp_file.write(content)
                    temp_file.close()
                    return temp_file.name, True
        except Exception:
            return None, False

    def _parse_user_input(self, user_msg: str):
        msg = user_msg.replace("测速", "").strip()
        if not msg: return None
        
        match = re.match(r'^([\u4e00-\u9fa5A-Za-z]+)\s*(\d+(?:\.\d+)?)', msg)
        if match:
            char_name, speed = match.group(1).strip(), float(match.group(2))
        else:
            parts = msg.split()
            if len(parts) < 2: return None
            char_name, speed = parts[0], float(parts[1])
            
        return (char_name, speed, self._parse_adjustments(msg, char_name))

    def _parse_adjustments(self, msg: str, base_char: str) -> dict:
        adjustments = {}
        p1 = r'(敌方|我方)?(?:([\u4e00-\u9fa5A-Za-z]+)被?|被)?(拉|推|退)条\s*(\d+(?:\.\d+)?)(?:%)?'
        for m in re.finditer(p1, msg):
            camp, name, act, val = m.group(1), m.group(2), m.group(3), float(m.group(4))
            if name == "全体":
                if camp == "我方": target_name = "__ally_all__"
                elif camp == "敌方": target_name = "__enemy_all__"
                else: target_name = "__all__"
            else:
                target_name = name if name else base_char
            if target_name not in adjustments: adjustments[target_name] = {}
            if camp: adjustments[target_name]["is_ally"] = (camp == "我方")
            if act == "拉": adjustments[target_name]["pull"] = val
            else: adjustments[target_name]["push"] = val
            
        p2 = r'(敌方|我方)?(?:([\u4e00-\u9fa5A-Za-z]+))?(初始|乱速|首回)\s*(\d+(?:\.\d+)?)(?:%)?'
        for m in re.finditer(p2, msg):
            camp, name, st, val = m.group(1), m.group(2), m.group(3), float(m.group(4))
            if name == "全体":
                if camp == "我方": target_name = "__ally_all__"
                elif camp == "敌方": target_name = "__enemy_all__"
                else: target_name = "__all__"
            else:
                target_name = name if name else base_char
            if target_name not in adjustments: adjustments[target_name] = {}
            if camp: adjustments[target_name]["is_ally"] = (camp == "我方")
            if "初始" in st or "乱速" in st: adjustments[target_name]["initial"] = val
            else: adjustments[target_name]["first_round"] = val
            
        return adjustments

    @filter.command("测速调试")
    async def speed_debug(self, event: AstrMessageEvent):
        image_components = [c for c in event.message_obj.message if isinstance(c, Image)]
        if not image_components:
            yield event.plain_result("⚠️ 调试需同时发送图片。")
            return

        image_files, temp_files_to_clean = [], []
        try:
            for img_component in image_components:
                file_path, is_temp = await self._download_image(img_component)
                if file_path:
                    image_files.append(file_path)
                    if is_temp: temp_files_to_clean.append(file_path)

            debug_output = ["🛠️ 视觉引擎诊断分析"]
            for i, file_path in enumerate(image_files):
                debug_output.append(f"\n【图 {i+1} 分析报告】")
                table, debug_data = self.engine.recognizer.recognize_action_table(file_path, debug=True)
                if not debug_data:
                    debug_output.append("❌ 引擎未能提取任何特征")
                    continue
                
                debug_output.append("📌 边缘备用词(Fallback):")
                debug_output.append(f"  {debug_data.get('fallback', [])}")
                
                debug_output.append("\n🎨 颜色与对齐判定(CV层):")
                for cv_info in debug_data.get('cv_colors', []):
                    debug_output.append(f"  - {cv_info}")
                    
                debug_output.append("\n📊 逻辑重组后的行动表(Table层):")
                if table:
                    for char in table.characters: debug_output.append(f"  {char}")
                else: debug_output.append("  无法组装为有效行动表")

            yield event.plain_result("\n".join(debug_output))
        except Exception as e:
            logger.error(f"调试失败: {e}", exc_info=True)
            yield event.plain_result(f"❌ 调试失败: {str(e)}\n\n{traceback.format_exc()}")
        finally:
            for temp_file in temp_files_to_clean:
                if os.path.exists(temp_file): os.unlink(temp_file)
