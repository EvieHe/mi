# 微信表情合集｜2026-12-26

已准备 7 套独立候选专辑，合计 66 张建议投稿表情、35 张投稿配套图（每套 5 张），另有原图、备选、逐图含义词与简介。所有图像沿用此前交付版本；公开同步版仅省去后台互动统计。尚未实际在微信提交或审核通过。

## 本地 Agent 使用方式

从仓库根目录运行：

```bash
git fetch origin assets/wechat-stickers-20261226
git worktree add --detach ../mi-wechat-20261226 origin/assets/wechat-stickers-20261226
cd ../mi-wechat-20261226/wechat-stickers/2026-12-26
python3 prepare.py
```

然后让本地 Agent 读取本目录的 `AGENT_PROMPT.md` 并执行；其素材位置为 `prepared/`。重复执行 prepare.py 不覆盖已存在且内容不同的文件。

|编号|专辑|建议投稿表情|
|---|---|---:|
|01|咪把天聊死了|10|
|02|咪要正常冰|8|
|03|咪的损友日常|9|
|04|咪的高敏日常|9|
|05|咪在职场添堵|10|
|06|咪来应聘了|10|
|07|咪的干饭日常|10|

- `packs/`：七个独立 ZIP，内含原图、适配稿、备选及投稿元数据。
- `manifest.json`：文件名、专辑名、表情数量、配套图数量、字节数与 SHA-256。
- `AGENT_PROMPT.md`：本地 Agent 完整任务说明。
- `prepare.py`：校验并解包，无需第三方依赖。
- `prepared/`：运行后生成的本地工作目录，不需要提交到仓库。

微信表情开放平台：https://sticker.weixin.qq.com/ 。实际投稿规格、审核要求及变现资格以平台当前规则为准。请如实标注 AI 来源。

本目录只存素材与任务说明，不涉及工作台或其部署。
