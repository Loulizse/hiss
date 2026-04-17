# main.py
# 插件名称: self_group_manager
# 版本: 3.14.0

import asyncio
import json
import random
import re
import shlex
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from astrbot import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import At, Image, Plain, Record
from astrbot.api.star import Context, Star, register
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)
from astrbot.core.star.filter.event_message_type import EventMessageType


# ---------- 规则定义 ----------
class ReplyRule:
    """回复规则，从 JSON 加载，支持多图片随机"""

    def __init__(self, data: dict, plugin_dir: Path):
        self.name = data.get("name", "unnamed")
        self.trigger_mode = data.get("trigger_mode", "auto")
        self.match_type = data.get("match_type", "regex")
        patterns = data.get("patterns", [])
        self.patterns = [patterns] if isinstance(patterns, str) else patterns
        self.reply_type = data.get("reply_type", "text")
        self.reply_text_raw = data.get("reply_text", None)
        self.reply_with_at = data.get("reply_with_at", False)
        self.random_reply = data.get("random_reply", False)
        self.audio_path = data.get("audio_path", None)
        self.delay_min = data.get("delay_min", None)
        self.delay_max = data.get("delay_max", None)

        self.compiled_patterns = []
        if self.match_type == "regex":
            for p in self.patterns:
                try:
                    self.compiled_patterns.append(re.compile(p, re.IGNORECASE))
                except re.error as e:
                    logger.error(f"[自助群管] 正则编译失败 {p}: {e}")

        raw_audio = data.get("audio_path", None)
        if raw_audio:
            self.audio_path = str(plugin_dir / "voice" / raw_audio)
        else:
            self.audio_path = None

        self.image_paths = []
        raw_image = data.get("image_path", None)
        raw_images = data.get("images", None)
        if raw_images and isinstance(raw_images, list):
            for img in raw_images:
                self.image_paths.append(str(plugin_dir / "picture" / img))
        elif raw_image:
            self.image_paths.append(str(plugin_dir / "picture" / raw_image))

    def matches(self, text: str) -> bool:
        if not self.patterns:
            return False
        if self.match_type == "regex":
            for pattern in self.compiled_patterns:
                if pattern.search(text):
                    return True
            return False
        else:
            return any(text == p for p in self.patterns)

    def get_reply(self, event: AstrMessageEvent) -> Optional[str]:
        if self.reply_type == "greeting":
            return self._greeting_reply(event)
        if self.reply_type == "time":
            return self._time_reply()
        if self.reply_text_raw is None:
            return None
        if isinstance(self.reply_text_raw, list):
            if self.random_reply:
                return random.choice(self.reply_text_raw)
            else:
                return "".join(self.reply_text_raw)
        return self.reply_text_raw

    def get_random_image(self) -> Optional[str]:
        if self.image_paths:
            return random.choice(self.image_paths)
        return None

    @staticmethod
    def _greeting_reply(event: AstrMessageEvent) -> str:
        msg = event.message_str
        match = re.search(r"(早上好|晚上好|上午好|晚安|午安)", msg)
        if match:
            return match.group(1) + "喵~"
        return "喵~"

    @staticmethod
    def _time_reply() -> str:
        beijing_tz = timezone(timedelta(hours=8))
        now = datetime.now(beijing_tz)
        beijing_time_str = now.strftime("%m月%d日 %H：%M")
        return f"现在是北京时间{beijing_time_str}喵"


# ---------- 指使类规则 ----------
class CommandRule:
    def __init__(self, data: dict, plugin_dir: Path):
        self.name = data.get("name", "unnamed")
        self.match_type = data.get("match_type", "exact")
        patterns = data.get("patterns", [])
        self.patterns = [patterns] if isinstance(patterns, str) else patterns
        self.reply_text_raw = data.get("reply_text", "")
        self.with_at = data.get("with_at", True)
        self.friendly = data.get("friendly", False)
        self.random_reply = data.get("random_reply", False)

        self.compiled_patterns = []
        if self.match_type == "regex":
            for p in self.patterns:
                try:
                    self.compiled_patterns.append(re.compile(p, re.IGNORECASE))
                except re.error as e:
                    logger.error(f"[自助群管] 指使规则正则编译失败 {p}: {e}")

        self.image_paths = []
        raw_image = data.get("image", None)
        raw_images = data.get("images", None)
        if raw_images and isinstance(raw_images, list):
            for img in raw_images:
                self.image_paths.append(str(plugin_dir / "picture" / img))
        elif raw_image:
            self.image_paths.append(str(plugin_dir / "picture" / raw_image))

    def matches(self, text: str) -> bool:
        if not self.patterns:
            return False
        if self.match_type == "regex":
            for pattern in self.compiled_patterns:
                if pattern.search(text):
                    return True
            return False
        else:
            return any(text == p for p in self.patterns)

    def get_reply_text(self) -> str:
        if self.reply_text_raw is None:
            return ""
        if isinstance(self.reply_text_raw, list):
            if self.random_reply:
                return random.choice(self.reply_text_raw)
            else:
                return "".join(self.reply_text_raw)
        return self.reply_text_raw

    def get_random_image(self) -> Optional[str]:
        if self.image_paths:
            return random.choice(self.image_paths)
        return None


