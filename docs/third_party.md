# Iris 1.0.0rc2.dev0 第三方组件清单

2026-12-21 Windows x64 本地测试版沿用 2026-12-18 RC1 的基础运行库和打包工具版本。清单按本机安装包的许可元数据及随附文件整理。此版仅供本机自测，未签名。项目许可和权属由权利人确认，仍待发布审核。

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

M6 本地测试包仅保留动态链接的 Core、Gui、Widgets、中文基础翻译、Windows 与 offscreen 平台插件和 Windows 样式。PySide6 额外安装的 Addons、Pdf 和 WebEngine 未作为组件打包。已核对的 PySide6 和 shiboken6 wheel 的许可目录只有 `LicenseRef-Qt-Commercial.txt` 引用，未含 LGPL、GPL 全文。商业条款引用不能证明项目已取得商业许可。

M9 源码的资源导航另使用 PySide6 Essentials 随附的 Qt Svg。Windows 构建清单已纳入 `QtSvg.pyd` 和 `Qt6Svg.dll`，随下一次构建一并复核。

正式分发前仍须确认适用许可方案，核对 Qt 模块和插件内第三方代码的完整声明、相应许可全文、源代码获取及库替换安排，并复核 Windows 运行时和各原生依赖的再分发条件。当前仅保留本机已有资料，没有取得对外发布授权。

## M9 网站图标（源码版）

资源导航采用 [Simple Icons 16.0.0](https://www.npmjs.com/package/simple-icons/v/16.0.0) 的五条 SVG 路径，仅作链接识别。图形来源为 [ArtStation](https://github.com/simple-icons/simple-icons/blob/16.0.0/icons/artstation.svg)、[MediBang Paint](https://github.com/simple-icons/simple-icons/blob/16.0.0/icons/medibangpaint.svg)、[Pexels](https://github.com/simple-icons/simple-icons/blob/16.0.0/icons/pexels.svg)、[Pixabay](https://github.com/simple-icons/simple-icons/blob/16.0.0/icons/pixabay.svg) 和 [Unsplash](https://github.com/simple-icons/simple-icons/blob/16.0.0/icons/unsplash.svg)。Iris 在显示时配色、缩放并裁为圆角。其余内置入口采用按用途绘制的图形。

该集合使用 [CC0 1.0](https://github.com/simple-icons/simple-icons/blob/16.0.0/LICENSE.md)。按[项目声明](https://github.com/simple-icons/simple-icons/blob/16.0.0/DISCLAIMER.md)，单个图标可能另有许可和品牌要求。[版本元数据](https://github.com/simple-icons/simple-icons/blob/16.0.0/data/simple-icons.json)未为这五项列出单独许可。品牌权利归原权利人，公开分发前需逐项复核，包括 [ArtStation 的品牌资源说明](https://www.artstation.com/about/logo)。

## 开发工具和可选功能

桌面源码版和检索实验使用 [Qwen3-VL-Embedding-2B](https://huggingface.co/Qwen/Qwen3-VL-Embedding-2B) 的固定快照 `9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda`，官方模型卡标注 Apache-2.0。经用户授权下载到本机，未提交或分发权重。复用本机 Transformers 和 PyTorch，仅用图文输入，未运行模型仓库内的 Python 脚本。见[评测](benchmarks/qwen-vl.md)。

本次构建工具还使用 setuptools 84.2.1、altgraph 0.17.5、pefile 2024.8.26（MIT），packaging 26.4（Apache-2.0 或 BSD-2-Clause），pywin32-ctypes 0.2.3（BSD-3-Clause）。开发环境测试工具 pytest 9.2.0 标注 MIT。这些工具无需由使用者另行安装。

基础包不提供 NumPy、PyTorch、Transformers、CUDA、CLIP 或 Chinese-CLIP 权重。实验记录见项目中的 `docs/benchmarks/m3-01.md`。两个快照的模型卡未明确给出独立权重许可，未授权随包分发。
