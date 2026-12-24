# Traffic_engine

SimEngPI 是一款适用于 Windows x64 的交通仿真引擎，提供本地浏览器工作台、
结构化引擎控制 API 和本地 MCP 适配器。

- [中文系统说明书](docs/rebuild/system-manual.md) · [下载 PDF](output/pdf/SimEngPI-system-manual.pdf)
- [框选街区并试跑](docs/rebuild/sandbox-guide.md#框选街区并试跑) · [合流预判与新旧对照](docs/rebuild/coach-merge.md)
- [构建与运行](BUILD.md)
- [引擎控制 API](CONTROL_API.md)
- [GitHub Actions](https://github.com/gccszs/Traffic_engine/actions/workflows/engine.yml)

修改 Markdown 后如需重新生成可打印版说明书，请查看
[print_manual.py](docs/rebuild/print_manual.py) 中列出的可选依赖，并在安装了
Microsoft Edge 的 Windows 上运行 `python docs/rebuild/print_manual.py`。

## CI 与交付

向 `main` 提交的拉取请求、推送到 `main` 的提交以及手动触发的工作流，都会在
Windows 上使用锁定的 vcpkg 依赖清单构建 Release/x64。检查流程会运行原生功能
测试套件（包括 WebSocket、HTTP 和 MCP）、28 项原生实验、六个内置旧版场景，
随后运行沙盘的 Edge 浏览器检查。任何检查失败都不会生成发布 ZIP。

成功运行后，可从 `windows-x64-release` 构件中获取已验证的 ZIP 文件及其 SHA-256
校验文件；诊断报告位于 `windows-x64-verification` 构件中。推送诸如 `v1.2.3`
这样的版本标签会重新运行同一套检查流程，并且只在验证成功后才将对应文件发布
到 GitHub Releases。该工作流不会部署到服务器。

如需在本地复现同一套检查流程，请在安装了 Visual Studio 2022 C++ 工具和
Python 3.12 的 PowerShell 中运行以下命令。浏览器检查还需要 Node.js/npm 和
Microsoft Edge：

```powershell
python -m pip install -r ci/requirements-test.txt
./ci/install-dependencies.ps1
./ci/verify-release.ps1 -Dependencies ./vcpkg_installed/x64-windows
npm --prefix ci/browser ci --no-audit --no-fund
npm --prefix ci/browser test
```

Windows ZIP 提供的是本地沙盘预览，不代表已认证完整兼容旧版教学系统，也不代表
具备硬实时行为。
