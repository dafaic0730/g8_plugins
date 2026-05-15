# 我独自保底
# 交流反馈群1047408517
import os
import sys
from pathlib import Path
import numpy as np
from PIL import Image as PILImage
if not hasattr(np, 'int'): np.int = int
if not hasattr(np, 'float'): np.float = float
if not hasattr(np, 'bool'): np.bool = bool
import aiohttp
import re
import json
import copy
import base64
from jinja2 import Template
from html2image import Html2Image
from rapidocr_onnxruntime import RapidOCR
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api.message_components import Image as AstrImage

shared_dir = str(Path(__file__).resolve().parent.parent.parent / "plugin_data" )
if shared_dir not in sys.path:
    sys.path.insert(0, shared_dir)
from g8_paths import SHARED_DIR, hero_head_icon_path, load_role_nickname_table

_, NAME_TO_CODE, _ = load_role_nickname_table()
_HERO_DATA_MTIME = 0

def _reload_hero_data():
    global NAME_TO_CODE, _HERO_DATA_MTIME
    try:
        from g8_paths import ROLE_NICKNAME_TABLE
        mtime = os.path.getmtime(ROLE_NICKNAME_TABLE)
        if mtime > _HERO_DATA_MTIME:
            _, NAME_TO_CODE, _ = load_role_nickname_table()
            _HERO_DATA_MTIME = mtime
    except Exception:
        pass

