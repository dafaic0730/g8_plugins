# 我独自保底
# 交流反馈群1047408517
import asyncio
import json
import os
import sys
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from astrbot.api.all import *
from astrbot.api.event import filter

PLUGIN_DIR = Path(__file__).resolve().parent
DEFAULT_UNPACKED_DIR = Path(os.getenv("G8_UNPACKED_DIR", Path(__file__).resolve().parent.parent.parent / "plugin_data" ))
DEFAULT_G8AUTO_DIR = DEFAULT_UNPACKED_DIR
STATE_PATH = PLUGIN_DIR / "state.json"

RUN_WEEKDAY = 2
RUN_START_HOUR = 14
RUN_END_HOUR = 19
RUN_INTERVAL_SECONDS = 300

def cn(*codes):
    return "".join(chr(code) for code in codes)

ZH_UNPACK = cn(0x89E3, 0x5305)
ZH_BIND = cn(0x7ED1, 0x5B9A)
ZH_STATUS = cn(0x72B6, 0x6001)
ZH_RUN = cn(0x6267, 0x884C)
ZH_FORCE = cn(0x5F3A, 0x5236)

CMD_BIND = "g8" + ZH_UNPACK + ZH_BIND
CMD_STATUS = "g8" + ZH_UNPACK + ZH_STATUS
CMD_RUN = "g8" + ZH_UNPACK + ZH_RUN
CMD_FORCE = "g8" + ZH_UNPACK + ZH_FORCE

def _load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default

def _save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def _now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def _read_short_text(path, limit=4000):
    if not path:
        return ""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except Exception:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... truncated ..."

