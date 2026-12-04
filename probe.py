# -*- coding: utf-8 -*-
"""机器探测：自己弄明白「这台机器上的 AI 对话数据在哪」。

设计前提：**探测只查路径存在性与约定布局，不读会话正文。** v3.0 起
默认加一层**目录名级**的有界深扫（``deep_scan_roots``）：只看目录名
找 OpenClaw 状态根，不读任何文件内容、不进 symlink/junction、有深度/
时间/条目上限，``--no-deep-scan`` / ``HEALTH_NO_DEEP_SCAN`` 可关。

老版本的失败模式是：默认只看 ``~/.openclaw``，一旦实例把状态目录
设到了别处（``OPENCLAW_HOME=C:\\recover``、junction 到外接盘、
staging 副本之类），它就安静地读到 0 条，然后输出一份空报告——
看起来「跑成功了」，实际什么都没有。但反过来做全盘反查更糟：
把 ``C:\\`` 整块盘的文件都翻一遍又慢又越权。所以折中成目录名级
深扫：``os.scandir`` 枚举目录名，只在命中 ``agents/<name>/sessions``
或 ``agents/<name>/agent/openclaw-agent.sqlite`` 时才认定一个根。

本模块的策略收口为：

1. 从环境变量拿线索（``OPENCLAW_HOME`` / ``OPENCLAW_STATE_DIR`` / ``OPENCLAW_CONFIG_PATH``）
2. 从常见已知位置查（``~/.openclaw``、``~``、``$HEALTH_PROBE_ROOTS`` 里
   显式命名的根）
3. 对显式命名的根做**有界**反查（深度、条目数、跳过 symlink/junction），
   找 ``agents/<name>/agent/openclaw-agent.sqlite`` 或
   ``agents/<name>/sessions/*.jsonl``，并把实际覆盖范围写进报告
4. 默认做目录名级深扫（``deep_scan_roots``，仅枚举目录名，junction 别名
   按 realpath 去重，~10s 预算）
5. 对每个候选真的连一次库、数一次行，把「有文件」和「有数据」分开报

其他框架（Claude Code / Codex / Gemini CLI / Cursor）按各自的约定路径探测。

对外只暴露三件事：``scan()`` 出清单、``roots()`` 出候选根、
``describe()`` 出人能读的诊断文本。
"""
import datetime as dt
import glob
import json
import os
import sqlite3
import sys

CN = dt.timezone(dt.timedelta(hours=8))

# 正文表：只有它存在且非空，SQLite 后端才算「真的有数据」
TRANSCRIPT_TABLE = "session_transcript_fts"
# 新版 schema：fts 为空时正文在 transcript_events 事件表里
TRANSCRIPT_TABLE_ALT = "transcript_events"

# 各框架在「home」下的约定位置（相对路径）
FRAMEWORK_HINTS = {
    "openclaw": [os.path.join("agents", "{agent}", "sessions"),
                 os.path.join("agents", "{agent}", "agent")],
    "claude-code": [".claude/projects"],
    "codex": [".codex"],
    "gemini-cli": [".gemini"],
    "cursor": [".cursor"],
    "zcode": [".zcode/cli/db"],
    "deepseek": [".dsh/sessions"],
    "workbuddy": [".workbuddy/projects"],
    "codebuddy": [".codebuddy/projects"],
    "qoder": [".qoder/projects"],
}

# 反查显式命名根时，最多往下看几层、每层最多枚举多少条目。
# 只作用于用户显式给的根（``--home`` / ``HEALTH_PROBE_ROOTS``），
# 不再对盘符根/系统目录做广域扫描。
_MAX_DEPTH = 3
_MAX_LIST_PER_DIR = 2000   # 单目录枚举条目上限，防超大目录卡死
_SKIP_LINKS = True          # 跳过 symlink/junction，避免回环与越权


# ---------------------------------------------------------------- 候选根
def _norm(p):
    if not p:
        return None
    try:
        p = os.path.abspath(os.path.expanduser(str(p)))
    except Exception:
        return None
    return p if os.path.isdir(p) else None


def _env_roots():
    """环境变量直接给出的线索，优先级最高。"""
    out = []
    for key in ("OPENCLAW_HOME", "OPENCLAW_STATE_DIR"):
        out.append(os.environ.get(key))
    cfg = os.environ.get("OPENCLAW_CONFIG_PATH")
    if cfg:
        out.append(os.path.dirname(os.path.expanduser(cfg)))
    return [x for x in out if x]


def _common_roots():
    """常见的落点。不加机器专属路径，靠后面的磁盘反查兜底。"""
    home = os.path.expanduser("~")
    out = [os.path.join(home, ".openclaw"), home]
    # 服务类部署常见位置
    for p in ("/root/.openclaw", "/opt", "/srv", "/var/lib", "/data",
              "/app", "/workspace"):
        out.append(p)
    return out