@register("g8_gear_analyzer", "我独自保底", "装备与面板分析插件", "1.1.0", "用于分析游戏装备并生成图片报告")
class GearAnalyzerPlugin(Star):
    def clean_merged_value(self, stat_name, raw_value_str, is_main=False):
        digits = re.sub(r'\D', '', raw_value_str)
        if not digits: return raw_value_str
        
        main_limits = {
            "速度": 45, "攻击力%": 65, "防御力%": 65, "生命力%": 65,
            "状态命中%": 65, "状态抗性%": 65, "暴击率%": 60, "暴击伤害%": 70,
            "攻击力": 550, "防御力": 350, "生命力": 2900
        }
        
        sub_limits = {
            "速度": 30, "攻击力%": 50, "防御力%": 50, "生命力%": 50,
            "状态命中%": 50, "状态抗性%": 50, "暴击率%": 30, "暴击伤害%": 45,
            "攻击力": 300, "防御力": 250, "生命力": 1500
        }
        
        limit = main_limits.get(stat_name, 9999) if is_main else sub_limits.get(stat_name, 9999)
        
        for i in range(len(digits), 0, -1):
            val = int(digits[:i])
            if val <= limit:
                return str(val) + ("%" if "%" in raw_value_str else "")
        
        return digits[0]

    def __init__(self, context: Context):
        super().__init__(context)
        self.ocr = RapidOCR()
        
        self.base_dir = os.path.dirname(os.path.abspath(__file__))
        self.temp_dir = os.path.join(self.base_dir, "temp")
        self.icon_dir = os.path.join(self.base_dir, "icons")
        
        os.makedirs(self.temp_dir, exist_ok=True)
        
        try:
            self.hti = Html2Image(output_path=self.temp_dir)
            self.hti.size = (1000, 1000) 
        except Exception as e:
            print(f"Html2Image 初始化失败: {e}")
            self.hti = None

        if not os.path.exists(self.temp_dir):
            os.makedirs(self.temp_dir)

        self.gold_roll_scores = {
            "攻击力%": {"avg": 6.0, "max": 8.0}, "防御力%": {"avg": 6.0, "max": 8.0}, 
            "生命力%": {"avg": 6.0, "max": 8.0}, "状态命中%": {"avg": 6.0, "max": 8.0}, "状态抗性%": {"avg": 6.0, "max": 8.0},
            "速度": {"avg": 6.0, "max": 8.0},              
            "暴击率%": {"avg": 6.4, "max": 8.0},          
            "暴击伤害%": {"avg": 6.27, "max": 7.98},      
            "攻击力": {"avg": 3.95, "max": 4.6},   
            "防御力": {"avg": 5.25, "max": 5.83},   
            "生命力": {"avg": 3.59, "max": 4.04}
        }
        
        self.purple_roll_scores = {
            "攻击力%": {"avg": 6.0, "max": 8.0}, "防御力%": {"avg": 6.0, "max": 8.0}, 
            "生命力%": {"avg": 6.0, "max": 8.0}, "状态命中%": {"avg": 6.0, "max": 8.0}, "状态抗性%": {"avg": 6.0, "max": 8.0},
            "速度": {"avg": 5.0, "max": 8.0},
            "暴击率%": {"avg": 6.4, "max": 8.0}, 
            "暴击伤害%": {"avg": 6.27, "max": 7.98},
            "攻击力": {"avg": 3.75, "max": 4.4}, 
            "防御力": {"avg": 4.91, "max": 5.5}, 
            "生命力": {"avg": 3.41, "max": 3.84}
        }

    def img_to_base64(self, img_path):
        if not os.path.exists(img_path):
            return None
        try:
            with open(img_path, "rb") as image_file:
                return base64.b64encode(image_file.read()).decode('utf-8')
        except Exception as e:
            print(f"图片转换 Base64 失败: {e}")
            return None

    async def download_image(self, url, save_path):
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as response:
                if response.status == 200:
                    with open(save_path, 'wb') as f:
                        f.write(await response.read())
                    return True
        return False

    def calculate_sub_score(self, stat_name, stat_value_str):
        score = 0.0
        is_percent = "%" in stat_value_str
        try:
            val = float(stat_value_str.replace("%", ""))
        except ValueError:
            return 0.0

        if stat_name == "速度": 
            score = val * 2.0  
        elif stat_name == "暴击率" and is_percent: 
            score = val * 1.6  
        elif stat_name == "暴击伤害" and is_percent: 
            score = val * 1.14 
        elif is_percent: 
            score = val * 1.0  
        else:
            if stat_name == "攻击力": score = val / 10.0
            elif stat_name == "防御力": score = val / 6.0
            elif stat_name == "生命力": score = val / 50.0
                
        return round(score, 1)

    def evaluate_gear_tier(self, total_score):
        if total_score < 40: return "过渡使用 🗑️"
        elif total_score < 50: return "差点及格 🤏"
        elif total_score < 60: return "及格 👍"
        elif total_score < 70: return "小毕业 🌟"
        else: return "大毕业 🎓"

    def predict_potential(self, current_score, enhance_level_str, sub_stats, grade):
        try:
            current_lvl = int(enhance_level_str.replace("+", ""))
        except:
            current_lvl = 0
            
        remaining_rolls = (15 - current_lvl) // 3
        if remaining_rolls <= 0:
            return current_score, current_score
            
        dict_ref = self.gold_roll_scores if grade == "传说" else self.purple_roll_scores
        
        avg_scores_of_current_subs = []
        max_scores_of_current_subs = []
        
        for sub in sub_stats:
            key = sub['name'] + ("%" if "%" in sub['value'] else "")
            if key in dict_ref:
                avg_scores_of_current_subs.append(dict_ref[key]["avg"])
                max_scores_of_current_subs.append(dict_ref[key]["max"])
        
        avg_roll_value = sum(avg_scores_of_current_subs) / len(avg_scores_of_current_subs) if avg_scores_of_current_subs else 6.0
        expected_final_score = current_score + (remaining_rolls * avg_roll_value)
        
        max_roll_value = max(max_scores_of_current_subs) if max_scores_of_current_subs else 8.0
        limit_final_score = current_score + (remaining_rolls * max_roll_value)
        
        return round(expected_final_score, 1), round(limit_final_score, 1)

    def load_character_db(self):
        rank_list_path = os.path.join(SHARED_DIR, "rank_list.json")
        char_db_path = os.path.join(self.base_dir, "characters.json")
        
        rank_list = []
        char_db = {}
        
        if os.path.exists(rank_list_path):
            try:
                with open(rank_list_path, 'r', encoding='utf-8') as f:
                    ranks = json.load(f)
                    rank_list = list(set(ranks.get("attack_top", []) + ranks.get("defense_top", [])))
            except Exception as e:
                print(f"读取榜单失败: {e}")
                
        if os.path.exists(char_db_path):
            try:
                with open(char_db_path, 'r', encoding='utf-8') as f:
                    char_db = json.load(f)
            except Exception as e:
                print(f"读取角色数据库失败: {e}")
                
        db_updated = False
        blank_template = {
            "weights": {
                "攻击力%": 0, "防御力%": 0, "生命力%": 0,
                "速度": 0, "暴击率%": 0, "暴击伤害%": 0, 
                "状态命中%": 0, "状态抗性%": 0
            },
            "sets": []
        }
        
        for char_name in rank_list:
            if char_name not in char_db:
                char_db[char_name] = copy.deepcopy(blank_template)
                db_updated = True
                
        if db_updated:
            try:
                with open(char_db_path, 'w', encoding='utf-8') as f:
                    json.dump(char_db, f, ensure_ascii=False, indent=4)
            except Exception as e:
                print(f"同步 characters.json 失败: {e}")
                
        return rank_list, char_db

    def calculate_match_rate(self, character_data, main_stat, sub_stats, gear_set):
        configured_sets = character_data.get("sets", [])
        set_matched = any(c_set in gear_set for c_set in configured_sets)
        
        numerator = 0.0   
        denominator = 0.0 
        weights = character_data.get("weights", {})
        
        def process_stat(stat_name, stat_val):
            nonlocal numerator, denominator
            score = self.calculate_sub_score(stat_name, stat_val)
            
            if stat_name in ["攻击力", "防御力", "生命力"] and "%" not in stat_val:
                weight_key = stat_name + "%"
            else:
                weight_key = stat_name + ("%" if "%" in stat_val else "")
                
            weight = weights.get(weight_key, 0)
            numerator += score * weight
            denominator += score * 5.0

        if main_stat: process_stat(main_stat.get('name'), main_stat.get('value'))
        for sub in sub_stats: process_stat(sub.get('name'), sub.get('value'))
            
        if denominator == 0: return 0.0, set_matched
        match_rate = (numerator / denominator) * 100
        if not set_matched: match_rate *= 0.7 
            
        return round(match_rate, 1), set_matched

    def generate_report_image(self, gear_data, recommend_data):
        if not self.hti: return None
        template_path = os.path.join(self.base_dir, "template.html")
        if not os.path.exists(template_path): return None
            
        try:
            from datetime import datetime 
            current_date = datetime.now().strftime("%Y-%m-%d")
            
            with open(template_path, 'r', encoding='utf-8') as f:
                template = Template(f.read())
            
            clean_set_name = gear_data['set_name'].replace("套装", "").strip()
            set_icon_path = os.path.join(SHARED_DIR, "set_icons", f"{clean_set_name}.png")
            gear_data['set_icon_base64'] = self.img_to_base64(set_icon_path)
            
            for rec in recommend_data:
                char_name = rec['name'].strip()
                avatar_path = None
                code = NAME_TO_CODE.get(char_name)
                if code:
                    shared_avatar = hero_head_icon_path(code)
                    if shared_avatar and os.path.exists(shared_avatar):
                        avatar_path = shared_avatar
                
                rec['avatar_base64'] = self.img_to_base64(avatar_path)
                
                if not rec['avatar_base64']:
                    print(f"【头像未找到】尝试路径: {avatar_path}")

            html_content = template.render(gear=gear_data, recommends=recommend_data, date=current_date)
            
            img_filename = "report.png"
            target_path = os.path.join(self.temp_dir, img_filename)
            if os.path.exists(target_path): os.remove(target_path)

            self.hti.screenshot(html_str=html_content, save_as=img_filename)
            return target_path if os.path.exists(target_path) else None
                
        except Exception as e:
            import traceback
            traceback.print_exc()
            return None

    @filter.command("分析")
    async def analyze_command(self, event: AstrMessageEvent):
        _reload_hero_data()
        message_chain = event.message_obj.message
        image_components = [comp for comp in message_chain if isinstance(comp, AstrImage)]
        
        if not image_components:
            yield event.plain_result("请在发送“分析”指令时附带一张需要分析的图片哦！")
            return
            
        target_image = image_components[0]
        img_source = target_image.url or target_image.file
        
        
        local_image_path = os.path.join(self.temp_dir, "temp_target.jpg")
        report_image_path = None
        
        try:
            success = False
            if img_source and img_source.startswith("http"):
                success = await self.download_image(img_source, local_image_path)
            elif img_source:
                local_image_path = img_source
                success = True
            
            if not success or not os.path.exists(local_image_path):
                yield event.plain_result("图片下载或加载失败，请重试。")
                return
            
            try:
                img = np.array(PILImage.open(local_image_path).convert("RGB"))
            except Exception:
                yield event.plain_result("图片解码失败。")
                return

            result, _ = self.ocr(local_image_path)
            extracted_texts = [line[1].replace(" ", "") for line in result if line[1].strip()] if result else []

            stat_names = ["攻击力", "防御力", "生命力", "速度", "暴击率", "暴击伤害", "状态命中", "状态抗性"]
            gear_parts = ["武器", "头盔", "铠甲", "项链", "戒指", "鞋子"]

            enhance_level = "+0"
            part = "未知部位"
            set_name = "未知套装"
            grade = "未知品阶"
            found_stats = []

            for text in extracted_texts:
                text = re.sub(r'副属分数[:：]?\d+', '', text)
                if not text.strip(): continue
                    
                enhance_match = re.search(r'\+\d+', text)
                if enhance_match: enhance_level = enhance_match.group(0)
                    
                if "传说" in text: grade = "传说"
                elif "史诗" in text: grade = "史诗"
                
                for p in gear_parts:
                    if p in text: part = p
                if "套装" in text: set_name = text

            if grade not in ["传说", "史诗"]:
                yield event.plain_result(f"解析到 {grade} 品阶，图片分析报告仅针对传说/史诗品阶。")
                return

            for i in range(len(extracted_texts)):
                text = extracted_texts[i]
                for stat in stat_names:
                    if text == stat or (text.startswith(stat) and len(text) > len(stat)):
                        is_main = len(found_stats) == 0
                        
                        if text == stat:
                            if i + 1 < len(extracted_texts):
                                raw_val = self.clean_merged_value(stat, extracted_texts[i+1], is_main)
                                val_match = re.search(r'^\d+%?', raw_val)
                                if val_match: found_stats.append({"name": stat, "value": val_match.group(0)})
                        else:
                            raw_val = text.replace(stat, "")
                            raw_val = self.clean_merged_value(stat, raw_val, is_main)
                            val_match = re.search(r'^\d+%?', raw_val)
                            if val_match: found_stats.append({"name": stat, "value": val_match.group(0)})
                        break

            main_stat = {}
            sub_stats = []
            if len(found_stats) > 0:
                main_stat = found_stats[0]
                sub_stats_raw = found_stats[1:5]
                for sub in sub_stats_raw:
                    sub_score = self.calculate_sub_score(sub['name'], sub['value'])
                    sub_stats.append({
                        "display_name": sub['name'] + ("%" if "%" in sub['value'] else "(固定)"),
                        "value": sub['value'],
                        "score": sub_score
                    })

            total_score = round(sum(s['score'] for s in sub_stats), 1)
            
            sub_stats_raw_named = found_stats[1:5]
            exp_score, limit_score = self.predict_potential(total_score, enhance_level, sub_stats_raw_named, grade)
            exp_tier = self.evaluate_gear_tier(exp_score).split(' ')[0]
            
            gear_dict = {
                "grade": grade, "part": part, "set_name": set_name,
                "enhance_level": enhance_level,
                "sub_stats": sub_stats, "total_score": total_score,
                "exp_score": exp_score, "exp_tier": exp_tier
            }
            
            if part in ["项链", "戒指", "鞋子"]:
                gear_dict["main_stat"] = main_stat
                
            rank_list, char_db = self.load_character_db()
            recommend_data = []
            
            if rank_list and char_db:
                matched_heroes = []
                for char_name in rank_list:
                    if char_name in char_db:
                        char_data = char_db[char_name]
                        
                        pass_main_stat = main_stat if part in ["项链", "戒指", "鞋子"] else None
                        match_rate, set_matched = self.calculate_match_rate(char_data, pass_main_stat, sub_stats_raw_named, set_name)

                        if match_rate >= 60.0:
                            matched_heroes.append({
                                "name": char_name,
                                "rate": match_rate,
                                "set_matched": set_matched
                            })
                recommend_data = sorted(matched_heroes, key=lambda x: x["rate"], reverse=True)[:5]

            report_image_path = self.generate_report_image(gear_dict, recommend_data)
            
            if report_image_path and os.path.exists(report_image_path):
                yield event.image_result(report_image_path)
            else:
                yield event.plain_result("图片报告生成失败，可能是环境缺少 Chrome/Edge 浏览器，或 template.html 缺失。")

        except Exception as e:
            import traceback
            error_details = traceback.format_exc()
            yield event.plain_result(f"图像识别或解析发生错误:\n{str(e)}\n\n错误详情(供调试):\n{error_details}")
            
        finally:
            if local_image_path and img_source and img_source.startswith("http") and os.path.exists(local_image_path):
                os.remove(local_image_path)
            
