# -*- coding: utf-8 -*-
"""默认脱敏层（阶段 2d 加强版）。

目标：报告的「典型原声」证据片段默认不再携带最敏感的机器可定位信息——
绝对路径里的用户名、URL（整串及 query）、手机号/订单号等数字串、
open_id、Bearer/Basic token / API key / JWT、云厂商/包管理器 token、
连接串密码、邮箱、IPv4/IPv6。
**不是**完整的隐私架构：raw/safe 全套分级输出留给阶段 2（见 README TODO）。

默认脱敏；调用方传 ``raw=True`` 可关闭（--raw 开关）。

覆盖矩阵（fixtures 见 tests/run_regressions.py + tests/run_phase2d.py，
均为合成数据，非真实用户数据）：
  * 数字串：7 位 / 8 位 / 11 位手机号 / 20 位订单号（含 - 分隔）
  * URL：整串替换为 <url>（query 一并不留）
  * 路径：Windows C:\\Users\\<name>、POSIX /home/<name>、macOS /Users/<name>、
    UNC \\\\server\\share、临时目录 %TEMP%/<name>/AppData/Local/Temp
  * OpenID：ou_/oc_/on_/om_ 前缀
  * HTTP 凭据：Authorization: Bearer/Basic、X-Api-Key
  * JWT：eyJ… 三段
  * 云厂商：AWS Access Key (AKIA/ASIA)、Secret Access Key
  * 代码托管：ghp_/gho_/ghu_/ghs_/ghr_/glpat-（GitHub/GitLab PAT）
  * 包管理器：npm_、pypi- token
  * 通用字段：secret= / password= / passwd= / pwd= / api_key= / token=
  * 连接串：scheme://user:pass@host（pass 段单独掩）
  * 邮箱：普通 + 含 +alias / 数字前缀变体
  * IP：v4 与 v6
  * 组合：同一句里多种敏感信息全部命中
"""
import re

# URL：整串（含 query）→ <url>。先于路径规则跑，避免 http://home/x 被误拆。
_RE_URL = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.\-]*://[^\s'\"<>)\\]{2,}")

# Windows 绝对路径里的用户名：C:\Users\<name>\ → C:\Users\<user>\
_RE_WIN_USER = re.compile(
    r"(?i)\b([a-z]:[\\/]+users[\\/]+)[^\\/\s]{1,64}([\\/])")
# Windows 临时目录里的用户名：C:\Users\x\AppData\Local\Temp → 命中上条即可；
# 再兜 AppData 段，防止自定义 profile 位置。
_RE_WIN_APPDATA = re.compile(
    r"(?i)\b([a-z]:[\\/]+[^\s\\/]{1,64}[\\/]+)appdata([\\/])")
# POSIX 家目录 / 临时目录用户名
_RE_POSIX_HOME = re.compile(r"(?<![\w/])/(home|root)/[^/\s]{1,64}")
_RE_MAC_HOME = re.compile(r"(?<![\w/])/Users/[^/\s]{1,64}")
_RE_POSIX_TMP = re.compile(r"(?<![\w/])/(tmp|var/tmp)/[^/\s]{1,64}")
# Windows 环境变量临时路径：%TEMP% / %TMP% / %LOCALAPPDATA%\Temp
_RE_WIN_ENV_TMP = re.compile(r"(?i)%(?:temp|tmp|localappdata)%[^\s'\"<>]{0,200}")
# Windows 机器级临时目录（无用户名的路径也要掩——路径本身即定位信息）
_RE_WIN_TMP = re.compile(r"(?i)\b[a-z]:[\\/]+(?:windows[\\/]+)?temp[\\/]+[^\s'\"<>]{1,200}")
# UNC 路径：\\server\share → <unc>
_RE_UNC = re.compile(r"(?<![\\/])\\\\[^\\/\s]{1,64}(?:[\\/]+[^\\/\s]{1,64})+")
# open_id / 租户 id（ou_ oc_ on_ om_ 前缀）
_RE_OPEN_ID = re.compile(r"\b(ou|oc|on|om)_[0-9a-zA-Z]{8,}\b")

# ---------- HTTP 凭据 ----------
# Authorization: Bearer xxx / Basic xxx（含 "Authorization:" 前缀字段名）
_RE_AUTH_HEADER = re.compile(
    r"(?i)\b(authorization|x-api-key|x-auth-token)\s*[:=]\s*"
    r"(bearer|basic|token)\s+[A-Za-z0-9_\-.=+/]{6,}\b")
# 裸 Bearer / Basic / sk-（没写字段名，直接 token 形式）
_RE_TOKEN = re.compile(
    r"(?i)\b(bearer\s+|basic\s+|token[\s:=]*|api[_-]?key[\s:=]*|secret[\s:=]*|sk-)"
    r"[A-Za-z0-9_\-.+/=]{6,}\b")
