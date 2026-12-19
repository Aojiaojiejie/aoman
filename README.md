# 傲慢

**AOMAN · 本地 MiniMax H3 音视频创作工坊** — PySide6 桌面客户端 + 本地 Web 界面 + [tela](https://github.com/sfumato-ai/tela) 推理引擎。

在 RTX 5070 Laptop 8 GB 显存上，通过流式加载、显存预算与 FP4 注意力完成 1344×768、24 fps、带声音的视频生成；全部计算在本机完成，素材与作品只保存在本地。

[![CI](https://github.com/Aojiaojiejie/aoman/actions/workflows/ci.yml/badge.svg)](https://github.com/Aojiaojiejie/aoman/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

![傲慢 AOMAN 总览](docs/images/overview.png)

> 非官方项目，与 MiniMax、Sfumato AI、Qt 无隶属或背书关系。
> 本项目**自身代码**以 Apache-2.0 发布；安装包内附带的 **tela 引擎为 Business Source License 1.1**（非 OSI 开源，生产使用有门槛），**FFmpeg 为 GPLv3**，详见[许可证与第三方组件](#许可证与第三方组件)。

## 功能

- **创作台**：文生音视频（T2V）、首尾帧（FLF）、参考图 / 视频 / 音频混合（Ref2VA）；9 套提示词模板；参考素材三分区上传；随机种子；4 / 8 步；3 / 5 / 9 / 15 秒时长。
- **15 秒长视频**：362 帧 + 8 GB 显存预算，后端自动按 124 帧窗口、22 帧重叠、pin 混合、local RoPE 分 4 窗渲染；提示词用 ` || ` 分隔 4 个节拍。
- **片库播放器**：左侧播放器直接播放本地成片，右侧作品列表显示时长 / 大小 / 时间，支持删除与键盘选择；文件位于 `<ROOT>/data/outputs`。
- **模型管理**：5 个模型文件状态、SHA-256 校验、缺失文件并行断点下载（强制哈希校验）。
- **设置**：显存 / 内存预算、FP4 注意力、默认分辨率 / 时长 / 步数 / 音频、LoRA 强度、引擎日志与显存释放。
- **AI 提示词优化**：接入 DeepSeek `deepseek-flash`，API Key 经 Windows DPAPI 加密后保存于 `data/ai_key.dat`，界面只显示「已配置」不回显；仅允许 DeepSeek 官方端点。
- **引擎管理**：自动拉起 / 重启 / 停止 tela `serve`，启动前校验 `tela.exe` 固定 SHA-256（基准缺失时拒绝启动）。
- **安装与卸载**：Windows 安装包支持覆盖安装（保留作品、设置与模型）、快捷方式、卸载程序与数据保留选项。

| 创作台 | 15 秒长视频分镜 |
|---|---|
| ![创作台](docs/images/creation.png) | ![15 秒长视频分镜](docs/images/long-video-contact-sheet.png) |

## 性能实测

测试环境：RTX 5070 Laptop 8 GB 显存 / 32 GB 内存，1344×768、24 fps、lcm 4 步、shift 12/2、cfg 1.0、DMAD LoRA 1.0 fold；模型包共 49.81 GB。

| 场景 | 参数 | 墙钟时间 | 峰值显存 | 备注 |
|---|---:|---:|---:|---|
| 6 GB 预算 + FP4 | 4 步 / 124 帧 | 111.5–155.8 s | 6.47–6.92 GiB | 稳定后约 112–126 s |
| 6 GB 预算 + FP4（Ref2VA） | 4 步 / 124 帧 | 133.2 s | 6.25 GiB | 参考图 + 音视频联合生成 |
| 8 GB 预算 + FP4（15 秒长视频） | 4 步 / 362 帧 / 4 窗 pin | 532.9 s（渲染 529.1 s：DiT 443.5 / 编码 30.5 / 解码 53.3） | 约 7 GiB | 1344×768 有声，输出 16,336,487 字节（15.083 秒，362 帧 + AAC） |

界面交互（真实 QtWebEngine 壳、1460×930 逻辑尺寸、DPR 1.5）：默认硬件合成路径连续滚动 2500 ms 共 151 帧，帧间隔均值 16.67 ms、p95 16.8 ms；软件渲染对照 p95 33.4 ms。

## 系统要求

- Windows 10 / 11 x64
- NVIDIA RTX 显卡（CUDA 13.4 驱动；开发与验证环境为 RTX 5070 Laptop 8 GB）
- 磁盘：程序与依赖约 1.5 GB；模型包约 49.8 GB（首次使用在应用内「模型」页下载）
- 内存：建议 32 GB（16 GB 亦可运行，需更保守的显存预算）

## 快速开始（用户）

1. 从 [Releases](https://github.com/Aojiaojiejie/aoman/releases) 下载 `AomanV1.5-win64.zip`，解压后运行 `傲慢V1.5安装程序.exe`，按向导安装。
   - 安装根优先取注册表登记的已有安装；否则若 `D:\Aoman` 或 `%LOCALAPPDATA%\Aoman` 存在合法安装则沿用；全新安装时若系统存在 D 盘则使用 `D:\Aoman`，否则使用 `%LOCALAPPDATA%\Aoman`。
   - 静默安装：`.\傲慢V1.5安装程序.exe --silent`、`.\傲慢V1.5安装程序.exe --silent --root D:\Aoman --no-shortcut`。
2. 启动桌面图标；首次启动会自动拉起 tela 引擎。
3. 打开「模型」页下载缺失的模型文件（约 49.8 GB，强制 SHA-256 校验，支持断点续传）。
4. 在「设置」页按显存选择预算（6 GB / 8 GB）与是否启用 FP4 注意力。
5. 15 秒视频：设置页显存预算设为 `8 GB` 并重启引擎 → 创作台时长选「约 15 秒 · 362 帧 · 长视频」→ 可用「15 秒四节拍」模板或点「✦ AI 优化提示词」。

卸载：`.\卸载傲慢.exe --silent`（默认保留模型与作品数据）；加 `--remove-models --remove-data` 可一并清理。

排障：设置环境变量 `AOMAN_SOFTWARE_RENDER=1` 可强制软件渲染；启动日志位于 `%LOCALAPPDATA%\Aoman\desktop-boot.log`，其中的 `webengine mode=...` 行记录实际渲染模式。

## 从源码运行

环境：Windows x64、Python 3.13（3.10+ 语法兼容）、Node.js（仅测试中的语法检查需要）。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 桌面客户端（内嵌本地服务 + Qt WebEngine 界面）
.\.venv\Scripts\python.exe app\desktop.py

# 仅后端 HTTP 服务（纯标准库，默认 127.0.0.1:17900，每次启动随机生成会话令牌）
.\.venv\Scripts\python.exe app\backend\server.py --help
```

常用环境变量：`AOMAN_ROOT`（源码模式下的数据 / 模型根目录，默认 `%LOCALAPPDATA%\Aoman`）、`AOMAN_APP_DIR`（静态资源目录）。

## 测试

```powershell
python tests\test_core.py        # 35 项：校验/鉴权/CSP/引擎/下载/安装凭据/工具链/长视频/渲染策略
python tests\test_prompt_ai.py   # 27 项：AI 提示词优化（Key 校验、端点与重定向校验、错误映射）
```

两套测试共 62 项，仅依赖标准库与 Node.js（`tools/*.mjs` 语法检查），CI 在 `windows-latest` 上运行。

## 构建安装包

依赖：Python 3.13、`pip install -r requirements.txt`、7-Zip（解压 ffmpeg 压缩包；`7z` 在 PATH 中、位于默认安装目录，或通过环境变量 `AOMAN_7Z` / 参数 `-SevenZip <7z.exe 路径>` 指定）。Node.js 仅测试步骤需要（`-SkipTests` 可跳过）。

```powershell
# 完整构建：测试 → 拉取并校验依赖 → PyInstaller 构建 → 载荷清单 → 安装程序 → 文档入包
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -Python python

# 同时生成 ASCII 命名的发布压缩包与校验和（dist\AomanV1.5-win64.zip、dist\SHA256SUMS.txt）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -Python python -Zip
```

构建流程：

1. 运行 `tests/test_core.py` 与 `tests/test_prompt_ai.py`（可用 `-SkipTests` 跳过）。
2. `scripts/fetch_deps.py` 按 `manifests/ffmpeg91.json` 与 `manifests/tela.json` 下载 ffmpeg 9.1 essentials 与 tela v0.5.21-cu134 到 `build/deps/`，校验压缩包与解压后二进制的 SHA-256；已存在且哈希正确的文件会跳过下载。可用 `-DepsDir <dir>` 复用已有目录（布局：`<dir>/ffmpeg/ffmpeg.exe|ffprobe.exe`、`<dir>/tela/v0.5.21-cu134/...`）。
3. PyInstaller 依次构建桌面客户端、卸载程序与安装程序（配置见 `scripts/specs/`）。
4. 组装 `dist/傲慢V1.5安装包/payload/` 并生成 `scripts/payload_manifest.json`（payload 内每个文件的大小与 SHA-256，安装器启动时逐文件校验）。
5. 产物：`dist/傲慢V1.5安装包/`（安装程序 + 载荷 + 文档与许可证）。

## 安全模型（摘要）

- **本地优先**：服务只绑定 `127.0.0.1`，独占端口（Windows `SO_EXCLUSIVEADDRUSE`）；每次启动生成随机会话令牌，除静态资源外所有 `/api/*` 均要求 `X-Aoman-Token`；`?token=` 查询参数仅限 `/api/media/output/` 与 `/api/media/upload/`。
- **浏览器侧防护**：Host / Origin 校验、严格 CSP（`default-src 'self'`、`object-src 'none'`、`frame-ancestors 'none'`）、主框架只允许导航到自身 `127.0.0.1:<port>`。
- **受管路径**：界面不能指定任意可执行文件或模型目录，`telaExe` / `modelsDir` 必须位于安装根之内。
- **供应链校验**：`tela.exe` 固定 SHA-256；模型与组件下载强制 HTTPS + 必填 SHA-256；安装载荷逐文件校验；安装 / 卸载前逐级检查重解析点。
- **渲染降级**：默认硬件合成 + QtWebEngine 沙箱；页面连续两次加载失败后按「硬件无沙箱（`--no-sandbox`）→ 软件渲染（`--no-sandbox --disable-gpu`）」两级降级，`AOMAN_SOFTWARE_RENDER=1` 可显式强制软件模式排障。
- **已知边界**：同一 Windows 用户下的恶意程序仍可调用 DPAPI 解密 `data/ai_key.dat` 与安装封条密钥；安装器重解析点检查为校验后使用，极端并发替换存在残余 TOCTOU。更多说明见 [SECURITY.md](SECURITY.md)。

## 目录结构

```text
app/
  backend/server.py           纯标准库 HTTP 服务：引擎管理、任务队列、模型校验与下载、AI 路由
  backend/prompt_ai.py        DeepSeek 提示词优化纯逻辑（端点 / 重定向校验、错误映射）
  backend/secret_store.py     DPAPI 机密读写（ai_key.dat）
  backend/install_seal.py     安装封条（随机密钥 + HMAC）
  backend/webengine_policy.py QtWebEngine 渲染模式 / 降级策略
  backend/version.py          版本、产物名、长视频常量、tela 哈希基准
  desktop.py                  PySide6 QtWebEngine 桌面壳（单实例、令牌注入、降级重启）
  web/                        静态页面（index.html / app.css / app.js）
  assets/                     图标资源
installer/                    安装器与卸载器（PySide6）
manifests/                    下载清单：ffmpeg、tela、模型（均带大小与 SHA-256）
scripts/
  build.ps1                   一键构建脚本
  fetch_deps.py               下载并校验构建依赖
  specs/                      PyInstaller 配置
  payload_manifest.json       最近一次构建的载荷清单（构建时重新生成）
tests/                        test_core.py、test_prompt_ai.py
tools/                        dl.mjs 并行下载器、模型头检查、基准脚本、图标与清单工具
docs/                         截图与 V1.5 加固说明
licenses/                     GPL-3.0、LGPL-3.0、tela BSL 1.1 与 tela 第三方声明全文
```

模型、数据、缓存默认位于安装根下（`models/`、`data/`、`tela/`）；源码模式下可通过 `AOMAN_ROOT` 指定。

## 许可证与第三方组件

| 组件 | 许可 | 说明 |
|---|---|---|
| 傲慢 AOMAN 自身代码 | **Apache-2.0**（见 [LICENSE](LICENSE)） | 不覆盖下方第三方组件 |
| [tela](https://github.com/sfumato-ai/tela) v0.5.21-cu134 | **BSL 1.1**（见 [licenses/tela-BSL-1.1.txt](licenses/tela-BSL-1.1.txt)） | 非 OSI 开源。允许再分发与非生产使用；个人非商业、非营利机构、或 Total Finances 低于 100 万美元的主体可生产使用，超出需向 Licensor 购买商业许可；2030-12-07 转为 Apache-2.0 |
| FFmpeg 9.1 essentials（ffmpeg.exe / ffprobe.exe） | **GPL-3.0**（见 [licenses/GPL-3.0.txt](licenses/GPL-3.0.txt)） | 独立进程调用；对应源码 <https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz> |
| PySide6 6.12.0 / Qt / Qt WebEngine | **LGPL-3.0 / GPL-3.0**（见 [licenses/LGPL-3.0.txt](licenses/LGPL-3.0.txt)） | 打包进桌面端与安装器；Qt 为 The Qt Company Ltd 的商标 |
| 模型权重（5 个 safetensors） | 各 ModelScope 仓库许可 + MiniMax H3 模型许可 | 不随安装包分发，由应用从 ModelScope 社区仓库下载（非官方发布），使用前请自行确认许可 |

完整声明见 [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt) 与 [licenses/](licenses/)。

## 参与贡献与安全报告

- 贡献流程与提交规范见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 安全问题请勿公开提交 Issue，按 [SECURITY.md](SECURITY.md) 中的方式私下报告。
- 版本变更记录见 [CHANGELOG.md](CHANGELOG.md)。
