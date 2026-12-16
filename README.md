## `media-dl` 独立短视频下载 CLI（Fork 增强）

本仓库在原 `media-parser` 解析能力之上，封装了完全解耦的本地命令行工具 **`media-dl`**，支持从 **抖音、小红书、微信视频号**（移动端分享口令与 PC 端网页链接）一键解析并下载无水印 MP4，并输出结构化 JSON，供人类或 AI Agent（如 `agy` / Multica）直接消费。

> **维护警示（Fork 独立演进）**：上游 `ucmao/media-parser` 曾公告可能在 2027-01-01 前移除大部分解析器代码，**请勿盲目 `git pull` 覆盖本 Fork**；如需同步上游改动，务必先 `git fetch` 并按文件审阅 diff。

### 相对上游的改动边界
- **新增独立包**：`media_dl/`（`cli.py`、`config.py`、`chrome_cookies.py`、`downloader.py`）、`pyproject.toml`、`skills/media-download/SKILL.md`、`tests/test_media_dl.py`。
- **仅 2 处底层 Parser 增强**（其余 48 平台与 Flask/Docker 原生能力完全未动）：
  1. `src/parsers/douyin_parser.py`：优先选择 `douyinvod.com` 稳定直链 CDN，并保持 `/playwm/ -> /play/` 与 `720p -> 1080p` 去水印升级。
  2. `src/parsers/xiaohongshu_parser.py`：兼容线上 `EF4`/`EF5`/`EF6`/`EF7` 流键名与 `backupUrls` 兜底，并**强制优先选择含音轨的视频流**（过滤 `audioCodec=None / audioChannels=0` 的纯视频分片）。

### 核心能力
- **抖音**：走 Mobile Feed API，**100% 免 Cookie**；支持 `v.douyin.com` 短链及 PC 端 `modal_id=` 搜索/主页链接。
- **小红书**：自动解密读取本机 macOS Chrome `Cookies`（支持 Chrome DB v24+ 32 字节前缀），单跳展开 `xhslink.com`/`xhslink.cn` 短链避免风控重定向，自动保留原短链或 `xsec_token` 确保 `canonical_url` 可点击直达。
- **微信视频号**：自动解密读取本机 macOS Chrome 腾讯元宝 Cookie（`.tencent.com` 域下的 `hy_user`/`hy_token`），无需手动复制粘贴 Cookie。
- **强校验与规范命名**：前 64 字节强制校验 `ftyp` MP4 魔数（拦截封面图/HTML 错误页），平铺保存为纯 ASCII 路径 `{MEDIA_DIR}/{dy|xhs|sph}_{video_id}.mp4`。
- **内置可复用原子 Skill**：见 [`skills/media-download/SKILL.md`](skills/media-download/SKILL.md)。

### 安装与换机迁移步骤（macOS）

```bash
# 1. 克隆个人 Fork 到纯英文路径
git clone https://github.com/guanyuWANG1996/media-parser.git ~/Documents/media-parser
cd ~/Documents/media-parser

# 2. 创建独立虚拟环境并安装 CLI
python3 -m venv .venv
.venv/bin/pip install -e .
mkdir -p ~/.local/bin
ln -sf "$(pwd)/.venv/bin/media-dl" ~/.local/bin/media-dl

# 3. 创建本机配置文件（不提交到 Git；MEDIA_DIR 必须为纯英文 ASCII 路径）
mkdir -p ~/.config/media-dl ~/Downloads/benchmark-videos
cat > ~/.config/media-dl/config.env <<'EOF'
MEDIA_DIR=/Users/<your-username>/Downloads/benchmark-videos
# 可选：指定 Chrome Profile 目录名（如 Default / Profile 1），留空则自动扫描
CHROME_PROFILE=
EOF

# 4. 在本机 Chrome 登录小红书与腾讯元宝后，自检配置与鉴权状态
media-dl check-auth

# 5. 下载测试（直接传入裸链接或整段分享口令）
media-dl "https://v.douyin.com/ks4r5DVDzws/"
```

