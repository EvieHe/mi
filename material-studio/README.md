# 咪的素材工作台 V0.1
## 已实现
- 逐图原梗、来源原帖与页码、参考图、作者、笔记点赞/收藏/评论与当前粉丝、核验日期。
- 搜索、自动主题分类（基于文本规则）、低粉高赞筛选、排序。
- 待筛选/喜欢/待生成/已生成/暂不做，编辑标签及生成备注。
- 单条新增、批量 JSON 导入与去重、导出备份、导出待生成任务。
- 桌面及手机响应式；线上 SQLite 保存，独立用户密码认证。
- 首批真实核验 3 个来源、6 张图。参考图仅供私人研究，请勿直接发布或商用；每条保留原帖链接。
- 点赞与收藏是**整篇笔记**数据，不是单图；当前粉丝不是发帖时粉丝。10万+采用100000下限排序。主题规则初版，可编辑标签。
## 线上部署
现有腾讯云主机由有权限的 Agent/用户 SSH 登录；请先确认目标主机和现有服务、端口，再上传本目录至新独立路径（如 ~/mi-material-studio）。
执行 `bash deploy.sh`。脚本创建随机密码和 Docker Compose 独立服务，默认绑定 127.0.0.1:8765，不修改现有代理、DNS、防火墙或其他项目。
通过已有安全 SSH 隧道接入（本地运行 `ssh -N -L 8765:127.0.0.1:8765 ubuntu@<确认后的IP>`），再访问 http://127.0.0.1:8765。账号和密码以服务器本地 .env 为准；不要把密码粘贴到聊天/公开仓库。
若需要手机直接访问，需在已有的 HTTPS 反向代理中新增独立子域名（例如 mi.eviehe.cn），确认 DNS、TLS 并保留认证。未配置 HTTPS 前不得直接公开端口；Basic Authentication 应仅在 SSH 隧道或 HTTPS 中使用。
健康检查 http://127.0.0.1:8765/healthz；备份 SQLite 可通过页面导出备份或在停止本服务后备份命名卷。
## 素材流转
Agent 从平台合法可见内容中筛选，逐图核验准确文案及画面，输出 JSON 数组，每条至少 text；可选 id, category, tags, author, title, url, page, likes, saves, comments, followers, image, visual, verified。导入自动分类和去重；核验日期只填写实际核验。参考图可上传本地图片作为 data URL，不依赖临时 CDN。
标记待生成后导出 JSON 给图片生成 Agent；只生成已选项，保持粉鼻炸毛橘猫与真实随手拍，原图仅研究，不原样搬运。完成后在工作台标记已生成。
本版本没有无人值守的第三方网站抓取、定时自动发现、OCR 服务或图片生成 API，未执行未经授权的爬虫。后续可在有合法访问渠道后接入任务调度、OCR 和模型生成队列；目前由 Agent 按需检索并批量导入。
## 本地测试（不需要 Docker）
`MI_PASSWORD='replace-with-long-private-password' python3 server.py`，浏览器访问 http://127.0.0.1:8765，用户 mi。开发默认仅本机监听。


