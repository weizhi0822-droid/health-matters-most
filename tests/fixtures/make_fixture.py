# -*- coding: utf-8 -*-
"""Write tests/fixtures/chat.jsonl — synthetic fixture for end-to-end verification."""
import io, json, os

LINES = [
    {"role": "user", "content": "今天好累啊，改不动了，先这样吧", "timestamp": "2026-11-17T09:15:00+08:00"},
    {"role": "assistant", "content": "好的，我来帮你", "timestamp": "2026-11-17T09:15:30+08:00"},
    {"role": "user", "content": "帮我看看这段代码为什么报错，快点快点", "timestamp": "2026-11-17T23:40:00+08:00"},
    {"role": "assistant", "content": "是变量作用域问题", "timestamp": "2026-11-17T23:41:00+08:00"},
    {"role": "user", "content": "算了，明天再说，先睡觉", "timestamp": "2026-11-18T01:10:00+08:00"},
    {"role": "assistant", "content": "晚安", "timestamp": "2026-11-18T01:10:20+08:00"},
    {"role": "user", "content": "继续昨天的问题，帮我修一下", "timestamp": "2026-11-18T10:00:00+08:00"},
    {"role": "assistant", "content": "修好了", "timestamp": "2026-11-18T10:05:00+08:00"},
]

here = os.path.dirname(os.path.abspath(__file__))
out = os.path.join(here, "chat.jsonl")
with io.open(out, "w", encoding="utf-8") as f:
    for o in LINES:
        f.write(json.dumps(o, ensure_ascii=False) + "\n")
print("wrote", out, os.path.getsize(out))
