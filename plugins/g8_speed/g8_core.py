import os

import cv2
import numpy as np
if not hasattr(np, 'int'): np.int = int
if not hasattr(np, 'float'): np.float = float
if not hasattr(np, 'bool'): np.bool = bool
from typing import List, Dict, Tuple, Optional
from pypinyin import lazy_pinyin
from rapidocr_onnxruntime import RapidOCR
import re
import difflib

import sys
from pathlib import Path
shared_dir = str(Path(__file__).resolve().parent.parent.parent / "plugin_data" / "g8_shared")
if shared_dir not in sys.path:
    sys.path.insert(0, shared_dir)
from g8_paths import ROLE_NICKNAME_TABLE, load_role_nickname_table

NICKNAME_DICT, _, _ = load_role_nickname_table()
OCR_ALIASES = {
    "HongKongDoll": ["HongKongDolI"],
    "兔女郎爱莉卡": ["免女郎", "免女郎爱莉卡"],
    "咲": ["笑", "关", "联", "唉"],
    "天宫咲夜": ["天宫联夜", "天宫唉夜"],
    "光明女神玳莲": ["光明女神莲", "光明女神王代莲"],
    "玳莲": ["莲", "王代莲"],
    "空": ["究"],
    "贝儿": ["光凯龙"],
    "烈酒赤兔芭索萝": ["烈酒赤兔巴索萝"],
}

_HERO_DATA_MTIME = 0

class CharacterMatcher:
    CHARACTER_ALIASES = None

    @classmethod
    def _build_character_aliases(cls):
        aliases = {}
        for std_name, alias_list in NICKNAME_DICT.items():
            combined = list(alias_list)
            ocr_list = OCR_ALIASES.get(std_name, [])
            for ocr_alias in ocr_list:
                if ocr_alias not in combined:
                    combined.append(ocr_alias)
            if combined:
                aliases[std_name] = combined
        for std_name, ocr_list in OCR_ALIASES.items():
            if std_name not in aliases:
                aliases[std_name] = list(ocr_list)
        return aliases

    @classmethod
    def normalize_name(cls, name: str) -> str:
        return re.sub(r'[^a-zA-Z\u4e00-\u9fa5]', '', name).lower()

    @classmethod
    def get_pinyin(cls, text: str) -> str:
        return ''.join(lazy_pinyin(text))

    @classmethod
    def match_character(cls, input_name: str, allow_pinyin: bool = True) -> Optional[str]:
        clean_input = cls.normalize_name(input_name)
        if not clean_input:
            return None

        candidates = []

        for std_name, aliases in cls.CHARACTER_ALIASES.items():
            all_forms = [std_name] + aliases
            for form in all_forms:
                clean_form = cls.normalize_name(form)
                if not clean_form: continue

                if clean_form in clean_input:
                    candidates.append((std_name, len(clean_form), 1.0))
                elif len(clean_input) >= 2 and clean_input in clean_form:
                    candidates.append((std_name, len(clean_input), 0.9))

        if candidates:
            candidates.sort(key=lambda x: (x[1], x[2]), reverse=True)
            return candidates[0][0]

        all_possible_names = []
        for std_name, aliases in cls.CHARACTER_ALIASES.items():
            all_possible_names.append(cls.normalize_name(std_name))
            all_possible_names.extend([cls.normalize_name(a) for a in aliases])

        closest_matches = difflib.get_close_matches(clean_input, all_possible_names, n=1, cutoff=0.6)
        if closest_matches:
            match_str = closest_matches[0]
            for std_name, aliases in cls.CHARACTER_ALIASES.items():
                if match_str == cls.normalize_name(std_name) or match_str in [cls.normalize_name(a) for a in aliases]:
                    return std_name

        if not allow_pinyin:
            return None

        input_pinyin = cls.get_pinyin(clean_input)
        for std_name, aliases in cls.CHARACTER_ALIASES.items():
            std_pinyin = cls.get_pinyin(cls.normalize_name(std_name))
            if len(input_pinyin) >= 4 and (input_pinyin in std_pinyin or std_pinyin in input_pinyin):
                return std_name
            for a in aliases:
                alias_pinyin = cls.get_pinyin(cls.normalize_name(a))
                if len(input_pinyin) >= 4 and (input_pinyin in alias_pinyin or alias_pinyin in input_pinyin):
                    return std_name

        return None

    @classmethod
    def reload_if_updated(cls):
        global _HERO_DATA_MTIME, NICKNAME_DICT, OCR_ALIASES
        try:
            mtime = os.path.getmtime(ROLE_NICKNAME_TABLE)
            if mtime > _HERO_DATA_MTIME:
                NICKNAME_DICT, _, _ = load_role_nickname_table()
                cls.CHARACTER_ALIASES = cls._build_character_aliases()
                _HERO_DATA_MTIME = mtime
        except Exception:
            pass