def _scan_bases(explicit_roots=None):
    """磁盘反查的起点：只扫**显式命名**的根，不默认扫盘符/系统目录。

    ``explicit_roots`` 为用户显式给的目录列表（``--home`` /
    ``HEALTH_PROBE_ROOTS`` 环境变量）。``None``/空 → 只退回 ``~`` 本身
    一层（不递归），让「没指路」的默认行为不越权。
    """
    if explicit_roots:
        out = []
        for p in explicit_roots:
            n = _norm(p)
            if n and n not in out:
                out.append(n)
        return out
    # 默认：只含 home 一层（不再加盘符根 / /opt / /srv 等系统目录）。
    home = os.path.expanduser("~")
    return [home] if os.path.isdir(home) else []


def _looks_like_state_root(path):
    """一个目录像不像 OpenClaw 状态根：有没有 agents/ 或 state/ 或 config。"""
    try:
        names = set(os.listdir(path))
    except OSError:
        return False
    if "agents" in names:
        return True
    if "openclaw.json" in names:
        return True
    # .openclaw 自己也算
    return os.path.basename(path) == ".openclaw"


def _reverse_lookup(explicit_roots=None):
    """从显式命名的根有界反推状态根（跳过 symlink/junction）。

    判据：某目录下存在 ``agents/<name>/agent/openclaw-agent.sqlite``
    或 ``agents/<name>/sessions``。命中就把它的父级（或它自己）当根。

    ``explicit_roots`` 为空时只浅扫 ``~`` 一层，不做递归——默认
    「没指路」不做广域探测。覆盖范围与限制写进 ``_reverse_lookup.stats``。
    """
    found = []
    stats = {"scanned_bases": 0, "dirs_listed": 0, "links_skipped": 0,
             "bounded": True, "bases": []}
    for base in _scan_bases(explicit_roots):
        stats["scanned_bases"] += 1
        stats["bases"].append(base)
        try:
            level1 = [os.path.join(base, d)
                      for d in os.listdir(base)[:_MAX_LIST_PER_DIR]]
        except OSError:
            continue
        for p in level1:
            if not os.path.isdir(p):
                continue
            if _SKIP_LINKS and os.path.islink(p):
                stats["links_skipped"] += 1
                continue
            stats["dirs_listed"] += 1
            if _looks_like_state_root(p):
                found.append(p)
                continue
            # 再往下一层（显式根下的 state/ 这种），同样有界 + 跳链
            if _depth(p) < _MAX_DEPTH:
                try:
                    subs = os.listdir(p)[:_MAX_LIST_PER_DIR]
                except OSError:
                    continue
                for q in subs:
                    qp = os.path.join(p, q)
                    if _SKIP_LINKS and os.path.islink(qp):
                        stats["links_skipped"] += 1
                        continue
                    if os.path.isdir(qp) and _looks_like_state_root(qp):
                        found.append(qp)
    _reverse_lookup.stats = stats
    return found


_reverse_lookup.stats = {"scanned_bases": 0, "dirs_listed": 0,
                          "links_skipped": 0, "bounded": True, "bases": []}


# ---------------------------------------------------------------- 深扫数据根
# v3.0 起默认做**目录名级**的有界反查：只看目录名（os.scandir），不读任何
# 无关文件内容；深度上限、时间预算、跳过名单全部写死，可 --no-deep-scan /
# HEALTH_NO_DEEP_SCAN 关闭。目标是找到搬到非默认位置的 OpenClaw 状态根
# （如 C:\recover -> junction、外接盘、staging 目录）。

_DEEP_MAX_DEPTH = 6          # 相对每个基座根的最大下钻层数
_DEEP_BUDGET = 10.0          # 秒；超时记 truncated=True 并返回已找到的
_DEEP_MAX_ENTRIES = 2000     # 单目录最多枚举条目
_DEEP_MAX_DIRS = 300_000     # 全进程最多枚举的目录数（兜底）

# 不进入的目录名（小写比较）：系统/缓存/依赖目录，不可能存 OpenClaw 状态根，
# 跳过它们既省时间也避免不必要的越权感。
_DEEP_SKIP_NAMES = {
    "windows", "program files", "program files (x86)", "programdata",
    "$recycle.bin", "recycler", "system volume information",
    "documents and settings", "msocache", "perflogs", "boot", "recovery",
    "node_modules", ".git", ".svn", ".hg", "__pycache__", ".venv", "venv",
    "temp", "tmp", "cache", "user data", "system32",
    # POSIX
    "proc", "sys", "dev", "run", "usr", "lib", "lib64", "bin", "sbin",
    "etc", "boot", "snap",
}


def _deep_bases():
    """深扫基座：Windows 各盘符根；POSIX 为 / + /Volumes|mnt|media/* + home。"""
    import string
    bases = []
    if os.name == "nt":
        for ch in string.ascii_uppercase:
            d = "%s:\\" % ch
            if os.path.isdir(d):
                bases.append(d)
    else:
        for p in ("/", "/Volumes", "/mnt", "/media"):
            if p == "/":
                if os.path.isdir(p):
                    bases.append(p)
                continue
            if os.path.isdir(p):
                try:
                    for name in sorted(os.listdir(p)):
                        q = os.path.join(p, name)
                        if os.path.isdir(q):
                            bases.append(q)
                except OSError:
                    continue
        h = os.path.expanduser("~")
        if os.path.isdir(h):
            bases.append(h)
    return bases