@register("g8_web_unpack", "Codex", "Ark ReCode Web unpack monitor", "1.0.0")
class G8WebUnpackPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.state = _load_json(
            STATE_PATH,
            {
                "g8auto_dir": str(DEFAULT_G8AUTO_DIR),
                "unpacked_dir": str(DEFAULT_UNPACKED_DIR),
                "notify_unified_msg_origin": "",
                "last_run": None,
                "last_result": None,
            },
        )
        self._run_lock = asyncio.Lock()
        self._scheduler_task = asyncio.create_task(self._scheduler_loop())

    async def terminate(self):
        task = getattr(self, "_scheduler_task", None)
        if task:
            task.cancel()

    @filter.command(CMD_BIND)
    async def bind_notify_session(self, event: AstrMessageEvent):
        self.state["notify_unified_msg_origin"] = event.unified_msg_origin
        _save_json(STATE_PATH, self.state)
        yield event.plain_result("G8 Web unpack notice target bound to this chat.")

    @filter.command(CMD_STATUS)
    async def show_status(self, event: AstrMessageEvent):
        bound = self.state.get("notify_unified_msg_origin") or "not bound"
        last = self.state.get("last_result") or {}
        lines = [
            "G8 Web unpack monitor",
            f"notice target: {bound}",
            f"g8auto: {self.state.get('g8auto_dir')}",
            f"last run: {self.state.get('last_run') or 'none'}",
        ]
        if last:
            lines.extend(
                [
                    f"last result: {last.get('kind', 'unknown')}",
                    f"catalog: {last.get('catalog_name') or last.get('catalog_url') or 'unknown'}",
                    f"tables: {last.get('table_count', 0)}",
                    f"processed bundles: {last.get('processed_bundle_count', 0)}",
                ]
            )
        yield event.plain_result("\n".join(lines))

    @filter.command(CMD_RUN)
    async def run_once(self, event: AstrMessageEvent):
        result = await self._run_pipeline(force=False, source="manual")
        yield event.plain_result(self._format_command_result(result))

    @filter.command(CMD_FORCE)
    async def run_force(self, event: AstrMessageEvent):
        result = await self._run_pipeline(force=True, source="manual-force")
        yield event.plain_result(self._format_command_result(result))

    @filter.command("g8webrescan")
    async def run_rescan(self, event: AstrMessageEvent):
        result = await self._run_pipeline(force=False, source="manual-rescan", rescan=True)
        yield event.plain_result(self._format_command_result(result))

    async def _scheduler_loop(self):
        await asyncio.sleep(10)
        while True:
            try:
                now = datetime.now()
                if self._in_run_window(now):
                    result = await self._run_pipeline(force=False, source="schedule")
                    if result["kind"] in {"new_data", "error"}:
                        await self._notify(result)
                    await asyncio.sleep(RUN_INTERVAL_SECONDS)
                else:
                    await asyncio.sleep(self._seconds_until_next_window(now))
            except asyncio.CancelledError:
                break
            except Exception:
                result = {
                    "kind": "error",
                    "time": _now_text(),
                    "errors": [traceback.format_exc()],
                }
                await self._notify(result)
                await asyncio.sleep(RUN_INTERVAL_SECONDS)

    def _in_run_window(self, now: datetime) -> bool:
        return (
            now.weekday() == RUN_WEEKDAY
            and RUN_START_HOUR <= now.hour < RUN_END_HOUR
        )

    def _seconds_until_next_window(self, now: datetime) -> int:
        target = now.replace(hour=RUN_START_HOUR, minute=0, second=0, microsecond=0)
        days = (RUN_WEEKDAY - now.weekday()) % 7
        target += timedelta(days=days)
        if target <= now:
            target += timedelta(days=7)
        return max(60, min(int((target - now).total_seconds()), 3600))

    async def _run_pipeline(self, force: bool, source: str, rescan: bool = False) -> dict:
        async with self._run_lock:
            g8auto_dir = Path(self.state.get("g8auto_dir") or DEFAULT_G8AUTO_DIR)
            if g8auto_dir.name.lower() == "g8auto":
                g8auto_dir = DEFAULT_UNPACKED_DIR
                self.state["g8auto_dir"] = str(g8auto_dir)
            monitor = g8auto_dir / "arkrecode_web_monitor.py"
            preview = g8auto_dir / "arkrecode_prepare_spine_preview.py"
            unpacked_dir = Path(self.state.get("unpacked_dir") or DEFAULT_UNPACKED_DIR)
            if not monitor.exists():
                return {
                    "kind": "error",
                    "time": _now_text(),
                    "errors": [f"Web monitor script not found: {monitor}"],
                }

            cmd = [sys.executable, str(monitor)]
            if force:
                cmd.append("--force")
            if rescan:
                cmd.append("--rescan")
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(g8auto_dir),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_b, stderr_b = await proc.communicate()
            stdout = stdout_b.decode("utf-8", errors="replace")
            stderr = stderr_b.decode("utf-8", errors="replace")

            report_path = unpacked_dir / "last_monitor_run.json"
            report = _load_json(report_path, {})
            result = self._build_result(proc.returncode, stdout, stderr, report, source)

            if result["kind"] == "new_data" and preview.exists():
                preview_result = await self._run_preview_builder(g8auto_dir, preview)
                result["preview"] = preview_result
                if preview_result.get("returncode") not in (0, None):
                    result["kind"] = "error"
                    result.setdefault("errors", []).append(
                        "Spine preview build failed: "
                        + (preview_result.get("stderr") or preview_result.get("stdout") or "unknown")
                    )

            self.state["last_run"] = _now_text()
            self.state["last_result"] = {
                "kind": result["kind"],
                "catalog_name": result.get("catalog_name"),
                "catalog_url": result.get("catalog_url"),
                "table_count": result.get("table_count", 0),
                "processed_bundle_count": result.get("processed_bundle_count", 0),
            }
            _save_json(STATE_PATH, self.state)
            return result

    async def _run_preview_builder(self, g8auto_dir: Path, preview: Path) -> dict:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(preview),
            cwd=str(g8auto_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await proc.communicate()
        return {
            "returncode": proc.returncode,
            "stdout": stdout_b.decode("utf-8", errors="replace")[-2000:],
            "stderr": stderr_b.decode("utf-8", errors="replace")[-2000:],
        }

    def _build_result(self, returncode: int, stdout: str, stderr: str, report: dict, source: str) -> dict:
        errors = list(report.get("errors") or [])
        bundle_errors = [
            f"{Path(item.get('bundle', '')).name}: {item.get('error')}"
            for item in report.get("bundles", [])
            if item.get("error")
        ]
        errors.extend(bundle_errors)
        if returncode != 0:
            errors.append(f"arkrecode_web_monitor.py exit code {returncode}")
        if stderr.strip():
            errors.append(stderr.strip()[-2000:])

        router = report.get("router") or {}
        tables = report.get("tables") or {}
        catalog_name = router.get("catalog_name")
        catalog_changed = bool(report.get("catalog_changed"))
        unchanged = "catalog hash unchanged" in (report.get("events") or [])
        update_summary_path = report.get("update_summary_path")
        update_summary_text = _read_short_text(update_summary_path)
        kind = (
            "error"
            if errors
            else (
                "new_data"
                if catalog_changed or (returncode == 0 and not unchanged and source == "manual-force")
                else "silent"
            )
        )

        return {
            "kind": kind,
            "time": report.get("time") or _now_text(),
            "source": source,
            "errors": errors,
            "catalog_changed": catalog_changed,
            "catalog_name": catalog_name,
            "catalog_url": report.get("catalog_url"),
            "path_domain": router.get("path_domain"),
            "processed_bundle_count": report.get("processed_bundle_count", 0),
            "exported_bundle_count": report.get("exported_bundle_count", 0),
            "cached_bundle_count": report.get("cached_bundle_count", 0),
            "matched_bundle_count": report.get("matched_bundle_count", 0),
            "table_count": tables.get("table_count", 0),
            "localization_chs_count": tables.get("localization_chs_count", 0),
            "image_reference_count": tables.get("image_reference_count", 0),
            "out_dir": str(Path(self.state.get("unpacked_dir") or DEFAULT_UNPACKED_DIR)),
            "update_summary_path": update_summary_path,
            "update_summary_text": update_summary_text,
            "stdout": stdout[-2000:],
        }

    async def _notify(self, result: dict):
        umo = self.state.get("notify_unified_msg_origin")
        if not umo:
            return
        text = await self._make_llm_notice(umo, result)
        if not text:
            text = self._format_notice_payload(result)
        await self.context.send_message(umo, MessageChain().message(text))

    async def _make_llm_notice(self, umo: str, result: dict) -> str:
        try:
            provider = self.context.get_using_provider(umo=umo)
            if not provider:
                return ""
            prompt = (
                "You are a social-media style notifier. Write a short Chinese notice "
                "for me based on this Ark ReCode Web unpack monitor result. "
                "For errors, say that I need to check it. For new data, say tables "
                "and Web assets were updated. Mention the update summary if present, "
                "but do not invent character names or conclusions.\n\n"
                + json.dumps(result, ensure_ascii=False, indent=2)
            )
            resp = await provider.text_chat(
                prompt=prompt,
                session_id=f"g8-web-unpack-{umo}",
                contexts=[],
                system_prompt="",
            )
            return (getattr(resp, "completion_text", "") or "").strip()
        except Exception:
            return ""

    def _format_notice_payload(self, result: dict) -> str:
        if result["kind"] == "error":
            errors = "\n".join(result.get("errors") or ["unknown error"])
            return f"G8 Web unpack failed.\ntime: {result.get('time')}\n{errors}"
        return (
            "G8 Web unpack found new data.\n"
            f"catalog: {result.get('catalog_name') or result.get('catalog_url')}\n"
            f"processed bundles: {result.get('processed_bundle_count', 0)}\n"
            f"exported/cached: {result.get('exported_bundle_count', 0)}/{result.get('cached_bundle_count', 0)}\n"
            f"tables: {result.get('table_count', 0)}\n"
            f"summary: {result.get('update_summary_path') or 'n/a'}\n"
            f"output: {result.get('out_dir')}"
            + (
                "\n\nUpdate summary:\n" + result.get("update_summary_text", "")
                if result.get("update_summary_text")
                else ""
            )
        )

    def _format_command_result(self, result: dict) -> str:
        if result["kind"] == "silent":
            return "Done: no new catalog and no errors. Scheduled runs will stay silent."
        if result["kind"] == "error":
            return "Done: errors found.\n" + "\n".join(result.get("errors") or ["unknown error"])
        return self._format_notice_payload(result)
