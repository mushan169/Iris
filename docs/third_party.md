# Iris 1.0.0rc1 第三方组件清单

2026-12-18 在 Windows x64 核对了本地安装包的许可元数据、随附文件、PyInstaller 收集记录和候选目录。此版为未签名的本机自测包。项目许可和权属由权利人确认，仍待发布审核。

## 基础包

| 组件 | 本次版本 | 本地包标注及文件 |
|---|---|---|
| CPython | 3.12.16 | PSF-2.0，见 `LICENSE_PYTHON.txt` |
| SQLite | 3.54.1 | Conda 标注 blessing，见 `LICENSE.md` |
| Pillow | 13.0.0 | MIT-CMU，保留完整 `LICENSE`，其中还列出 libjpeg-turbo、libwebp、libpng、zlib-ng 等第三方声明 |
| Qt、PySide6、PySide6 Essentials、shiboken6 | 6.12.1 | Python wheel 标注 `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`，详见下文 |
| PyInstaller 引导程序与运行时 | 6.22.3 | GPLv2 或更新版本，随附 `COPYING.txt` 含 Bootloader Exception |
| PyInstaller 社区钩子 | 2026.11 | `LICENSE` 按文件类型说明 GPL 和 Apache 条款 |
| bzip2、libexpat、libffi、libzlib | 1.0.8、2.10.0、3.4.8、1.3.2 | 对应 bzip2-1.0.8、MIT、MIT、Zlib |
| OpenSSL | 3.5.9 | Apache-2.0 |
| XZ（liblzma） | 5.8.4 | Conda 整包标注 LGPL-2.1-or-later、GPL-2.0-or-later、0BSD，按 `COPYING` 区分组件 |
| UCRT、VC14 Runtime | 10.0.22621.0、14.44.35208 | Conda 标注 LicenseRef-MicrosoftWindowsSDK10、LicenseRef-MicrosoftVisualCpp2015-2022Runtime。Qt 和 shiboken6 目录也有 VC 运行时 DLL |

候选包中 `Iris/notices/` 含本清单、CPython 许可、相关 wheel 的 `.dist-info/licenses` 原件和本次 Conda 运行库缓存内的许可文件。预览图、图标和截图无需额外素材包。界面使用系统字体，安装包不提供字体文件。

### Qt 待补资料

仅保留动态链接的 Core、Gui、Widgets、中文基础翻译、Windows 与 offscreen 平台插件和 Windows 样式。PySide6 额外安装的 Addons、Pdf 和 WebEngine 未作为组件打包。已核对的 PySide6 和 shiboken6 wheel 的许可目录只有 `LicenseRef-Qt-Commercial.txt` 引用，未含 LGPL、GPL 全文。商业条款引用不能证明项目已取得商业许可。

正式分发前仍须确认适用许可方案，核对 Qt 模块和插件内第三方代码的完整声明、相应许可全文、源代码获取及库替换安排，并复核 Windows 运行时和各原生依赖的再分发条件。当前仅保留本机已有资料，没有取得对外发布授权。

## 开发工具和可选功能

本次构建工具还使用 setuptools 84.2.1、altgraph 0.17.5、pefile 2024.8.26（MIT），packaging 26.4（Apache-2.0 或 BSD-2-Clause），pywin32-ctypes 0.2.3（BSD-3-Clause）。开发环境测试工具 pytest 9.2.0 标注 MIT。这些工具无需由使用者另行安装。

基础包不提供 NumPy、PyTorch、Transformers、CUDA、CLIP 或 Chinese-CLIP 权重。实验记录见项目中的 `docs/benchmarks/m3-01.md`。两个快照的模型卡未明确给出独立权重许可，未授权随包分发。