def _entry_is_link(e):
    """scandir entry 是 symlink 或 junction/reparse point 吗。

    Windows 上 ``is_symlink()`` 对 junction 返回 False（junction 不是
    symlink），必须用 ``st_file_attributes`` 的 REPARSE_POINT 位才能拦住。
    """
    try:
        if e.is_symlink():
            return True
    except OSError:
        return True
    try:
        st = e.stat(follow_symlinks=False)
        attr = getattr(st, "st_file_attributes", 0)
        if attr & 0x400:        # FILE_ATTRIBUTE_REPARSE_POINT
            return True
    except OSError:
        pass
    return False


def _root_has_data(root):
    """候选目录里是否真有 OpenClaw 数据形态（只查存在性，不读内容）。

    判据：``<root>/agents/<name>/sessions`` 或
    ``<root>/agents/<name>/agent/openclaw-agent.sqlite``，
    两种布局（顶层 ``agents/`` 与 ``.openclaw/agents/``）都算。
    """
    for adir in (os.path.join(root, "agents"),
                 os.path.join(root, ".openclaw", "agents")):
        if not os.path.isdir(adir):
            continue
        try:
            names = os.listdir(adir)[:200]
        except OSError:
            continue
        for nm in names:
            d = os.path.join(adir, nm)
            if os.path.isdir(os.path.join(d, "sessions")):
                return True
            if os.path.exists(os.path.join(
                    d, "agent", "openclaw-agent.sqlite")):
                return True
    return False


def _deep_candidate(path, names):
    """walk 中快速判一个目录是否可能是状态根（只看枚举到的目录名）。"""
    if "agents" in names or "openclaw.json" in names:
        return _root_has_data(path)
    if os.path.basename(path.rstrip(os.sep)).lower() == ".openclaw":
        return _root_has_data(path)
    return False


def deep_scan_roots(time_budget=_DEEP_BUDGET, max_depth=_DEEP_MAX_DEPTH):
    """有界目录名遍历，找出所有 OpenClaw 状态根。

    只看目录名与存在性（``agents/<name>/sessions`` /
    ``agents/<name>/agent/openclaw-agent.sqlite``），**不读任何文件内容**；
    不进入 symlink/junction（但会把链接本身当候选做一次存在性检查——
    junction 指向的状态根靠 ``realpath`` 去重后与实体路径只留一份）。

    返回去重后的根路径列表（realpath 归一）；覆盖范围与限制写进
    ``deep_scan_roots.stats``：``{bases, dirs_seen, links_skipped,
    found, elapsed, truncated, max_depth, bounded}``。
    """
    import time
    t0 = time.monotonic()
    bases = _deep_bases()
    found = []
    seen_rp = set()
    stats = {"bases": list(bases), "dirs_seen": 0, "links_skipped": 0,
             "found": found, "elapsed": 0.0, "truncated": False,
             "max_depth": max_depth, "bounded": True, "ran": True}

    def record(path):
        try:
            rp = os.path.realpath(path).lower()
        except Exception:
            rp = os.path.abspath(path).lower()
        if rp in seen_rp:
            return
        seen_rp.add(rp)
        found.append(path)

    from collections import deque
    for base in bases:
        if monotonic_exceeded(t0, time_budget):
            stats["truncated"] = True
            break
        queue = deque()
        queue.append((base, 0))
        while queue:
            if stats["dirs_seen"] >= _DEEP_MAX_DIRS or \
                    monotonic_exceeded(t0, time_budget):
                stats["truncated"] = True
                queue.clear()
                break
            d, depth = queue.popleft()
            try:
                entries = list(os.scandir(d))[:_DEEP_MAX_ENTRIES]
            except OSError:
                continue
            names_lower = {e.name.lower() for e in entries}
            # 当前目录本身（depth>=1 才有意义，基座根一般不是状态根）
            if depth >= 1 and _deep_candidate(d, names_lower):
                record(d)
            if depth >= max_depth:
                continue
            for e in entries:
                lname = e.name.lower()
                if lname in _DEEP_SKIP_NAMES:
                    continue
                try:
                    isdir = e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if not isdir:
                    continue
                p = e.path
                if _entry_is_link(e):
                    stats["links_skipped"] += 1
                    # 不下钻；但链接本身可能就是状态根（junction → 数据根）
                    try:
                        if _root_has_data(p):
                            record(p)
                    except OSError:
                        pass
                    continue
                stats["dirs_seen"] += 1
                queue.append((p, depth + 1))
        if stats["truncated"]:
            break
    stats["elapsed"] = time.monotonic() - t0
    deep_scan_roots.stats = stats
    return found


def monotonic_exceeded(t0, budget):
    import time
    return (time.monotonic() - t0) >= budget


deep_scan_roots.stats = {"ran": False}