# JWT：eyJ… 三段式（payload 与 signature 允许 base64url 字符）
_RE_JWT = re.compile(
    r"\beyJ[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-.=+/]{4,}\b")

# ---------- 云厂商 / 平台 token ----------
# AWS Access Key ID：AKIA / ASIA 前缀 + 16 位大写字母数字
_RE_AWS_KEY = re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}\b")
# AWS Secret Access Key 字段：secret_access_key=xxx 或 aws_secret=xxx
_RE_AWS_SECRET_FIELD = re.compile(
    r"(?i)\b(aws_secret_access_key|aws_secret|secret_access_key)"
    r"[\s:=]+[A-Za-z0-9/+=]{30,}\b")
# GitHub PAT：ghp_/gho_/ghu_/ghs_/ghr_ + 至少 30 位
_RE_GH_PAT = re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")
# GitLab PAT：glpat- + token
_RE_GITLAB_PAT = re.compile(r"\bglpat-[A-Za-z0-9_\-]{15,}\b")
# npm token：npm_ + 36 位
_RE_NPM_TOKEN = re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b")
# pypi token：pypi- + base64-ish（值可能很长，宽松上限）
_RE_PYPI_TOKEN = re.compile(r"\bpypi-[A-Za-z0-9_\-]{15,}\b")
# Slack / Discord / Telegram token 形态
_RE_SLACK_TOK = re.compile(
    r"\b(?:xox[baprs]|xapp)-[A-Za-z0-9\-]{10,}\b")
_RE_TG_TOK = re.compile(r"\b\d{8,10}:[A-Za-z0-9_\-]{30,}\b")

# ---------- 通用字段密码/凭据 ----------
# key=value / key: value 形式的 secret/password/pwd/passwd/api_key/token
# 字段名常见变体（含下划线、连字符），值不许空白。
# 阶段 2f 扩展：
#   * 允许字段名后带 ``%3D`` / ``%3d``（URL 编码 ``=``）——Web 日志 / query
#     里的 ``password%3Dfoo`` 会被脱敏。
#   * 允许 JSON 形态 ``"secret":"v"`` —— 冒号两侧允许 ``"``、
#     ``\"`` 或 ``'``，值收尾同号引号才会吞；值含 ``\\"`` / ``\\uXXXX``
#     转义时照样匹到最近的真收尾引号。
_RE_SECRET_FIELD = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|secret_key|api_secret|"
    r"private_key|client_secret|access_token|refresh_token|auth_token)"
    # 三种分隔：裸 key=value / key: value、URL 编码 key%3Dvalue、
    # JSON "key":"value" 或 'key':'value'（引号可同色）
    r"(?:[\s]*[:=][\s]*|[\s]*%3[dD][\s]*|[\"']?[\s]*:[\s]*[\"'])"
    r"([\"']?)"
    # 值：非空白非引号（允许 \" \\ \\uXXXX 转义字序列内部字符）
    r"((?:\\[\"'\\/bfnrtu0-9a-zA-Z]|[^\s\"'<>]){4,})")

# URL 编码形式的裸 token（无字段名），如 ``?key%3Dsk-…`` 后续段
# 或者 ``%3D`` 后接长 token 的形态。先处理 ``<field>%3D<val>`` 由上面规则抓，
# 这里兜裸 ``%3D<val>`` 且 val 有已知 token 前缀（sk-/ghp_/eyJ 等）的情况。
_RE_URLENC_TOKEN = re.compile(
    r"(?i)%3[dD]((?:sk-|ghp_|gho_|ghs_|ghr_|glpat-|npm_|pypi-|xox[baprs]-|"
    r"xapp-|eyJ|AKIA|ASIA)[A-Za-z0-9_\-.%]{6,})")


def _urlenc_token_sub(m):
    return "%3D<urlenc-token>"


def _secret_field_sub(m):
    field, quote, value = m.group(1), m.group(2), m.group(3)
    # 同号引号才吞掉；不配对的引号就只吃 value
    if quote and value.endswith(quote):
        value = value[:-1]
    return "%s=%s<secret>%s" % (field, quote, quote)

# 连接串里的密码段：scheme://user:pass@host
# 例：postgres://u:p@h、mysql://root:abc@localhost/db、redis://:pass@host
# 我们只掩「:pass@」段。密码里可能出现 @ ——取「最后一个 @」前面的整个
# user:pass 段、只留 :user: 后第一个 @ 之前为密码区段太保守，改成：
# 在 :// 与最后一个 @ 之间所有「:xxx@」都掩。先按「最后一个 @」找边界，
# 再在头部里把 :password 段掩掉。
# 简化做法：所有「scheme://userinfo@」都掩为 <url>（完整 URL 含密码），
# 但单独掩 :password@ 部分会泄漏 user。所以整体掩，同时另设规则掩
# 密码段中间部分（:user:pw@ → :user:<pw>@）。
_RE_CONN_PASS_FULL = re.compile(
    r"\b([a-zA-Z][a-zA-Z0-9+.\-]*://[^\s'\"<>@]{1,64}:)"
    r"[^\s'\"<>@]{1,200}(?=@)")
