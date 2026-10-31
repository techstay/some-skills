---
name: super-publisher
description: >
  Publish articles and social media posts on Toutiao / 今日头条.
  Supports one-step direct publishing, manual review mode (default), Markdown article importing,
  and multi-image micro-posts via Ego Lite (preferred) or Chrome CDP.
license: MIT
version: "1.2.0"
---

# Super Publisher

Unified UV-managed content publisher skill for AI coding agents. Currently provides full capabilities for **Toutiao (今日头条 / 头条号)**:

1. **WeiTouTiao (微头条)**: Social micro-posts with topics, paragraph preservation, and up to 9 attached images.
2. **Articles (图文/文章)**: Long-form Markdown rendering with inline image replacements, covers, or raw mode.

---

## ⚡ 核心行为准则（Core Behavioral Rules）

### 1. 一步到位直接执行准则（One-Step Direct Execution Rule）

> [!IMPORTANT]
> **日常发布或填写草稿时，直接调用对应的发布命令（`weitoutiao`、`article`），严禁在发布前先无端运行 `auth status --verify`！**
>
> - 发布脚本自身**已经内置**了 CDP 连接、新标签页创建、页面加载与登录态检测逻辑。
> - 在发布前单独运行 `auth status --verify` 会额外弹出一个短暂的探针标签页去检查 Cookie，导致浏览器频繁闪烁并打扰用户。
> - **只有在发布命令执行失败且明确提示需要登录（重定向至登录页 / 鉴权失效）时，或者用户明确要求检查凭据时，才调用 `auth` 命令。**

### 2. 默认人工审核模式（Default Manual Review Mode）

> [!WARNING]
> 本技能的所有发布操作，**人工审核模式（`--mode manual`）必须作为绝对默认模式**。在用户没有明确提出“自动发布/auto”要求的情况下，一律使用 `manual` 模式（仅填写内容至后台草稿/编辑器供用户人工确认），严禁擅自自动提交发布。

### 3. 隔离标签页机制（Isolated Tab Policy）

- 脚本连接至现有 Chrome 实例（通过 CDP）时，**固定新建一个独立标签页**执行任务，绝不复用、覆盖或关闭用户原本正在浏览的任何已有标签页。
- 在 `manual` 模式下，完成填写后该标签页**保持开启**，供用户直观审核与点击发布；仅短命的探测命令在退出时自动关闭自身标签页。

### 4. 微头条 AI 创作声明默认勾选（Default AI Declaration Rule）

> [!IMPORTANT]
> 微头条内容均由 AI 辅助生成，发布时**必须默认勾选发布页「创作声明 → 内容由AI生成」选项**。
> 脚本已内置该勾选逻辑（填充正文与图片后自动执行），发布时无需任何额外参数。
> 仅当用户明确要求不做 AI 声明时，才追加 `--no-ai-declaration` 关闭该行为。

---

## 📚 References

| 文件                             | 用途                                                                                         | 何时读                                                                                 |
| -------------------------------- | -------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| `references/weitoutiao-style.md` | **微头条写作风格规范**：Owner 的八条硬性行文要求、修改前后对照实例、定稿范文、发布前自检清单 | **撰写或改写任何微头条正文之前必读**；用户说「写个微头条」「把这稿润色一下」时同样适用 |

### ⚠️ 动笔前先读风格规范

用户对 AI 味非常敏感，已逐条纠正过一次。以下七条是最容易翻车的地方，写稿前先自查：

1. **不用戏剧化开场**：禁止「两记重拳」「掀桌子」「炸场」「杀疯了」。
2. **不用判断性引导句**：禁止「更刺激的是」「榜单已经先动了」「这两件事放在一起看，信号很清楚」「翻译一下」——这类句子替读者下结论，不像人说话。
3. **不做总结升华**：没有站得住的判断就直接结束，不要硬写一段收束。
4. **不在句尾放时间/状语**：如「……，同一天」，中文放句尾会带出额外情绪，新闻稿不需要。
5. **参数平铺直叙**：不加感叹、不用「竟然/硬是/只用了」，不替读者惊讶。
6. **结尾开放式提问**：必须带主语，称呼用「**朋友们**」（不用「哥们」，过于随意），结尾如「有没有朋友们试用过？感觉怎么样，咱们一起在评论区聊聊。」
7. **emoji 克制**：只放在段首做视觉锚点（🐧 🟣 📊 💬），全篇 3–5 个，绝不在句尾用表情强化情绪。

需要铺垫时，用行业性叙述引入（如「最近各大模型厂商都有了新的动作……国产厂商这边也不甘示弱」），兼顾前几日新闻并自然过渡到当天内容。完整规则、对照表与定稿范文见 `references/weitoutiao-style.md`。