> 首次在 macOS 读取 `Chrome Safe Storage` 时，系统可能弹出钥匙串授权框，点击 **“始终允许”** 即可。下载的高清原片保留在 `MEDIA_DIR`（默认 `~/Downloads/benchmark-videos`）中，按需手动清理。

### CLI 参数与 JSON 输出契约

| 命令 / 参数 | 说明 |
| :--- | :--- |
| `media-dl "<url_or_share_text>"` | 解析并下载视频，成功退出码 `0`，失败退出码 `1`，`stdout` 永远输出纯 JSON |
| `--dir <ascii_path>` | 本次覆盖下载目录（须为纯 ASCII 路径） |
| `--chrome-profile <name>` | 指定 Chrome Profile（如 `Default` / `Profile 1`） |
| `--force` | 忽略本地缓存文件，强制重新下载 |
| `media-dl check-auth` | 自检配置文件与各平台 Chrome 登录态就绪情况（绝不输出明文 Cookie） |

成功响应关键字段：`ok`, `platform` (`dy|xhs|sph`), `platform_name`, `video_key`, `video_id`, `canonical_url`（可直接点击跳转的原链）, `source_url`, `title`, `description`, `author`, `local_path`, `file_size_bytes`, `duration_sec`, `width`, `height`, `cached`。

### 错误码表与常见排查

| `error_code` | 原因 | 排查与处理 |
| :--- | :--- | :--- |
| `XHS_AUTH_REQUIRED` | 本机 Chrome 小红书未登录、登录态过期或触发风控拦截（`error_code=300031`） | 在配置对应的 Chrome Profile 打开 `https://www.xiaohongshu.com` 登录并刷新笔记页，再重试 |
| `YUANBAO_AUTH_REQUIRED` | 本机 Chrome 腾讯元宝未登录或 Cookie 失效（微信视频号解析依赖） | 在 Chrome 打开 `https://yuanbao.tencent.com` 登录，执行 `media-dl check-auth` 确认就绪后重试 |
| `KEYCHAIN_ERROR` | macOS Keychain 拒绝读取 `Chrome Safe Storage` | 终端手动执行 `security find-generic-password -w -s "Chrome Safe Storage"` 并在弹窗点击「始终允许」 |
| `IMAGE_ONLY_UNSUPPORTED` | 目标链接为纯图文笔记，不含视频流 | 当前仅支持视频类内容下载 |
| `INVALID_URL` / `UNSUPPORTED_PLATFORM` | 未识别到链接或非抖音/小红书/视频号链接 | 检查分享文本是否完整 |
| `PARSE_FAILED` / `DOWNLOAD_FAILED` | 作品已删除、私密、链接过期或 CDN 校验失败 | 在浏览器确认链接是否仍可正常观看；必要时加 `--force` 重试 |

---

<div align="center">
<img src="static/images/logo.png" width="360" height="auto" alt="Media-Parser Logo">

**基于 Python 的多平台媒体原生本地解析系统**

