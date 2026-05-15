# 我独自保底
# 交流反馈群1047408517
import sys
from pathlib import Path

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api.message_components import Image as AstrImage
from astrbot.api import logger

_shared_dir = Path(__file__).resolve().parent.parent.parent / "plugin_data" 
sys.path.insert(0, str(_shared_dir))

from g8_paths import (
    SHARED_DIR,
    ROLE_NICKNAME_TABLE,
    BOND_NICKNAME_TABLE,
    load_role_nickname_table,
    load_bond_nickname_table,
)

NICKNAME_DICT, NAME_TO_CODE, CODE_TO_NAME = load_role_nickname_table()
BOND_NICKNAME_DICT, BOND_NAME_TO_CODE, BOND_CODE_TO_NAME = load_bond_nickname_table()
OCR_ALIASES = {}
BOND_STATS = {}

try:
    from pypinyin import lazy_pinyin
    HAS_PYPINYIN = True
except ImportError:
    HAS_PYPINYIN = False

BONDS_DIR = Path(SHARED_DIR) / "intros" / "bonds"
HEROES_DIR = Path(SHARED_DIR) / "intros" / "character_cards"

import csv as _csv
import os as _os

_CSV_NICKNAME_DICT = {}
_CSV_NAME_TO_CODE = {}
_CSV_CODE_TO_NAME = {}
_nickname_csv = None
_nickname_csv_mtime = 0

if ROLE_NICKNAME_TABLE.exists():
    _nickname_csv = str(ROLE_NICKNAME_TABLE)

_CSV_BOND_NICKNAME_DICT = {}
_CSV_BOND_NAME_TO_CODE = {}
_CSV_BOND_CODE_TO_NAME = {}
_bond_nickname_csv = str(BOND_NICKNAME_TABLE) if BOND_NICKNAME_TABLE.exists() else None
_bond_nickname_csv_mtime = 0

_derived_dir = Path(SHARED_DIR) / "g8unpacked" / "Tables" / "Derived"
if not _nickname_csv and _derived_dir.exists():
    for _f in _derived_dir.iterdir():
        if _f.suffix.lower() == '.csv' and '角色' in _f.name and '外号' in _f.name:
            _nickname_csv = str(_f)
            break

def _load_nickname_csv(force: bool = False):
    global _CSV_NICKNAME_DICT, _CSV_NAME_TO_CODE, _CSV_CODE_TO_NAME, _nickname_csv_mtime
    if not _nickname_csv:
        return
    try:
        mtime = _os.path.getmtime(_nickname_csv)
    except OSError:
        return
    if not force and mtime == _nickname_csv_mtime:
        return
    _CSV_NICKNAME_DICT.clear()
    _CSV_NAME_TO_CODE.clear()
    _CSV_CODE_TO_NAME.clear()
    with open(_nickname_csv, 'r', encoding='utf-8-sig') as _fh:
        _reader = _csv.reader(_fh)
        next(_reader)
        for _row in _reader:
            if len(_row) >= 2:
                _code = _row[0].strip()
                _name = _row[1].strip()
                if not _name or not _code:
                    continue
                _CSV_CODE_TO_NAME[_code] = _name
                _CSV_NAME_TO_CODE[_name] = _code
                _nicks_str = _row[3].strip() if len(_row) > 3 else ''
                _nicks = [n.strip() for n in _nicks_str.split(',') if n.strip()] if _nicks_str else []
                _CSV_NICKNAME_DICT[_name] = _nicks
    _nickname_csv_mtime = mtime
    logger.info(f'[g8_intro] 加载角色外号表: {len(_CSV_NICKNAME_DICT)} 条')

_load_nickname_csv(force=True)

BOND_SUFFIXES = ("羁绊", "神器", "专武", "专属")
BOND_PREFIXES = ("查询羁绊", "查询神器", "查询专武", "查询专属")
HERO_PREFIXES = ("查询角色", "查询英雄")