class ActionValue:
    def __init__(self, display_value: float, range_offset: float = 0.0):
        self.display = display_value
        self.min = display_value - range_offset
        self.max = display_value + range_offset

    def __sub__(self, other: 'ActionValue') -> 'ActionValue':
        result = ActionValue(self.display - other.display)
        result.min = self.min - other.max
        result.max = self.max - other.min
        return result

class Character:
    def __init__(self, name: str, action_value: float, is_ally: bool, is_identified: bool = True):
        self.name = name
        self.action_value = ActionValue(action_value)
        self.is_ally = is_ally
        self.is_identified = is_identified

    def __repr__(self):
        side = "🟦我方" if self.is_ally else "🟥敌方"
        status = "" if self.is_identified else "(未识别)"
        return f"{side} {self.name}{status}: {self.action_value.display}%"

class ActionTable:
    def __init__(self, characters: List[Character]):
        self.characters = characters

    def is_initial_table(self) -> bool:
        if not self.characters: return False
        return all(0 <= char.action_value.display <= 5 for char in self.characters)

    def is_first_round_table(self) -> bool:
        if not self.characters: return False
        return any(char.action_value.display > 5 for char in self.characters)

    def get_character(self, name: str, is_ally: Optional[bool] = None) -> Optional[Character]:
        for char in self.characters:
            if char.name == name and (is_ally is None or char.is_ally == is_ally):
                return char
        return None

    def deduce_missing_characters(self, default_val: float):
        ally_count = sum(1 for c in self.characters if c.is_ally)
        enemy_count = sum(1 for c in self.characters if not c.is_ally)
        
        for _ in range(3 - ally_count):
            self.characters.append(Character("我方未知角色", default_val, True, False))
        for _ in range(3 - enemy_count):
            self.characters.append(Character("敌方未知角色", default_val, False, False))