def _deep_scan_enabled(flag=None):
    """深扫开关：参数优先，其次 ``HEALTH_NO_DEEP_SCAN`` 环境变量。"""
    if flag is not None:
        return bool(flag)
    return not (os.environ.get("HEALTH_NO_DEEP_SCAN") or "").strip()


def _depth(path):
    return path.rstrip(os.sep).count(os.sep)


class InvalidPathError(ValueError):
    """用户显式传入的 --home/--path 不存在或不可读。上层捕获后统一 exit=2。"""


def roots(explicit=None, strict=False, deep_scan=None):
    """返回去重后的 OpenClaw 状态根候选列表（只含真实存在的目录）。

    ``explicit`` 非空时**只认它**：用户既然指定了路径，他就是在说「别处
    不用看了」。曾经的做法是先放 explicit 再追加各种自动候选，结果用户
    指向一个空目录，工具仍从别处找出数据来，造成“你说什么不重要”的错觉。

    ``strict``：显式参数校验模式（P0-4）。explicit 不存在时不再静默返回 []，
    而是抛 ``InvalidPathError``——「你给的路径不存在」与「探测成功但没数据」
    是两种完全不同的失败，不该混为 exit=1。

    ``deep_scan``：None → 默认启用（可被 HEALTH_NO_DEEP_SCAN 关闭）；
    False → 跳过深扫（``--no-deep-scan``）。
    """
    if explicit:
        n = _norm(explicit)
        if not n:
            if strict:
                raise InvalidPathError(
                    "您指定的路径不存在或不是目录：{!r}".format(explicit))
            return []
        return [n]

    cand = []
    cand += _env_roots()
    cand += [os.path.join(os.path.expanduser("~"), ".openclaw"),
             os.path.expanduser("~")]
    # 显式命名根：HEALTH_PROBE_ROOTS（os.pathsep 分隔）追加的已知位置。
    extra = [p for p in (os.environ.get("HEALTH_PROBE_ROOTS") or "").split(
        os.pathsep) if p]
    cand += _reverse_lookup(extra)
    cand += _common_roots()
    # v3.0：目录名级深扫数据根（有界，不读文件内容；--no-deep-scan /
    # HEALTH_NO_DEEP_SCAN 可关）。junction 别名靠 realpath 去重。
    if _deep_scan_enabled(deep_scan):
        cand += deep_scan_roots()

    out = []
    seen_rp = set()
    for c in cand:
        n = _norm(c)
        if not n:
            continue
        try:
            rp = os.path.realpath(n).lower()
        except Exception:
            rp = n.lower()
        if rp in seen_rp:
            continue
        seen_rp.add(rp)
        out.append(n)
    return out


# ---------------------------------------------------------------- 找 agent
def agents_bases(root):
    """某个状态根下所有真实存在的 ``agents/`` 目录（双布局并集，P0-7 复审）。

    ``<root>/agents`` 与 ``<root>/.openclaw/agents`` 可能同时存在
    （真实踩坑：两边各存了不同 agent，旧实现只挑一边，探测说数据在、
    读取漏一半）。现在返回**两者并集**，顺序固定顶层 ``agents`` 在前。
    与 ``adapters.base.agents_dirs`` 是同一套判据，全局唯一口径。
    """
    try:
        from adapters.base import agents_dirs as _ad
        return _ad(root)
    except Exception:
        direct = os.path.join(root, "agents")
        dotted = os.path.join(root, ".openclaw", "agents")
        out = []
        if os.path.isdir(direct):
            out.append(direct)
        if os.path.isdir(dotted):
            out.append(dotted)
        return out or [direct]


def agents_base(root):
    """首选 agents 目录（兼容旧调用）。双布局并存时仍返回顶层 ``agents``。"""
    return agents_bases(root)[0]


def agents_in(root):
    """列出某个状态根下的 agent 名（双布局并集，有 sessions 或 agent 库都算）。

    同一 agent 同时出现在 ``agents/`` 与 ``.openclaw/agents/`` 时只返回一次；
    但两个目录确实是不同真实路径时会记一条 warning 到 ``agents_in.warnings``，
    让上层（scan/--doctor）能把「双布局冲突」暴露给用户而不是静默丢弃。
    """
    out, seen = [], set()
    conflicts = []
    for base in agents_bases(root):
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            d = os.path.join(base, name)
            if not os.path.isdir(d):
                continue
            has_db = os.path.exists(os.path.join(d, "agent", "openclaw-agent.sqlite"))
            has_sessions = os.path.isdir(os.path.join(d, "sessions"))
            if not (has_db or has_sessions):
                continue
            try:
                real = os.path.realpath(d).lower()
            except Exception:
                real = d.lower()
            if name in seen:
                if real not in conflicts:
                    conflicts.append(real)
                continue
            seen.add(name)
            out.append(name)
    if conflicts:
        agents_in.warnings = list(conflicts)
    else:
        agents_in.warnings = []
    return out


agents_in.warnings = []


def sqlite_paths(root, agent):
    """某个 agent 在所有布局下的 sqlite 库路径候选（存在的在前）。"""
    out = []
    for base in agents_bases(root):
        p = os.path.join(base, agent, "agent", "openclaw-agent.sqlite")
        if p not in out:
            out.append(p)
    return out


