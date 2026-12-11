<h1 align="center">🛠️ some-skills</h1>

<p align="center">
  <a href="README.md">English</a> | <strong>简体中文</strong>
</p>

<p align="center">
  <img src="https://visitor-badge.laobi.icu/badge?page_id=techstay.some-skills&left_color=555&right_color=e74c3c&left_text=visitors" alt="访问量" />
  <a href="https://github.com/techstay/some-skills/stargazers"><img src="https://img.shields.io/github/stars/techstay/some-skills?style=flat-square&logo=github&color=f59e0b" alt="GitHub Stars" /></a>
  <a href="https://github.com/techstay/some-skills/commits/main"><img src="https://img.shields.io/github/last-commit/techstay/some-skills?style=flat-square&logo=git&color=0ea5e9" alt="最近提交" /></a>
  <a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/Skills-16%20Packed-8b5cf6?style=flat-square&logo=sparkles&logoColor=white" alt="收录 16 个技能" />
</p>

<p align="center">
  <a href="https://github.com/vercel-labs/skills"><img src="https://img.shields.io/badge/npx%20skills-40%2B%20AI%20Agents-111827?style=flat-square&logo=vercel&logoColor=white" alt="兼容 40+ AI 编程智能体" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Powered%20by-uv-DE5FE9?style=flat-square&logo=uv&logoColor=white" alt="Powered by uv" />
  <img src="https://img.shields.io/badge/Linted%20with-Ruff-D7FF64?style=flat-square&logo=ruff&logoColor=261230" alt="Linted with Ruff" />
  <img src="https://img.shields.io/badge/Batteries-Included-10b981?style=flat-square&logo=lightning&logoColor=white" alt="开箱即用" />
  <img src="https://img.shields.io/badge/Fuel-Coffee%20%26%20Tokens-b45309?style=flat-square&logo=buymeacoffee&logoColor=white" alt="咖啡与 Token 驱动" />
  <img src="https://img.shields.io/badge/Made%20with-%E2%9D%A4-red?style=flat-square" alt="Made with love" />
</p>

一组面向 AI 编程智能体的实用技能合集。每个技能都将领域规则、参考文档和可运行的 Python/`uv` 脚本打包为独立单元，智能体按需加载即可调用。

<!--Quote starts-->
<details>
<summary><b>💡 每日一句</b></summary>

<img src="https://quotes-github-readme.vercel.app/api?type=horizontal&theme=light" alt="Random Quote" />

</details>
<!--Quote ends-->

## 🚀 安装方式

本仓库中的技能可通过 `npx skills` 命令行工具安装到 OpenCode、Claude Code、Cursor、Codex 等 40 余款 AI 编程智能体中。

### 快速开始

```bash
# 将全部技能安装到当前项目
npx skills add techstay/some-skills

# 全局安装
npx skills add techstay/some-skills -g

# 仅安装指定技能
npx skills add techstay/some-skills --skill rss-news --skill search-and-extract

# 为指定智能体安装
npx skills add techstay/some-skills -a opencode -a claude-code

# 查看仓库内可用技能列表（不执行安装）
npx skills add techstay/some-skills --list
```

### 常用管理命令

| 命令                         | 说明             |
| ---------------------------- | ---------------- |
| `npx skills list`            | 列出已安装的技能 |
| `npx skills find [query]`    | 搜索技能         |
| `npx skills remove [skills]` | 卸载指定技能     |
| `npx skills check`           | 检查技能更新     |
| `npx skills update`          | 更新全部已装技能 |