---

## 🚀 Quick Reference (常用工作流)

工作目录位于 `skills/super-publisher/scripts`（或直接使用绝对路径通过 `uv run` 调用）：

```bash
cd skills/super-publisher/scripts
```

### 📰 今日头条 (Toutiao)

#### (1) 发布微头条 (WeiTouTiao)

```bash
# 方式 A：通过本地文本/Markdown 文件填写（推荐，保留完整换行格式与话题）
uv run main.py toutiao weitoutiao \
  --content-file "/path/to/content.txt" \
  --images "img1.jpg" "img2.png" \
  --topics "科技" "人工智能" \
  --mode manual

# 方式 B：直接传入文本正文（自动勾选「创作声明 → 内容由AI生成」）
uv run main.py toutiao weitoutiao \
  --content-text "今日科技快讯，SpaceX 星舰完成新里程碑！ #航天# #科技#" \
  --mode manual

# 方式 C：用户明确要求不做 AI 声明时
uv run main.py toutiao weitoutiao \
  --content-text "人工撰写的内容" \
  --no-ai-declaration \
  --mode manual
```

#### (2) 发布长文/图文 (Article)

```bash
# Markdown 文章发布（自动渲染富文本排版、处理行内本地图片、设置封面）
uv run main.py toutiao article \
  --title "2026 技术展望：现代智能体架构" \
  --content-file "article.md" \
  --cover "cover.jpg" \
  --mode manual

# 无封面长文发布
uv run main.py toutiao article \
  --title "纯干货长文分享" \
  --content-file "article.md" \
  --no-cover \
  --mode manual
```

---

### 🔐 身份认证与排错（仅在需要或鉴权失效时调用）

> 提醒：**正常发布时不要调用！** 仅在首次配置环境、发布命令报错需要重新登录，或用户明确要求查询状态时执行。

```bash
# 头条号：交互式登录引导 / 重新登录 / 状态检查
uv run main.py toutiao auth setup
uv run main.py toutiao auth status --verify
uv run main.py toutiao auth clear --yes
```

---

## 🛠️ 参数规范与平台限制（Constraints & Specifications）

| 平台与内容类型        | 命令                 | 标题限制                   | 正文/字数限制                           | 图片限制与特性                  |
| --------------------- | -------------------- | -------------------------- | --------------------------------------- | ------------------------------- |
| **今日头条 · 微头条** | `toutiao weitoutiao` | 无独立标题（融入正文首行） | 最大 2000 字（含追加的话题）            | 最多 9 张本地图片；段落换行保留 |
| **今日头条 · 长文**   | `toutiao article`    | 2 ~ 30 字符                | 支持标准 Markdown；支持行内图片与代码块 | 单张本地封面图，或 `--no-cover` |

### 本地图片格式支持

所有本地图片路径必须真实存在，仅支持以下扩展名：
`.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`

---

## 🌐 Browser Connection (Ego Lite & CDP Fallback)

The skill prefers **Ego Lite** (`ego-browser nodejs`) whenever it is installed
and running, falls back to an existing Chrome/Edge instance via CDP (Chrome
DevTools Protocol), and exits with an error if neither browser is available.

When falling back to CDP, the endpoint is **auto-discovered** from the
`DevToolsActivePort` file Chrome writes into its user-data directory: line 1 is
the dynamic debugging port; line 2 (Chrome 136+) is the secret browser
WebSocket path, which is required because HTTP `/json` discovery is disabled
on those builds. Override the profile directory with `CHROME_USER_DATA_DIR`.

Resolution order (highest first, matching `scripts/config.py`):

1. The CLI `--cdp-url` argument (a full URL, a `ws://...` browser endpoint, or
   a bare port such as `9222`).
2. Environment variables: `TOUTIAO_CDP_URL`, then `CDP_URL` /
   `CHROME_CDP_URL`, then `AGENT_BROWSER_CDP`.
3. `DevToolsActivePort` discovery (Chrome and Edge user-data directories on
   Windows / macOS / Linux).
4. Legacy fallback: `http://localhost:9222`.

If no endpoint can be reached, enable remote debugging in Chrome (so it writes
`DevToolsActivePort`) or start it manually, e.g.
`chrome.exe --remote-debugging-port=9222`.

On Chrome 136+ the first connection to the dynamically discovered endpoint may
make Chrome show a remote-debugging confirmation dialog; click "Allow" (the
handshake waits up to 60s). The approval persists for the browser session.

Local session and cookie persistence paths:

- Toutiao: `~/.super-publisher/toutiao-publisher/`