[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE) [![Python Version](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/) [![Flask](https://img.shields.io/badge/Framework-Flask-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/) [![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](#-部署指南) [![Support](https://img.shields.io/badge/support-50%20Platforms-brightgreen.svg)](#-支持的平台矩阵)

<p align="center">
<a href="#-交流群">交流群</a> •
<a href="#-核心特性">核心特性</a> •
<a href="#-支持的平台矩阵">支持平台</a> •
<a href="#-项目原则与免责声明">项目原则</a> •
<a href="#-部署指南">部署指南</a> •
<a href="#-api-接口">API 接口</a> •
<a href="#-自动化测试与健康自检">测试自检</a> •
<a href="#-联系作者">联系作者</a>
</p>

Media-Parser是一款专为短视频创作者与开发者打造的**100%原生本地解析工具**。

通过“智能识别 -> 本地抓取 -> 提取地址 -> 快捷下载”的闭环，助你高效获取无水印素材。

**不依赖外部API，不套壳第三方库，无浏览器开销，纯底层协议与算法逆向。**

<br>

<div id="-交流群">
  <img src="static/images/wechat-qrcode.jpg" width="180" alt="微信交流二维码"><br>
  <sub>💬 <b>扫码添加作者微信</b>（备注 <code>media-parser</code> 拉你入群交流）</sub>
</div>

</div>

---

## ✨ 核心特性

* **极速轻量**：纯 HTTP 网络协议与底层算法逆向，免启动 Chromium/Playwright 等笨重浏览器，内存占用极低（<100MB），毫秒级极速响应。
* **原生自主**：100% 本地代码闭环抓取，零外部商用 API 或第三方代解析依赖，数据链路自主可控，杜绝断流与隐私泄露风险。
* **插件化解耦**：内置 `ParserFactory` 模块自动发现与工厂分发机制，50 个平台独立解耦，遵循统一的数据契约，新增与维护平台极度轻松（详见 [📖 系统架构与生命周期](docs/architecture.md)）。
* **开箱即用**：提供标准 JSON 接口、Web 体验页与轻量运营控制台，默认内置 SQLite，Docker Compose 一键构建。
* **访问控制**：支持客户注册（可选 SMTP 邮箱验证码）、管理员配置有效期与积分、API Key 管理、全局与单平台开关、用户总量/单个密钥/平台全局三级 QPS 限流和调用日志。

---

## 💾 支持的平台矩阵

| 平台名称 | 作者 | 标题 | 文案 | 封面 | 视频 | 图集 | 多视频 | 实况 | 音频 | 字幕 | 逆向思路 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **抖音** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | [查看](docs/parsers/douyin.md) |
| **小红书** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  | [查看](docs/parsers/xiaohongshu.md) |
| **视频号** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  | [查看](docs/parsers/wechat-channels.md) |
| **微信公众号** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  | [查看](docs/parsers/wechat-mp.md) |
| **快手** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  | [查看](docs/parsers/kuaishou.md) |
| **哔哩哔哩** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  | [查看](docs/parsers/bilibili.md) |
| **豆包** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  | [查看](docs/parsers/doubao.md) |
| **即梦AI** | ✓ | ✓ | ✓ | ✓ | ✓* | ✓ | ✓ |  |  |  | [查看](docs/parsers/jimeng.md) |
| **小云雀AI** | ✓ | ✓ | ✓ | ✓* | ✓* | ✓ |  |  |  |  | [查看](docs/parsers/xiaoyunque.md) |
| **可灵AI** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/kling.md) |
| **海螺AI** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/hailuo.md) |
| **夸克AI** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/quark-ai.md) |
| **通义千问** | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  | [查看](docs/parsers/qianwen.md) |
| **腾讯元宝** | ✓ | ✓ |  | ✓ | ✓* | ✓ | ✓ |  |  |  | [查看](docs/parsers/yuanbao.md) |
| **闲鱼** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/xianyu.md) |
| **拼多多** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  | ✓ |  | [查看](docs/parsers/pinduoduo.md) |
| **Soul** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/soul.md) |
| **汽水音乐** | ✓ | ✓ |  | ✓ | ✓ |  |  |  | ✓ | ✓ | [查看](docs/parsers/qsmusic.md) |
| **QQ音乐** | ✓ | ✓ |  | ✓ | ✓ |  | ✓ |  | ✓ | ✓ | [查看](docs/parsers/qqmusic.md) |
| **网易云音乐** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  | ✓ | ✓ | [查看](docs/parsers/netease-music.md) |
| **酷狗音乐** | ✓ | ✓ |  | ✓ | ✓ |  |  |  | ✓ |  | [查看](docs/parsers/kugou-music.md) |
| **配音秀** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/peiyinxiu.md) |
| **松果时刻** | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | ✓ |  | [查看](docs/parsers/pinecone-moment.md) |
| **腾讯频道** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/tencent-channel.md) |
| **剪映 / CapCut** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  | ✓ |  | [查看](docs/parsers/jianying.md) |
| **快影** | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  | ✓ |  | [查看](docs/parsers/kwaiying.md) |
| **皮皮搞笑** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/pipigaoxiao.md) |
| **微视** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/weishi.md) |
| **AcFun** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/acfun.md) |
| **西瓜视频** | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/xigua.md) |
| **今日头条** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/toutiao.md) |
| **绿洲** | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/lvzhou.md) |
| **皮皮虾** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/pipixia.md) |
| **全民K歌** |   | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/quanminkge.md) |
| **新片场** | ✓ | ✓ |  | ✓ | ✓ |  | ✓ |  |  |  | [查看](docs/parsers/xinpianchang.md) |
| **好看视频** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/haokan.md) |
| **梨视频** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/lishipin.md) |
| **微博** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  | [查看](docs/parsers/weibo.md) |
| **知乎** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/zhihu.md) |
| **虎牙** |   | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/huya.md) |
| **美拍** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/meipai.md) |
| **最右** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  | [查看](docs/parsers/zuiyou.md) |
| **番茄小说** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/fanqie.md) |
| **红果短剧** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/fanqie.md) |
| **红果漫剧** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/fanqie.md) |
| **得物** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/dewu.md) |
| **网易LOFTER** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/lofter.md) |
| **星绘AI** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/butterflyai.md) |
| **央视** | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  |  | [查看](docs/parsers/cctv.md) |
| **央视频** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  | [查看](docs/parsers/yangshipin.md) |

