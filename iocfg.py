# -*- coding: utf-8 -*-
"""控制台输出安全层：所有入口脚本统一调用 ``setup_stdio()``。

解决的问题（P0-2）：Windows 中文/英文控制台的默认代码页是 cp936/cp1252，
脚本一旦 print 中文或 ℹ/✓/✗ 这类字符就会 UnicodeEncodeError 直接崩。
「装完先跑 --doctor」是用户的第一步，第一步就崩是不能接受的。

用法：每个 __main__ 入口的第一行调用 ``setup_stdio()``，只调一次。
"""
import sys


def setup_stdio():
    """把 stdout/stderr 切到 UTF-8 且 errors=replace；不支持的流静默跳过。"""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            # 某些嵌入环境（IDLE、pytest capture）不允许 reconfigure，
            # 那就保持原样——下面的 safe_print 兜底。
            pass


def safe_print(s, file=None):
    """打印一段文本，绝不抛 UnicodeEncodeError。"""
    file = file if file is not None else sys.stdout
    try:
        print(s, file=file)
    except UnicodeEncodeError:
        try:
            enc = getattr(file, "encoding", None) or "utf-8"
            print(str(s).encode(enc, "replace").decode(enc, "replace"), file=file)
        except Exception:
            try:
                print(str(s).encode("ascii", "replace").decode("ascii"), file=file)
            except Exception:
                pass
    except Exception:
        pass
