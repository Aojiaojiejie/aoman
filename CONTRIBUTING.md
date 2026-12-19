# 参与贡献

感谢你愿意改进傲慢 AOMAN。提交 Issue 或 Pull Request 前请先阅读本文件。

## 开发环境

- Windows 10 / 11 x64，Python 3.13（3.10+ 语法兼容），Node.js（仅测试中的 `node --check` 语法检查需要）。
- 安装依赖：`python -m pip install -r requirements.txt`。
- 运行桌面端：`python app\desktop.py`；只跑后端：`python app\backend\server.py --help`。

## 提交前自检

```powershell
python tests\test_core.py
python tests\test_prompt_ai.py
node --check app\web\app.js
```

- 两套测试共 62 项，必须全部通过；CI 会在 `windows-latest` 上重跑。
- 涉及界面或安装器的改动，请附上截图或构建验证记录。
- 涉及下载清单、哈希基准、封条、令牌、CSP、路径校验的改动，请同时补充对应测试。

## 代码约定

- **注释只写「为什么」**：非显然约束、Workaround、魔数与正则、公共 API / 模块边界、TODO / FIXME、复杂状态流转。不要给每个 getter / setter 或显而易见的赋值写注释。
- 后端（`app/backend/`）保持**纯标准库**；桌面壳与安装器使用 PySide6。
- 前端不使用外部 CDN 或内联脚本 / 样式（CSP 为 `default-src 'self'`）；动态内容统一转义。
- 不提交真实 API Key、Cookie、个人路径或真实作品数据；测试用假 Key（`sk-test-000…`）。
- 新增第三方依赖或二进制前请先开 Issue 讨论，并同步更新 `THIRD_PARTY_NOTICES.txt` 与 `licenses/`。

## 提交信息

采用 Conventional Commits，例如：

```text
fix(server): reject chunked uploads
feat(ui): add 15-second long-video template
docs: clarify tela license boundary
```

## Pull Request

1. 从 `main` 切出分支（`feat/<topic>` 或 `fix/<topic>`）。
2. 保持改动聚焦；一个 PR 只解决一件事。
3. 在 PR 描述中说明动机、实现方式、验证结果与已知限制。
4. 确认没有提交 `build/`、`dist/`、`models/`、`data/`、日志或个人数据。

## 许可证

提交贡献即表示你同意以 [Apache License 2.0](LICENSE) 授权你的贡献，并确认你有权这样做。第三方组件（tela、FFmpeg、PySide6、模型权重）仍遵循各自许可。