<sub>注：带 `*` 的项表示该素材保留官方原生水印，未带 `*` 的项均为纯净无水印素材。</sub>

> **逆向与抓包SOP**：各平台详细技术分析与抓包规范，请查阅 [📖 平台逆向指南索引](docs/index.md) 与 [📖 通用逆向方法论](docs/reverse-guide.md)。

---

## 🚀 部署指南

> 阅读顺序：**选择运行模式（第 1 节）→ 启动服务（第 2 节）→ 按所选模式完成配置（第 3 或第 4 节，二选一）→ 通用增强配置（第 5 节，可选）**。

### 1. 选择运行模式

系统通过一个环境变量 `API_ONLY` 切换两种部署形态，根据你的实际使用场景按需选择：

| | **纯API微服务模式** | **完整运营SaaS模式** |
| :--- | :--- | :--- |
| 启用方式 | `API_ONLY=true` | `API_ONLY=false`（默认） |
| 适用场景 | 内部微服务、Bot/下载器后端、本地集成 | 独立自建站点、发卡运营、多用户管理 |
| 接口鉴权 | 免鉴权，直接调用 | API Key 鉴权 |
| Web 页面 | 无，仅提供解析接口 | 前台体验页、用户中心、管理后台 |
| 用户与计费 | 无 | 注册登录、积分扣除、多级 QPS 限流、调用日志 |
| 特点 | 零数据库开销，适合高并发与多容器扩展 | 开箱即可对外运营 |

