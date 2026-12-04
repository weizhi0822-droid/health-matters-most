# -*- coding: utf-8 -*-
"""阶段 1 P0 修复的回归基线。

零依赖、纯标准库。直接跑：``python tests/run_regressions.py``
每条用例在临时目录里跑真实子进程（不是 mock），失败打真实退出码+输出。

覆盖审计报告里 P0-2 ~ P0-8 的关键路径：
  * cp1252 / cp936 / utf-8 三种控制台编码下的 --doctor / --demo / 正常入口
  * --home + 默认 --agent *（真实踩坑：agent 名被当字面路径拼进去）
  * --home/--path 指向不存在路径 → exit=2 + 明确报错（不再静默回退）
  * 未知 --platform → exit=2 + 列可选
  * 空数据 → exit=2，不写合法空 JSON
  * 输出目录不存在 → 自动 mkdir 或 exit=2 不裸崩
  * 非法 --date → exit=2 + 格式提示
  * Pillow 缺失 → 人话错误而不是 ModuleNotFoundError traceback
  * agents/ 与 .openclaw/agents/ 并存 → 探测和读取用同一套布局
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import iocfg
    iocfg.setup_stdio()
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = sys.executable


def run(cmd, cwd=ROOT, env=None, encoding=None):
    """跑一条命令，返回 (rc, stdout, stderr)。"""
    e = dict(os.environ)
    e["PYTHONIOENCODING"] = "utf-8"
    if env:
        e.update(env)
    # 关掉继承的 OPENCLAW_* 线索，保证用例间隔离
    for k in list(e):
        if k.upper().startswith("OPENCLAW"):
            e.pop(k, None)
    proc = subprocess.run(
        cmd, cwd=cwd, env=e, capture_output=True,
        text=True, encoding=encoding or "utf-8", errors="replace")
    return proc.returncode, proc.stdout, proc.stderr


PASS, FAIL = [], []


def check(name, ok, detail=""):
    if ok:
        PASS.append(name)
        print("  PASS", name)
    else:
        FAIL.append((name, detail))
        print("  FAIL", name, "::", detail[:300])


def fixture_openclaw_home(base, layouts=("agents",)):
    """在 base 下造一个 OpenClaw 状态根，包含一个 agent + sessions/jsonl。"""
    for lay in layouts:
        if lay == "agents":
            d = os.path.join(base, "agents", "main", "sessions")
        else:
            d = os.path.join(base, ".openclaw", "agents", "main", "sessions")
        os.makedirs(d, exist_ok=True)
        fn = os.path.join(d, "sid-00000000-0000-0000-0000-000000000001.jsonl")
        with open(fn, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "type": "message",
                "message": {"role": "user", "content": "hi there"},
                "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
            fh.write(json.dumps({
                "type": "message",
                "message": {"role": "assistant", "content": "hello back"},
                "timestamp": "2026-10-20T10:00:30+08:00"}) + "\n")
    return base


def fixture_generic_dir(base):
    os.makedirs(base, exist_ok=True)
    fn = os.path.join(base, "chat.jsonl")
    with open(fn, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"role": "user", "content": "hello",
                             "timestamp": "2026-10-20T10:00:00+08:00"}) + "\n")
        fh.write(json.dumps({"role": "assistant", "content": "hi",
                             "timestamp": "2026-10-20T10:00:30+08:00"}) + "\n")
    return base


def main():
    tmp = tempfile.mkdtemp(prefix="hmm-regress-")
    try:
        print("tmp:", tmp)

        # ---------- 编码：cp1252 ----------
        print("\n== cp1252 console ==")
        env = {"PYTHONIOENCODING": "cp1252"}
        rc, so, se = run([PY, "report.py", "--doctor"], env=env)
        check("doctor cp1252 no traceback", rc in (0, 1) and "UnicodeEncodeError" not in se,
              f"rc={rc} se={se!r}")

        # ---------- 编码：cp936 ----------
        print("\n== cp936 console ==")
        env = {"PYTHONIOENCODING": "cp936"}
        rc, so, se = run([PY, "report.py", "--doctor"], env=env)
        check("doctor cp936 no traceback", rc in (0, 1) and "UnicodeEncodeError" not in se,
              f"rc={rc} se={se!r}")

        rc, so, se = run([PY, "report.py", "--demo"], env=env)
        check("demo cp936", rc == 0, f"rc={rc} se={se[:300]!r}")

        # ---------- 显式 --home + agent=* ----------
        print("\n== --home + agent=* ==")
        home = fixture_openclaw_home(os.path.join(tmp, "oc1"))
        rc, so, se = run([PY, "report.py", "--home", home, "--period", "month",
                          "--date", "2026-10-22", "--json"])
        check("explicit home + agent=* returns data",
              rc == 0 and '"count"' in so, f"rc={rc} so={so[:200]!r} se={se[:200]!r}")

        # ---------- 不存在的 --home ----------
        rc, so, se = run([PY, "report.py", "--home", os.path.join(tmp, "nope")])
        check("--home missing -> exit=2 + 路径不存在",
              rc == 2 and "不存在" in se,
              f"rc={rc} se={se[:300]!r}")

        # ---------- 不存在的 --path ----------
        rc, so, se = run([PY, "report.py", "--path", os.path.join(tmp, "nope")])
        check("--path missing -> exit=2",
              rc == 2 and "不存在" in se,
              f"rc={rc} se={se[:300]!r}")

        # ---------- 未知 platform ----------
        rc, so, se = run([PY, "health_matters.py", "--platform", "doesnotexist",
                          "--date", "2026-10-22", "--no-image"])
        check("bogus platform -> exit=2 + 列出可选",
              rc == 2 and "未知" in se,
              f"rc={rc} se={se[:300]!r}")

        # ---------- 空数据 ----------
        empty = os.path.join(tmp, "empty"); os.makedirs(empty)
        rc, so, se = run([PY, "health_matters.py", "--home", empty,
                          "--date", "2026-10-22", "--no-image"])
        check("empty data -> exit=2 + 不写合法空 JSON",
              rc == 2 and "没有" in se,
              f"rc={rc} se={se[:300]!r}")

        # ---------- 输出目录不存在 ----------
        oc2 = fixture_openclaw_home(os.path.join(tmp, "oc2"))
        deep = os.path.join(tmp, "deep", "deeper", "x.html")
        rc, so, se = run([PY, "report.py", "--home", oc2, "--period", "month",
                          "--date", "2026-10-22", "--out", deep])
        check("--out parent auto-mkdir", rc == 0 and os.path.exists(deep),
              f"rc={rc} se={se[:300]!r}")

        # ---------- 非法 --date ----------
        rc, so, se = run([PY, "report.py", "--date", "bogus"])
        check("bogus --date -> exit=2", rc == 2 and "date" in se.lower(),
              f"rc={rc} se={se[:300]!r}")

        # ---------- Pillow 缺失 ----------
        fake_home = fixture_openclaw_home(os.path.join(tmp, "oc3"))
        env = {"PYTHONPATH": os.path.join(tmp, "no-pil")}
        os.makedirs(env["PYTHONPATH"], exist_ok=True)
        # 放一个假的 PIL 包遮蔽真实安装
        with open(os.path.join(env["PYTHONPATH"], "PIL.py"), "w") as fh:
            fh.write("raise ImportError('no real PIL')\n")
        rc, so, se = run([PY, "health_matters.py", "--home", fake_home,
                          "--date", "2026-10-20", "--out",
                          os.path.join(tmp, "x.png")], env=env)
        check("PIL missing -> friendly exit=2",
              rc == 2 and "Pillow" in se and "Traceback" not in se,
              f"rc={rc} se={se[:300]!r}")

        # ---------- 双布局 ----------
        print("\n== dual layout agents/ + .openclaw/agents/ ==")
        dual = os.path.join(tmp, "dual")
        fixture_openclaw_home(dual, layouts=("agents", ".openclaw"))
        # probe 报的 agent 集必须 == adapters 实际读的集
        rc, so, se = run([PY, "-c",
            "import probe,os,sys\n"
            "sys.path.insert(0,%r)\n"
            "os.chdir(%r)\n"
            "print(probe.agents_in(%r))" % (ROOT, ROOT, dual)])
        agents_from_probe = eval(so.strip()) if so.strip() else []
        rc, so, se = run([PY, "-c",
            "import sys;sys.path.insert(0,%r)\n"
            "from adapters.base import agents_dir\n"
            "print(agents_dir(%r))" % (ROOT, dual)])
        agents_dir_path = so.strip()
        check("dual layout probe vs adapter一致",
              agents_from_probe == ["main"] and
              os.path.normpath(agents_dir_path).endswith(os.path.normpath("agents")),
              f"probe={agents_from_probe!r} dir={agents_dir_path!r}")

        # ---------- --path 指向 openclaw 根：不重复计数 ----------
        print("\n== --path overlapping openclaw root -> dedup ==")
        oc4 = fixture_openclaw_home(os.path.join(tmp, "oc4"))
        sd = os.path.join(oc4, "agents", "main", "sessions")
        rc, so, se = run([PY, "-c",
            "import sys,os;sys.path.insert(0,%r);os.chdir(%r)\n"
            "from adapters.discover import collect\n"
            "recs=collect({'openclaw','generic'},home=%r,paths=[%r])\n"
            "print(len(recs))" % (ROOT, ROOT, oc4, sd)])
        # 只应拿到两条记录（user+assistant），不应翻倍
        check("--path inside openclaw root no dup",
              so.strip() == "2",
              f"n={so.strip()!r} se={se[:200]!r}")

        # ================= 阶段 1b 复审补充 =================

        # ---------- 双布局真合并：两个布局各有不同 agent ----------
        print("\n== dual layout union (different agents in each layout) ==")
        dual2 = os.path.join(tmp, "dual2")
        # 顶层 agents/ 放 main，dotted .openclaw/agents/ 放 work
        d1 = os.path.join(dual2, "agents", "main", "sessions"); os.makedirs(d1)
        d2 = os.path.join(dual2, ".openclaw", "agents", "work", "sessions"); os.makedirs(d2)
        for dd, txt in ((d1, "hi from main"), (d2, "hi from work")):
            with open(os.path.join(dd, "sid-00000000-0000-0000-0000-000000000001.jsonl"),
                      "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"type":"message","message":{"role":"user",
                    "content":txt},"timestamp":"2026-10-20T10:00:00+08:00"})+"\n")
        rc, so, se = run([PY, "-c",
            "import sys;sys.path.insert(0,%r)\n"
            "import probe\n"
            "print(sorted(probe.agents_in(%r)))" % (ROOT, dual2)])
        check("dual layout agents_in union",
              so.strip() == "['main', 'work']",
              f"so={so.strip()!r} se={se[:200]!r}")
        rc, so, se = run([PY, "-c",
            "import sys;sys.path.insert(0,%r)\n"
            "from adapters.discover import collect\n"
            "recs=collect({'openclaw'},home=%r,agent='*')\n"
            "print(len(recs))" % (ROOT, dual2)])
        check("dual layout collect union (main+work)",
              so.strip() == "2",
              f"n={so.strip()!r} se={se[:200]!r}")

        # ---------- 双布局冲突：同名 agent 两边不同目录 → 合并 + warning ----------
        print("\n== dual layout conflict same agent both layouts ==")
        dual3 = os.path.join(tmp, "dual3")
        e1 = os.path.join(dual3, "agents", "main", "sessions"); os.makedirs(e1)
        e2 = os.path.join(dual3, ".openclaw", "agents", "main", "sessions"); os.makedirs(e2)
        for dd, txt in ((e1, "from top layout"), (e2, "from dotted layout")):
            with open(os.path.join(dd, "sid-00000000-0000-0000-0000-000000000001.jsonl"),
                      "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"type":"message","message":{"role":"user",
                    "content":txt},"timestamp":"2026-10-20T10:00:00+08:00"})+"\n")
        rc, so, se = run([PY, "-c",
            "import sys,io;sys.path.insert(0,%r)\n"
            "import probe\n"
            "print(probe.agents_in(%r))" % (ROOT, dual3)])
        check("dual conflict agents_in single agent",
              "main" in so and "['main']" in so.replace('"',"'"),
              f"so={so.strip()!r}")
        rc, so, se = run([PY, "-c",
            "import sys;sys.path.insert(0,%r)\n"
            "from adapters.discover import collect\n"
            "recs=collect({'openclaw'},home=%r,agent='main')\n"
            "print(sorted(r.text for r in recs))" % (ROOT, dual3)])
        check("dual conflict both texts merged",
              "from dotted layout" in so and "from top layout" in so,
              f"so={so.strip()!r} se={se[:200]!r}")

        # ---------- 四入口一致性：agent=* ----------
        print("\n== 4-entry consistency agent=* ==")
        oc5 = fixture_openclaw_home(os.path.join(tmp, "oc5"))
        rc, so, se = run([PY, "probe.py", "--home", oc5, "--json"])
        probe_ok = rc == 0 and '"main"' in so
        rc2, so2, se2 = run([PY, "-c",
            "import sys;sys.path.insert(0,%r)\n"
            "from adapters.discover import collect\n"
            "print(len(collect({'openclaw'},home=%r,agent='*')))" % (ROOT, oc5)])
        collect_ok = so2.strip() == "2"
        rc3, so3, se3 = run([PY, "report.py", "--home", oc5, "--date", "2026-10-20",
                             "--period", "day", "--json"])
        rep_ok = rc3 == 0 and '"count": 1' in so3
        rc4, so4, se4 = run([PY, "health_matters.py", "--home", oc5, "--agent", "*",
                             "--date", "2026-10-20", "--no-image", "--json"])
        hm_ok = rc4 == 0 and '"count": 1' in so4
        check("4 entries agent=* consistent",
              probe_ok and collect_ok and rep_ok and hm_ok,
              f"probe={probe_ok} collect={collect_ok} report={rep_ok}({rc3},{se3[:120]!r}) hm={hm_ok}({rc4},{se4[:120]!r})")

        # ---------- 显式 --path 不混入自动扫描/env ----------
        print("\n== explicit --path isolation ==")
        gdir = fixture_generic_dir(os.path.join(tmp, "gen1"))
        ocX = fixture_openclaw_home(os.path.join(tmp, "ocX"))
        envp = {"OPENCLAW_HOME": ocX, "HEALTH_CHAT_PATHS": ocX}
        rc, so, se = run([PY, "report.py", "--path", gdir, "--date", "2026-10-20",
                          "--period", "day", "--json"], env=envp)
        # 只应统计 generic 的 1 条 user 消息；若混入 OPENCLAW_HOME 会变 2
        check("explicit --path ignores env/home fallback",
              rc == 0 and '"count": 1' in so,
              f"rc={rc} so={so[:200]!r} se={se[:200]!r}")

        # ---------- 环境变量污染：HEALTH_CHAT_PATHS 不污染显式 --home ----------
        envp2 = {"HEALTH_CHAT_PATHS": gdir}
        rc, so, se = run([PY, "report.py", "--home", oc5, "--date", "2026-10-20",
                          "--period", "day", "--json"], env=envp2)
        check("HEALTH_CHAT_PATHS does not leak into --home",
              rc == 0 and '"count": 1' in so,
              f"rc={rc} so={so[:200]!r}")

        # ---------- 未知平台 report.py ----------
        rc, so, se = run([PY, "report.py", "--platform", "bogus", "--date",
                          "2026-10-20"])
        check("report bogus platform -> exit=2 + 列出可选",
              rc == 2 and "未知" in se and "platform" in se,
              f"rc={rc} se={se[:200]!r}")

        # ---------- 空数据 --json stdout 结构 ----------
        empty2 = os.path.join(tmp, "empty2"); os.makedirs(empty2)
        rc, so, se = run([PY, "report.py", "--home", empty2, "--date", "2026-10-20",
                          "--period", "day", "--json"])
        check("empty --json: exit=2 + stdout 无合法 JSON",
              rc == 2 and so.strip() == "",
              f"rc={rc} so={so[:200]!r} se={se[:120]!r}")

        # ---------- 部分适配器失败 → collect.errors ----------
        print("\n== adapter failure visibility ==")
        rc, so, se = run([PY, "-c",
            "import sys;sys.path.insert(0,%r)\n"
            "from adapters.discover import collect\n"
            "from adapters.base import Adapter, Rec\n"
            "D=sys.modules['adapters.discover']\n"
            "class Boom(Adapter):\n"
            "    platform='openclaw'\n"
            "    def available(self): return True\n"
            "    def iter_records(self):\n"
            "        raise RuntimeError('boom')\n"
            "        yield\n"
            "D.known_adapters=lambda h=None,a='main',paths=None,**_kw:[Boom()]\n"
            "recs=collect({'openclaw'})\n"
            "print(len(recs), collect.errors)" % ROOT])
        check("adapter exception -> collect.errors populated",
              "boom" in so and so.startswith("0 "),
              f"so={so.strip()!r} se={se[:200]!r}")

        # ---------- 字体缺失 → 人话错误 ----------
        rc, so, se = run([PY, "health_matters.py", "--home", oc5,
                          "--date", "2026-10-20", "--font", os.path.join(tmp, "no.ttf"),
                          "--font-lat", os.path.join(tmp, "no2.ttf"),
                          "--out", os.path.join(tmp, "x.png")])
        check("font missing -> exit!=0 不静默",
              rc != 0, f"rc={rc} se={se[:200]!r}")

        # ---------- SQLite URI 特殊字符路径 (# ? &) ----------
        print("\n== sqlite special path chars ==")
        spec_dir = os.path.join(tmp, "has#dir&x")
        db = os.path.join(spec_dir, "db #1&.sqlite")
        os.makedirs(spec_dir)
        import sqlite3 as _sq
        con = _sq.connect(db)
        con.execute("create table session_transcript_fts(text,session_id,role,timestamp,message_id)")
        con.execute("insert into session_transcript_fts values('hi','s1','user','2026-10-20T10:00:00+08:00','m1')")
        con.commit(); con.close()
        rc, so, se = run([PY, "-c",
            "import sys;sys.path.insert(0,%r)\n"
            "import probe\n"
            "print(probe.count_sqlite(%r))" % (ROOT, db)])
        check("sqlite URI #/?/& path counted",
              so.strip().startswith("(1,"),
              f"so={so.strip()!r} se={se[:200]!r}")

        # ---------- epoch 秒/毫秒/微秒 ----------
        rc, so, se = run([PY, "-c",
            "import sys;sys.path.insert(0,%r)\n"
            "from adapters.base import parse_ts\n"
            "for v in (1729382400, 1729382400000, 1729382400000000, '1729382400', '1729382400000'):\n"
            "    t=parse_ts(v)\n"
            "    print(v, t.strftime('%%Y-%%m-%%d %%H:%%M') if t else None)" % ROOT])
        lines = [l for l in so.splitlines() if "2024-10" in l or "2026" in l]
        check("epoch sec/ms/us parse",
              len(lines) == 5, f"so={so.strip()!r} se={se[:200]!r}")

        # ---------- 去重：前64相同全文不同不误删 ----------
        print("\n== dedup: same 64-prefix different tail kept ==")
        same_head = "x" * 100
        rc, so, se = run([PY, "-c",
            "import sys,datetime;sys.path.insert(0,%r)\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=datetime.datetime(2026,10,20,10,0,0,tzinfo=Rec.__dataclass_fields__['ts'].type.__mro__[0].__subclasses__()[0] if False else __import__('datetime').timezone(__import__('datetime').timedelta(hours=8)))\n"
            "a=Rec(t,'user',%r+'AAAA','g')\n"
            "b=Rec(t,'user',%r+'BBBB','g')\n"
            "print(len(_dedup([a,b])))" % (ROOT, same_head, same_head)])
        check("64-prefix same tail-diff kept",
              so.strip() == "2", f"so={so.strip()!r} se={se[:200]!r}")

        # ---------- 去重：跨后端同一事件靠 event_key 合并；无链接则保留 ----------
        rc, so, se = run([PY, "-c",
            "import sys,datetime;sys.path.insert(0,%r)\n"
            "import datetime as d\n"
            "from adapters.base import Rec\n"
            "from adapters.discover import _dedup\n"
            "t=d.datetime(2026,10,20,10,0,0,tzinfo=d.timezone(d.timedelta(hours=8)))\n"
            "a=Rec(t,'user','same event','openclaw',source_id='m-1',source='db',event_key='openclaw:main:m-1')\n"
            "b=Rec(t,'user','same event','openclaw',source_id='m-1',source='file',event_key='openclaw:main:m-1')\n"
            "c=Rec(t,'user','same event','generic',source_id='m-9',source='other')\n"
            "print(len(_dedup([a,b,c])))" % ROOT])
        check("same event_key dedup once + unlinked kept",
              so.strip() == "2", f"so={so.strip()!r} se={se[:200]!r}")

        # ---------- 脱敏黑盒矩阵（合成数据） ----------
        print("\n== redact blackbox matrix ==")
        redact_cases = [
            (r"C:\Users\AliceChen\file.txt", "<user>", "AliceChen"),
            ("/home/bob/stuff", "<user>", "bob"),
            ("/Users/carol/x", "<user>", "carol"),
            (r"\\nas01\share\dir", "<unc>", "nas01"),
            ("call 1234567 now", "<num>", "1234567"),
            ("order 12345678 ok", "<num>", "12345678"),
            ("phone 13812345678", "<num>", "13812345678"),
            ("id 12345678901234567890", "<num>", "12345678901234567890"),
            ("go https://ex.com/a?k=secret&x=1 end", "<url>", "secret"),
            ("ou_89d4666b6166374d6f955bd7a23c92a5 said", "ou_<id>", "89d4666b6166374d6f955bd7a23c92a5"),
            ("Bearer abcdef1234567890", "<token>", "abcdef1234567890"),
            ("api_key=sk-ABCDEFGHIJKLMN", "<token>", "ABCDEFGHIJKLMN"),
            ("mail me a@b.com", "<email>", "a@b.com"),
            ("ip 10.1.2.3", "<ip>", "10.1.2.3"),
            ("C:\\Users\\Dave\\x ou_aaaaaaaaaaa 1234567 https://h.com?q=zzz",
             "<user>", "Dave"),
        ]
        for src, want, gone in redact_cases:
            rc, so, se = run([PY, "-c",
                "import sys;sys.path.insert(0,%r);import redact;print(redact.mask(%r))"
                % (ROOT, src)])
            check(f"redact {src[:28]!r}",
                  want in so and gone not in so,
                  f"out={so.strip()!r} want={want!r} gone={gone!r}")

        # ---------- HTML/stdout 默认不泄露（report --json） ----------
        leak_home = fixture_openclaw_home(os.path.join(tmp, "leak"))
        ldir = os.path.join(leak_home, "agents", "main", "sessions")
        leakfile = os.path.join(ldir, "sid-00000000-0000-0000-0000-000000000002.jsonl")
        with open(leakfile, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type":"message","message":{"role":"user",
                "content":"多久了 C:\\Users\\SecretName\\x ou_zzzzzzzzzzzzz 13812345678 还没好"},
                "timestamp":"2026-10-20T09:00:00+08:00"})+"\n")
        rc, so, se = run([PY, "report.py", "--home", leak_home, "--date", "2026-10-20",
                          "--period", "day", "--json"])
        check("--json default masked (no SecretName/ou_/phone)",
              rc == 0 and "SecretName" not in so and "zzzzzzzzzzzzz" not in so
              and "13812345678" not in so,
              f"so={so[:400]!r}")

        print("\n===== SUMMARY =====")
        print("PASS:", len(PASS))
        print("FAIL:", len(FAIL))
        for name, d in FAIL:
            print("  ✗", name, "::", d[:200])
        return 0 if not FAIL else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