> 更多用法参见：[vercel-labs/skills](https://github.com/vercel-labs/skills)

## 📁 技能目录

### 速览表

| 技能                                                       | 分类       | 简介                                                                         |
| ---------------------------------------------------------- | ---------- | ---------------------------------------------------------------------------- |
| [`search-and-extract`](skills/search-and-extract/SKILL.md) | 信息检索   | 聚合 7 家搜索与网页正文提取后端的统一命令行工具                              |
| [`rss-news`](skills/rss-news/SKILL.md)                     | 信息检索   | 分类 RSS 新闻聚合与 HN 热门技术博客全文抓取                                  |
| [`jellyfin-arsenal`](skills/jellyfin-arsenal/SKILL.md)     | 影音与图书 | 六阶段影音与电子书流水线（找种、下载、刮削入库、字幕、Jellyfin API、电子书） |
| [`kavita`](skills/kavita/SKILL.md)                         | 影音与图书 | 读写并联网拉取 PDF/EPUB 的 Calibre 风格元数据，适配 Kavita 分组              |
| [`lyrics-fetcher`](skills/lyrics-fetcher/SKILL.md)         | 影音与图书 | 按语种自动回退的四源歌词抓取工具，支持 LRC 时间轴与翻译                      |
| [`video-summarizer`](skills/video-summarizer/SKILL.md)     | 视频与字幕 | B 站/YouTube 转写、B 站热评上下文、百炼/在线 ASR 与本地 GPU 硬字幕 OCR       |
| [`srt-polish`](skills/srt-polish/SKILL.md)                 | 视频与字幕 | 火山豆包语音识别 + AI 字幕校对，支持词表积累与 Premiere 桥接模式             |
| [`video-director`](skills/video-director/SKILL.md)         | 视频与字幕 | 免插件 Premiere Pro 游戏解说粗剪 XML、`.prproj` 音轨提取与高亮 PNG 字幕渲染  |
| [`github-starring`](skills/github-starring/SKILL.md)       | 效率工具   | GitHub Star 与 Star List 管理，支持智能体自主分类与限流并发应用              |
| [`microsoft-todo`](skills/microsoft-todo/SKILL.md)         | 效率工具   | 借鉴 Todoist CLI 风格的 Microsoft To-Do 命令行客户端 `mstd`                  |
| [`activitywatch`](skills/activitywatch/SKILL.md)           | 效率工具   | 本地 ActivityWatch 时长统计、作息规律视图与分类规则管理                      |
| [`push-and-notify`](skills/push-and-notify/SKILL.md)       | 效率工具   | 支持 Telegram、ntfy 与 WxPusher 的统一消息推送工具                           |
| [`super-publisher`](skills/super-publisher/SKILL.md)       | 内容与图片 | 基于 Ego Lite / Chrome CDP 的今日头条图文与微头条发布工具，内置去 AI 味规范  |
| [`unsplash-images`](skills/unsplash-images/SKILL.md)       | 内容与图片 | 通过官方 API 搜索、筛选并下载 Unsplash 高清免版权图片                        |
| [`mihoyo-status`](skills/mihoyo-status/SKILL.md)           | 游戏辅助   | 米哈游四款游戏实时体力/树脂查询、自动签到、区服过滤与极验风控处理            |
| [`steam`](skills/steam/SKILL.md)                           | 游戏辅助   | Steam Web API 命令行工具，覆盖资料、库存、成就、创意工坊与免 Key 评测查询    |

### 🔍 search-and-extract

多后端联网搜索与网页正文提取工具，适合核查时效信息、查询事实与引文、提取文章正文供大模型直接阅读。

**主要特性：**

- 支持 7 种后端：Tavily、Exa、Ollama Cloud、Jina AI、Parallel Web Systems、Firecrawl 及本地 SearXNG
- 提供 `search`（网页搜索）与 `extract`（单页正文提取）两个子命令
- 自动选择首个已配置密钥的可用后端，也可用 `--<service>` 手动指定
- 支持通过 `--max-results` 控制返回条数（默认 10 条）
- `stdout` 输出以 `\n---\n` 分隔的 Markdown/纯文本块，日志与错误统一走 `stderr`，方便智能体消费
- 通过环境变量或 `scripts/.env` 配置各家 API Key

### 🗞️ rss-news

RSS 分类新闻聚合与 HN 热门博客抓取技能。`rss-fetch.py` 按分类拉取新闻源并输出 `[date] title` + 摘要块，`blog-fetch.py` 覆盖 HN Popularity Contest 2025 的 92 个热门技术博客，支持关键词检索与正文全文提取。

**主要特性：**

- **分类新闻（`rss-fetch.py`）**：涵盖中国、国际、科技、财经、政治、体育、科学、健康、娱乐、文化 10 个分类，支持跨源标题去重
- **HN 热门博客（`blog-fetch.py`）**：基于 `blog-source.json` 拉取 92 个技术博客最新文章，支持关键词过滤（`-k`）与 `--full` 正文 Markdown 提取供 AI 总结
- 支持自定义时间窗口（`--within-hours`，默认 24 小时，`0` 表示不限）
- 默认 4 小时本地缓存（可用 `--refetch-interval-hours` 调整），支持 HTTP 条件请求（ETag/Last-Modified）与跨进程文件锁防并发冲突
- 多源并发抓取并具备容错能力，单源失败不会中断整体流程
- 提供 `--fetch-only` 静默预热缓存与 `--debug` 调试日志

### 🧰 jellyfin-arsenal

面向 Jellyfin 媒体库的六阶段影音与电子书流水线，涵盖找种、下载、刮削重命名、字幕下载、字幕翻译、Jellyfin REST API 管理远控与电子书获取。所有阶段共用一个目录、一份 `.env` 配置和一个 `output/` 目录。

**主要特性：**

- **资源搜索（`torrents.py`）**：并发检索 9 个主流站点（ThePirateBay、1337x、Nyaa、YTS、EZTV、FitGirl、SubsPlease、BitTorrented、UIndex）及 AnimeGarden/AniBT 动漫合集站，按做种数排序并按序号解析磁链
- **下载控制**：对接本地 qBittorrent（推荐增强版）WebUI API，支持添加磁链、查询进度与暂停/恢复
- **整理入库（`tmdb.py`）**：查询 TMDB 元数据，生成电影/剧集 NFO 与海报；内置人工确认重命名流程、绝不误删保护（`Rubbish/` 隔离目录）、由深到浅重命名顺序、追加式 `rename-log.md` 及完整 Jellyfin 命名规范
- **字幕下载（`subtitle_search.py`）**：支持伪射手网（assrt.net 官方 API）与 SubHD（免登录，遇到 Cloudflare 验证时自动经 Ego Lite / Chrome CDP 回退）双源抓取中文字幕
- **字幕翻译（`subtitle_translate.py`）**：智能体原生 `export -> translate -> verify -> apply` 流程，动态积累专有名词词表，逐条校验时间轴对齐并按毫秒精度回装，无需外部翻译 API Key
- **Jellyfin 媒体库管理与远控（`jellyfin.py`）**：直连 Jellyfin REST API，可列出媒体库、触发扫库、检索已入库条目、查看活跃播放会话，并远程控制播放或发送弹窗提示
- **电子书获取（`ebooks.py`）**：支持在 Z-Library（EAPI）与 Anna's Archive（网页检索 + 会员高速下载 API）中搜索并下载电子书至 `JELLYFIN_DIR_BOOKS` 或 `output/ebooks/`
- **下载后自动入库工作流**：按「字幕组中文字幕优先、无源再机翻」原则，串联元数据重命名、字幕匹配、目录归位与 Jellyfin 扫库

### 🔔 push-and-notify

统一的多端消息推送命令行工具，内置 Telegram、ntfy 和 WxPusher（微信推送）三个独立子命令，按需配置对应凭据即可使用。

**主要特性：**

- 一套命令覆盖三种推送通道：
  - **Telegram** — 调用 Telegram Bot API
  - **ntfy** — 推送到 ntfy 主题（支持自建服务与鉴权令牌）
  - **WxPusher** — 微信消息推送（支持多接收人）
- 自动规范多行正文（兼容 Windows/Mac/Unix 换行符与转义换行）
- 统一调用形式：`uv run notify.py <service> <title> <content>`
- 以 YAML 格式输出执行结果，错误日志经 loguru 输出到 `stderr`
- 各服务凭据在 `.env` 中相互独立配置

### ⏱️ activitywatch

本地 ActivityWatch 时间追踪分析与分类配置工具。直连运行中的 ActivityWatch 服务，自动剔除 AFK 挂机时段并按本地时区生成日/周/月使用报告。

**主要特性：**

- `activity`（简写 `a`）：生成按分类汇总的每日、每周或每月应用使用报告
- 支持锁定到指定日期（`YYYY-MM-DD`）、周或月份（`YYYY-MM`）查询
- `--routine` 作息视图：按天展示首次/末次活跃时间与总活跃时长，便于复盘作息规律
- 支持自定义展示前 N 项（`--top`，默认 10）与单应用专注时间线
- 支持自定义服务地址（`--url`，默认 `http://localhost:5600`）
- `category`（简写 `c`）：读取或写回分类规则（覆盖前自动备份），并提供 `category unclassified` 找出尚未匹配规则的应用与窗口标题

### 🎵 lyrics-fetcher

多源歌词抓取工具，聚合 Genius、LRCLIB、网易云音乐与 QQ 音乐四个数据源，并按歌曲语种自动选择回退链。支持单曲、歌手全目录及整张专辑查询。

**主要特性：**

- 四个数据源：Genius（英文歌曲与注释）、LRCLIB（J-pop、动漫、VOCALOID）、网易云音乐（中文、日系、ACG）、QQ 音乐（中文补充）——仅 Genius 需要 API Key
- `--source auto`（默认）按语种走回退链：拉丁字母标题按 `genius → lrclib → netease → qq`，中日韩标题按 `qq → netease → lrclib → genius`
- 提供 `song`（单曲）、`artist`（歌手）和 `album`（专辑）三个子命令
- 在输出纯文本歌词的同时，自动保留数据源提供的 LRC 时间轴、中文翻译与罗马音
- 支持 `-a/--artist` 作为同名歌曲软匹配参考；默认清理 `[Chorus]`/`[Verse]` 段落标签（可用 `--keep-headers` 保留）
- 支持关键词排除（`--excluded-terms`）、`txt`/`json` 输出、`--save` 保存至 `output/` 及 `--max-songs` 限制歌手曲目数

### 📰 super-publisher

面向今日头条（头条号）的内容发布工具，优先通过 Ego Lite 连接浏览器并支持 Chrome/Edge CDP 回退。支持微头条多图发布与 Markdown 长文导入，默认只填充草稿等待人工审核。

**主要特性：**

- **微头条**：保留完整段落换行与 `#话题#` 标签，最多附带 9 张本地图片
- **图文/长文**：自动将 Markdown 渲染为富文本，替换上传行内本地图片，支持指定封面或 `--no-cover` 无封面发布
- **微头条风格规范（`references/weitoutiao-style.md`）**：内置去 AI 味行文细则、修改前后对照样例与发布前自查清单
- **默认人工审核模式**：所有发布命令默认 `--mode manual`，只将内容填入后台编辑器，除非用户明确指定否则绝不自动点击发布
- **一步直达与标签页隔离**：内部自动完成浏览器连接、新建独立标签页、页面加载与登录检测，不复用也不关闭用户已有标签页
- **AI 声明默认勾选**：微头条发布时自动勾选「内容由 AI 生成」创作声明，需要关闭时传入 `--no-ai-declaration`
- **浏览器连接**：优先接入 Ego Lite（`ego-browser nodejs`），回退至 Chrome/Edge CDP 时自动读取 `DevToolsActivePort`（兼容 Chrome 136+ 动态 WebSocket 地址）

### ⭐ github-starring

通过 `GITHUB_TOKEN`（PAT）或 `gh` CLI 管理 GitHub Stars 与 Star Lists，内置智能体原生分类工作流，可由 AI 直接阅读仓库信息并完成列表归类。

**主要特性：**

- `stars.py`：收藏/取消收藏（支持 `--list` 收藏同时加入列表），按语言（`-l`）、关键词（`-q`）、标签（`-t`）、列表（`--in-list`）或未分类（`-u`）筛选，查询仓库详情与所属列表（`info`），同步全部 Star 到 `output/stars.toml`
- `star_lists.py`：创建、编辑（名称/描述/可见性）、删除、列举（`--no-sync` 读缓存）和查看（`show`）Star List；增删或移动仓库（`move-repo`）时自动保留仓库原有的多列表归属
- `recommend.py`：`context` 导出各 Star List 画像及待分类仓库的简介、Topic、语言（可用 `--readme` 附带 README 节选）供 AI 直接判断；`apply` 按仓库聚合变更，默认采用合并模式（支持 `--replace` 和 `--dry-run`），并通过带限速的线程池（`--workers`、`--rate`）稳定执行
- `main.py`：统一入口，一条 `sync` 命令即可同步两份 TOML 数据
- Star 操作走 REST `/user/starred`，列表操作走 GraphQL `createUserList` / `updateUserList` / `deleteUserList` / `updateUserListsForItem`
- 内置 502/503/504/429/EOF 瞬时错误自动重试与 `node_id` 缓存
- 输出完整仓库元数据的 TOML 文件（`full_name`、`language`、`topics`、`starred_at`、`node_id` 等）

### 🎬 video-summarizer

一条命令将 B 站或 YouTube 视频链接转为文字稿。优先探测 UP 主人工上传字幕；无人工字幕时自动下载音频并走多级 ASR 回退链，也支持本地 GPU 硬字幕 OCR，以及抓取 B 站视频简介与热评上下文。

**主要特性：**

- **五个子命令**：默认/`run`（字幕优先，否则音频 + 转写）、`subs`（仅字幕）、`download`（仅音频）、`transcribe`（本地音频转写）以及 **`info`**（抓取 B 站 UP 主信息、视频数据、标签、完整简介及 WBI 签名的热门评论与高赞回复，保存为 `output/<title>.info.txt`）
- **人工字幕优先**：自动忽略 YouTube 机翻字幕与 B 站 AI 字幕；`yt-dlp` 作为 Python 库在进程内直接调用
- **多级 ASR 回退链**：优先消耗阿里云百炼免费额度模型池，其次按 `scripts/.env` 中的密钥顺序尝试在线供应商，再回退到本地 FunASR 服务，全部失败则输出逐后端排错报告
- **本地视频 OCR（`--video` / `--both`）**：拉取最低清晰度纯视频流（`≤480p`），经 VideoSubFinder + PP-OCRv5 GPU 引擎本地识别硬字幕（首次使用在独立 `tools/vse/.venv` 中自动初始化）；`--both` 可同时输出 ASR 与 OCR 两份文本交叉核对
- **全自动 Cookie 管理**：按需从 Ego Lite（优先）或已运行的 Chrome CDP 导出站点 Cookie 到 `cookies/<domain>.txt`，过期或触发风控时自动刷新并重试
- 文本结果统一保存到技能根目录下的 `output/<视频标题>.txt`（以及 `.ocr.txt` / `.info.txt`）

### 📝 srt-polish

集成了火山引擎豆包语音识别与 AI 字幕校对工作流的 SRT 工具。先用脚本剥离时间戳，让 AI 结合领域专有名词词表直接校对带编号纯文本，再严格校验编号并回装为 `.polished.srt`。

**主要特性：**

- **火山引擎豆包 ASR（`volc_asr.py`）**：直接从音视频生成初始 SRT（利用 20 小时免费试用额度），基于词级时间戳自动重切分（`--max-chars`、`--max-duration-ms`、按停顿断句，支持 `--speakers` 区分说话人），避免整段长句挤成字幕墙
- `extract` 子命令去除时间戳与序号，大幅节省 AI 校对时的上下文开销
- `apply` 子命令在回装 `.polished.srt` 前执行严格块校验（拦截缺失、重复或乱序字幕块），并支持 `--drop-empty` 按需剔除识别幻觉行
- 支持按 `--start` / `--end` 分段提取长字幕及多文件合并 `apply`
- 完整保留 `<i>`、`<b>`、`{\an8}` 等样式标签及多行/双语结构；专有名词词表存放于 `glossary/`，中间与成品文件默认落入已忽略的 `output/`
- 支持在 **Premiere Voice Subtitle** 桥接器下无头运行，读取任务目录中的 `TASK.md` 并输出版本化字幕与 `report.md` 供面板直接导入

### 🎮 mihoyo-status

查询米哈游四款游戏（原神、崩坏：星穹铁道、绝区零、崩坏3）的实时体力/树脂、每日委托、派遣进度与回满倒计时，并支持国服四款游戏自动每日签到（米游社 Luna 签到）。

**主要特性：**

- **实时状态查询**：默认并发拉取全部已绑定角色的树脂、开拓力、电量、体力、委托与派遣信息，支持 `--json` 输出
- **自动每日签到**：支持国服四款游戏自动签到，签到前先查当日状态防重复，游戏之间带随机延时
- **区服过滤（`--region cn|global|all|auto`）**：默认 `auto` 仅查询已配置区服，纯国服环境自动跳过国际服接口，避免无效 `-100` 报错
- **多源凭据自动发现**：直读本地 Starward 启动器数据库（含 0.19+ `AndroidDeviceInfo` 设备档案）、Chromium/WebView2 浏览器、环境变量及本地配置
- **DS2 动态签名**：内置 takumi-record 与 HoYoLAB 官方向动态签名算法，配合设备指纹绑定与定期轮换
- **浏览器登录（Ego Lite / CDP）**：优先通过 Ego Lite 或已运行的 Chrome/Edge（自动发现 Chrome 136+ `DevToolsActivePort`）完成米游社登录并保存完整低风控会话
- **风控验证码处理**：遇到 `retcode 1034` / `10041` 风控时自动打开本地极验滑块页，人工通过后捕获校验参数并重试请求

### 📚 kavita

读写并联网拉取 PDF/EPUB 电子书元数据（书名、作者、系列、卷号），写入 Kavita 原生识别的 Calibre 风格 `calibre:series` 与 `calibre:series_index` 字段，无需安装 Calibre。

**主要特性：**

- `read`：以表格或 JSON 格式查看 PDF/EPUB 现有元数据
- `write`：直接修改书名、作者、系列、卷号、简介、标签、出版社、出版日期、语言或 ISBN
- `fetch`：支持从 Hardcover（默认，GraphQL）、Open Library（免 Key）、Google Books（中文书覆盖好）及中国国家图书馆 OPAC（免 Key）检索元数据，`--source auto` 自动按 Hardcover → Open Library → Google Books 顺序查询
- `apply`：通过标准输入、`--meta` 字符串或 `--meta-file` 批量写入 JSON 元数据
- 基于 `pikepdf` 处理 PDF、直接读写 EPUB OPF，无 Calibre 依赖
- 仅 Hardcover 和 Google Books 需要 API Key，`read`、`write`、Open Library 与国图 OPAC 均可免 Key 使用

### 🖼️ unsplash-images

通过 Unsplash 官方 API 搜索并下载高清免版权图片的命令行工具，支持方向与色系筛选、交互式挑选及指定分辨率下载。

**主要特性：**

- `search <query>`：关键词搜图，支持 `-o/--orientation`（横图、竖图、方图）、`-c/--color` 颜色筛选、`-p/--per-page`（1–30）及默认交互选图模式
- `download <photo_id>`：按 Unsplash 图片 ID 直接下载
- `random [query]`：获取随机图片（可按关键词筛选，`-c/--count` 支持 1–30 张）
- 支持 5 档尺寸：`thumb`、`small`、`regular`（默认）、`full`、`raw`
- 非交互终端自动降级：在 AI 智能体或脚本中运行时跳过确认提示，仅列出结果而不擅自下载
- 限流感知：Demo Key 限制每小时 50 次请求，超限时给出清晰提示而非原始 HTTP 报错
- 需在 `scripts/.env` 中配置 `UNSPLASH_ACCESS_KEY`（已被 git 忽略）

### 📝 microsoft-todo

基于 Microsoft Graph API 的 Microsoft To-Do 命令行客户端与 AI 智能体技能，操作体验借鉴 Todoist CLI（`td`）。

**主要特性：**

- **高效命令行（`mstd`）**：内置日常视图（`today`、`inbox`、`lists`、`completed`）以及完整的清单、任务、子步骤管理命令（`task`、`list`、`step`）
- **灵活定位清单**：支持直接传清单名称（如 `--list "Work"`）或 Graph List ID
- **子任务与检查项**：完整支持嵌套步骤的增删改查
- **无痛登录认证**：通过 MSAL 浏览器设备码流程（`mstd auth login`）登录，自动刷新并缓存本地令牌
- **面向智能体设计**：全部命令支持 `--json` 结构化输出，便于大模型解析

### 🎮 steam

Steam Web API 命令行封装工具，并附带免 API Key 的三源用户评测查询链。可在终端以清晰排版查询个人资料、游戏库、成就、统计数据、新闻、在线人数、创意工坊、商店关注及玩家好评率。

**主要特性：**

- **资料与社交**：`profile`、`friends`、`bans`、`groups`、`level`、`badges`、`badge-progress` 及自定义链接解析 `resolve`
- **游戏库与时长**：已拥有游戏（`games`）与近两周游玩记录（`recent`），自动格式化游玩时长
- **成就与统计**：玩家成就（`achievements`）、数值统计（`stats`）、游戏 Schema（`schema`）及全球成就解锁率
- **玩家评测（`reviews <appid>`，免 Key）**：按 `store.steampowered.com/appreviews` JSON → 商店页 `selectolax` 解析 → SteamSpy API 三级回退，输出评价等级、好评率、总评/近期评数、Metacritic 评分、价格与发售日；支持 `--language`、`--reviews N`、`--source` 与 `--json`
- **免 Key 公开信息**：当前在线人数（`players`）、新闻公告（`news`）、全球成就率（`global-achievements`）、版本检查（`up-to-date`）与服务器查询（`servers`）
- **创意工坊与商店**：`workshop` 物品详情、`collection` 合集内容、关注游戏列表（`followed`）与数量（`followed-count`）
- API Key 与默认 SteamID 支持从命令行参数、环境变量、技能目录 `.env` 或本地配置（`~/.config/steam`）按优先级读取

### 🎬 video-director

免插件的 Adobe Premiere Pro 游戏剧情解说视频制作流水线：自动粗剪原始录屏并打上四色时间轴标记、无需 UXP 插件直接从 `.prproj` 工程提取与时间轴精确对齐的旁白音轨，并差异化渲染带高亮预设的透明 PNG 字幕且支持 Premiere 原地热更新。

**主要特性：**

- **游戏剧情粗剪（`story-analyze` / `story-export`）**：结合 ASR 对话文稿、静音检测与 FFmpeg 场景切点检测，导出无损 Premiere Pro FCP7 XML 序列，带预切片段与四色区间标记（绿色主线、黄色高能、蓝色过渡、红色水时长，支持 `--filler-v2` 禁用轨）
- **免插件 `.prproj` 旁白提取（`pr-inspect` / `pr-voice`）**：严格只读解析 Premiere gzip-XML 工程文件，自动识别解说音轨并用 FFmpeg（`atrim`、`atempo`、`adelay`、`amix` 及可选响度整理）拼出与时间轴逐帧一致的旁白音频
- **统一 ASR 回退链（`transcribe`）**：火山豆包（`volc_asr.py`）→ 阿里云百炼（`paraformer-v2`）→ 本地 Whisper CLI
- **高亮预设字幕（`sub-prepare` / `sub-render`）**：支持 `==强调==` 与 `!!高能!!` 行内标记，内置 4 套游戏风格预设（`game-story`、`game-hype`、`game-roast`、`game-minimal`）
- **差异化透明 PNG 渲染器**：复用本机 Edge/Chrome + Playwright（免额外下载浏览器），按单条字幕哈希增量缓存，原地覆写 PNG 实现 Premiere 热重载，支持原生缩放弹出关键帧、生成干净的 `.polished.srt` 备份与离线预览页 `review_gallery.html`

## ⭐ Star History

<a href="https://www.star-history.com/?repos=techstay%2Fsome-skills&type=date&legend=top-left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/image?repos=techstay/some-skills&type=date&theme=dark&legend=top-left" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/image?repos=techstay/some-skills&type=date&legend=top-left" />
    <img alt="Star History Chart" src="https://api.star-history.com/image?repos=techstay/some-skills&type=date&legend=top-left" />
  </picture>
</a>