def sqlite_path(root, agent):
    """首选 sqlite 路径：返回第一个真实存在的库，否则返回首选布局下的拼法。"""
    for p in sqlite_paths(root, agent):
        if os.path.exists(p):
            return p
    return sqlite_paths(root, agent)[0]


def sessions_dirs(root, agent):
    """某个 agent 在所有布局下的 sessions 目录候选。"""
    out = []
    for base in agents_bases(root):
        p = os.path.join(base, agent, "sessions")
        if p not in out:
            out.append(p)
    return out


def sessions_dir(root, agent):
    """首选 sessions 目录：第一个真实存在的，否则首选布局下的拼法。"""
    for p in sessions_dirs(root, agent):
        if os.path.isdir(p):
            return p
    return sessions_dirs(root, agent)[0]


# ---------------------------------------------------------------- 数数据
def _fmt_ts(v):
    """把库里的时间戳（epoch 秒/毫秒 或 ISO 串）转成 YYYY-MM-DD。

    各实例存法不统一：有的写秒，有的写毫秒，有的直接存 ISO 串。
    这里统一收口，失败就原样返回，不让格式化把整次探测搞挂。
    """
    if v is None:
        return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            f = float(v)
            if f > 1e12:      # 毫秒
                f /= 1000.0
            elif f > 1e10:    # 微秒
                f /= 1e6
            return dt.datetime.fromtimestamp(f, CN).strftime("%Y-%m-%d")
        s = str(v).replace("Z", "+00:00")
        t = dt.datetime.fromisoformat(s)
        if t.tzinfo is None:
            t = t.replace(tzinfo=CN)
        return t.astimezone(CN).strftime("%Y-%m-%d")
    except Exception:
        return str(v)[:19]


def count_sqlite(db, since=None):
    """返回 (行数, 最早, 最晚)；读不了返回 (0, None, None)。只读、限时。"""
    if not os.path.exists(db):
        return 0, None, None
    try:
        # 路径中的 ? # % 必须 percent-encode，否则被当成 query/fragment
        p = os.path.abspath(db).replace("\\", "/")
        try:
            from urllib.parse import quote
            uri = "file:" + quote(p, safe="/:@") + "?mode=ro"
        except Exception:
            uri = "file:{}?mode=ro".format(p)
        con = sqlite3.connect(uri, uri=True, timeout=5)
    except sqlite3.Error:
        return 0, None, None
    try:
        tables = {r[0] for r in con.execute(
            'select name from sqlite_master where type="table"')}
        # 优先旧 fts 表；空/缺则退回新版 transcript_events（created_at ms）
        for name, tscol in ((TRANSCRIPT_TABLE, "timestamp"),
                            (TRANSCRIPT_TABLE_ALT, "created_at")):
            if name not in tables:
                continue
            n = con.execute('select count(*) from "%s"' % name).fetchone()[0]
            if not n:
                continue
            lo, hi = con.execute(
                'select min(%s), max(%s) from "%s"' % (tscol, tscol, name)
            ).fetchone()
            return int(n), _fmt_ts(lo), _fmt_ts(hi)
        return 0, None, None
    except sqlite3.Error:
        return 0, None, None
    finally:
        try:
            con.close()
        except Exception:
            pass


def count_jsonl(folder):
    """数 sessions 目录下的会话文件数与消息行数（粗算）。

    v3.0：归档变体（``.jsonl.deleted.*`` / ``.jsonl.reset.*`` / ``cold/*.zst``）
    也计进**文件数**——真实根里归档才是大头，只数 ``*.jsonl`` 会让
    ``--doctor`` 把有数据的重灾根显示成 0 文件。行数仍只从明文文件粗算
    （压缩归档不展开，探测保持只看不解）。
    """
    if not os.path.isdir(folder):
        return 0, 0
    files = glob.glob(os.path.join(folder, "*.jsonl"))
    files += [p for p in glob.glob(os.path.join(folder, "*.jsonl.*"))
              if ".jsonl.deleted." in p or ".jsonl.reset." in p]
    files += glob.glob(os.path.join(folder, "cold", "*.jsonl.zst"))
    total = 0
    for f in files:
        if f.endswith((".zst", ".zstd")):
            continue          # 压缩归档不展开，探测不碰内容
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                total += sum(1 for line in fh if line.strip())
        except OSError:
            continue
    return len(files), total


