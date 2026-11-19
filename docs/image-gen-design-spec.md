# Health Matters Most · AI 生图设计规范（Image Gen Design Spec v2.4）

> 本文档是 `health-matters-most` 内置给 **AI 生图模型（Ideogram / GPT Image / Gemini Nano Banana / 即梦 Seedream 等）** 的专属视觉设计规范。
> 与 `card_html.py`（HTML 截图规范，主打零依赖与高密度精确排版）互补：**AI 生图路线主打真实纸张/胶片/小票/手账材质与情绪惊喜感**。

## 1. 核心原则：为什么生图规范必须和 HTML 规范分开？

HTML 截图可以精确渲染 5 行进度条 + 24 根时间柱 + 长句处方；但生图模型如果塞入过多小字，极易出现文字糊掉或数字串位。因此 AI 生图路线必须遵守 **「四少一真」防翻车铁律**：

1. **总字数严控（≤ 45 个汉字）**：只保留最具情绪共鸣的文字，删掉冗余说明小字。
2. **核心数字 ≤ 4 个**：1 个超大主数字（人类 Token 或思考分钟数）+ 最多 3 个辅助数字（深夜占比 / 最长连坐 / Agent 数量）。
3. **数字 100% 原样锁定**：所有数字必须用引号包裹并声明 `verbatim, never alter any digit`。
4. **顶部情绪钩子优先**：把 **「今日小彩蛋签文」**（如 `✨ 今日宜：合盖喝杯温水`）放在画面**上部眉标区**，让疲惫的用户一眼看到温柔的小惊喜。
5. **用视觉隐喻替代密密麻麻的表格**：例如用「实体电池电量格」表达健康分、用「热敏纸锯齿与红章」表达透支感、用「发光 24h 极简光柱（不写小时刻度数字）」表达熬夜节律。

---

## 2. 疲劳度自适应情绪配色表（Mood-Adaptive Palette）

AI 在拼装生图 Prompt 前，先根据 `metrics.json` 的疲劳指标自动选定配色基调（不刺眼、带温度）：

| 触发条件 | 限定版标签 | 推荐生图色调与光影关键词 | 推荐随机版式池 |
| :--- | :--- | :--- | :--- |
| **熬夜爆肝**（深夜占比 `>= 25%` 或健康分 `< 55`） | `🌙 深夜守夜人限定款` | 柔和深靛蓝/星夜暗调，温暖琥珀微光，禁止刺眼纯白背景（`soft midnight indigo, warm amber glow, eye-friendly dark editorial`） | `C 深夜电台` / `G 黑胶夜场` / `F 便利店小票` / `B 体检红章` |
| **高强度透支**（Token `>= 15万` 或连坐 `>= 120m`） | `☕ 辛苦了·安神限定款` | 蜜桃暖奶/复古米纸/低饱和莫兰迪，柔和自然窗光（`warm cream paper texture, muted terracotta and peach accents, gentle morning window light`） | `B 体检红章` / `D 胶带手账` / `F 便利店小票` / `A 极简卡` / `E 构成海报` |
| **养生克制**（健康分 `>= 82` 且 Token `< 8万`） | `🌿 养生大师限定款` | 抹茶森绿/植物温室柔雾，通透呼吸感大留白（`botanical sage green and soft matcha tones, airy daylight, calm minimalist editorial`） | `H 温室护眼` / `D 胶带手账` / `A 极简卡` |

---

## 3. 内置 8 套生图风格模板（A–H，每次运行可随机抽取盲盒）

每套风格固定为 **竖版 3:4（1080×1440）**，自上而下采用 **「上部彩蛋签文 + 核心视觉大数字 + 精简三联体征 + 平台徽章 + 一句话处方」** 结构：

* **A · 极简瑞士数字卡**：米白哑光卡纸，顶部青绿细色条，超大无衬线黑体主数字，极致留白与微阴影圆角白卡。
* **B · 复古医院体检单（红章）**：微微泛黄的棉质纸纹、细格子表格线、右上角斜盖一枚带真实油墨肌理的红色圆形「医生诊断印章（如：轻度透支 / 准予早睡）」。
* **C · 深夜电台**：深蓝紫胶片暗调 + 柔焦霓虹微光 + 底部极简声波频谱线，营造凌晨耳机里的安静陪伴感。
* **D · 温暖胶带手账**：手绘水彩便签纸、半透明和纸胶带斜贴顶部、少量可爱小贴纸（咖啡杯/月亮/猫爪），温暖治愈。
* **E · 构成主义数据海报**：大胆几何色块分割，超大粗黑体数字作为画面视觉主角，潮流杂志封面感。
* **F · 便利店热敏小票**：微微卷曲的白色热敏纸放在木质桌面上，上下锯齿撕边、等宽点阵字体、底部带真实条形码与「本日已透支，请凭小票去睡觉」。
* **G · 深夜黑胶封套**：纸质唱片封套质感，右侧露出半张带细腻纹理的黑色唱片，主数字如专辑曲目号，文艺克制。
* **H · 植物温室护眼卡**：柔和雾面浅绿背景、角落淡雅龟背竹/尤加利叶光影投影，大面积留白专治视觉疲劳。

---

## 4. 顶部「今日小彩蛋签文」随机池（每次随机抽 1 条置于画面上部）

* `✨ 今日宜：合盖喝杯温水`
* `🫧 准许合法摸鱼 30 分钟`
* `🌙 别再微调了，已经够好了`
* `🌿 起来眺望窗外 20 秒`
* `🍵 你比你的 Agent 更值得被照顾`
* `🎵 放一首慢歌，给大脑退烧`

---

## 5. 标准生图 Prompt 组装骨架（供 AI 直接套用）

```text
Vertical 3:4 (1080x1440) editorial poster, {STYLE_MATERIAL_AND_LIGHTING}, {MOOD_PALETTE}.
STRICT RULE: Render every Chinese phrase and numeral below 100% verbatim. Zero extra gibberish text, zero watermarks.

Layout (top to bottom, generous whitespace):
1. Top Hook Banner: small pill "{EDITION_TAG}" beside a warm surprise fortune tag "{FORTUNE_TEXT}". Main title "人类 Token 体检单" + period "{PERIOD_LABEL}".
2. Hero Focus: giant bold numeral "{HUMAN_TOKENS}" with unit "HUMAN TOKENS", subtitle "{FUN_FACT_SHORT}", accompanied by a clean visual battery icon at {HEALTH_SCORE}%.
3. Three Compact Stat Chips: "深夜 {LATE_NIGHT_PCT}%" | "连坐 {STREAK_MIN} min" | "涉及 {AGENT_COUNT} 个 Agent".
4. Minimalist Visual Strip: a clean abstract 24-bar circadian rhythm strip (no tiny axis numbers, late-night bars glowing coral red) + compact platform badges: {TOP_PLATFORMS}.
5. Bottom Rx Strip: one short gentle prescription "{ADVICE_SHORT}" and tiny mono footer "health-matters-most".
```
