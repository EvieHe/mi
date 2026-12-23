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