> 平台 Cookie、动态代理、CORS 等解析相关配置两种模式通用，见 [第 5 节](#5-通用增强配置可选两种模式均生效)。

---

### 2. 启动服务

#### Docker Compose 部署（推荐）

需要 Docker Compose **v2.24 及以上**（可通过 `docker compose version` 查看）。

```bash
# 1. 获取源码
git clone https://github.com/ucmao/media-parser.git
cd media-parser

# 2. 创建配置文件（全部配置项均可选，留空即使用默认值）
cp .env.example .env
# 纯API微服务模式：在 .env 中设置 API_ONLY=true
# 完整运营SaaS模式：保持默认 API_ONLY=false 即可

# 3. 构建并启动服务
docker compose up -d --build

# 4. 查看日志与运行状态
docker compose logs -f web
```

> **修改 `.env` 后**需执行 `docker compose up -d` 重建容器才会生效（`docker compose restart` 不会读取新的环境变量）。

#### Python 本地运行

适用于调试与二次开发，推荐 **Python 3.10+**，启动时会自动读取项目根目录的 `.env`：

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 启动服务（默认端口 8051）
python app.py
```

服务就绪后可访问 `http://localhost:8051/api/health` 检查运行状态。

---

### 3. 纯API微服务模式（`API_ONLY=true`）

- **无需任何初始化**：服务启动后直接调用 `/api/v1/parse` 即可，调用方式见下方 [API 接口](#-api-接口) 的「方式 A」。
- **不加载任何 Web 页面**：首页、登录 / 注册、用户中心、管理后台均返回 404；API Key、积分、限流与调用日志全部关闭。
- **以下配置不生效，无需填写**：管理后台的各项开关、`API_BASE_URL`、`SMTP_*` 邮件配置等。
- 如需增强特定平台的解析能力，参见 [5. 通用增强配置](#5-通用增强配置可选两种模式均生效)。

---

### 4. 完整运营SaaS模式（`API_ONLY=false`，默认）

#### 4.1 首次初始化

首次部署请访问 `http://localhost:8051/auth/setup` 创建管理员账号，初始化完成后入口自动关闭。数据默认持久化在 `./data` 目录（用户、API Key、开关配置与调用日志）。

#### 4.2 后台运营开关

登录管理后台「系统设置」即可在线调整，无需重启：

* **全局开关**：API 服务总开关、前台首页、首页在线体验。
* **用户注册**：是否开放注册、每日注册上限，以及新账号默认的 QPS、试用天数与赠送积分。
* **安全防护**：IP 黑名单（命中后注册、登录、接口调用全部拒绝）。

> 「前台首页」与「用户注册」是两个独立开关：关闭首页只影响网站首页，登录 / 注册页仍可访问；如需停止新用户注册，请关闭「开放用户注册」。

#### 4.3 注册邮箱验证（可选）

默认仅需用户名 + 密码注册；在 `.env` 中配置 `SMTP_*` 后，注册需邮箱验证码（可在后台关闭）。填写示例见 [`.env.example`](.env.example)。

#### 4.4 部署在反向代理之后

使用 Nginx / Caddy 等反向代理时，建议设置：

* `TRUST_PROXY_HEADERS=true`：从代理传递的请求头中获取真实客户端 IP，保证限流、IP 黑名单与注册防护按真实 IP 生效。
* `API_BASE_URL=https://api.yourdomain.com`：控制台与接口文档中展示的对外访问地址。

---

### 5. 通用增强配置（可选，两种模式均生效）

以下配置作用于解析引擎本身，与运行模式无关，全部在 `.env` 中填写：

* **平台 Cookie 凭据**：绝大多数平台支持免登录匿名解析；如需配置小红书、视频号等平台凭证，可参考 [`.env.example`](.env.example)，详细方法见 [📖 平台Cookie配置指南](docs/cookie-config.md)。运营模式下也可在管理后台在线覆盖。
* **动态代理**：配置 `DYNAMIC_PROXY_API_URL` 后，默认在 Cookie 校验失败时自动触发平台级 15 分钟代理访问；高解析量场景可切换为「始终走代理」，每次解析从 IP 池轮换分配出口。详见 [📖 动态代理配置说明](docs/proxy-retry.md)。
* **跨域访问**：`CORS_ORIGINS` 控制允许跨域调用 `/api/*` 的来源，默认 `*`，多个来源用逗号分隔。
* **服务端口**：`WEB_PORT`，默认 `8051`。

---

## 🔌 API 接口

### 1. 接口调用方式

#### 方式 A：免鉴权调用（微服务模式）
无需申请或传递 API Key，直接传入分享链接即可解析：

```bash
curl 'http://localhost:8051/api/v1/parse?url=https://v.douyin.com/xxx/'
```

#### 方式 B：API Key 鉴权调用（运营模式）
在 URL 参数中附带后台生成的 API Key 即可调用：

```bash
curl 'http://localhost:8051/api/v1/parse?key=mp-xxx&url=https://v.douyin.com/xxx/'
```

> **提示**：接口同样完整支持 `POST` 请求（支持 JSON / Form 表单）及 `Authorization: Bearer <API_KEY>` 请求头鉴权，详细协议见 [📖 API接口与协议规范
](docs/api.md)。

---

### 2. 返回数据规范

接口以统一的 JSON 格式返回标题、正文文案、作者信息及提取出的多媒体资源（视频、图集、实况图、音频等）：

```json
{
  "retcode": 200,
  "retdesc": "成功",
  "data": {
    "video_id": "7123...",
    "platform": "抖音",
    "title": "视频标题内容",
    "desc": "视频文案内容",
    "video_url": "https://... (主视频地址)",
    "video_list": [
      "https://... (仅多视频/合集内容额外返回，首项与 video_url 相同)"
    ],
    "audio_url": "https://... (背景音乐/独立音频地址)",
    "cover_url": "https://... (高清封面地址)",
    "author": {
      "nickname": "作者昵称",
      "author_id": "作者ID",
      "avatar": "https://..."
    },
    "image_list": [
      "https://... (普通图集地址)",
      {
        "url": "https://... (实况图封面地址)",
        "live_photo_url": "https://... (实况图视频原件地址)"
      }
    ],
    "subtitles": [
      { "start": 0.64, "end": 2.12, "text": "文案/字幕内容" }
    ]
  },
  "succ": true
}
```

失败时会返回稳定的错误码：

```json
{
  "retcode": 400,
  "retdesc": "该链接尚未支持提取 / 解析失败",
  "data": null,
  "error_code": "PLATFORM_NOT_SUPPORTED",
  "succ": false
}
```

默认响应还会附带可由管理员配置或关闭的 `_tip` 服务信息字段。

> **接口说明**：标准对接建议统一使用 `/api/v1/parse`。在运营模式下，`/api/parse` 仅供网站首页在线体验（受 IP 频控限制）；在微服务模式下，`/api/v1/parse` 与 `/api/parse` 均为完全免鉴权的解析接口。

---

## 🧪 自动化测试与健康自检

本项目拥有完备的双层测试体系（Mock 单元测试 + 基于 [`tests/live_parser_samples.json`](tests/live_parser_samples.json) 的 300+ 条真实在线样本库回归）。遇到解析异常或日常部署验证时，可一键运行 50 平台健康自检：

```bash
# 50 平台极速冒烟测试（读取样本库，每个平台测 1 条最具代表性的链接，秒级完成）
python3 tests/manual_verify_parsers.py --limit 1

# 仅验证单个或指定平台（如：小云雀AI / 抖音）
python3 tests/manual_verify_parsers.py --platform "小云雀AI"
```

> 更多单测规范与 Mock 机制，请查阅 [📖 测试体系与回归验证](docs/testing.md)。

---

## 📩 联系作者

如果您在安装、使用过程中遇到问题，或有交流与定制需求，请通过以下方式联系：

* **微信**：csdnxr
* **QQ**：294323976
* **邮箱**：leoucmao@gmail.com
* **Bug反馈**：[GitHub Issues](https://github.com/ucmao/media-parser/issues)

---

## 🛡️ 项目原则与免责声明

### 1. 核心设计原则与边界红线
本项目定位为**网络传输协议分析、Web逆向工程教学与研究**，严格恪守以下原则与红线：
* **仅限公开UGC内容**：仅解析普通用户公开发布的短视频、图集素材，不支持任何私密、好友可见等未公开内容。
* **拒绝VIP付费破解**：不解析任何会员专享、单点付费、付费短剧等收费内容；系统不依赖亦不索取任何付费VIP Cookie。
* **不支持版权长视频**：专注于短视频生态，坚决不做任何爱优腾芒、Netflix、电影、电视剧等长视频版权内容的嗅探与破解。
* **无破坏性协议分析**：不破坏任何DRM加密流，不从事任何黑产或恶意绕过行为。如遇平台接口调整或合规要求，将主动调整或下线对应解析模块。

### 2. 开源协议 & 法律合规
* 本项目基于 **[MIT LICENSE](LICENSE)** 协议开源。
* **免责声明**：本项目所有代码和文档仅用于网络技术研究、接口逆向工程学习与防御性安全交流。使用者请遵守各目标平台的《用户服务协议》与相关法律法规，不得用于任何形式的商业侵权抓取或恶意攻击行为。因使用本工具造成的任何直接或间接法律责任由使用者自行承担。