class VoiceRule:
    def __init__(self, data: dict, plugin_dir: Path):
        self.name = data.get("name", "unnamed")
        self.trigger_mode = data.get("trigger_mode", "auto")
        patterns = data.get("patterns", [])
        if isinstance(patterns, str):
            patterns = [patterns]
        self.patterns = patterns
        self.audio_path = data.get("audio_path", None)
        if self.audio_path:
            self.audio_path = str(plugin_dir / "voice" / self.audio_path)
        # 正则预编译
        self.compiled_patterns = []
        for p in self.patterns:
            try:
                self.compiled_patterns.append(re.compile(p, re.IGNORECASE))
            except re.error as e:
                logger.error(f"[自助群管] 语音规则正则编译失败 {p}: {e}")

    def matches(self, text: str) -> bool:
        if not self.patterns:
            return False
        for pattern in self.compiled_patterns:
            if pattern.search(text):
                return True
        return False


@register(
    name="hiss",
    author="群主",
    desc="机器猫的自助群管，支持自动回复、指使类指令和语音规则，管理员可动态添加规则",
    version="3.14.1",
    repo="https://github.com/loulizse/hiss",
)
class SelfGroupManagerPlugin(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.bot_qq = "3880785834"
        self.special_qq = "706773532"
        self.config = config or {}
        # 远程控制配置
        self.remote_allowed_users = ["706773532"]  # 允许远程控制的用户
        self.remote_target_groups = ["1094494685"]  # 目标群号
        self.delay_min = self.config.get("delay_min", 1.0)
        self.delay_max = self.config.get("delay_max", 3.0)

        self.plugin_dir = Path(__file__).parent
        self.rules_file = self.plugin_dir / "rules.json"
        self.commands_file = self.plugin_dir / "commands.json"
        self.voice_rules_file = self.plugin_dir / "rules_voice.json"
        self.voice_rules: List[VoiceRule] = []
        self._load_voice_rules()
        self.rules: List[ReplyRule] = []
        self.commands: List[CommandRule] = []
        self._load_rules()
        self._load_commands()

        logger.info(
            f"[自助群管] 已加载 {len(self.rules)} 条自动回复规则，{len(self.commands)} 条指使类指令"
        )

    # ---------- 加载与重载 ----------

    def _load_from_json(
        self, file_path: Path, item_class, list_key: str, log_name: str
    ):
        """通用JSON加载方法"""
        if not file_path.exists():
            logger.info(f"[自助群管] {log_name}文件不存在: {file_path}")
            return []
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            items_data = data.get(list_key, [])
            items = [item_class(item, self.plugin_dir) for item in items_data]
            logger.info(f"[自助群管] 成功加载 {len(items)} 条{log_name}")
            return items
        except Exception as e:
            logger.error(f"[自助群管] 加载{log_name}文件失败: {e}")
            return []

    def _load_rules(self):
        self.rules = self._load_from_json(self.rules_file, ReplyRule, "rules", "规则")

    def _load_commands(self):
        self.commands = self._load_from_json(
            self.commands_file, CommandRule, "commands", "指使类指令"
        )

    def _load_voice_rules(self):
        self.voice_rules = self._load_from_json(
            self.voice_rules_file, VoiceRule, "rules", "语音规则"
        )

    async def _reload_rules(self, event: AstrMessageEvent):
        self._load_rules()
        self._load_commands()
        self._load_voice_rules()
        await asyncio.sleep(0.4)
        await self.send_delayed(
            event,
            event.plain_result(
                f"✅ 规则已重载，共 {len(self.rules)}+{len(self.voice_rules)} 条规则, {len(self.commands)} 条指令"
            ),
        )

    # ==================== 动态添加规则 ====================
    def _parse_args(self, args_str: str):
        """解析参数，返回 dict {keys: [], replies: [], image: None, voice: None}"""
        parts = shlex.split(args_str)  # 支持引号包裹的空格
        result = {"keys": [], "replies": [], "image": None, "voice": None}
        i = 0
        while i < len(parts):
            token = parts[i]
            if token in ("k", "K"):
                if i + 1 < len(parts):
                    result["keys"].append(parts[i + 1])
                    i += 2
                else:
                    i += 1
            elif token in ("r", "R"):
                if i + 1 < len(parts):
                    result["replies"].append(parts[i + 1])
                    i += 2
                else:
                    i += 1
            elif token in ("p", "P"):
                if i + 1 < len(parts):
                    result["image"] = parts[i + 1]
                    i += 2
                else:
                    i += 1
            elif token in ("v", "V"):
                if i + 1 < len(parts):
                    result["voice"] = (
                        parts[i + 1] + ".mp3"
                        if not parts[i + 1].endswith(".mp3")
                        else parts[i + 1]
                    )
                    i += 2
                else:
                    i += 1
            else:
                i += 1
        return result

    def _save_rule_to_json(self, rule_type: str, rule_data: dict):
        """保存规则到对应的 JSON 文件"""
        file_map = {
            "auto": self.rules_file,
            "at": self.rules_file,
            "command": self.commands_file,
            "voice_auto": self.voice_rules_file,
            "voice_at": self.voice_rules_file,
        }
        file_path = file_map.get(rule_type)
        if not file_path:
            return False
        # 读取现有数据
        if file_path.exists():
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = (
                {"rules": []}
                if "voice" in rule_type
                else {"rules": []} if rule_type in ("auto", "at") else {"commands": []}
            )
        # 确定列表键名
        if "voice" in rule_type:
            list_key = "rules"
        elif rule_type in ("auto", "at"):
            list_key = "rules"
        else:
            list_key = "commands"
        data[list_key].append(rule_data)
        # 写入
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True

    @filter.command("a")
    async def cmd_add_auto_rule(self, event: AstrMessageEvent):
        """添加自动触发规则（无需@）"""
        if not (event.is_admin or event.is_master):
            await self.send_delayed(event, event.plain_result("权限不足"))
            return
        args = event.message_str.split(maxsplit=1)
        if len(args) < 2:
            await self.send_delayed(
                event,
                event.plain_result("❌ 用法：/a k关键词 r回复 [p图片]  (可多个k/r)"),
            )
            return
        parsed = self._parse_args(args[1])
        if not parsed["keys"] or not parsed["replies"]:
            await self.send_delayed(
                event, event.plain_result("❌ 至少需要一个关键词(k)和一个回复(r)")
            )
            return
        rule = {
            "name": f"auto_{len(self.rules)+1}",
            "trigger_mode": "auto",
            "match_type": "regex",
            "patterns": parsed["keys"],
            "reply_type": "text",
            "reply_text": (
                parsed["replies"]
                if len(parsed["replies"]) > 1
                else parsed["replies"][0]
            ),
            "random_reply": len(parsed["replies"]) > 1,
            "reply_with_at": False,
            "image_path": parsed["image"] if parsed["image"] else None,
        }
        self._save_rule_to_json("auto", rule)
        await self._reload_rules(event)

    @filter.command("at")
    async def cmd_add_at_rule(self, event: AstrMessageEvent):
        """添加需要@机器人的规则"""
        if not (event.is_admin or event.is_master):
            await self.send_delayed(event, event.plain_result("权限不足"))
            return
        args = event.message_str.split(maxsplit=1)
        if len(args) < 2:
            await self.send_delayed(
                event, event.plain_result("❌ 用法：/at k关键词 r回复 [p图片]")
            )
            return
        parsed = self._parse_args(args[1])
        if not parsed["keys"] or not parsed["replies"]:
            await self.send_delayed(
                event, event.plain_result("❌ 至少需要一个关键词(k)和一个回复(r)")
            )
            return
        rule = {
            "name": f"at_{len(self.rules)+1}",
            "trigger_mode": "at",
            "match_type": "regex",
            "patterns": parsed["keys"],
            "reply_type": "text",
            "reply_text": (
                parsed["replies"]
                if len(parsed["replies"]) > 1
                else parsed["replies"][0]
            ),
            "random_reply": len(parsed["replies"]) > 1,
            "reply_with_at": False,
            "image_path": parsed["image"] if parsed["image"] else None,
        }
        self._save_rule_to_json("at", rule)
        await self._reload_rules(event)

    @filter.command("z")
    async def cmd_add_friendly_command(self, event: AstrMessageEvent):
        """添加友好指使指令"""
        if not (event.is_admin or event.is_master):
            await self.send_delayed(event, event.plain_result("权限不足"))
            return
        args = event.message_str.split(maxsplit=1)
        if len(args) < 2:
            await self.send_delayed(
                event, event.plain_result("❌ 用法：/z k关键词 r回复 [p图片]")
            )
            return
        parsed = self._parse_args(args[1])
        if not parsed["keys"] or not parsed["replies"]:
            await self.send_delayed(
                event, event.plain_result("❌ 至少需要一个关键词(k)和一个回复(r)")
            )
            return
        cmd_data = {
            "name": parsed["keys"][0],
            "patterns": parsed["keys"],
            "match_type": "regex",
            "reply_text": (
                parsed["replies"]
                if len(parsed["replies"]) > 1
                else parsed["replies"][0]
            ),
            "random_reply": len(parsed["replies"]) > 1,
            "with_at": True,
            "friendly": True,
            "image": parsed["image"] if parsed["image"] else None,
        }
        self._save_rule_to_json("command", cmd_data)
        await self._reload_rules(event)

    @filter.command("zf")
    async def cmd_add_unfriendly_command(self, event: AstrMessageEvent):
        """添加非友好指使指令"""
        if not (event.is_admin or event.is_master):
            await self.send_delayed(event, event.plain_result("权限不足"))
            return
        args = event.message_str.split(maxsplit=1)
        if len(args) < 2:
            await self.send_delayed(
                event, event.plain_result("❌ 用法：/zf k关键词 r回复 [p图片]")
            )
            return
        parsed = self._parse_args(args[1])
        if not parsed["keys"] or not parsed["replies"]:
            await self.send_delayed(
                event, event.plain_result("❌ 至少需要一个关键词(k)和一个回复(r)")
            )
            return
        cmd_data = {
            "name": parsed["keys"][0],
            "patterns": parsed["keys"],
            "match_type": "regex",
            "reply_text": (
                parsed["replies"]
                if len(parsed["replies"]) > 1
                else parsed["replies"][0]
            ),
            "random_reply": len(parsed["replies"]) > 1,
            "with_at": True,
            "friendly": False,
            "image": parsed["image"] if parsed["image"] else None,
        }
        self._save_rule_to_json("command", cmd_data)
        await self._reload_rules(event)

    @filter.command("v")
    async def cmd_add_voice_auto(self, event: AstrMessageEvent):
        """添加自动语音规则（无需@）"""
        if not (event.is_admin or event.is_master):
            await self.send_delayed(event, event.plain_result("权限不足"))
            return
        args = event.message_str.split(maxsplit=1)
        if len(args) < 2:
            await self.send_delayed(
                event, event.plain_result("❌ 用法：/v k关键词 v语音文件名(不带.mp3)")
            )
            return
        parsed = self._parse_args(args[1])
        if not parsed["keys"] or not parsed["voice"]:
            await self.send_delayed(
                event, event.plain_result("❌ 需要关键词(k)和语音文件(v)")
            )
            return
        rule = {
            "name": f"voice_auto_{len(self.voice_rules)+1}",
            "trigger_mode": "auto",
            "patterns": parsed["keys"],
            "audio_path": parsed["voice"],
        }
        self._save_rule_to_json("voice_auto", rule)
        await self._reload_rules(event)

    @filter.command("hl")
    async def cmd_list_rules(self, event: AstrMessageEvent):
        """罗列所有已加载的规则"""
        if not (event.is_admin or event.is_master):
            await self.send_delayed(event, event.plain_result("权限不足"))
            return

        lines = []
        lines.append("📋 **当前规则列表**\n")

        # 1. 文本回复规则（rules.json）
        if self.rules:
            lines.append("**📝 文本回复规则**")
            for idx, rule in enumerate(self.rules, 1):
                # 关键词
                keywords = ", ".join(rule.patterns[:3])
                if len(rule.patterns) > 3:
                    keywords += f" 等{len(rule.patterns)}个"
                # 回复内容
                if isinstance(rule.reply_text_raw, list):
                    reply_preview = ", ".join(rule.reply_text_raw[:2])
                    if len(rule.reply_text_raw) > 2:
                        reply_preview += f" 等{len(rule.reply_text_raw)}个"
                else:
                    reply_preview = rule.reply_text_raw if rule.reply_text_raw else "无"
                # 触发模式描述
                if rule.trigger_mode == "auto":
                    mode_desc = "自动检测"
                    at_desc = "at回复" if rule.reply_with_at else "回复"
                else:  # at
                    mode_desc = "at检测"
                    at_desc = "at回复" if rule.reply_with_at else "不at回复"
                lines.append(
                    f"{idx}. {mode_desc}关键词：{keywords}   {at_desc}：{reply_preview}"
                )
            lines.append("")
        else:
            lines.append("📝 文本回复规则：无\n")

        # 2. 指使指令（commands.json）
        if self.commands:
            lines.append("**👆 指使指令**")
            for idx, cmd in enumerate(self.commands, 1):
                keywords = ", ".join(cmd.patterns[:3])
                if len(cmd.patterns) > 3:
                    keywords += f" 等{len(cmd.patterns)}个"
                friendly = "友好" if cmd.friendly else "非友好"
                lines.append(f"{idx}. {keywords} ({friendly})")
            lines.append("")
        else:
            lines.append("👆 指使指令：无\n")

        # 3. 语音规则（rules_voice.json）
        if self.voice_rules:
            lines.append("**🎵 语音回复规则**")
            for idx, rule in enumerate(self.voice_rules, 1):
                keywords = ", ".join(rule.patterns[:3])
                if len(rule.patterns) > 3:
                    keywords += f" 等{len(rule.patterns)}个"
                mode_desc = "自动检测" if rule.trigger_mode == "auto" else "at检测"
                audio_name = Path(rule.audio_path).stem if rule.audio_path else "未知"
                lines.append(
                    f"{idx}. {mode_desc}关键词：{keywords}  播放：{audio_name}"
                )
            lines.append("")
        else:
            lines.append("🎵 语音回复规则：无\n")

        result = "\n".join(lines)
        # 如果内容过长，分段发送
        if len(result) > 1500:
            for i in range(0, len(result), 1500):
                await self.send_delayed(event, event.plain_result(result[i : i + 1500]))
        else:
            await self.send_delayed(event, event.plain_result(result))

    @filter.command("vat")
    async def cmd_add_voice_at(self, event: AstrMessageEvent):
        """添加需要@机器人的语音规则"""
        if not (event.is_admin or event.is_master):
            await self.send_delayed(event, event.plain_result("权限不足"))
            return
        args = event.message_str.split(maxsplit=1)
        if len(args) < 2:
            await self.send_delayed(
                event, event.plain_result("❌ 用法：/vat k关键词 v语音文件名")
            )
            return
        parsed = self._parse_args(args[1])
        if not parsed["keys"] or not parsed["voice"]:
            await self.send_delayed(
                event, event.plain_result("❌ 需要关键词(k)和语音文件(v)")
            )
            return
        rule = {
            "name": f"voice_at_{len(self.voice_rules)+1}",
            "trigger_mode": "at",
            "patterns": parsed["keys"],
            "audio_path": parsed["voice"],
        }
        self._save_rule_to_json("voice_at", rule)
        await self._reload_rules(event)

    @filter.command("hh")
    async def cmd_help_add(self, event: AstrMessageEvent):
        """显示添加规则帮助"""
        help_text = """ 
    **添加规则帮助**
    /a  添加自动触发规则（无需@）
    /at 添加@触发规则
    /z  添加友好指使指令
    /zf 添加非友好指使指令
    /v  添加自动语音规则
    /vat 添加@触发语音规则

    **参数格式（无序）**：
    k关键词（可多个） r回复文本（可多个，随机） p图片名（可选） v语音文件名（不带.mp3）

    **示例**：
    /a k你好 r你好呀 phello.jpg
    /at k你好 k问好 r你好呀 r你好喵
    /z k摸摸 r摸摸头 ptouch.jpg
    /zf k咬 r咬你！ r咬咬咬 pbite.jpg
    /v k原色 vyuanse
    /vat k原色 vyuanse
    """
        await self.send_delayed(event, event.plain_result(help_text))

    async def send_delayed(self, event, message_chain, delay_min=None, delay_max=None):
        delay_min = delay_min or self.delay_min
        delay_max = delay_max or self.delay_max
        delay = random.uniform(delay_min, delay_max)
        await asyncio.sleep(delay)
        await self.context.send_message(event.unified_msg_origin, message_chain)

    def build_reply_chain(
        self,
        event,
        text=None,
        with_at=False,
        target_qq=None,
        audio_path=None,
        image_path=None,
        image_paths=None,
    ):
        chain = []
        if with_at:
            if target_qq:
                chain.append(At(qq=target_qq))
            else:
                chain.append(At(qq=event.get_sender_id()))
        if text:
            prefix = " " if with_at else ""
            chain.append(Plain(f"{prefix}{text}"))
        final_image = None
        if image_path:
            final_image = image_path
        elif image_paths and isinstance(image_paths, list) and len(image_paths) > 0:
            final_image = random.choice(image_paths)
        if final_image:
            try:
                chain.append(Image.fromFileSystem(final_image))
            except Exception as e:
                logger.error(f"[自助群管] 加载图片失败 {final_image}: {e}")
        if audio_path:
            try:
                chain.append(Record.fromFileSystem(audio_path))
            except Exception as e:
                logger.error(f"[自助群管] 加载音频失败 {audio_path}: {e}")
        return event.chain_result(chain)

    def _get_first_at_target(
        self, event: AstrMessageEvent, include_bot: bool = False
    ) -> Optional[At]:
        message_obj = event.message_obj
        if not hasattr(message_obj, "message"):
            return None
        for comp in message_obj.message:
            if isinstance(comp, At):
                qq = str(comp.qq)
                if include_bot:
                    if qq != self.special_qq:
                        return comp
                else:
                    if qq != self.bot_qq and qq != self.special_qq:
                        return comp
        return None

    def _is_at_special(self, event: AstrMessageEvent) -> bool:
        message_obj = event.message_obj
        if not hasattr(message_obj, "message"):
            return False
        for comp in message_obj.message:
            if isinstance(comp, At) and str(comp.qq) == self.special_qq:
                return True
        return False

    def _extract_command_text(self, event: AstrMessageEvent) -> str:
        raw_str = event.message_str
        pattern = rf"\[At:{self.bot_qq}\](.*?)$"
        match = re.search(pattern, raw_str, re.DOTALL)
        if match:
            command = match.group(1).strip()
            command = re.sub(r"\[引用消息\(.*?\)\]", "", command).strip()
            return command
        pure_text = ""
        message_obj = event.message_obj
        if hasattr(message_obj, "message"):
            for comp in message_obj.message:
                if not isinstance(comp, At) and hasattr(comp, "text"):
                    pure_text += comp.text
        return pure_text.strip()

    # ---------- 命令 ----------
    @filter.command("rr")
    async def cmd_reload_rules(self, event: AstrMessageEvent):
        if not (event.is_admin or event.is_master):
            await self.send_delayed(event, event.plain_result("权限不足，仅管理员可用"))
            return
        await self._reload_rules(event)

    async def _protect_special_user(self, event: AstrMessageEvent, msg: str) -> bool:
        sender = event.get_sender_id()
        if sender == self.special_qq:
            return False

        # 情况1：直接 @特殊用户 并说“哈！”
        if self._is_at_special(event) and re.search(r"哈[！!]?", msg):
            hiss_path = self.plugin_dir / "picture" / "hiss.jpg"
            chain = self.build_reply_chain(
                event,
                text="不准哈我的主人，哈！",
                with_at=True,
                image_path=str(hiss_path) if hiss_path.exists() else None,
            )
            await self.send_delayed(event, chain)
            return True

        # 情况2：用户 @机器人 并指使机器人针对特殊用户
        if not event.is_at_or_wake_command:
            return False

        pure_text = self._extract_command_text(event)
        target_at = self._get_first_at_target(event, include_bot=False)
        if target_at and str(target_at.qq) == self.special_qq:
            for cmd in self.commands:
                if cmd.matches(pure_text):
                    if cmd.friendly:
                        logger.debug(
                            f"[自助群管] 友好指令 {cmd.name} 允许对特殊用户执行"
                        )
                        return False
                    else:
                        hiss_path = self.plugin_dir / "picture" / "hiss.jpg"
                        chain = self.build_reply_chain(
                            event,
                            text=f"不准{cmd.name}我的主人，哈！",
                            with_at=True,
                            image_path=str(hiss_path) if hiss_path.exists() else None,
                        )
                        await self.send_delayed(event, chain)
                        return True
            return False
        return False

    # ---------- 否定词检测（针对自动规则中的精确匹配）----------
    async def _handle_negation(self, event: AstrMessageEvent, msg: str) -> bool:
        """
        检测消息中是否包含“不+关键词”模式（仅针对 auto 规则中 match_type='exact' 的关键词）。
        如果匹配，回复“居然说我不{关键词}，哈！” + hiss.jpg，返回 True。
        """
        for rule in self.rules:
            if rule.trigger_mode != "auto":
                continue
            if rule.match_type != "exact":
                continue
            for pattern in rule.patterns:
                # 检查消息中是否有“不”+pattern（忽略大小写）
                neg_pattern = re.compile(rf"不{re.escape(pattern)}", re.IGNORECASE)
                if neg_pattern.search(msg):
                    hiss_path = self.plugin_dir / "picture" / "hiss.jpg"
                    chain = self.build_reply_chain(
                        event,
                        text=f"不{pattern}？哈！",
                        with_at=True,
                        image_path=str(hiss_path) if hiss_path.exists() else None,
                    )
                    await self.send_delayed(event, chain)
                    return True
        return False

    # ---------- 处理指使指令中目标为机器人的情况 ----------

    async def _handle_command_to_bot(
        self, event: AstrMessageEvent, cmd: CommandRule, pure_text: str
    ) -> bool:
        """
        处理指使指令目标为机器人自身的情况。
        仅当消息中 @ 了机器人且没有 @ 任何其他普通用户时触发。
        对于友好指令：放行（让机器人正常回应）；
        对于非友好指令：拦截并回复“不准{cmd.name}我！哈！”。
        """
        message_obj = event.message_obj
        if not hasattr(message_obj, "message"):
            return False

        has_at_bot = False
        has_at_other = False
        for comp in message_obj.message:
            if isinstance(comp, At):
                qq = str(comp.qq)
                if qq == self.bot_qq:
                    has_at_bot = True
                elif qq != self.special_qq:
                    has_at_other = True

        if has_at_bot and not has_at_other:
            if not cmd.friendly:
                hiss_path = self.plugin_dir / "picture" / "hiss.jpg"
                chain = self.build_reply_chain(
                    event,
                    text=f"不准{cmd.name}我和主人！哈！",
                    with_at=True,
                    image_path=str(hiss_path) if hiss_path.exists() else None,
                )
                await self.send_delayed(event, chain)
                return True
            else:
                # 友好指令，放行，让机器人正常执行回复（如摸摸头）
                return False
        return False

    @filter.event_message_type(EventMessageType.PRIVATE_MESSAGE)
    async def on_remote_broadcast(self, event: AstrMessageEvent):
        """私聊远程控制：广播 / 直接执行指使指令到指定群"""
        # 仅允许特定用户
        if event.get_sender_id() != "706773532":
            return
        msg = event.message_str.strip()
        # 模式1：广播消息（以 //s 或 /s 开头）
        if msg.startswith("s"):
            # 提取广播内容
            if msg.startswith("//s"):
                content = msg[3:].strip()
            else:
                content = msg[2:].strip()
            if not content:
                await self.send_delayed(
                    event, event.plain_result("❌ 广播内容不能为空")
                )
                return
            target_group = self.remote_target_groups[0]
            if not isinstance(event, AiocqhttpMessageEvent):
                await self.send_delayed(
                    event, event.plain_result("❌ 仅支持 aiocqhttp")
                )
                return
            try:
                await event.bot.api.call_action(
                    "send_group_msg",
                    group_id=int(target_group),
                    message=[{"type": "text", "data": {"text": content}}],
                )
            except Exception as e:
                logger.error(f"广播失败: {e}")
                await self.send_delayed(event, event.plain_result(f"❌ 广播失败: {e}"))
            return
        # 模式2：指使指令（以“去群里”或“在群里”开头）
        if not (msg.startswith("去群里") or msg.startswith("在群里")):
            logger.info("[远程控制] 不匹配任何模式，忽略")
            return
        # 提取指令部分（去掉“去群里”或“在群里”）
        if msg.startswith("去群里"):
            cmd_part = msg[3:].strip()
        else:
            cmd_part = msg[3:].strip()
        if not cmd_part:
            await self.send_delayed(
                event, event.plain_result("❌ 请提供指使指令，例如：去群里 哈 @123456")
            )
            return
        # 解析 @ 目标
        at_match = re.search(r"@(\d+)", cmd_part)
        target_qq = None
        verb_part = cmd_part
        if at_match:
            target_qq = at_match.group(1)
            verb_part = re.sub(r"@\d+", "", cmd_part).strip()
        # 动词（指使指令关键词）
        verb = verb_part.strip()
        if not verb:
            verb = "哈！"
        # 目标群
        target_group = self.remote_target_groups[0]
        # 特殊处理：动词为“哈”或“哈！”（不在 commands.json 中）
        if verb in ["哈", "哈!", "哈！"]:
            # 直接回复：@目标用户 哈！ + hiss.jpg
            hiss_path = self.plugin_dir / "picture" / "hiss.jpg"
            message_segments = []
            if target_qq:
                message_segments.append({"type": "at", "data": {"qq": int(target_qq)}})
                message_segments.append({"type": "text", "data": {"text": " 哈！"}})
            else:
                # 没有目标时，@发送者自己
                sender = event.get_sender_id()
                message_segments.append({"type": "at", "data": {"qq": int(sender)}})
                message_segments.append({"type": "text", "data": {"text": " 哈！"}})
            # 添加图片
            if hiss_path.exists():
                message_segments.append(
                    {"type": "image", "data": {"file": str(hiss_path)}}
                )

            if not isinstance(event, AiocqhttpMessageEvent):
                await self.send_delayed(
                    event, event.plain_result("❌ 仅支持 aiocqhttp")
                )
                return

            try:
                await event.bot.api.call_action(
                    "send_group_msg",
                    group_id=int(target_group),
                    message=message_segments,
                )
            except Exception as e:
                logger.error(f"发送失败: {e}")
                await self.send_delayed(event, event.plain_result(f"❌ 发送失败: {e}"))
            return

        # 其他动词：查找 commands.json 中的指使指令
        matched_cmd = None
        for cmd in self.commands:
            if cmd.matches(verb):
                matched_cmd = cmd
                break

        if not matched_cmd:
            await self.send_delayed(
                event, event.plain_result(f"❌ 未找到匹配的指使指令：{verb}")
            )
            return

        # 构建回复消息
        reply_text = matched_cmd.get_reply_text()
        image_path = matched_cmd.get_random_image()

        message_segments = []
        if target_qq:
            message_segments.append({"type": "at", "data": {"qq": int(target_qq)}})
            if reply_text:
                message_segments.append(
                    {"type": "text", "data": {"text": f" {reply_text}"}}
                )
        else:
            sender = event.get_sender_id()
            message_segments.append({"type": "at", "data": {"qq": int(sender)}})
            if reply_text:
                message_segments.append(
                    {"type": "text", "data": {"text": f" {reply_text}"}}
                )

        if image_path:
            try:
                message_segments.append({"type": "image", "data": {"file": image_path}})
            except Exception as e:
                logger.error(f"添加图片失败: {e}")

        if not isinstance(event, AiocqhttpMessageEvent):
            await self.send_delayed(event, event.plain_result("❌ 仅支持 aiocqhttp"))
            return

        try:
            await event.bot.api.call_action(
                "send_group_msg", group_id=int(target_group), message=message_segments
            )
        except Exception as e:
            logger.error(f"发送指使指令失败: {e}")
            await self.send_delayed(event, event.plain_result(f"❌ 发送失败: {e}"))

    # ---------- 消息处理 ----------
    @filter.event_message_type(EventMessageType.GROUP_MESSAGE)
    async def on_group_message(self, event: AstrMessageEvent):
        if event.is_private_chat():
            return
        msg = event.message_str.strip()
        # 特殊用户自身行为（保持不变）
        if event.get_sender_id() == self.special_qq:
            if "哈！" in msg:
                ats = [
                    comp for comp in event.message_obj.message if isinstance(comp, At)
                ]
                is_at_bot = any(str(comp.qq) == self.bot_qq for comp in ats)
                at_others = [comp for comp in ats if str(comp.qq) != self.bot_qq]

                if is_at_bot:
                    image_path = self.plugin_dir / "picture" / "cc.jpg"
                    if image_path.exists():
                        chain = event.chain_result(
                            [Image.fromFileSystem(str(image_path))]
                        )
                        await self.send_delayed(event, chain)
                    return
                elif at_others:
                    hiss_image_path = self.plugin_dir / "picture" / "hiss.jpg"
                    for target_at in at_others:
                        target_qq = str(target_at.qq)
                        chain = event.chain_result([])
                        chain.chain.append(At(qq=target_qq))
                        chain.chain.append(Plain(" 哈！"))
                        if hiss_image_path.exists():
                            chain.chain.append(
                                Image.fromFileSystem(str(hiss_image_path))
                            )
                        await self.send_delayed(event, chain)
                    return
                else:
                    return

        # ----- 新增：否定词检测（优先级最高，在保护规则之前）-----
        if await self._handle_negation(event, msg):
            return

        # ----- 保护特殊用户（放在自动规则之前，避免自动规则重复回复）-----
        if await self._protect_special_user(event, msg):
            return

        for rule in self.voice_rules:
            if rule.trigger_mode != "auto":
                continue
            if rule.matches(msg):
                chain = self.build_reply_chain(
                    event,
                    audio_path=rule.audio_path,
                )
                await self.send_delayed(event, chain)
                return
        # 1. 自动触发规则（但若消息已@机器人，则跳过，让后续指使指令处理）
        if not event.is_at_or_wake_command:
            for rule in self.rules:
                if rule.trigger_mode != "auto":
                    continue
                if rule.matches(msg):
                    reply_text = rule.get_reply(event)
                    chain = self.build_reply_chain(
                        event,
                        text=reply_text,
                        with_at=rule.reply_with_at,
                        audio_path=rule.audio_path,
                        image_paths=rule.image_paths,
                    )
                    await self.send_delayed(
                        event, chain, rule.delay_min, rule.delay_max
                    )
                    return

        # 必须 @ 机器人才继续
        if not event.is_at_or_wake_command:
            return

        pure_text = self._extract_command_text(event)
        logger.debug(f"[自助群管] 提取的指令: {pure_text}")
        # 语音规则检测（at模式）
        for rule in self.voice_rules:
            if rule.trigger_mode != "at":
                continue
            if rule.matches(pure_text):
                chain = self.build_reply_chain(
                    event,
                    audio_path=rule.audio_path,
                )
                await self.send_delayed(event, chain)
                return
        # 2. 特殊指令：哈！
        if pure_text in ["哈", "哈!", "哈！"]:
            target_at = self._get_first_at_target(event, include_bot=False)
            if target_at:
                chain = event.chain_result([target_at, Plain(" 哈！")])
            else:
                chain = self.build_reply_chain(event, text="哈！", with_at=True)
            await self.send_delayed(event, chain)
            return

        # 3. 复读
        if pure_text.endswith("复读"):
            replied_text = pure_text[:-2].strip()
            if replied_text:
                await self.send_delayed(event, event.plain_result(replied_text))
            else:
                await self.send_delayed(
                    event, event.plain_result("请引用一条消息后再复读～")
                )
            return

        # 4. 指使类规则
        for cmd in self.commands:
            if cmd.matches(pure_text):
                if await self._handle_command_to_bot(event, cmd, pure_text):
                    return
                target_at = self._get_first_at_target(event, include_bot=False)
                reply_text = cmd.get_reply_text()
                if target_at:
                    chain = self.build_reply_chain(
                        event,
                        text=reply_text,
                        with_at=cmd.with_at,
                        target_qq=str(target_at.qq),
                        image_paths=cmd.image_paths,
                    )
                else:
                    chain = self.build_reply_chain(
                        event,
                        text=reply_text,
                        with_at=cmd.with_at,
                        image_paths=cmd.image_paths,
                    )
                await self.send_delayed(event, chain)
                return

        # 5. 原有的 at 规则
        for rule in self.rules:
            if rule.trigger_mode != "at":
                continue
            if rule.matches(pure_text):
                reply_text = rule.get_reply(event)
                chain = self.build_reply_chain(
                    event,
                    text=reply_text,
                    with_at=rule.reply_with_at,
                    audio_path=rule.audio_path,
                    image_paths=rule.image_paths,
                )
                await self.send_delayed(event, chain, rule.delay_min, rule.delay_max)
                return