def _load_bond_nickname_csv(force: bool = False):
    global _CSV_BOND_NICKNAME_DICT, _CSV_BOND_NAME_TO_CODE, _CSV_BOND_CODE_TO_NAME, _bond_nickname_csv_mtime
    if not _bond_nickname_csv:
        return
    try:
        mtime = _os.path.getmtime(_bond_nickname_csv)
    except OSError:
        return
    if not force and mtime == _bond_nickname_csv_mtime:
        return
    _CSV_BOND_NICKNAME_DICT.clear()
    _CSV_BOND_NAME_TO_CODE.clear()
    _CSV_BOND_CODE_TO_NAME.clear()
    with open(_bond_nickname_csv, 'r', encoding='utf-8-sig') as _fh:
        _reader = _csv.reader(_fh)
        next(_reader, None)
        for _row in _reader:
            if len(_row) >= 2:
                _code = _row[0].strip()
                _name = _row[1].strip()
                if not _name or not _code:
                    continue
                _CSV_BOND_CODE_TO_NAME[_code] = _name
                _CSV_BOND_NAME_TO_CODE[_name] = _code
                _nicks_str = _row[3].strip() if len(_row) > 3 else ''
                _nicks = [n.strip() for n in _nicks_str.split(',') if n.strip()] if _nicks_str else []
                _CSV_BOND_NICKNAME_DICT[_name] = _nicks
    _bond_nickname_csv_mtime = mtime
    logger.info(f'[g8_intro] 加载羁绊外号表: {len(_CSV_BOND_NICKNAME_DICT)} 条')

_load_bond_nickname_csv(force=True)

def _clean_text(text: str) -> str:
    result = []
    for ch in text:
        if '\u4e00' <= ch <= '\u9fff' or '\u3400' <= ch <= '\u4dbf':
            result.append(ch)
        elif ch.isascii() and (ch.isalpha() or ch.isdigit()):
            result.append(ch)
    return ''.join(result)

def _get_pinyin(text: str) -> str:
    if not HAS_PYPINYIN:
        return ''
    return ''.join(lazy_pinyin(text)).lower()

def _dedup(results: list) -> list:
    seen = set()
    unique = []
    for name, code in results:
        if code not in seen:
            seen.add(code)
            unique.append((name, code))
    return unique

def _find_hero(query: str) -> list:
    _load_nickname_csv()
    results = []
    query_upper = query.upper()
    query_lower = query.lower()
    query_pinyin = _get_pinyin(query) if HAS_PYPINYIN else ''

    if query_upper in CODE_TO_NAME and CODE_TO_NAME[query_upper]:
        code = query_upper
        if code[0] in ('H', 'M', 'B'):
            return [(CODE_TO_NAME[code], code)]

    for code, name in CODE_TO_NAME.items():
        if not name:
            continue
        if name.upper() == query_upper and code[0] in ('H', 'M', 'B'):
            results.append((name, code))
    if results:
        return _dedup(results)

    _name_to_code = _CSV_NAME_TO_CODE if _CSV_NAME_TO_CODE else NAME_TO_CODE
    _nickname_dict = _CSV_NICKNAME_DICT if _CSV_NICKNAME_DICT else NICKNAME_DICT

    if query in _name_to_code:
        return [(query, _name_to_code[query])]

    for hero_name, nicknames in _nickname_dict.items():
        if query in nicknames:
            code = _name_to_code.get(hero_name) or NAME_TO_CODE.get(hero_name)
            if code:
                results.append((hero_name, code))

    if not results:
        for hero_name, nicknames in _nickname_dict.items():
            for nick in nicknames:
                if nick.lower() == query_lower:
                    code = _name_to_code.get(hero_name) or NAME_TO_CODE.get(hero_name)
                    if code:
                        results.append((hero_name, code))

    if not results:
        for hero_name, aliases in OCR_ALIASES.items():
            if query in aliases or query_lower in [a.lower() for a in aliases]:
                code = NAME_TO_CODE.get(hero_name)
                if code:
                    results.append((hero_name, code))

    if not results and query_pinyin:
        for hero_name, code in _name_to_code.items():
            if not hero_name:
                continue
            if _get_pinyin(hero_name) == query_pinyin:
                results.append((hero_name, code))
        if not results:
            for hero_name, nicknames in _nickname_dict.items():
                for nick in nicknames:
                    if _get_pinyin(nick) == query_pinyin:
                        code = _name_to_code.get(hero_name) or NAME_TO_CODE.get(hero_name)
                        if code:
                            results.append((hero_name, code))

    return _dedup(results)

