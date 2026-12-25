# M6-02、M6-04 Windows 基础包验证

## 2026-12-21 本地测试包 1.0.0rc2.dev0

Windows 11 x64 26300，Python 3.12.16、Pillow 13.0.0、SQLite 3.54.1、PySide6 6.12.1、PyInstaller 6.22.3。第 13 版数据库。保留原 RC1。下表标识本次本地构建，两个 ZIP 均未上传。后续 M7 代码不在该包内。

| 对象 | 文件及 SHA-256 |
| --- | --- |
| 便携包 | `dist/m6-verified/Iris-1.0.0rc2.dev0-windows-x64.zip`，35,445,011 字节，`4b0087de6ee52104a046276e83294533d04a73334725d24ba240579620d7d484` |
| 构建输入快照 | `local_data/m6-verified/Iris-M6-1.0.0rc2.dev0-source.zip`，122 个文件，`dcc0a06ad9670d1a5b823261b9ad79163ced8a1fb8a0e8bb338d98605334f64a` |

源码基于 `1718d31` 及本地改动，含 R22。快照包括 `src/iris` 下的 Python 文件、项目安装元数据、README、构建脚本与配置、当前离线手册、截图和组件清单。它用于内部复核，未确定登记范围或权利人。两个 ZIP 都通过 CRC 校验。

同日首包保留在 `dist` 根目录，摘要为 `37bb5d7ca8081eac40ad7aa23ab42410c1b02e90bd8a8adf0277e2fd7b209775`。首次构建已核对快照和工作区。复查发现升级完成后加载失败时仍显示重试升级。以原始快照为基础，仅替换 `services/library.py`、`ui/main_window.py`、`ui/upgrade.py` 和离线手册后在新目录重建。**复验请使用上表中 `m6-verified` 下的修订包。**

1. 新建不继承开发环境包的 venv，从本机 wheel 缓存离线安装 GUI、打包工具和暂存目录中的项目。非 editable 安装后执行 `pip check`、`python -I -m iris --version` 和 `python -I -W error -X utf8 scripts/iris_windows_entry.py --smoke-test` 通过。核对 torch、NumPy、transformers、onnxruntime、cupy、clip、open_clip、faiss、nvidia 均不可用。
2. 对修订快照运行 `python -I -X utf8 local_data/m6-verified/source/scripts/package_windows.py --output-dir dist/m6-verified`。解压后 124 个文件共 83,600,489 字节，其中 18 个文件在 notices 目录。逐字节核对已安装的 Python 源码与修订快照、包内[离线手册](../guide-current.md)、八张图和[组件清单](../third_party.md)。包内没有素材库、模型权重或个人设置。
3. 打包脚本以仅含系统目录的 PATH、软件渲染和隐藏 CUDA 的环境，从中文空格路径执行自检，退出码 0。再次独立解压并设 `QT_SCALE_FACTOR=1.5` 自检通过。自检使用临时库与 Qt offscreen，未读取上次使用的真实库。物理机有 NVIDIA RTX 5070 Ti Laptop GPU。

### 复验该包

