---
name: mi-workbench
description: 操作咪的碎碎念素材工作台 mi.eviehe.cn。用户提到发到工作台、批量建稿、读取审批、查看原图、补标题正文候选、补图、上传帖子成品时使用，优先走 Agent API。小红书发布和定时另行处理。
---

# 咪的工作台

用同目录 scripts/mi.py。仓库根目录执行以下命令，只有 GitHub 连接器时先从 EvieHe/mi 的 main 取脚本到临时目录。Python 3.10+，超出审核图限制的本地图片需要 Pillow。清单、图片和返回的私人稿件放在仓库外。

## 先查再写

```sh
MI=.agents/skills/mi-workbench/scripts/mi.py
python3 "$MI" reviews
python3 "$MI" reviews --id "$DRAFT_ID"
python3 "$MI" catalog --category 打工 --offset 0
python3 "$MI" image "$IMAGE_REF" /tmp/mi-reference.jpg
```

- 通过运行环境的密钥管理安全注入 MI_REVIEW_TOKEN。授权入口在「稿件审核 → Agent 接口授权」，有效期 30 天。重新生成会撤销原令牌。缺失或 401 时先完成本地清单和预检，说明缺少的授权，不自行重签，不要求把令牌贴进聊天，不读浏览器 Cookie，不在仓库、参数、日志中存密钥。只有用户明确要求时才用页面逐条操作。
- 目录按 nextOffset 翻页。只下载目标素材的 imageRef 或审核行的 image。核对同名稿、已归档标记、用户自定义、首图及审批意见。已提交稿读取 final 和最终顺序，不用候选覆盖。新选题参考 prompts/title-guide.md。
- 一图一帖对应多个 items，各一行。图集是一条 item，rows 按顺序排列。新稿 key 用稳定的项目、批次和图号，重试保持不变。不要按标题变动重建。第一套推荐，标题与正文按相同顺序各最多 12 项，可显式传 title 和 body 覆盖默认首项。每行从 file、materialId、已有关联的 image 三选一，也支持纯文字。file 相对清单目录，自动生成审核预览，原图保留。

## 写入示例

create 的 JSON 清单如下。每批 1–20 稿，1–60 行/稿，预览 ≤512 KiB/张，请求 ≤12 MiB。超出总量按稿件拆批，单篇过大可先建文字行再分批补图。

```json
{"items":[{"key":"mango-20261230-window-01","titleOptions":["我妈问我辞职以后打算干嘛","人，你说咱俩咋就混成这样了"],"bodyOptions":["上午坐这个窗户，下午坐对面那个。","现在一个坐窗台，一个在上班偷看坐窗台的。"],"tags":"#咪的碎碎念 #打工人","rows":[{"text":"窗台发呆","visual":"保留无字原图","file":"01.png"}]}]}
```

```sh
python3 "$MI" create /tmp/mi-batch.json
python3 "$MI" create /tmp/mi-batch.json --apply
```

所有写命令默认仅本地预检。用户已要求入库时自行核对后加 --apply。create 固定 revision=0，只新增。已有稿件改用以下命令替换 create，使用刚读到的真实 id 和 revision。

- options 追加候选，示例 {"items":[{"id":"稿件UUID","revision":1,"titleOptions":["另一个标题"],"bodyOptions":["对应正文"]}]}。服务端按列去重，留意重复项造成配对错位。
- images 补图，示例 {"items":[{"id":"稿件UUID","revision":2,"rows":[{"index":0,"file":"01.png"}]}]}。index 从零开始，先核对行内容，仅在明确要求替换时改已有图。
- post 仅在明确要求新增「帖子成品」时使用独立的一次性 MI_INGEST_TOKEN。示例 {"title":"选定标题","body":"选定正文","tags":["猫咪"],"images":["01.png"]}。上传 1–30 张原图，每张 ≤8 MiB，ZIP ≤128 MiB。核对回执 id 和 count，不能用审核令牌代替。超时不自动重传。

审核写入后脚本自动回读，比对回执、版本、候选和本地预览哈希。409、网络中断或回读异常先查实际结果，禁止盲重试或换 key 绕过冲突。只报告已验证的数量、状态和工作台链接 https://mi.eviehe.cn/#drafts 。不替用户审批，不把入库视作授权发布。