class ImageRecognizer:
    def __init__(self):
        self.ocr = RapidOCR()

    def recognize_action_table(self, image_path: str, debug: bool = False) -> tuple[Optional[ActionTable], dict]:
        img_data = np.fromfile(image_path, dtype=np.uint8)
        img = cv2.imdecode(img_data, cv2.IMREAD_COLOR)
        if img is None:
            return None, {}

        try:
            result, _ = self.ocr(img)
        except Exception:
            return None, {}

        if not result:
            return None, {}

        ocr_items = []
        for line in result:
            bbox = line[0]
            text = line[1]
            y_center = int(np.mean([p[1] for p in bbox]))
            x_center = int(np.mean([p[0] for p in bbox]))
            ocr_items.append({'text': text, 'bbox': bbox, 'y': y_center, 'x': x_center})

        height, width, _ = img.shape

        percent_items = [item for item in ocr_items if '%' in item['text']]
        if not percent_items:
            return None, {"raw": [item['text'] for item in ocr_items], "fallback": [], "cv_colors": []}

        aligned_percents = [item for item in percent_items if item['x'] < width * 0.8]

        aligned_percents.sort(key=lambda x: x['y'])

        fallback_names = self._extract_fallback_names(ocr_items, aligned_percents, width, height)

        raw_vals = []
        for p_item in aligned_percents:
            text = p_item['text'].replace(" ", "")
            
            if re.search(r'%(\d+)', text):
                v_match = re.search(r'%(\d+)', text)
                digits = v_match.group(1)
                fixed_digits = digits[::-1].replace('6', 'T').replace('9', '6').replace('T', '9')
                raw_vals.append(int(fixed_digits))
            else:
                v_match = re.search(r'(\d+)', text)
                raw_vals.append(int(v_match.group(1)) if v_match else 0)

        def get_fixed_vals(vals):
            if not vals: return []
            is_initial = all(v <= 5 or 60 <= v <= 65 for v in vals)
            
            cleaned = []
            for i, v in enumerate(vals):
                cv = float(v)
                if cv >= 600:
                    cv = float(str(int(cv))[1:])
                
                if not is_initial and i == 0 and v == 60 and len(vals) >= 5:
                    cv = 0.0
                
                if is_initial and 60 <= v <= 65:
                    cv = float(v % 10)
                
                cleaned.append(cv)
            return cleaned

        fixed_vals = get_fixed_vals(raw_vals)
        final_vals = fixed_vals if fixed_vals else [float(v) for v in raw_vals]

        characters = []
        cv_debug_info = []
        last_valid_action_val = 0.0 

        for i, p_item in enumerate(aligned_percents):
            y_anchor = p_item['y']
            action_value = final_vals[i]

            if action_value < last_valid_action_val:
                action_value = last_valid_action_val
            last_valid_action_val = action_value

            row_items = [item for item in ocr_items if abs(item['y'] - y_anchor) < height * 0.045]
            row_items.sort(key=lambda x: x['x'])
            
            raw_text = "".join(item['text'] for item in row_items)
            standard_name = CharacterMatcher.match_character(raw_text, allow_pinyin=False)

            is_ally, color_debug = self._detect_ally_color(img, p_item)
            cv_debug_info.append(f"Y:{y_anchor} | 文本:[{raw_text}] | {color_debug}")

            if standard_name:
                characters.append(Character(standard_name, action_value, is_ally, True))
            else:
                characters.append(Character("我方未知角色" if is_ally else "敌方未知角色", action_value, is_ally, False))

        if not characters:
            return None, {"raw": ocr_items, "fallback": fallback_names, "cv_colors": cv_debug_info}

        table = ActionTable(characters)
        default_val = 0.0 if table.is_initial_table() else 100.0
        table.deduce_missing_characters(default_val)
        
        self._apply_fallback_names(table, fallback_names)

        return table, {
            "raw": [item['text'] for item in ocr_items],
            "fallback": fallback_names,
            "cv_colors": cv_debug_info
        }

    def _extract_fallback_names(self, ocr_items, aligned_percents, width, height) -> List[str]:
        fallbacks = []
        for item in ocr_items:
            is_in_table = False
            for p_item in aligned_percents:
                if abs(item['y'] - p_item['y']) < height * 0.045:
                    is_in_table = True
                    break
            
            if is_in_table:
                continue

            x, y = item['x'], item['y']
            if x < width * 0.3 and y > height * 0.75:
                if not re.search(r'\d', item['text']):
                    fallbacks.append(item['text'])
            elif x < width * 0.3 and height * 0.05 < y < height * 0.3:
                 if "顺序" not in item['text'] and "NEXT" not in item['text'].upper():
                    fallbacks.append(item['text'])
        
        standard_fallbacks = []
        for f in fallbacks:
            std = CharacterMatcher.match_character(f, allow_pinyin=False)
            if std: standard_fallbacks.append(std)
        return standard_fallbacks

    def _apply_fallback_names(self, table: ActionTable, fallback_names: List[str]):
        if not fallback_names: return
        unidentified = [c for c in table.characters if not c.is_identified]
        if len(unidentified) == 1 and fallback_names:
            unidentified[0].name = fallback_names[0]
            unidentified[0].is_identified = True

    def _detect_ally_color(self, img: np.ndarray, percent_item: dict) -> tuple[bool, str]:
        height, width = img.shape[:2]
        
        bbox = percent_item['bbox']
        min_x = int(min([p[0] for p in bbox]))
        max_x = int(max([p[0] for p in bbox]))
        min_y = int(min([p[1] for p in bbox]))
        max_y = int(max([p[1] for p in bbox]))
        
        box_height = max_y - min_y
        
        sample_min_x = max(0, min_x - 10)
        sample_max_x = min(width, max_x)

        sample_min_y = max(0, int(min_y - box_height * 0.4))
        sample_max_y = min(height, int(max_y + box_height * 0.4))

        sample_region = img[sample_min_y:sample_max_y, sample_min_x:sample_max_x]
        if sample_region.size == 0:
            return True, "裁剪失败默认我方"

        hsv = cv2.cvtColor(sample_region, cv2.COLOR_BGR2HSV)
        
        blue_mask = cv2.inRange(hsv, np.array([90, 20, 20]), np.array([140, 255, 255]))
        red_mask = cv2.inRange(hsv, np.array([0, 20, 20]), np.array([15, 255, 255])) | \
                   cv2.inRange(hsv, np.array([160, 20, 20]), np.array([180, 255, 255]))

        blue_pixels = cv2.countNonZero(blue_mask)
        red_pixels = cv2.countNonZero(red_mask)

        is_ally = blue_pixels >= red_pixels
        return is_ally, f"蓝:{blue_pixels} 红:{red_pixels} -> {'我方' if is_ally else '敌方'}"