## 独立 mi 仓库部署
工作流在 EvieHe/mi 的 main 分支，仅响应 material-studio/** 和专用 workflow 修改。使用 mi-material-studio 环境：变量 TENCENT_SSH_HOST、TENCENT_SSH_USER，Secrets TENCENT_SSH_PRIVATE_KEY、TENCENT_SSH_KNOWN_HOSTS。已有仓库的环境凭据不会自动跨仓库继承。禁止将凭据写入代码或打印到日志。



## Agent 审核接口（独立权限）
在「稿件审核 → Agent 接口授权」生成令牌，有效期 30 天；仅显示一次。
将令牌安全注入 Agent 的环境变量 MI_REVIEW_TOKEN，不在聊天、浏览器 URL、Git 仓库或 CI 日志中公开。生成新令牌 / 修改账户密码会撤销旧令牌。
- GET /api/agent/catalog?category=圣诞·平安夜&limit=100：小型素材目录，含 id、原梗、原帖链接、图像引用。只在选中图片时 GET 返回的 imageRef。
- GET /api/agent/reviews：读取所有审核草稿及最终稿、状态、revision，图片仅为引用。
- POST /api/agent/reviews：批量创建或修改未审核稿件，一次 1—20 份，最多 60 行/稿。原子事务；同一 id+revision 防重复及误覆盖。
- POST /api/agent/reviews/images：批量补充原图，不改变文字或采用/丢弃决定；index 从 0 开始，必须携带最新 revision；已提交稿件禁止 Agent 更新。
- GET /api/agent/reviews/image/<哈希>：读取已关联的原图。
示例（所有 Agent 请求使用 Authorization: Bearer $MI_REVIEW_TOKEN）：

```json
{"items":[{"id":"12345678-1234-4321-9876-123456789abc","revision":0,"title":"稿件标题","body":"正文","tags":"#标签","rows":[{"text":"原梗","visual":"画面要求","source":"原帖链接","materialId":"素材目录ID","status":"pending"}]}]}
```

补图示例（如来自素材库，优先使用 materialId，无需重新传图）：
```json
{"items":[{"id":"12345678-1234-4321-9876-123456789abc","revision":1,"rows":[{"index":0,"materialId":"素材目录ID"}]}]}
```
新增参考图可用 `"imageUpload":{"mime":"image/jpeg","base64":"..."}` 替代 materialId，单张压缩至不超过 512KB（建议最长边 1200px、240KB 左右），也可复用返回的 image 引用。不支持从外部 URL 自动下载，避免失效与越权。
Agent 专用令牌不允许改人工审核决定、提交最终稿、删除素材、修改账号或访问帖子成品数据。HTTP 409 先读取最新版本，不要盲目重试。列表返回元数据；小图按需读取。老稿件保持兼容。


### 标题和正文候选
稿件 `titleOptions` / `bodyOptions` 字符串数组各最多 12 项，第一项是推荐；`title` / `body` 是独立的当前选用内容。用户可直接选择候选或自定义编辑，最终稿仅包含选中的文字。
`POST /api/agent/reviews/options` 批量补充候选（最多20稿，需最新 revision）：仅追加、去重，保留原有选项和当前选用文字、图片及人工审核决定。禁止修改已提交稿。示例：
```json
{"items":[{"id":"12345678-1234-4321-9876-123456789abc","revision":1,"titleOptions":["推荐标题","备选标题"],"bodyOptions":["推荐正文","备选正文"]}]}
```
旧稿件无候选字段时仍可正常查看与编辑；原稿的 title 和 body 不受影响。

### 首图与审批意见
用户可选择未丢弃的候选为首图，允许取消选择。草稿 `coverIndex` 为原审核表中从 0 开始的行号或 null，`approvalNotes` 是整篇稿件的人工审批意见（最多 10000 字符）。提交时，首图必须采用；未指定时默认第一条采用文案。最终稿 `final.rows` 将首图排到第一条，其余采用文案维持原顺序，`final.coverIndex` 为 0，`final.coverSourceIndex` 为原审核表行号，`final.approvalNotes` 为提交时的意见快照。Agent 创建成品前应读取 GET /api/agent/reviews 中已提交稿件的 final 并执行其中的审批意见；不使用丢弃文案。草稿的首图及审批意见仅用户可编辑；补图和补候选接口保留用户反馈。老稿件无需迁移，未重新提交前可能无上述 final 字段。

### 默认采用与审批状态
待审批稿件的 `pending` 候选在页面默认保留，不需逐条点击采用；用户保存时将保留项规范为 `adopt`，提交时只校验非空保留项，丢弃可恢复。Agent 仍只能创建 pending 候选，不能代替用户审批。稿件按 status 分为待审批（draft）与已审批（submitted）：提交即移入已审批；已审批默认只读展示 final，重新编辑并保存为待审批后需重新提交。Agent 只处理 status=submitted 的最新 final。

### 素材采用状态
稿件提交时，在同一数据库事务中把最终保留且关联素材库的行对应素材标为 `adopted`（已采用），不改变丢弃素材及已生成（done）素材。审核行保留 materialId 和独立原图快照。旧稿升级时仅凭唯一完全一致的原图字节或原文与来源 URL 精确匹配，不做模糊猜测。已采用是历史使用记录，重新编辑稿件不会自动撤销；素材库「已入库」过滤掉已采用和已生成，「已采用」独立筛选，全部素材仍可查看。Agent 目录支持 status=adopted。

### 低分辨率预览
本地存储的图片统一通过原图 URL 的 `?thumb=1` 参数获得最长边 420px、WebP 质量 72 的工程缩略图，原图仍按原字节保存与下载。缩略图首次访问才创建、按内容散列缓存，限制最多 1000 条，删除原图时同步清理对应缓存。GIF 列表展示首帧，原文件仍可播放；第三方远程 URL 不由服务端拉取。部署使用工作台独立 Pillow 依赖（不修改其他服务）。


## 运营数据看板（V1）

在「数据看板」可导入 XiaohongshuSkills 的 `content-data --csv-file` CSV（要求真实原生 `_id`），按数据口径查询全部笔记、互动指标、历史快照、粉丝快照及已绑定成品。未提供的指标显示缺失；不同统计范围不合并。发布以来数据只与同来源前次快照计算变化。

### Agent 上报
从「数据看板 → Agent 数据授权」生成独立 30 天令牌，安全设置为 `MI_ANALYTICS_TOKEN`。只允许读取运营数据及写入快照，不允许发布、编辑小红书笔记或修改成品；重新生成/撤销/修改工作台密码会使旧令牌失效。指定真实采集时间和统计范围，无法核实的口径使用 unknown，禁止编造数据。通过已确认属于本账号的创作者登录态采集，遇登录失效/验证/风控停止。

- POST /api/agent/analytics/ingest  (Bearer token)
- GET /api/agent/analytics/overview?scope=lifetime
- GET /api/agent/analytics/history?scope=lifetime&note_id=真实笔记ID
- 账号粉丝可随批次提交 `followers`（真实账号总粉丝数）。可以仅上报账号粉丝，items 为空。
- 每批最多 1000 篇，2MB；同笔记 ID + 采集时间 + 口径 + 来源为唯一快照键。同批校验失败整体回滚。绑定成品及分类需要在工作台详情手工确认；标题不用于自动绑定。
- 数字字段 impressions/views/likes/saves/comments/shares/follows/danmaku，ctr 为 0～1 或百分号字符串，avg_view_seconds 单位秒；缺失用 null。

示例（仅说明格式，不是实测数据）：
```json
{"observed_at":"2026-12-24T18:00:00+08:00","scope":"unknown","source":"agent","items":[{"note_id":"real-note-id","title":"真实标题","published_at":"2026-12-24T10:00:00+08:00","metrics":{"views":123,"likes":5,"follows":null}}]}
```

### 复用现有 Skill（不复制/重写采集算法）
上游 https://github.com/white0dew/XiaohongshuSkills 的 `scripts/cdp_publish.py content-data` 实际输出 CSV 和 JSON，存在分页。先在已授权的本地环境验证当前账号及字段，再执行：
```bash
python sync_skill_analytics.py --skill-script /path/to/XiaohongshuSkills/scripts/cdp_publish.py --scope unknown
```
按分页读取，校验总量和 ID 去重，失败不进行上传；使用已有会话，不接收/上传平台 Cookie。Skill 可访问范围之外的历史笔记需另行补录，不等于账户全历史。也可从已经导出的多页 CSV 上报：
```bash
python report_analytics.py page1.csv page2.csv --observed-at '2026-12-24T18:00:00+08:00' --scope unknown --expected-count 20
```
上报地址默认 https://mi.eviehe.cn，可通过 `MI_ANALYTICS_URL` 覆盖。验证真实结果后再用本地定时器每日执行；暂不启用无人值守同步。代码不包含远端登录凭据或账号数据。


### V2 数据诊断
- 同统计口径下各非空字段独立取最新快照，保留来源及采集时间；比率由同一快照的分子和观看数计算，不混用口径。历史快照仍原样保存。
- 发布以来支持 2/6/24/72/168 小时同生命周期对比，仅取落在页面所示容差内的真实快照；不插值、不补造。
- 详情可记录实际修改时间和内容，使用修改前真实快照，并展示同来源 6/24/48 小时增量。实验接口仅登录用户可写，Agent 令牌权限不扩大。
- 官方后台 CSV 须包含真实笔记 ID；新增字段别名。现有 Skill 采集和上传命令保持兼容，官方缺失数据仍显示缺失。

### 视频生成队列
- 视频生成页上传 MP4 / MOV（最多80MB）、可选 JPG / PNG（最多8MB）和生成要求；只有完整上传后加入队列。未完成的草稿可继续上传。
- 通过现有工作台登录访问，新增独立 SQLite 任务表、原片/参考/逐版成品保存在同一持久卷的 video-files 目录。无公共文件或第三方 URL 拉取；HTTP Range、下载、会话鉴权，写入需同源请求。视频占用独立3GB上限，并遵守服务器最低空闲空间。不改变原有素材、审核或运营数据。
- 队列只能有一个在途任务。领取时生成唯一 MI-任务ID-A次数；在即梦历史先去重。必须查到实际任务后才确认提交。提交不确定或登录失效，标记阻塞；恢复原尝试，不重新提交。仅 Seedance 2.0 Fast VIP 0积分畅用、实际费用0，不加速、不充值、不消耗积分，不发布到社交平台。
- Agent 使用同一已登录工作台的「生成执行记录 / Agent 操作」：领取→实际即梦回执→生成中→上传MP4→真实验收记录→待你验收。原片须为用户上传，原声合成必须保留原时间偏移。确认成品可下载后通知；不假称实际生成或验收。自动质量重试最多一次，保留每版；用户可填写反馈再重试，满意后亲自确认。其他即梦在途任务未结束时不提交。
- 9:16 720P，时长自动或用户选择。超过单次时长时先评估分段并维护同一任务；不能悄悄截掉尾段。上传仅做容器签名和大小检查，执行方仍须实际解码及逐段质量核验。

### 视频自动跟进专用授权
视频任务使用独立、可撤销的 Agent 凭据，不需要保存工作台密码。部署时仅注册随机凭据的 SHA-256 摘要，明文由执行环境私有保存；最长90天，用户可从「视频生成 → 撤销自动跟进授权」撤销，修改账户密码也会撤销。Agent 只能读取视频任务/文件、领取单任务、回写实际进度、回传成品、记录质量和通知回执；不能新增任务、替用户验收、取消任务、读写其他素材/账号。优先使用 `video_worker_cli.py`，通过私有 `MI_VIDEO_TOKEN_FILE` 调用，不打印凭据。无效或过期即暂停，不自动绕过。

### 视频轻量预览

原片和各版本成品仍按原文件下载。移动端预览使用私有 H.264/AAC、最长边 640 像素的 faststart MP4，保留全部时长及原有声音与字幕；不接触生成供应商，不消耗积分。服务启动时预热最近成品，上传后后台生成，其余历史版本按需生成；同一时刻只转码一个，预览缓存独立限制 256 MiB，可清理而不影响原片或任务。播放期间暂停列表自动刷新；失败时保留高清下载入口。