在干净 Windows 和无独显设备上分别使用同一 ZIP。下列命令在含该 ZIP 的目录运行，核对摘要后解压到一个新的中文目录。自检不需要 Python。完成后另行打开程序按[用户验收表](m6.md#用户验收表待执行)操作。保留系统版本、显卡、缩放、执行人、结果和复现步骤，不记录个人素材路径。

```powershell
$zip = '.\Iris-1.0.0rc2.dev0-windows-x64.zip'
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne '4b0087de6ee52104a046276e83294533d04a73334725d24ba240579620d7d484') { throw '文件摘要不符' }
$target = Join-Path $PWD ('本地验证 ' + [guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath $zip -DestinationPath $target
$process = Start-Process -FilePath (Join-Path $target 'Iris\Iris.exe') -ArgumentList '--smoke-test' -WindowStyle Hidden -Wait -PassThru
$process.ExitCode
```

## 历史包 1.0.0rc1

2026-12-18，在 Windows 11 x64 内部版本 26300 上，使用独立的 Python 3.12.16 虚拟环境和 SQLite 3.54.1 完成本机验证。未签名候选包仅保存在本机，未上传。

| 核查项 | 结果 |
| --- | --- |
| ZIP | `dist/Iris-1.0.0rc1-windows-x64.zip`，34,791,744 字节 |
| SHA-256 | `2da9b2eba156164a7e19f76c7e8e657a9471aa5217f4b467ac36e2ec7d60d024` |
| 解压 | 119 个文件，共 82,924,641 字节。入口为 `Iris/Iris.exe` |
| 随附说明 | `Iris/guide.md`、三张合成图界面截图和 `Iris/notices/` 下的[第三方清单](../third_party.md)与可获得的许可文件 |

## 测试记录

- 从 Conda 提供的 CPython 新建不继承系统包的 venv，起初只有 pip 25.0.1。先从 PyPI 和本地缓存准备 wheel，再以 `--no-index` 从本机安装非 editable 的项目及 GUI 依赖。`pip check` 通过，`python -I -m iris --version` 返回 `Iris 1.0.0rc1`。只有 Iris、pip、Pillow 13.0.0、PySide6 及其依赖。确认找不到 NumPy、torch、transformers、onnxruntime、faiss、clip、cupy、nvidia、open_clip。此后另装 PyInstaller 6.22.3 和构建依赖。
- 在独立环境中用 [Qt 验证脚本](../../scripts/_m1_desktop.py) 操作中文路径临时库。分别生成一张 JPEG、PNG、WebP、BMP，通过窗口导入，检查四个缩略图和四张原图的尺寸。在第二个进程中重新开库，再次验证四项预览。
- [打包脚本](../../scripts/package_windows.py) 对比 venv 内已安装的 Iris 源码与当前项目，检查版本，按 [onedir 配置](../../scripts/iris_windows.spec) 生成目录。只保留 Qt Widgets 所需的模块和插件。ZIP 解压到包含中文和空格的临时目录，子进程 PATH 只含 Windows 和 System32，使用软件渲染并屏蔽 CUDA 设备。自检退出码 0。复验时还核对了 ZIP 全部文件的 CRC、手册、三张截图和许可清单内容。另以正常入口启动，按进程 ID 核对原生主窗口标题 `Iris 1.0.0rc1`，向该窗口发送关闭消息，进程正常退出。
- [自检入口](../../scripts/iris_windows_entry.py) 生成一张 64 × 32 合成 PNG，建库、导入、备份、校验并恢复至新位置。Qt offscreen 检查中文翻译，再通过主窗口打开恢复库，等待原图预览成功后退出。自检数据均在临时目录。
- `python -X utf8 -m pytest -q -rs --tb=short -W error tests/unit/test_package_windows.py` 通过 13 项，覆盖非预期文件拦截、同名包保护和离线手册插图。

初测时，备份存储模块还在开发，导入主窗口报 `ModuleNotFoundError`，待模块完成后从当前源码重新安装并复测。另一次在同一进程连续调用两次 `run_desktop` 遇到 QApplication 单例错误，按脚本约定改成每次启动新进程后通过。PyInstaller 提示 venv 自身没有 `conda-meta`，运行库取自基础解释器，并分别核对了随包文件。

## 本机复验

在完整解压后的 `Iris` 目录执行。自检成功时退出码为 0。

```powershell
$process = Start-Process -FilePath .\Iris.exe -ArgumentList '--smoke-test' -WindowStyle Hidden -Wait -PassThru
$process.ExitCode
```

从源码重建请在项目根目录使用新的 Windows x64 Python 3.12 venv。以下示例使用已激活的同版 Conda 基础解释器。若使用 Conda，需保留对应包缓存中的许可文件。实际验证时先将 `pyproject.toml`、`README.md` 和 `src/iris` 下的 Python 源文件复制到空的暂存目录，再用该目录代替命令中的 `.` 作为 pip 安装源。

```powershell
$work = ".\local_data\m6-" + [guid]::NewGuid().ToString("N")
python -m venv "$work\venv"
$py = "$work\venv\Scripts\python.exe"
& $py -I -m pip download --only-binary=:all: --dest "$work\wheels" PyInstaller==6.22.3 Pillow==13.0.0 PySide6==6.12.1 setuptools==84.2.1 wheel
& $py -I -m pip install --no-index --find-links "$work\wheels" ".[gui]"
& $py -I -m pip check
& $py -I -m iris --version
& $py -I -m pip install --no-index --find-links "$work\wheels" PyInstaller==6.22.3
& $py -I -X utf8 scripts\iris_windows_entry.py --smoke-test
& $py -I -X utf8 scripts\package_windows.py --output-dir "$work\dist"
```

打包脚本默认写入项目 `dist/`，拒绝覆盖同名文件。示例选用独立输出目录。SHA-256 仅标识本次 ZIP，重建时依赖、时间戳等可能变化。

## 仍需验证

本次复用了已有 Windows 系统和本机驱动。没有在全新 Windows 虚拟机、真正没有独立显卡的设备或网络被物理断开的机器上测试。仍需在未装开发环境的系统中验证解压、正常启动、导入、备份恢复和卸载，完成用户验收及许可复核。万张合成图性能见[独立记录](m6-02.md)。