# ---------------------------------------------------------------- 扫描
def scan(explicit_root=None, deep_scan=None):
    """完整扫描，返回结构化清单。

    {
      "openclaw": [{"root","agent","kind","path","rows","first","last"}],
      "others":   [{"platform","path","files","rows"}],
      "roots":    [...],
    }
    """
    result = {"openclaw": [], "others": [], "roots": [],
              "discovery": dict(getattr(_reverse_lookup, "stats",
                                        {}) or {})}
    _seen_db = {}   # 真实路径 -> 已记录的条目，防止 junction/别名重复计数

    # strict=True：explicit 不存在时让 InvalidPathError 直接冒上去，
    # 由上层统一转成「您指定的路径不存在：X」+ exit=2。
    for root in roots(explicit_root, strict=True, deep_scan=deep_scan):
        if root in result["roots"]:
            continue
        ags = agents_in(root)
        if not ags:
            continue
        result["roots"].append(root)
        # 双布局冲突警告（同名 agent 出现在两个不同真实目录）：
        # 探测的 agent 集与读取的 agent 集是同一份，但必须让用户看见。
        for _w in getattr(agents_in, "warnings", []):
            sys.stderr.write(
                "⚠️ 双布局冲突：{} 与 {}/agents 同名 agent 指向不同目录，"
                "已取 agents/ 布局\n".format(_w, root))
        for ag in ags:
            # 对该 agent 枚举所有布局下的数据位置；双布局真正合并：
            # 同名 agent 在两个不同真实目录下各有数据时两边都计入，
            # 按 realpath 去重（junction/软链指向同一份的不重复计）。
            # v3.0：sqlite 与 jsonl **两种后端都列出**——归档会话（deleted/
            # reset/cold）只在文件里，active 事件只在库里，靠 event_key
            # 去重而不是二选一。
            for db in sqlite_paths(root, ag):
                rows, lo, hi = count_sqlite(db)
                if not rows:
                    continue
                # 同一份库可能经 junction / 短路径 / 相对路径被算多次。
                # 用 realpath 去重；Windows 上 realpath 能穿透 junction。
                try:
                    real = os.path.realpath(db).lower()
                except Exception:
                    real = db.lower()
                if real in _seen_db:
                    continue
                _seen_db[real] = True
                result["openclaw"].append({
                    "root": root, "agent": ag, "kind": "sqlite",
                    "path": db, "rows": rows, "first": lo, "last": hi,
                })
            for sd in sessions_dirs(root, ag):
                nf, nl = count_jsonl(sd)
                if not nf:
                    continue
                try:
                    real = os.path.realpath(sd).lower()
                except Exception:
                    real = sd.lower()
                if real in _seen_db:
                    continue
                _seen_db[real] = True
                result["openclaw"].append({
                    "root": root, "agent": ag, "kind": "jsonl",
                    "path": sd, "rows": nl, "files": nf,
                    "first": None, "last": None,
                })

    # 其他框架：按约定路径找。显式 --home 时不扫 ~/ 下的其他框架——
    # 用户给定了状态根就意味着「别处不要看」（P1-4 / P0-4），
    # 否则在共享机/审计场景会把别人家数据越权暴露出来。
    home = os.path.expanduser("~")
    for plat in () if explicit_root else ("claude-code", "codex", "gemini-cli", "cursor"):
        for rel in FRAMEWORK_HINTS.get(plat, []):
            p = os.path.join(home, rel)
            if not os.path.isdir(p):
                continue
            files = 0
            for dirpath, _dirnames, filenames in os.walk(p):
                files += sum(1 for f in filenames
                             if f.endswith((".jsonl", ".json")) or f.endswith(".vscdb"))
                if files > 5000:
                    break
            if files:
                result["others"].append({
                    "platform": plat, "path": p, "files": files,
                })

    result["openclaw"].sort(key=lambda r: -r.get("rows", 0))
    return result


def total_rows(rep):
    return sum(r.get("rows", 0) for r in rep["openclaw"])


# ---------------------------------------------------------------- 轻量清点
# 首次运行 / 默认入口的「有哪些数据」清点。**只查路径与元数据存在性**，
# 不读会话正文、不对正文表做 COUNT / 全表扫、不 fallback 到全平台。
# 产出给「用户选择数据源 + 日期范围 + 渲染方式」的 onboarding 用。

KNOWN_PLATFORM_LABELS = (
    ("openclaw", "OpenClaw"),
    ("claude-code", "Claude Code"),
    ("codex", "Codex CLI"),
    ("gemini-cli", "Gemini CLI"),
    ("cursor", "Cursor"),
    ("antigravity", "Antigravity"),
    ("opencode", "OpenCode"),
    ("cline", "Cline"),
    ("roo-code", "Roo Code"),
    ("zcode", "ZCode"),
    ("devin", "Devin"),
    ("deepseek", "DeepSeek"),
    ("workbuddy", "WorkBuddy"),
    ("codebuddy", "CodeBuddy"),
    ("qoder", "Qoder"),
)


