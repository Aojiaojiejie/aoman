# 安全策略

## 支持的版本

只有最新发布的次版本（当前为 1.5.x）接收安全修复。

## 报告漏洞

请**不要**通过公开 Issue 报告安全问题。请使用本仓库 **Security → Report a vulnerability** 私下提交，并尽量包含：

- 受影响版本与 Windows 版本；
- 复现步骤或概念验证（PoC）；
- 影响评估（本地权限提升 / 数据泄露 / 拒绝服务等）；
- 你希望公开的时间安排（如有）。

维护者会尽快确认收到，并在修复发布后致谢（如你愿意）。

## 威胁模型

傲慢 AOMAN 是一个**单用户本地应用**：

- 本地 HTTP 服务只监听 `127.0.0.1` 的独占端口，每次启动生成随机会话令牌（`X-Aoman-Token`）；除静态资源外所有 `/api/*` 都要求令牌，`?token=` 查询参数仅限 `/api/media/output/` 与 `/api/media/upload/`。
- 桌面壳只允许主框架导航到自身的 `127.0.0.1:<port>`；Host / Origin 校验、严格 CSP（`default-src 'self'`、`object-src 'none'`、`frame-ancestors 'none'`）。
- 界面不能指定任意可执行文件或模型目录；`telaExe` / `modelsDir` 必须位于安装根内。发布模式忽略 `AOMAN_ROOT`、`AOMAN_APP_DIR`、`AOMAN_PORT`、`AOMAN_BOOT_LOG`、`QTWEBENGINE_CHROMIUM_FLAGS` 等环境变量。
- 下载与更新：`tela.exe` 固定 SHA-256；模型与组件下载强制 HTTPS + 必填 SHA-256；安装器在安装前按 `payload_manifest.json` 逐文件校验载荷。
- AI 提示词优化仅连接 DeepSeek 官方端点（`https://api.deepseek.com/chat/completions`）；API Key 经 Windows DPAPI 加密后保存，不写日志、不回显。

**不在防护范围内**：能与你以同一 Windows 用户身份运行代码的恶意程序；已提权的管理员；对本机磁盘或内存的物理访问。

## 已知残余风险

- **DPAPI 同用户边界**：`data/ai_key.dat` 与注册表中的安装封条密钥由当前用户的 DPAPI 保护，同一登录用户下的任意程序都可以调用 DPAPI 解密它们。这是本地单用户工具的固有限制。
- **安装器重解析点检查**：安装 / 卸载前的重解析点检查属于「校验后使用」，在极端并发替换场景下存在残余 TOCTOU。
- **渲染降级**：默认使用硬件合成 + QtWebEngine 沙箱；若页面连续两次加载失败，应用会依次降级到 `--no-sandbox`（硬件）与 `--no-sandbox --disable-gpu`（软件）。降级状态会写入 `%LOCALAPPDATA%\Aoman\desktop-boot.log`。`AOMAN_SOFTWARE_RENDER=1` 可显式强制软件模式。
- **模型与引擎来源**：模型权重从 ModelScope 社区仓库下载（按大小与 SHA-256 固定），tela 引擎来自其 GitHub Release（按 SHA-256 固定）。上游仓库或其许可条款变化不由本项目控制。
- **第三方组件许可**：tela 采用 Business Source License 1.1（非 OSI 开源），商业生产使用存在门槛；FFmpeg 为 GPLv3。详见 [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)。

## 发布物校验

每个 Release 附带 `SHA256SUMS.txt`。下载后可用 PowerShell 核对：

```powershell
Get-FileHash .\AomanV1.5-win64.zip -Algorithm SHA256
```