class SpeedCalculator:
    @staticmethod
    def calculate_speed(known_speed: float, known_action_change: ActionValue, unknown_action_change: ActionValue) -> Tuple[float, float]:
        max_denom = known_action_change.max if known_action_change.max > 0 else 0.1
        min_denom = known_action_change.min if known_action_change.min > 0 else 0.1
        min_speed = known_speed / max_denom * unknown_action_change.min
        max_speed = known_speed / min_denom * unknown_action_change.max
        return (min_speed, max_speed)

CharacterMatcher.CHARACTER_ALIASES = CharacterMatcher._build_character_aliases()

class SpeedTestEngine:
    def __init__(self, debug: bool = False):
        self.recognizer = ImageRecognizer()
        self.debug = debug
        self.initial_table: Optional[ActionTable] = None
        self.first_round_table: Optional[ActionTable] = None

    def process_images(self, image_paths: List[str], debug: bool = False) -> str:
        self.initial_table = None
        self.first_round_table = None

        tables = []
        for path in image_paths:
            table, _ = self.recognizer.recognize_action_table(path, debug=debug or self.debug)
            if table: tables.append(table)

        if not tables:
            return "❌ 未能识别到有效的行动表"

        for table in tables:
            if table.is_initial_table():
                self.initial_table = table
            elif table.is_first_round_table():
                self.first_round_table = table

        if not self.first_round_table:
            if len(tables) == 1 and tables[0].is_initial_table():
                return "❌ 识别到您只提供了一张【初始表】（数值全在0~5%）。测速至少需要【首回表】！"
            self.first_round_table = tables[0]
            self.initial_table = None

        result_parts = ["✅ 行动表识别完成\n"]
        if self.initial_table:
            result_parts.append("初始表识别到:")
            for char in self.initial_table.characters:
                result_parts.append(f"  {char}")
            result_parts.append("")
            
        if self.first_round_table:
            result_parts.append("首回表识别到:")
            for char in self.first_round_table.characters:
                result_parts.append(f"  {char}")
        result_parts.append("\n请输入已知角色速度进行测速，可附加文字推拉条/补全指令。")

        return "\n".join(result_parts)

    def calculate_speeds(self, known_char_name: str, known_speed: float, adjustments: Dict[str, Dict] = None) -> Tuple[str, str]:
        CharacterMatcher.reload_if_updated()
        if not self.first_round_table:
            return "❌ 请至少提供首回表截图", ""
        for i, char in enumerate(self.first_round_table.characters):
            if char.action_value.display == 0 and i == 0:
                char.action_value.display = 100.0
                char.action_value.min = 100.0
                char.action_value.max = 100.0

        min_init_val = 5.0
        if self.initial_table and self.initial_table.characters:
            real_vals = [c.action_value.display for c in self.initial_table.characters if c.action_value.display > 0 or c.is_identified]
            if real_vals:
                min_init_val = min(5.0, min(real_vals))

        if not self.initial_table:
            self.initial_table = ActionTable([Character(c.name, 0, c.is_ally, c.is_identified) for c in self.first_round_table.characters])
            for c in self.initial_table.characters:
                c.action_value.max = 5.0
        else:
            for c in self.initial_table.characters:
                if not c.is_identified and c.action_value.display == 0.0:
                    c.action_value.max = min_init_val

        if adjustments:
            self._apply_adjustments(adjustments)

        for char in self.first_round_table.characters:
            if char.action_value.display == 0:
                char.action_value.display = 100
                char.action_value.min = 100.0
                char.action_value.max = 100.0

        self._complement_tables(min_init_val)

        warning_messages = []
        standard_name = CharacterMatcher.match_character(known_char_name) or known_char_name
        
        has_explicit_base_camp = adjustments and standard_name in adjustments and "is_ally" in adjustments[standard_name]
        base_char_is_ally = adjustments[standard_name]["is_ally"] if has_explicit_base_camp else True
        
        known_first = self.first_round_table.get_character(standard_name, is_ally=base_char_is_ally)
        
        if not known_first and not has_explicit_base_camp:
            known_first_enemy = self.first_round_table.get_character(standard_name, is_ally=False)
            if known_first_enemy:
                base_char_is_ally = False
                known_first = known_first_enemy

        has_base_in_first = self.first_round_table.get_character(standard_name, is_ally=base_char_is_ally)
        
        if not has_base_in_first:
            unid_allies = [c for c in self.first_round_table.characters if c.is_ally and not c.is_identified]
            unid_enemies = [c for c in self.first_round_table.characters if not c.is_ally and not c.is_identified]
            
            target_unids = unid_allies if base_char_is_ally else unid_enemies
            
            if len(target_unids) == 1:
                target_unids[0].name = standard_name
                target_unids[0].is_identified = True
                if self.initial_table:
                    init_unids = [c for c in self.initial_table.characters if c.is_ally == base_char_is_ally and not c.is_identified]
                    if len(init_unids) == 1:
                        init_unids[0].name = standard_name
                        init_unids[0].is_identified = True
            
            elif len(unid_allies) + len(unid_enemies) == 1:
                only_unid = unid_allies[0] if unid_allies else unid_enemies[0]
                only_unid.name = standard_name
                only_unid.is_identified = True
                base_char_is_ally = only_unid.is_ally
                if self.initial_table:
                    init_unids = [c for c in self.initial_table.characters if not c.is_identified]
                    if len(init_unids) == 1:
                        init_unids[0].name = standard_name
                        init_unids[0].is_identified = True

        known_initial = self.initial_table.get_character(standard_name, is_ally=base_char_is_ally)
        known_first = self.first_round_table.get_character(standard_name, is_ally=base_char_is_ally)

        if not known_initial or not known_first:
            known_initial = self.initial_table.get_character(standard_name)
            known_first = self.first_round_table.get_character(standard_name)
        
        if known_first and not known_initial:
            known_initial = Character(standard_name, 0, known_first.is_ally)
            known_initial.action_value.max = min_init_val
            self.initial_table.characters.append(known_initial)
        elif known_initial and not known_first:
            known_first = Character(standard_name, 100, known_initial.is_ally)
            known_first.action_value.min = 100.0
            known_first.action_value.max = 100.0
            self.first_round_table.characters.append(known_first)
            
        if not known_initial or not known_first:
            return f"❌ 在行动表中未找到基准角色：{standard_name}", ""

        known_action_change = known_first.action_value - known_initial.action_value
        ally_chars, enemy_chars = [], []

        for char in self.first_round_table.characters:
            initial_char = self.initial_table.get_character(char.name, char.is_ally)
            if not initial_char: continue

            if initial_char.action_value.min == 0.0 and initial_char.action_value.max > 0.0:
                 if char.name != standard_name and char.name not in warning_messages and char.is_identified:
                     warning_messages.append(char.name)

            action_change = char.action_value - initial_char.action_value

            if char.name == standard_name and char.is_ally == base_char_is_ally:
                char_data = {'name': char.name, 'min_speed': known_speed, 'max_speed': known_speed, 'is_base': True}
            else:
                min_speed, max_speed = SpeedCalculator.calculate_speed(known_speed, known_action_change, action_change)
                char_data = {'name': char.name, 'min_speed': min_speed, 'max_speed': max_speed, 'is_base': False}

            if char.is_ally: ally_chars.append(char_data)
            else: enemy_chars.append(char_data)

        overflow_names = []
        filtered_ally, filtered_enemy = [], []
        for char in ally_chars:
            if not char['is_base'] and (char['min_speed'] < 50 or char['max_speed'] > 500):
                overflow_names.append(char['name'])
            else:
                filtered_ally.append(char)
        for char in enemy_chars:
            if not char['is_base'] and (char['min_speed'] < 50 or char['max_speed'] > 500):
                overflow_names.append(char['name'])
            else:
                filtered_enemy.append(char)

        part1_lines = ["📊 测速结果（如果有推拉条但没有写的话，计算的会是等效速度而非真实速度）"]
        if warning_messages:
            part1_lines.append(f"⚠️ {', '.join(warning_messages)} 缺初始条，按 0~{min_init_val:.0f}% 估算")
        if overflow_names:
            part1_lines.append(f"（图片有误！{'，'.join(overflow_names)}角色无法计算，请确保给的图片是全场一速角色行动结束前的）")
        for char in filtered_ally:
            if char['is_base']:
                part1_lines.append(f"（我方）{char['name']} {char['min_speed']:.0f}速（基准）")
            elif abs(char['max_speed'] - char['min_speed']) < 0.1:
                part1_lines.append(f"（我方）{char['name']} {char['min_speed']:.0f}速")
            else:
                part1_lines.append(f"（我方）{char['name']} {char['min_speed']:.0f}-{char['max_speed']:.0f}速")

        part2_lines = []
        for char in filtered_enemy:
            if char['is_base']:
                part2_lines.append(f"　{char['name']} {char['min_speed']:.0f}速（基准）")
            elif abs(char['max_speed'] - char['min_speed']) < 0.1:
                part2_lines.append(f"　{char['name']} {char['min_speed']:.0f}速")
            else:
                part2_lines.append(f"　{char['name']} {char['min_speed']:.0f}-{char['max_speed']:.0f}速")

        return "\n".join(part1_lines), "\n".join(part2_lines)

    def _apply_adjustments(self, adjustments: Dict[str, Dict]):
        for all_key in ["__all__", "__ally_all__", "__enemy_all__"]:
            adj = adjustments.pop(all_key, None)
            if not adj: continue

            def _matches_all(char, key):
                if key == "__all__": return True
                if key == "__ally_all__": return char.is_ally
                if key == "__enemy_all__": return not char.is_ally
                return False

            for t_name, table in [("initial", self.initial_table), ("first_round", self.first_round_table)]:
                if t_name in adj and table:
                    for char in table.characters:
                        if not _matches_all(char, all_key): continue
                        char.action_value = ActionValue(adj[t_name])

            if ("pull" in adj or "push" in adj) and self.first_round_table:
                net_change = adj.get("push", 0) - adj.get("pull", 0)
                for char in self.first_round_table.characters:
                    if not _matches_all(char, all_key): continue
                    char.action_value.display += net_change
                    char.action_value.min += net_change
                    char.action_value.max += net_change

        for char_name, adj in adjustments.items():
            standard_name = CharacterMatcher.match_character(char_name) or char_name
            
            has_explicit_camp = "is_ally" in adj
            target_is_ally = adj["is_ally"] if has_explicit_camp else True
            
            for t_name, table in [("initial", self.initial_table), ("first_round", self.first_round_table)]:
                if t_name in adj and table:
                    char = table.get_character(standard_name, is_ally=target_is_ally)
                    if not char and not has_explicit_camp:
                        char = table.get_character(standard_name, is_ally=False)
                        
                    if not char: 
                        table.characters.append(Character(standard_name, adj[t_name], target_is_ally))
                    else: 
                        char.action_value = ActionValue(adj[t_name])
                        if has_explicit_camp: char.is_ally = target_is_ally
            
            if ("pull" in adj or "push" in adj) and self.first_round_table:
                char = self.first_round_table.get_character(standard_name, is_ally=target_is_ally)
                if not char and not has_explicit_camp:
                    char = self.first_round_table.get_character(standard_name, is_ally=False)
                    
                if char:
                    net_change = adj.get("push", 0) - adj.get("pull", 0)
                    char.action_value.display += net_change
                    char.action_value.min += net_change
                    char.action_value.max += net_change

    def _complement_tables(self, min_init_val: float):
        if not self.initial_table or not self.first_round_table: return

        for camp_is_ally in [True, False]:
            init_chars = [c for c in self.initial_table.characters if c.is_ally == camp_is_ally]
            first_chars = [c for c in self.first_round_table.characters if c.is_ally == camp_is_ally]
            
            init_id = {c.name for c in init_chars if c.is_identified}
            first_id = {c.name for c in first_chars if c.is_identified}
            
            init_unid = [c for c in init_chars if not c.is_identified]
            first_unid = [c for c in first_chars if not c.is_identified]
            
            missing_in_first = init_id - first_id
            missing_in_init = first_id - init_id
            
            if len(missing_in_init) == 1 and len(init_unid) == 1:
                init_unid[0].name = list(missing_in_init)[0]
                init_unid[0].is_identified = True
                
            if len(missing_in_first) == 1 and len(first_unid) == 1:
                first_unid[0].name = list(missing_in_first)[0]
                first_unid[0].is_identified = True
                
            if len(init_unid) == len(first_unid):
                for i in range(len(init_unid)):
                    shared_name = f"{'我方' if camp_is_ally else '敌方'}神秘人{i+1}"
                    if not init_unid[i].is_identified: init_unid[i].name = shared_name
                    if not first_unid[i].is_identified: first_unid[i].name = shared_name

            for name in (first_id - init_id):
                if not self.initial_table.get_character(name):
                    new_char = Character(name, 0, camp_is_ally)
                    new_char.action_value.max = min_init_val
                    self.initial_table.characters.append(new_char)