def _platform_presence(home, plat):
    """已知平台的约定位置是否存在（只看路径存在性，不数文件、不读内容）。"""
    from pathlib import Path
    if plat == "opencode":
        candidates = [Path(home) / ".local/share/opencode/opencode.db"]
        if os.getenv("XDG_DATA_HOME") and home == os.path.expanduser("~"):
            candidates.append(Path(os.environ["XDG_DATA_HOME"]) / "opencode/opencode.db")
        return next((str(p) for p in candidates if p.is_file()), None)
    if plat == "zcode":
        p = Path(home) / ".zcode" / "cli" / "db" / "db.sqlite"
        return str(p) if p.is_file() else None
    if plat == "devin":
        appdata = os.environ.get("APPDATA") if home == os.path.expanduser("~") else None
        candidates = ([Path(appdata) / "devin/cli/sessions.db"] if appdata else []) + [
            Path(home) / ".local/share/devin/cli/sessions.db",
            Path(home) / ".config/devin/cli/sessions.db",
            Path(home) / "Library/Application Support/devin/cli/sessions.db",
            Path(home) / "AppData/Roaming/devin/cli/sessions.db",
        ]
        return next((str(p) for p in candidates if p.is_file()), None)
    if plat == "antigravity":
        candidates = [Path(home) / ".gemini" / app for app in ("antigravity-cli", "antigravity")]
        return next((str(p) for p in candidates if p.is_dir()), None)
    if plat in ("cline", "roo-code"):
        from adapters.cline_roo import ClineAdapter, RooCodeAdapter, _global_storage_roots
        cls = ClineAdapter if plat == "cline" else RooCodeAdapter
        candidates = (p / cls.extension_id / "tasks" for p in
                      _global_storage_roots(Path(home), home == os.path.expanduser("~")))
        return next((str(p) for p in candidates if p.is_dir()), None)
    for rel in FRAMEWORK_HINTS.get(plat, []):
        p = os.path.join(home, rel)
        if os.path.isdir(p):
            return p
    return None


def inventory(home=None, deep_scan=None):
    """轻量清单：本机有哪些数据源（仅路径/元数据存在性）。

    返回 ``{"sources":[...], "scanned_roots":[...], "agents":[...]}``：

    * ``sources`` 每条 ``{platform, kind, root, agent, path, status}``——
      ``status`` 为 ``detected``（存在约定路径/库）或 ``absent``。
      **绝不读正文、不做 COUNT。**
    * ``agents`` 为 OpenClaw 状态根下实际探测到的 agent id 列表
      （仅目录名枚举，不进 sessions/agent 目录读文件）。
    * ``scanned_roots`` 为实际看过的状态根。

    ``home`` 显式给定时只看该状态根；``None`` 时用环境变量与 ``~`` 候选
    （与 ``roots()`` 同一套已知位置 + 有界深扫，不读文件内容）。
    """
    explicit_home = home
    home = home or os.path.expanduser("~")
    roots_tried = []
    sources = []
    agents = []

    # OpenClaw：列出每个状态根下的 agent 与其后端形态（文件/库），仅存在性。
    seen_agent_root = set()
    for root in roots(explicit_home, deep_scan=deep_scan):
        if root in roots_tried:
            continue
        roots_tried.append(root)
        for ag in agents_in(root):
            if ag not in agents:
                agents.append(ag)
            # v3.0：两种后端都列出——sqlite 存 active 事件，sessions/
            # 存归档（deleted/reset/cold），collect 按 event_key 去重。
            kinds = []
            db = sqlite_path(root, ag)
            if os.path.exists(db):
                kinds.append(("sqlite", db))
            sd = sessions_dir(root, ag)
            if os.path.isdir(sd):
                kinds.append(("jsonl", sd))
            for kind, path in kinds:
                key = (os.path.realpath(path).lower(), ag)
                if key in seen_agent_root:
                    continue
                seen_agent_root.add(key)
                sources.append({
                    "platform": "openclaw", "kind": kind,
                    "root": root, "agent": ag, "path": path,
                    "status": "detected",
                })

    # 其他已知平台：约定路径存在 → detected；不存在 → absent（显式标注）。
    detected_platforms = {s["platform"] for s in sources}
    for plat, label in KNOWN_PLATFORM_LABELS:
        if plat == "openclaw":
            continue
        p = _platform_presence(home, plat)
        if p:
            sources.append({"platform": plat, "kind": "dir",
                            "root": home, "agent": None, "path": p,
                            "status": "detected", "label": label})
        elif plat not in detected_platforms:
            sources.append({"platform": plat, "kind": "dir",
                            "root": home, "agent": None, "path": None,
                            "status": "absent", "label": label})

    return {"sources": sources, "scanned_roots": roots_tried,
            "agents": sorted(agents)}


