# Changelog

本文件记录傲慢 AOMAN 的主要版本变更，格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循语义化版本。

## [1.5] - 2026-12-17

### Changed

- **渲染后端反转**：桌面壳不再默认向 QtWebEngine 注入 `--disable-gpu`。默认 `hardware` 模式使用系统 GL/D3D 硬件合成并保留沙箱；页面连续两次加载失败后按「`--webengine-fallback`（`--no-sandbox`，仍硬件）→ `--webengine-software`（`--no-sandbox --disable-gpu`，软件兜底）」两级降级；`AOMAN_SOFTWARE_RENDER=1` 可显式强制软件模式排障。策略抽到 `app/backend/webengine_policy.py`。
- **CSS 减负**：移除 `body` 全屏双层径向渐变、`.hero-glow` 与侧栏 / 卡片 / 首页横幅 / 弹窗 / 缩略图的大面积渐变，改为纯色背景并保留金色描边与排版。
- **轮询减写**：`applyEngine`、总览统计、创作提示、下载框、日志等渲染函数增加签名比对，内容不变不写 DOM；`/api/overview` 空闲时降至约 9 秒一次，`/api/jobs` 保持 2.6 秒。

### Added

- 启动日志记录 `webengine mode=... flags=... fallback=... softwareRenderEnv=...`，降级时记录目标模式。

### Fixed

- 冻结版降级重启时清理 `_PYI_*` / `_MEIPASS2` 继承变量并设置 `PYINSTALLER_RESET_ENVIRONMENT=1`，修复旧 bootloader 清理共享 `_MEI` 目录导致 `icon.png` / 样式脚本 404 的问题。

### Tests

- `tests/test_core.py` 35 项 + `tests/test_prompt_ai.py` 27 项，共 62 项；新增渲染策略回归测试 2 项。

## [1.4] - 2026-12-17

### Added

- **AI 提示词优化**：接入 DeepSeek `deepseek-flash`；API Key 经 DPAPI 加密保存（`data/ai_key.dat`），只写不回显；`prompt_ai.py` 仅允许官方端点或回环测试地址，校验重定向后主机、限制响应体 1 MiB、错误不透传上游响应体、用户创意包在 `<creative_input>` 标签内隔离提示词注入；`/api/prompt/optimize` 单飞互斥（冲突 429），超时 60 秒。
- 主题化确认弹窗与提示词撤销；参考素材拆分为参考图片 / 视频 / 音频三分区上传。
- 单播放器片库（左侧播放器 + 右侧列表，支持删除与键盘选择）。
- 15 秒长视频（362 帧、4 窗渲染、22 帧重叠、pin 混合、local RoPE）。

### Changed

- 首页主标语改为「把脑海里的画面，变成眼前的作品。」；片库取消逐条 `<video preload="metadata">` 预览与下载按钮。
- 移除多层全屏渐变、固定点阵伪元素、`backdrop-filter`、`scroll-behavior:smooth` 等重绘制效果，改善滚动与拖动跟手度。

## [1.3] - 2026-12-16

### Security

- 安装封条改为每次安装随机生成 32 字节 HMAC 密钥（DPAPI 保护后写入注册表），移除 `version.py` 中写死的封条密钥。
- 冻结（发布）模式不再信任 `AOMAN_ROOT` / `AOMAN_APP_DIR` / `AOMAN_PORT` / `AOMAN_BOOT_LOG` / `QTWEBENGINE_CHROMIUM_FLAGS` 等环境变量与 `D:/Aoman` 回退。
- 服务器禁用地址复用，Windows 下设置 `SO_EXCLUSIVEADDRUSE`；安装器 / 卸载器逐级检查重解析点。
- 下载器强制 HTTPS + 必填 SHA-256，严格解析 `Content-Range` 与重定向协议；`?token=` 仅限媒体路由。
- 校验流程加锁、原子写改用同目录唯一临时文件；删除与生成竞态修复；系统工具路径改由 `GetSystemDirectoryW` / `GetWindowsDirectoryW` 获取。
- `tela.exe` 哈希基准为空时直接拒绝启动引擎。

### Tests

- 测试扩展至 22 项（鉴权、CSP、设置路径、分块拒绝、封条校验、载荷清单、哈希、JS 语法等）。

## [1.2] - 2026-12-16

### Security

- 本地 API 引入会话令牌（`X-Aoman-Token`，每次启动随机生成）；所有 `/api/*` 必须携带令牌。
- 安装时生成随机封条并绑定安装根目录、版本与 HMAC；卸载器与安装器校验封条。
- `tela_install.ps1` 固定版本与 SHA-256；`ffmpeg91.json` 首选官方 GitHub Release 并固定 7z 哈希；`dl.mjs` 强制每个条目提供 64 位十六进制 SHA-256。
- 所有 API 与媒体响应附带严格 CSP；前端移除内联样式并统一转义；HTTP 处理超时 15 秒、活动连接上限 32，拒绝 `Transfer-Encoding` 分块请求。
- 构建阶段生成 `payload_manifest.json` 并嵌入安装器，安装前逐文件校验。

### Added

- `app/backend/secret_store.py`、`app/backend/install_seal.py`。

## [1.1] - 2026-12-16

### Added

- 性能调优：FP4 注意力成为默认配置，DMAD 4 步 LoRA fold 融合加载，显存预算档位（4 / 6 / 8 GB）与内存预算。
- 按用户安装的安装器 / 卸载器（快捷方式、卸载注册项、覆盖安装保留数据）。
- `tests/test_core.py` 单元测试与合成基准脚本 `tools/bench.py`。

## [1.0] - 2026-12-16

### Added

- 首个可用版本：PySide6 桌面端 + 本地 Web 界面 + tela 引擎管理，文生音视频、首尾帧与参考素材生成，片库与设置页。