def _find_bond(query: str) -> list:
    _load_bond_nickname_csv()
    results = []
    query_upper = query.upper()
    query_lower = query.lower()
    query_pinyin = _get_pinyin(query) if HAS_PYPINYIN else ''
    _bond_code_to_name = _CSV_BOND_CODE_TO_NAME if _CSV_BOND_CODE_TO_NAME else BOND_CODE_TO_NAME
    _bond_name_to_code = _CSV_BOND_NAME_TO_CODE if _CSV_BOND_NAME_TO_CODE else BOND_NAME_TO_CODE
    _bond_nickname_dict = _CSV_BOND_NICKNAME_DICT if _CSV_BOND_NICKNAME_DICT else BOND_NICKNAME_DICT

    if query_upper in _bond_code_to_name:
        return [(_bond_code_to_name[query_upper], query_upper)]

    if query in _bond_name_to_code:
        return [(query, _bond_name_to_code[query])]

    for bond_name, nicknames in _bond_nickname_dict.items():
        if query in nicknames:
            code = _bond_name_to_code.get(bond_name) or BOND_NAME_TO_CODE.get(bond_name)
            if code:
                results.append((bond_name, code))

    if not results:
        for bond_name, nicknames in _bond_nickname_dict.items():
            for nick in nicknames:
                if nick.lower() == query_lower:
                    code = _bond_name_to_code.get(bond_name) or BOND_NAME_TO_CODE.get(bond_name)
                    if code:
                        results.append((bond_name, code))

    if not results and query_pinyin:
        for bond_name, code in _bond_name_to_code.items():
            if not bond_name:
                continue
            if _get_pinyin(bond_name) == query_pinyin:
                results.append((bond_name, code))

    return _dedup(results)

def _find_bonds_for_hero(hero_code: str) -> list:
    results = []
    for bond_code, bond_info in BOND_STATS.items():
        if bond_info.get('owner_code') == hero_code:
            bond_name = bond_info.get('name') or BOND_CODE_TO_NAME.get(bond_code, bond_code)
            results.append((bond_name, bond_code))
    return results

@register("g8_intro", "我独自保底", "星陨计划综合查询插件", "1.0.0")
class G8IntroPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def _on_message(self, event: AstrMessageEvent):
        raw = (event.message_str or '').strip()
        if not raw:
            return

        query_type = None
        query_text = None

        for pf in BOND_PREFIXES:
            if raw.startswith(pf):
                tail = raw[len(pf):].lstrip(' :：\t')
                if tail:
                    query_type = 'bond'
                    query_text = tail
                break

        if not query_type:
            for pf in HERO_PREFIXES:
                if raw.startswith(pf):
                    tail = raw[len(pf):].lstrip(' :：\t')
                    if tail:
                        query_type = 'hero'
                        query_text = tail
                    break

        if not query_type:
            cleaned = _clean_text(raw)
            if not cleaned:
                return

            for sf in BOND_SUFFIXES:
                if cleaned.endswith(sf) and len(cleaned) > len(sf):
                    query_text = cleaned[:-len(sf)]
                    query_type = 'bond'
                    break

            if not query_type:
                query_text = cleaned
                heroes = _find_hero(query_text)
                if len(heroes) == 1:
                    query_type = 'hero'
                else:
                    bonds = _find_bond(query_text)
                    if len(bonds) == 1:
                        query_type = 'bond'
                    else:
                        return

        if not query_text:
            return
        query_clean = _clean_text(query_text)
        if not query_clean:
            return

        if query_type == 'bond':
            async for res in self._handle_bond(event, query_clean):
                yield res
        else:
            async for res in self._handle_hero(event, query_clean):
                yield res

    async def _handle_bond(self, event: AstrMessageEvent, name: str):
        heroes = _find_hero(name)
        if heroes:
            hero_name, hero_code = heroes[0]
            bonds = _find_bonds_for_hero(hero_code)
            if bonds:
                for bond_name, bond_code in bonds:
                    img = BONDS_DIR / f'{bond_code}.png'
                    if img.is_file():
                        logger.info(f'[g8_intro] {hero_name}({hero_code}) -> {bond_name}({bond_code})')
                        yield event.chain_result([AstrImage.fromFileSystem(str(img))])
                    else:
                        logger.warning(f'[g8_intro] 图片缺失: {img}')
                return
            else:
                logger.info(f'[g8_intro] {hero_name} 暂无羁绊')
                yield event.plain_result(f'暂未{hero_name}的羁绊信息')
                return

        bonds = _find_bond(name)
        if bonds:
            for bond_name, bond_code in bonds:
                img = BONDS_DIR / f'{bond_code}.png'
                if img.is_file():
                    logger.info(f'[g8_intro] 羁绊 {bond_name}({bond_code})')
                    yield event.chain_result([AstrImage.fromFileSystem(str(img))])
                else:
                    logger.warning(f'[g8_intro] 图片缺失: {img}')

    async def _handle_hero(self, event: AstrMessageEvent, name: str):
        heroes = _find_hero(name)
        if len(heroes) == 1:
            hero_name, hero_code = heroes[0]
            img = HEROES_DIR / f'{hero_code}.png'
            if img.is_file():
                logger.info(f'[g8_intro] 角色 {hero_name}({hero_code})')
                yield event.chain_result([AstrImage.fromFileSystem(str(img))])
            else:
                logger.warning(f'[g8_intro] 图片缺失: {img}')
