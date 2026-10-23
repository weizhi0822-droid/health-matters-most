# -*- coding: utf-8 -*-
"""适配器：把各种 AI 框架的会话记录，统一成 Rec(ts, role, text, platform)。"""
from .base import Rec, Adapter  # noqa
from .openclaw import OpenClawAdapter  # noqa
from .openclaw_sqlite import OpenClawSqliteAdapter  # noqa
from .claude_code import ClaudeCodeAdapter  # noqa
from .codex import CodexAdapter  # noqa
from .gemini_cli import GeminiCliAdapter  # noqa
from .cursor import CursorAdapter  # noqa
from .generic_jsonl import GenericAdapter  # noqa
from .discover import discover, collect, known_adapters, ALL_PLATFORMS  # noqa
