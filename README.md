# Traffic_engine

SimEngPI is a Windows x64 traffic simulation engine with a local browser
workbench, a structured engine control API, and a local MCP adapter.

- [中文系统说明书](docs/rebuild/system-manual.md) · [下载 PDF](output/pdf/SimEngPI-system-manual.pdf)
- [框选街区并试跑](docs/rebuild/sandbox-guide.md#框选街区并试跑) · [合流预判与新旧对照](docs/rebuild/coach-merge.md)
- [Build and run](BUILD.md)
- [Engine control API](CONTROL_API.md)
- [GitHub Actions](https://github.com/gccszs/Traffic_engine/actions/workflows/engine.yml)

To refresh the printable manual after editing the Markdown, see the optional
dependencies in [print_manual.py](docs/rebuild/print_manual.py) and run
`python docs/rebuild/print_manual.py` on Windows with Microsoft Edge installed.

## CI and delivery

Pull requests to `main`, pushes to `main`, and manual runs build Release/x64 on
Windows with the pinned vcpkg dependency manifest. The gate runs the native
functional suite (including WebSocket, HTTP and MCP), 28 native experiments and
six bundled legacy scenarios. Failed checks cannot produce a release ZIP.

Get the verified ZIP and its SHA-256 sidecar from the
`windows-x64-release` artifact of a successful run. Diagnostic reports are
available as `windows-x64-verification`. Pushing a version tag such as
`v1.2.3` reruns the same gate and publishes those exact files to GitHub Releases
only after verification succeeds. The workflow does not deploy to a server.

To run the same gate locally from PowerShell with Visual Studio 2022 C++ tools
and Python 3.12 installed:

```powershell
python -m pip install -r ci/requirements-test.txt
./ci/install-dependencies.ps1
./ci/verify-release.ps1 -Dependencies ./vcpkg_installed/x64-windows
```

The Windows ZIP is a local sandbox preview, not certification of full legacy
teaching-system parity or hard real-time behavior.