def describe_inventory(inv, default_period="week"):
    """把轻量清单写成人能读的选择提示（onboarding 文案）。"""
    L = []
    detected = [s for s in inv["sources"] if s["status"] == "detected"]
    absent = [s for s in inv["sources"] if s["status"] == "absent"]

    if not detected:
        L.append("没在本机发现已知 AI 工具的会话数据。")
        L.append("")
        L.append("（本次只做了轻量路径清点，未读取任何会话正文，"
                 "也未对数据库做全表统计。）")
        L.append("")
        L.append("如果你的数据在自定义位置，请用 --home <状态目录> 或"
                 " --path <会话目录> 指明后重试。")
        return "\n".join(L)

    L.append("本机检测到以下来源（仅路径清点，未读取会话正文）：")
    L.append("")
    oc = [s for s in detected if s["platform"] == "openclaw"]
    others = [s for s in detected if s["platform"] != "openclaw"]
    if oc:
        L.append("  OpenClaw 状态根：")
        for s in oc:
            L.append("    · agent={:<12} 后端={}".format(
                s["agent"], s["kind"]))
    if others:
        L.append("  其他平台：")
        for s in others:
            L.append("    · {}".format(s.get("label") or s["platform"]))
    if absent:
        L.append("")
        L.append("  未检测到数据（可能未安装或无会话）: {}".format(
            "、".join(s.get("label") or s["platform"] for s in absent)))
    L.append("")
    L.append("下一步（需要你明确选择，默认不扫、不出图）：")
    L.append("  1. 扫哪些来源：--platform <平台名> 或 --agent <OpenClaw agent>")
    L.append("     （可选：{}；不传不扫）".format(
        ", ".join(sorted({s['platform'] for s in detected} | {"openclaw"}))))
    L.append("  2. 看哪个范围：--period day|week|month|year"
             "（默认 {}）或 --date YYYY-MM-DD".format(default_period))
    L.append("  3. 出什么图：出 HTML 体检卡 → card_html.py，"
             "出 AI 生图提示词 → promptkit.py --render-mode image；"
             "只要报告文本/JSON → report.py --json")
    L.append("")
    L.append("例：python report.py --platform openclaw --agent main --period week")
    return "\n".join(L)


# ---------------------------------------------------------------- 人读文本
def describe(rep):
    """把扫描结果写成人能读的诊断文本（给 --doctor 用）。"""
    L = []
    oc = rep["openclaw"]
    other = rep["others"]

    if not oc and not other:
        L.append("✗ 没在这台机器上找到任何可读的 AI 对话数据。")
        L.append("")
        L.append("我找过这些地方（已知平台路径 + 显式配置位置 + 目录名级深扫，不读文件内容）：")
        for r in roots()[:8]:
            L.append("  - " + r)
        _disc = rep.get("discovery") or {}
        if _disc.get("scanned_bases"):
            L.append("")
            L.append("  反查覆盖：{} 个显式根、列出 {} 个目录、跳过 {} 个链接"
                     "（有界遍历，跳过 symlink/junction）".format(
                         _disc.get("scanned_bases", 0),
                         _disc.get("dirs_listed", 0),
                         _disc.get("links_skipped", 0)))
        L.append("")
        L.append("如果你确定用过 AI 编程/对话工具，可能是：")
        L.append("  1. 数据在自定义位置 → 加 --home <状态目录> 重试")
        L.append("  2. 数据在另一台机器/容器里 → 在那边跑，或挂载进来")
        L.append("  3. 用的是本工具还不认识的工具 → 用 --path <目录> 指过去")
        return "\n".join(L)

    if oc:
        L.append("✓ 找到 OpenClaw 会话数据：")
        cur_root = None
        for r in oc:
            if r["root"] != cur_root:
                cur_root = r["root"]
                L.append("")
                L.append("  状态根：" + cur_root)
            span = ""
            if r.get("first") and r.get("last"):
                span = "  范围 {} → {}".format(str(r["first"])[:10], str(r["last"])[:10])
            L.append("    · agent={:<12} {:<6} {:>7} 条{}".format(
                r["agent"], r["kind"], r["rows"], span))
        L.append("")
        L.append("  合计 {} 条消息".format(total_rows(rep)))

    if other:
        L.append("")
        L.append("✓ 还发现其他框架：")
        for r in other:
            L.append("    · {:<12} {} 个文件  {}".format(
                r["platform"], r["files"], r["path"]))

    _disc = rep.get("discovery") or {}
    if _disc.get("scanned_bases"):
        L.append("")
        L.append("（覆盖范围：已知平台路径 + 显式命名根 + 目录名级深扫"
                 "（仅枚举目录名、不进 symlink/junction、不读文件内容）；"
                 "反查 {} 个根、列出 {} 个目录、跳过 {} 个链接。"
                 " 若数据在非默认位置请用 --home / --path 指明。".format(
                     _disc.get("scanned_bases", 0),
                     _disc.get("dirs_listed", 0),
                     _disc.get("links_skipped", 0)))

    return "\n".join(L)


def main(argv=None):
    try:
        import iocfg
        iocfg.setup_stdio()
    except Exception:
        pass
    argv = argv or sys.argv[1:]
    explicit = None
    as_json = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--home" and i + 1 < len(argv):
            explicit = argv[i + 1]
            i += 2
            continue
        if a in ("--json", "-j"):
            as_json = True
        i += 1

    try:
        rep = scan(explicit)
    except InvalidPathError as e:
        _safe_print("✗ " + str(e))
        return 2
    if as_json:
        _safe_print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
    else:
        _safe_print(describe(rep))
    return 0 if total_rows(rep) or rep["others"] else 1


def _safe_print(s):
    """Windows 控制台默认 GBK，中文会炸。尽量用 UTF-8 输出。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        print(s)
    except UnicodeEncodeError:
        print(s.encode("utf-8", "replace").decode("utf-8", "replace"))


if __name__ == "__main__":
    try:
        import iocfg
        iocfg.setup_stdio()
    except Exception:
        pass
    sys.exit(main())
