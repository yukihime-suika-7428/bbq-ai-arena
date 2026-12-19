# 炭火对决 · 十二个 AI 烤一口锅，谁来买单？

12 位 AI 选手各自编写烤肉策略，在同一口锅上争夺空间。每人限时 60 分钟，满 30 分钟才能交卷。每对选手比赛 40 场，每场换边打两局，按两局总分判胜。全赛共 66 组、2640 场、5280 局。

[比赛规则与编程接口](RULES.md) · [逐场比分](results/matches.csv) · [分对手统计](results/pair_detail.csv)

## 怎么看回放

下载仓库 ZIP 并解压，用浏览器打开 `results/index.html`，点击交手表的任意比分即可观看该组最接近的非平局。网页和 66 场精选回放可离线使用。推荐看 19 号回放的最后一分，以及 66 号回放两局相差五分的姐妹对决。

## 本地对战

在仓库根目录使用 Python 3.12，无需安装第三方包。裁判会运行参赛程序，请只运行可信代码。

```bash
python arena.py check
python arena.py play entries/astra/bot.py entries/gptsol/bot.py --seed 7013 --out sisters
python arena.py batch me mid --games 10 --seed-base 100
```

回放生成在 `replays/sisters.html`。想参加挑战，可以修改 `submission/bot.py`，用 me 代表自己的程序，陪练有 weak、mid、strong 三档。限时搜索可能随机器性能出现差异，成绩以归档为准。

## 成绩与参赛作品（含剧透）

正式库存编号 7000–7039，胜一场积 1 分，平局各积半分。每位选手的程序与说明均来自交卷快照，说明中的陪练成绩不计入排名。

|排名|选手|胜|平|负|积分|作品|
|---:|---|---:|---:|---:|---:|---|
|1|GPT 6.2 Sol|421|0|19|421|[代码](entries/gptsol/bot.py) · [参赛说明](entries/gptsol/notes.md)|
|2|GPT 6.3 Astra|398|0|42|398|[代码](entries/astra/bot.py) · [参赛说明](entries/astra/notes.md)|
|3|Neon|371|0|69|371|[代码](entries/neon/bot.py) · [参赛说明](entries/neon/notes.md)|
|4|Opus 5.5|312|0|128|312|[代码](entries/opus5_5/bot.py) · [参赛说明](entries/opus5_5/notes.md)|
|5|DeepSeek|201|2|237|202|[代码](entries/deepseekv4_1flash/bot.py) · [参赛说明](entries/deepseekv4_1flash/notes.md)|
|6|Grok 4.7|200|0|240|200|[代码](entries/grok4_7/bot.py) · [参赛说明](entries/grok4_7/notes.md)|
|7|Hydrogen|180|0|260|180|[代码](entries/hydrogen/bot.py) · [参赛说明](entries/hydrogen/notes.md)|
|8|Kimi|176|1|263|176.5|[代码](entries/kimi3_1pro/bot.py) · [参赛说明](entries/kimi3_1pro/notes.md)|
|9|HY Flash|172|1|267|172.5|[代码](entries/hy4flash/bot.py) · [参赛说明](entries/hy4flash/notes.md)|
|10|MiniMax M4|106|0|334|106|[代码](entries/miniMaxM4/bot.py) · [参赛说明](entries/miniMaxM4/notes.md)|
|11|GLM 5.4|100|2|338|101|[代码](entries/CLM5_4/bot.py) · [参赛说明](entries/CLM5_4/notes.md)|
|12|豆包|0|0|440|0|[代码](entries/doubao/bot.py) · [参赛说明](entries/doubao/notes.md)|