# 单独掩中间「@剩余」中残留（如果密码本身含 @，掩到第一个为止）
_RE_CONN_TAIL = re.compile(
    r"\b[a-zA-Z][a-zA-Z0-9+.\-]*://[^\s'\"<>@]{1,64}:<pw>[^\s'\"<>]{0,200}")

# ---------- 标识符 / 通用凭据 ----------
# 长十六进制 token（>=32 位 hex）
_RE_HEX_TOKEN = re.compile(r"(?<![\w.])[0-9a-fA-F]{32,}(?![\w.])")
# 长数字串：7 位起（覆盖 7/8/11/20 位；手机号、订单号、身份证段）。
# 两侧不许贴数字或小数点，避免把版本号/小数误掩。
_RE_LONG_NUM = re.compile(r"(?<![\d.])(\d[\d\-]{5,}\d)(?![\d.])")
# IP v4
_RE_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# IP v6（简化：覆盖 :: / 2001:db8::/32 等完整形与压缩形，足够挡泄漏）
# IPv6 完整形与压缩形（含 ::1 / fe80::1 等单段压缩）
_RE_IPV6 = re.compile(
    # 首选：含 :: 的压缩形（优先最长，先吃整段）
    r"\b(?:[0-9a-fA-F]{1,4}:){1,7}:(?:[0-9a-fA-F]{1,4}:){0,6}[0-9a-fA-F]{0,4}\b|"
    # 完整 8 段
    r"\b(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}\b|"
    # 裸 :: 或 ::1 / ::ffff:1.2.3.4 型（两侧不能贴 hex 或冒号）
    r"(?<![0-9a-fA-F:])::(?:[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{1,4}){0,6})?(?![0-9a-fA-F:])")
# 邮箱（含 +alias、点号、数字前缀）
_RE_EMAIL = re.compile(
    r"\b[\w.+\-]{1,64}@[\w\-]{1,64}(?:\.[\w\-]{1,64})+\b")


def mask(s, raw=False):
    """返回脱敏后的字符串；raw=True 时原样返回。"""
    if raw or s is None:
        return s
    s = str(s)
    # 连接串先掩密码段（含 :// 的串会被 _RE_URL 整串吃掉，先单独处理）
    s = _RE_CONN_PASS_FULL.sub(r"\1<pw>", s)
    # 若密码含 @ 导致上步只掩到第一个 @，这里把残留的尾巴吃掉
    s = _RE_CONN_TAIL.sub("<url>", s)
    # URL 掩整串（含 query 一起换），否则 query 里的 token/path 会漏
    s = _RE_URL.sub("<url>", s)
    # 平台/厂商 token：在通用 token 规则前先掩，避免被通用 secret 截断
    s = _RE_GH_PAT.sub("<gh-token>", s)
    s = _RE_GITLAB_PAT.sub("<gl-token>", s)
    s = _RE_NPM_TOKEN.sub("<npm-token>", s)
    s = _RE_PYPI_TOKEN.sub("<pypi-token>", s)
    s = _RE_SLACK_TOK.sub("<slack-token>", s)
    s = _RE_TG_TOK.sub("<tg-token>", s)
    s = _RE_AWS_KEY.sub("<aws-key>", s)
    s = _RE_AWS_SECRET_FIELD.sub(r"\1=<aws-secret>", s)
    s = _RE_JWT.sub("<jwt>", s)
    # HTTP 凭据 / 通用 secret 字段 / 裸 token
    s = _RE_AUTH_HEADER.sub(r"\1: <auth>", s)
    s = _RE_SECRET_FIELD.sub(_secret_field_sub, s)
    s = _RE_URLENC_TOKEN.sub(_urlenc_token_sub, s)
    s = _RE_TOKEN.sub("<token>", s)
    # 路径类
    s = _RE_WIN_USER.sub(r"\1<user>\2", s)
    s = _RE_POSIX_HOME.sub(r"/\1/<user>", s)
    s = _RE_MAC_HOME.sub("/Users/<user>", s)
    s = _RE_POSIX_TMP.sub("/<p>", s)
    s = _RE_WIN_ENV_TMP.sub("<tmp>", s)
    s = _RE_WIN_TMP.sub("<tmp>", s)
    s = _RE_UNC.sub("<unc>", s)
    # 标识符 / 凭据
    s = _RE_OPEN_ID.sub(r"\1_<id>", s)
    s = _RE_HEX_TOKEN.sub("<hex>", s)
    # 联系方式 / 网络定位
    s = _RE_EMAIL.sub("<email>", s)
    s = _RE_IPV6.sub(lambda m: "<ipv6>", s)
    s = _RE_IPV4.sub("<ip>", s)
    s = _RE_LONG_NUM.sub("<num>", s)
    return s
