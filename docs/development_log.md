# 开发日志

每条记录：日期 / 任务 ID / 变更 / 验证 / 已知问题 / 下一步。按实际结果记录，不预填未来完成状态。

## 2026-12-14 · M0-01～M0-03 · 工程初始化

**已完成**

- 创建独立的 Iris 工程骨架，采用 src/ 布局、可选 GUI/dev 依赖、CLI 版本与帮助入口、最小 PySide6 启动窗口。
- 建立项目总体方案、需求、架构、数据库、AI 检索、UI、版本路线图、开发规范、软著留存说明和架构决策记录。
- 建立单元测试与未来集成测试、实验、资源目录；明确各阶段验收条件。

**验证记录（当前 Linux 容器，Python 3.13.5；不是目标 Windows 环境）**

| 命令 | 结果 |
| --- | --- |
| `python -m pytest -q` | 3 passed（版本、帮助、缺少 PySide6 时的提示） |
| `PYTHONPATH=src python -m iris --version` | Iris 0.0.1 |
| `python -m compileall -q src` | 通过语法编译 |

**已知限制**

未定位到用户已有 Iris 本地项目目录；本次建立的是独立初始化工程包，未修改用户原项目。未在 Windows/Python 3.12 安装依赖、运行 GUI 或验证 CUDA；当前容器无 PySide6。未初始化用户本地 Git 仓库、未提交远程仓库；可按 README 操作。所有素材管理与 AI 功能仍待开发。项目代号、软件许可、第三方许可与名称查重尚未确定。技术方案中的 SQLite 向量 BLOB、单写入进程等是建议性细化，后续复核。

**下一步**

M0-04：打开解压后的 Iris 目录，创建 Windows Python 3.12 虚拟环境，验证 GUI 启动与测试，检查 Git 状态并建立初始提交。随后 M1-01：实现安全的素材库创建/打开和 SQLite 初始化，不提前接入 CLIP。

## 2026-12-14 · M0-04 · Windows 工程初始化与环境验证

**工程与环境**

- 核对了 37 个初始化文件，包括 10 份规划文档、包配置、启动入口、测试和资源目录占位文件。README 的 11 个本地链接均有效。
- 实测系统为 Windows 11 家庭中文版，64 位，内部版本 26300。使用独立 CPython 3.12.10 的 `python.exe -m venv .venv` 创建环境，确认已隔离系统包。环境内 pip 为 25.0.1。
- 以可编辑方式安装 Iris 0.0.1，先安装开发依赖，再补齐 GUI 依赖。核对安装包的许可元数据，pytest 9.2.0 标注 MIT，PySide6 6.12.1 和 shiboken6 6.12.1 标注 LGPL-3.0-only、GPL-2.0-only 或 GPL-3.0-only。
- 沿用已初始化的本地 Git 仓库和 `master` 分支。本次工程基线随 `chore: initialize Iris project` 首次提交保存。已核对忽略规则，虚拟环境、测试缓存、字节码和安装元数据均已排除。

**实测结果**

下表中的 `python` 均指项目根目录下的 `.\.venv\Scripts\python.exe`。按表中顺序在新环境中可覆盖缺少 PySide6 的分支。

| 命令或检查 | 结果 |
| --- | --- |
| `python -m pip install -e ".[dev]"` 后运行 `python -m pytest -q` | 3 项通过，覆盖版本、帮助和缺少 PySide6 时的提示 |
| `python -m pip install -e ".[gui,dev]"` 后运行 `python -m pip check` | 安装成功，依赖检查通过，Qt 运行时为 6.12.1 |
| `python -m pytest -q -rs` | 2 项通过，1 项跳过。已安装 PySide6，缺失依赖用例按设计跳过，该用例在第一轮已通过 |
| `python -m iris --version`、`.\.venv\Scripts\iris.exe --version` | 两个入口均输出 `Iris 0.0.1` |
| `python -X utf8 -m iris --help`、`python -m compileall -q src tests` | 中文帮助显示正常，源码与测试编译通过 |
| `python -m iris` | Windows 检测到标题为 `Iris 0.0.1` 的主窗口，窗口句柄有效且能响应。正常关闭后进程退出码为 0 |
| Qt 离屏检查 | 主窗口为 1000 × 640，阶段 0 中文提示及版本状态栏可见，窗口可渲染并关闭 |

**问题与处理**

受限终端中的 `py -0p` 未识别解释器，改用 CPython 3.12.10 的完整路径创建环境。本机用户环境中复查确认 `py -3.12` 对应同一解释器。首次安装开发依赖时下载 setuptools 超时，获得网络访问后通过原镜像重试成功。

**下一步**

M0 验收完成。下一里程碑从 M1-01 素材库创建与打开开始，待确认后启动。

## 2026-12-14 · M0-05 · 切换到 Conda 开发环境

新增 `environment.yml`，在本机创建 Conda 环境 `iris`（Python 3.12.16、pip 26.2.2）。README 已更新创建、激活和运行方式。Conda 管理解释器和 pip，项目通过 pip 可编辑安装，沿用 `pyproject.toml` 的依赖分组，方便按需安装 Qt。已核对安装包的许可元数据，pytest 9.2.0、PySide6 6.12.1 和 shiboken6 6.12.1 与 M0-04 一致。

**验证记录**

| 命令或检查 | 结果 |
| --- | --- |
| `conda env create -f environment.yml` | 创建成功 |
| `conda run -n iris python -m pip install -e ".[dev]"` 后用该环境的 Python 运行 `-m pytest -q -rs` | 3 项通过，含缺少 PySide6 的提示 |
| `conda run -n iris python -m pip install -e ".[gui,dev]"` 后执行 `conda activate iris` 和 `python -m pip check` | 依赖检查通过，确认解释器来自该环境，Iris 从本仓库的 `src/iris` 加载 |
| `python -m iris --version`、`iris --version` | 均输出 `Iris 0.0.1` |
| `python -m pytest -q -rs` | 2 项通过，已安装 PySide6，缺失依赖用例按设计跳过 |
| Qt 离屏检查（`QT_QPA_PLATFORM=offscreen`） | 主入口可打开、渲染并关闭 1000 × 640 的主窗口，退出码为 0 |

**问题与处理**

受限终端无法直接启动 `conda.exe`，在本机 PowerShell 中完成创建和激活。首次执行 `conda env create -f environment.yml --offline` 时，缓存缺少所选 Python 和 setuptools 包，去掉 `--offline` 后使用已配置的软件源安装成功。原 `.venv` 保留，已绑定该路径的 IDE 需切换到 `iris`。

**下一步**

M1-01 素材库创建与打开，待确认后启动。

## 2026-12-14 · M0-06 · 首次推送至 GitHub

将本地 `master` 改名为 `main`，与 [mushan169/Iris](https://github.com/mushan169/Iris) 的默认分支一致。保留初始提交 `9093e80`，将 Conda 环境定义和配套文档提交为 `158b5a4`。README 改用克隆和同步步骤。

**验证记录**

| 命令或检查 | 结果 |
| --- | --- |
| Conda `iris` 环境下的 `python -m iris --version` 和 `python -m pytest -q -rs` | Iris 0.0.1，2 项通过，已安装 PySide6，缺失依赖用例按设计跳过 |
| `git push --set-upstream origin main` | 首次推送成功，本地 `main` 跟踪 `origin/main` |
| `git ls-remote --symref origin HEAD refs/heads/main` | 首次推送后，远端 HEAD 指向 `main`，提交号与本地 `158b5a4` 一致 |

**问题与处理**

本机 Git 全局代理与 Windows 当前代理不一致，已在此仓库的本地配置中为 GitHub 指定可用代理，并通过 Git Credential Manager 完成登录。代理配置和编辑器个人设置均未提交。

**下一步**

M1-01 素材库创建与打开，待确认后启动。

## 2026-12-14 · M1-01 · 创建与打开本地素材库

**变更**

- `iris.services.LibraryService` 提供 `create` 和 `open`。库的位置由调用路径确定，整库移动后保留名称和 UUID。README 增加可运行示例，启动窗口显示当前功能入口。
- 在领域层定义 `Library` 和 `LibraryStore`。本地存储实现独占创建目录与文件，最后写入清单，写入失败时按文件身份回滚。SQLite 迁移 `0 → 1` 仅建立库身份表，打开时只读核对版本、完整性和清单 UUID。
- 新增 `tests/integration/test_library_service.py` 和 `test_library_safety.py`，同步数据库设计、架构、需求、路线图与更新记录。

**验证记录**

在 Windows 11、Conda `iris`、Python 3.12.16、SQLite 3.54.1 下使用临时目录验证。

| 命令或检查 | 结果 |
| --- | --- |
| `git pull --ff-only` | 开始时已与 `origin/main` 同步，基线为 `009a879` |
| `python -X utf8 -m pytest -q -rs` | 29 项通过，其中 27 项为素材库集成测试。已安装 PySide6，缺少 GUI 依赖的 1 项用例按设计跳过 |
| 两个独立 Python 进程同时创建同一素材库 | 5 轮均只有一个成功，重开后的 UUID 与成功创建的库一致 |
| README 临时库示例及本地文档链接检查 | 创建、改名、重开后输出 `光影参考 1`，链接有效 |
| `python -X utf8 -m compileall -q src tests`、`python -X utf8 -m iris --version` | 编译通过，版本输出为 `Iris 0.0.1` |
| Qt 离屏检查 | 主窗口显示 M1 与 Python 接口提示，渲染、关闭正常 |

**问题与处理**

- `python -X utf8 -m pytest -q -k "duplicate_version_field or metadata_view"` 最初有 2 项失败。JSON 解析保留了最后一个同名版本字段，数据库查询也能从同名视图读出 UUID。现已拒绝重复键并核对身份表类型，两项回归测试通过。
- 受限终端无法创建 NTFS 联接和硬链接。在本机临时目录复测，路径联接和核心文件硬链接保护均通过。
- 当前打开操作仅校验已关闭的库。遇到事务旁文件或残缺目录时保留原状并报告错误。持续写入、异常中断恢复和桌面端选库仍待后续实现。

**下一步**

M1-02 资产仓储、导入操作日志、格式检查和 SHA-256 精确去重。

## 2026-12-14 · M1-02 · 资产仓储、导入日志与图片查重

**变更**

- 新增 `AssetService`、领域模型、SQLite 资产仓储和只读图片检查。按内容识别静态 JPEG、PNG、WebP、BMP，完整解码后从同一文件句柄计算原始字节的 SHA-256。已在 `pyproject.toml` 声明 Pillow，核对了本机安装包的 MIT-CMU 许可文件。
- 数据库升级到第 2 版。新建 `assets` 和 `file_operations`，通过唯一约束和事务绑定资产与日志。打开旧库时先验证并备份，失败回滚。清单格式版本沿用 1。
- 登记结果区分新任务、已有待办和已完成的重复素材。完成前检查库内文件的路径、格式、尺寸、大小和摘要。失败重试保留资产 ID，使用新操作 ID。README、架构、需求、数据库设计和路线图已同步。

**验证记录**

Windows 11、Conda `iris`、Python 3.12.16、SQLite 3.54.1、Pillow 13.0.0。使用临时目录和合成图片。

| 命令或检查 | 结果 |
| --- | --- |
| `git pull --ff-only` 及开发前基线 | 本地提交 `cc7fd35` 已包含远端变更。29 项通过，1 项按设计跳过 |
| `python -m pip install -e ".[gui,dev]"`、`python -m pip check` | 安装成功，依赖一致，JPEG 和 WebP 解码器可用 |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 58 项通过，已安装 PySide6，缺失 GUI 依赖用例按设计跳过。NTFS 联接与硬链接用例均在本机执行 |
| 旧库迁移和日志写入故障注入 | 迁移中断后保留可读的第 1 版备份，重试成功。操作日志插入失败时资产插入也回滚 |
| 三个独立 Python 进程对同一临时库同时登记相同图片 | 修正后连续 6 轮各返回 1 次 `reserved` 和 2 次 `in_progress`，共 6 条资产、6 个不同摘要、6 条待办 |
| README 两个示例、本地文档链接、`python -X utf8 -m compileall -q src tests` | 示例输出 `光影参考 1` 和 `PNG reserved in_progress`，链接和编译检查通过 |

**问题与处理**

- 多进程同时调用 `prepare_import` 时，部分请求曾将正在写入的回滚日志误判为异常残留。改为先取得每个库的短期文件锁，再检查旁文件及执行数据库事务。锁随文件句柄关闭而释放。
- `python -X utf8 -m pytest -q -k unknown_wal_database` 最初失败。只读连接打开未知版本的 WAL 数据库也会新增 `-wal` 和 `-shm` 文件。改为连接前检查文件头，复测确认拒绝打开前后的文件及内容一致。
- 本次集成测试由测试代码模拟原图落盘。`prepare_import` 仅登记任务，原图未放置或校验失败时，素材继续保持不可见。

**下一步**

M1-03 接入暂存复制、落盘与中断恢复，再实现批量导入、进度和取消。

## 2026-12-14 · M1-03 · 批量导入与中断恢复

**变更**

- 新增 `ImportService`。支持单文件、多文件和递归扫描文件夹。`submit` 使用后台线程执行，逐项报告进度和错误。调用方可通过 `threading.Event` 取消，之后重新提交同一批次即可复用已完成素材。
- 新增原图存储操作。独占新建暂存文件，分块复制、刷盘、复读校验，再发布至摘要路径。源文件保持不变。保留冲突文件和无法确认归属的暂存项。
- `LibraryService.open` 校验本地库后尝试恢复待办。独立的导入锁避免恢复过程接管正在复制的文件，数据库仍使用短事务。沿用第 2 版数据库和现有依赖。
- 更新启动提示、README、需求、架构、数据库设计、路线图、集成测试说明和变更日志。

**验证记录**

Windows 11、Conda `iris`、Python 3.12.16、SQLite 3.54.1、Pillow 13.0.0、PySide6 6.12.1。仅使用临时目录和合成图片。

| 命令或检查 | 结果 |
| --- | --- |
| `git pull --ff-only` 及开发前基线 | 本地 `a197fe5` 已包含远端变更。58 项通过，1 项跳过 |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 79 项通过，1 项因已安装 PySide6 跳过。包含 NTFS 联接、硬链接、并发开库、磁盘写入故障、目标抢占、取消及恢复用例 |
| 混合批次和进度回调 | 6 条进度，4 张不同格式的图片入库，1 张复用，1 张损坏报错。暂存区和待办均为空 |
| 独立子进程在原图改名前、改名后但登记完成前分别执行 `os._exit(73)` | 两次重开均恢复 1 项，源图和最终文件字节一致，待办清空，再次导入返回 `duplicate` |
| 三个独立进程同时导入同一张图片 | 连续 3 轮，每轮 1 次 `imported`、2 次 `duplicate`，操作 ID 一致，每轮只新增一份原图 |
| Qt 离屏检查 | 启动窗口显示 1000 × 640，提示文本正确，可抓取窗口并正常关闭 |
| `python -m pip check`、`python -X utf8 -m compileall -q src tests`、README 三个示例和本地文档链接 | 均通过 |

**已知限制**

- 桌面端仍为启动窗口。批量导入、进度与取消通过 Python 服务调用。取消不会中断正在进行的单次图片解码或已开始的发布。
- 文件恢复以清单和数据库检查通过为前提。SQLite 异常旁文件仍会阻止开库。内容冲突须人工核查。此次仅在 Windows 上验证，未实测 POSIX 文件发布分支。

**下一步**

M1-04 实现 Pillow 缩略图缓存、Qt 列表模型、网格展示和原图预览。

## 2026-12-15 · M1-04 · 桌面素材浏览与原图预览

**变更**

- 将原启动窗口替换为 PySide6 桌面浏览器。接入 M1-01 至 M1-03 的建库、开库、批量导入和恢复服务，支持切库、选择文件或文件夹、拖放、取消和查看失败详情。
- `AssetService.list_assets` 返回当前页和可见总数。`AssetModel` 分页加载，`AssetGrid` 按需请求缩略图，支持多选、排序和调整网格尺寸。切库、调节尺寸和切图时忽略过期结果。
- `ImageService` 使用 Pillow 校正 EXIF 方向，保留透明通道，按需重建 256 和 512 像素两档缩略图。预览单独校验并解码原图，支持滚轮缩放、拖动、实际像素、适应窗口和方向键切图。
- 继续使用数据库第 2 版，无新依赖或迁移。新增浏览和桌面交互测试，更新 README、架构、数据库设计、界面、需求、路线图与变更日志。

**验证记录**

Windows 11、Conda `iris`、Python 3.12.16、Pillow 13.0.0、PySide6 6.12.1。全部测试素材在临时目录生成，未使用个人素材或真实 Eagle 库。

| 命令或检查 | 结果 |
| --- | --- |
| `git pull --ff-only` 和开发前基线 | 本地 `c15166d` 已包含远端变更。79 项通过，1 项跳过 |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 92 项通过，1 项因已安装 PySide6 跳过。覆盖 NTFS 联接、缓存并发重建、分页、拖放、选择、预览、切库、取消和关闭 |
| `QT_SCALE_FACTOR=1.5` 下运行 `python -X utf8 -m pytest -q tests/integration/test_desktop.py -rs --tb=short -W error` | 5 项通过 |
| 四种格式的 1200 × 900 合成图片 | 缩略图分别为 256 × 192 和 512 × 384，命中缓存时像素一致，预览宽度为 1200 |
| Windows 原生 Qt 隐藏窗口与离屏渲染 | 建库、导入 15 张合成图片、网格选图、空格预览与关闭通过。检查了 1140 × 760 和 840 × 520 两种布局。Windows 设备像素比 1.5 时，100% 模式实测每个原图像素对应一个屏幕像素 |
| `python -m pip check`、`python -X utf8 -m compileall -q src tests`、README 三个示例与 27 个本地链接 | 全部通过 |

**问题与处理**

- 首次网格脚本固定等待 800 毫秒后读到 0 行。改为运行 Qt 事件循环，等待目标状态并设置超时。离屏插件默认没有字体，截图检查使用本机字体，另以 Windows 原生平台复核。
- 15 张图片在 1140 × 760 窗口下曾因滚动条显隐在四列与五列之间反复切换。预留固定滚动条宽度后稳定为五列。
- 在后台任务仍运行时提前隐藏主窗口，进程曾超时未退出。改为保留窗口并等待线程完成。可运行 `python -m pytest -q -k window_closes_during_background_work` 复测。
- 首次以 `-W error` 运行拖放用例时，Qt 6.12 将 `QPoint` 事件构造参数标为弃用。改用 `QPointF` 后通过。

**已知限制与下一步**

网格内存缓存按 128 MiB 估算淘汰，磁盘缩略图暂未设置容量配额。原图预览会解码单张完整图片，超大图可能占用较多内存。M1-05 将使用 1,000 张合成图片进行压测，并验证重启与整库移动。

## 2026-12-15 · M1-05 · 千张导入、进程重启和整库移动

**结论**

M1 基础素材管理通过计划内验收。三轮均从空库导入 1,000 张不同的合成图片，另有 4 份副本命中查重、4 个截断文件返回 `invalid_image`。重启进程和同卷移动后，库身份、全部资产 ID、元数据、排序与原图摘要均一致。详见 [M1-05 验收报告](benchmarks/m1-05.md)。

**变更**

- 新增 `scripts/benchmark_m1.py` 和 `scripts/_m1_desktop.py`，按固定种子生成四种格式的测试图片。每轮在独立的临时目录中运行三个桌面进程，逐屏读取缩略图，抽查四种格式的原图，并在退出进程后校验磁盘与 SQLite 状态。
- 新增 `tests/integration/test_m1_benchmark.py`，用 8 张独立图片和 8 个对照文件快速回归整个脚本。完整千张测试单独执行，避免让日常测试依赖机器速度。
- 在 `docs/benchmarks/` 保存实测报告和三轮 JSON 输出，更新脚本说明、README、需求、路线图、变更日志及集成测试说明。应用代码、依赖及数据库结构均未修改。

**验证记录**

Windows 11、Ryzen 9 9955HX、可见内存约 31.8 GiB、本地 NVMe／NTFS。Conda `iris`，Python 3.12.16、SQLite 3.54.1、Pillow 13.0.0、PySide6 6.12.1。仅处理临时生成的数据。

| 命令或检查 | 结果 |
| --- | --- |
| `git pull --ff-only` 及开发前测试 | 本地 `d3457c2` 已包含远端变更。92 项通过，1 项跳过 |
| `python -X utf8 -m scripts.benchmark_m1` 分别加 `--count 16` 和 `--count 104` | 两次试跑通过，104 张覆盖默认每页 96 条的分页边界 |
| `python -X utf8 -m scripts.benchmark_m1` 三轮 | 三轮输入摘要相同，正式导入分别耗时 80.8134、82.8936 和 97.1600 秒，中位数折合每秒新增 12.06 张。每轮收到 1,008 条进度信号 |
| 桌面端滚动及重开 | 每阶段完整读取 11 页、1,000 张缩略图。重启后首屏 15 张就绪耗时中位数 276.35 毫秒，整库移动后为 290.86 毫秒 |
| 移动后重放及一致性检查 | 每轮重复 1,004 项、预期损坏 4 项、新增 0 项。源文件摘要、清单和数据库摘要、缩略图相对路径与修改时间保持一致。完整性及外键检查均通过，暂存区为空 |
| 另建 4 张合成图的临时库验证检查逻辑 | 依次模拟等长原图字节变化、缺少一张缩略图和错误的待处理操作，均被正确检出 |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 93 项通过，已安装 PySide6，缺失依赖场景的 1 项按设计跳过 |
| `python -m pip check`、`python -X utf8 -m compileall -q src scripts tests`、README 示例、本地文档链接及报告中位数复算 | 通过 |

**限制与下一步**

本轮使用 Qt 离屏平台、合成图片及同卷移动。导入耗时有波动，未设固定性能门槛。未覆盖跨卷复制、断电、真实大型绘画文件或万张规模。下一任务为 M2-01 多级虚拟文件夹、素材与文件夹多对多关联及循环检查。

## 2026-12-16 · M2-01 · 多级虚拟文件夹与素材归类

**变更**

- 新增 `FolderService`、`FolderRepository` 和 SQLite 实现。支持新建、重命名、移动、删除无子文件夹的节点，以及批量添加和移出。素材可归入多个文件夹，重复添加不增加记录。未发布或无效的素材会使整批修改回滚。
- 数据库升级到第 3 版，新增 `folders` 和 `asset_folders`。旧库在迁移前备份，清单格式沿用第 1 版。以规范化名称约束同级重名，在写入时检查循环，开库时验证层级可达性。资产和文件夹共用原有库锁及独立连接。详见[数据库设计](database_design.md)。
- 桌面端新增文件夹树、目标选择和删除确认。直接归类数量与网格筛选一致。选图后可连续添加到多个文件夹，移出或删除文件夹不会改动原图。同步 README、需求、架构、界面、路线图、集成测试说明与变更记录。未新增依赖。

**验证记录**

Windows 11、Conda `iris`、Python 3.12.16、SQLite 3.54.1、Pillow 13.0.0、PySide6 6.12.1。仅使用临时库和本地合成图片。

| 命令或检查 | 结果 |
| --- | --- |
| `git pull --ff-only` | 开发基线 `7cf4ca4` 已包含远端更新 |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 108 项通过，1 项因已安装 PySide6 跳过。覆盖迁移与故障回滚、同级重名、并发互移、批量插入循环、损坏层级、归类事务、原图保护、分页、刷新与切库 |
| `QT_SCALE_FACTOR=1.5` 下运行 `python -X utf8 -m pytest -q -W error tests/integration/test_desktop.py --tb=short` | 7 项通过。另用 Windows 原生 Qt 隐藏窗口和离屏平台检查 1140 × 760、840 × 520 布局及文件夹选择框 |
| 从提交 `7cf4ca4` 读取 M1 源码，在独立进程创建第 2 版临时库并导入 108 张图 | 升级后备份仍为第 2 版，新库为第 3 版。将其中 104 张和全部 108 张分别归入两个文件夹，首个文件夹分页为 96 + 8，顺序正确。删除首个文件夹并同卷移动整库后，清单与所有原图的 SHA-256、另一个文件夹内的 108 个素材 ID 均一致，完整性和外键检查通过 |
| `python -X utf8 -m scripts.benchmark_m1 --count 104` | 新增 104 张，识别 4 份副本与 4 个损坏文件。导入、重启、移动三个阶段各加载 2 页、104 张缩略图及 4 种原图预览，重复导入未新增素材 |
| `python -m pip check`、`python -X utf8 -m compileall -q src scripts tests`、README 示例和本地链接检查 | 依赖及编译检查通过，4 个 Python 示例运行成功，44 个本地链接有效 |

**问题与处理**

新增左栏后，默认窗口的网格可用宽度为 880 像素，Qt 将刚好占满一行的第 4 张图片提前换行。计算列宽时预留 1 像素，复查确认恢复四列，加入桌面回归测试。深层文件夹的缩进曾完全遮挡名称，现允许水平滚动并在选中时定位到名称，长名称可悬停查看。

**边界与下一步**

文件夹视图只统计直接归类，不合并子树。删除有子文件夹的节点会被阻止，避免一次清除多层归类。升级后的数据库无法由 M1 程序打开。此次未使用个人素材库，也未重跑 M1 的三轮千张压测。下一任务为 M2-02 标签、评分、作者、备注、来源和批量编辑。

## 2026-12-16 · M2-02 · 标签和批量信息编辑

**变更**

新增 `MetadataService`、`MetadataPatch`、SQLite 仓储和右侧编辑面板。单选与多选使用相同的编辑流程，按字段保存修改，保留不同的原值。点击标签可添加、移除或恢复部分归类。数据库第 4 版新增标签及关联表，并在资产表保存 0–5 整数评分、作者、来源和备注。旧库按原始版本备份后升级，库清单格式不变。同步 README、架构、数据库、界面、需求和路线图。没有新增依赖。

**验证记录**

在 Windows 11、Conda `iris`、Python 3.12.16 下只使用临时库和合成图片。`git pull --ff-only` 确认基线 `5093b69` 已包含远端更新。

| 命令或检查 | 结果 |
| --- | --- |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 131 项通过，1 项因已安装 PySide6 跳过。包含第 1 至 3 版迁移、失败回滚、并发编辑、标签去重、评分范围、保留混合值和取消保护 |
| `QT_SCALE_FACTOR=1.5` 下运行 `python -X utf8 -m pytest -q -W error --tb=short tests/integration/test_desktop.py` | 11 项通过。另在 Windows 原生 Qt 隐藏窗口检查单选和批量面板、840 × 520 滚动布局与保存 |
| 独立进程以 `5093b69` 源码创建第 3 版库，导入 504 张合成图并建两层文件夹 | 自动升级至第 4 版，保留一份第 3 版备份。批量写入 504 张并单独修改 252 张，追加无效 ID 后整批回滚。同卷移动后由另一进程重开，字段、标签、两层归类、清单和全部原图摘要一致，完整性及外键检查通过 |

**问题、边界与下一步**

离屏渲染时默认字体缺少勾号，改用自绘图标。Windows 150% 缩放下标签命中数曾截断，增加文字留白后复查正常。来源仅保存在本地，移除关联保留可复用的标签。暂不提供标签分组或颜色设置。旧程序无法打开第 4 版数据库。下一任务为 M2-03 传统搜索和过滤。

## 2026-12-16 · M2-03 · 本地关键词搜索与组合筛选

**变更**

- `AssetQuery` 和 `AssetService.list_assets` 支持搜索文件名、标签、作者、备注及来源。全部字段取并集，随后与文件夹、完整标签、评分、方向和格式取交集。新增评分降序，沿用 UUID 作为同值排序键。总数和单页读取共享条件和读事务。
- 新增桌面搜索栏、Ctrl+F、无结果提示和清除操作。连续输入时延迟 220 毫秒再查询，使用请求版本避免旧结果覆盖新结果。编辑元数据后刷新标签选项，并在筛选或按评分排序时重新查询。
- 更新 README、需求、界面、架构、数据库查询说明、路线图和测试说明。继续使用第 4 版数据库，没有迁移或新依赖。

**验证记录**

Windows 11、Conda `iris`、Python 3.12.16。使用临时目录和合成图。`git pull --ff-only` 确认基线 `9c39c51` 已包含远端更新。

| 命令或检查 | 结果 |
| --- | --- |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 138 项通过，1 项因已安装 PySide6 跳过。覆盖多字段中文子串、Unicode 大小写、特殊字符、标签去重、相同评分分页、隐藏未发布素材、旧请求丢弃、条件清除和保存后刷新 |
| `QT_SCALE_FACTOR=1.5` 下运行 `python -X utf8 -m pytest -q -W error --tb=short tests/integration/test_desktop.py` | 14 项通过。另用原生 Windows 隐藏窗口和离屏渲染检查 1140 × 760 与 840 × 520 窗口的筛选、空结果和编辑布局 |
| 116 张 PNG 组合筛选 | 文件夹直接归类 112 张。关键词「光影」、完整标签「色彩」、4 星、横图、PNG 同时满足的有 104 张。Qt 网格按文件名分 96 + 8 张加载，全部 ID 与预期顺序相同，同卷移动重开后一致 |
| `python -m pip check`、`python -X utf8 -m compileall -q src scripts tests`、README 示例和文档链接 | 依赖和编译检查通过，4 段 Python 示例、信息编辑与搜索接口示例及 46 个本地链接均有效 |

**边界与下一步**

关键词按连续子串匹配，未做分词、模糊匹配或语义推理。方向按导入时记录的原始宽高判断，带 EXIF 旋转的图片可能与显示方向不同。未验证万张规模下的查询延迟。下一任务为 M2-04 回收站、恢复和永久删除保护。

## 2026-12-16 · M2-04 · 回收站、恢复及永久删除保护

**实现**

- 新增 `TrashService`、回收站仓储和原图校验。第 5 版数据库用 `deleted_at` 标识回收站，保留原图、元数据和已有归类。普通搜索、编辑和文件夹计数排除这些素材，重复导入提示先恢复。
- 回收站支持独立搜索、多选、预览及恢复。Delete 仅在普通网格触发软删除。永久删除默认取消，确认时固定选区和条目版本，在后台核对原图后逐张处理。
- 共用导入操作锁避免指纹冲突。文件移除前提交 `purge_operations`，移除后清理对应日志与关联。重开时仍有原图的条目保留在回收站，仅补完已移除原图的数据库操作。迁移和中断处理见[数据库设计](database_design.md)。

**验证**

Windows 11，Conda `iris`，Python 3.12.16。`git pull --ff-only` 确认基线为 `ff3b495`。只使用临时素材库和合成图。

| 命令或检查 | 结果 |
| --- | --- |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 153 项通过。1 项因已安装 PySide6 跳过。包含 1–4 版升级和回滚、篡改文件与路径、硬链接与目录联接、中途替换及在移除原图前后强制退出子进程 |
| `QT_SCALE_FACTOR=1.5` 下执行 `python -X utf8 -m pytest -q -W error --tb=short tests/integration/test_desktop.py` | 15 项通过。另用 Windows 原生隐藏窗口和离屏渲染验证 1140 × 760 和 840 × 520 下的归类、移入、预览列表和恢复 |
| 用 `ff3b495` 源码创建第 4 版库并打开升级 | 124 张 PNG 中按标签、评分、备注和文件夹命中 112 张。移入耗时 0.021 秒，恢复 105 张耗时 0.657 秒，确认删除其余 7 张耗时 0.434 秒。整库移动重开后 117 张原图摘要、可见数量和归类一致，124 份来源均保留。旧数据库备份为第 4 版，完整性和外键检查通过。单次小图计时仅用于验证流程 |
| `python -m pip check`、`python -X utf8 -m compileall -q src scripts tests` 和 README 检查 | 通过。执行 4 段 Python 示例、元数据与检索调用，核对 48 个本地链接 |

**修正及边界**

首次运行迁移用例时，第 4 版样例未指定 `asset_tags` 的插入列，已改为显式列名。首次执行 `python -m pytest tests/integration/test_trash.py` 时，Windows 对改名后的原图用 `fstat` 和 `lstat` 返回不同的 ctime，导致 5 个用例误报。现用同一接口对比时间戳，另用文件句柄校验身份并计算摘要。小窗口中当前节点在侧栏高度变化后会自动滚入视野。

永久删除会先校验整批，再逐张提交，已完成项无法回滚。无法识别的缩略图及既有备份可能保留。测试覆盖文件移除前后两个提交边界，未模拟断电或 SQLite 自身提交过程中断。下一步为 M3-01 独立模型实验。

## 2026-12-16 · M3-01 · 本地图文模型对比

**范围与环境**

在 M2-04 本地提交 `fb05522` 后，按用户要求开始 M3-01。先阅读 `docs/ai_design.md`，检查设备、本机缓存和已安装的运行库。获得用户明确同意后，只从 Hugging Face 下载 CLIP ViT-B/32 与 Chinese-CLIP ViT-B/16 的固定版本配置、词表和 PyTorch 权重。共约 1.36 GB，已校验下载内容。全程只用本地合成图，未上传素材或路径。

- 新增 `experiments/clip_retrieval/` 离线实验、依赖清单和[操作说明](../experiments/clip_retrieval/README.md)，结果与许可核查见[实测报告](benchmarks/m3-01.md)。版本、权重摘要、预处理、双语查询名次和耗时记录在[原始结果](benchmarks/m3-01.json)及报告内。桌面程序、数据库结构和正式包依赖保持不变。
- 初次借用本机 Python 3.12.13 环境的 PyTorch 做探测，`pip check` 报告 d2l 与 Jupyter、NumPy 等 7 项已有版本冲突。改用 Conda `iris` 的 Python 3.12.16 创建独立 `local_data/m3-01`，保留原环境，清理本次临时探测环境。
- PyTorch 官方 CUDA 安装包下载速度约 0.1 MB/s，已停止该次下载。复用本机已安装的 `torch 2.12.1+cu130` 同平台同 ABI 文件，按原安装记录逐一校验 11,932 个文件的大小和 SHA-256，经临时本地 wheel 安装到独立环境。该检查验证了与本机已有文件的一致性。复现说明提供官方安装路径，本次未完成从零下载官方 wheel 的验证。

**执行结果**

| 命令或检查 | 结果 |
| --- | --- |
| `nvidia-smi` 与实验环境 `python -X utf8 -m experiments.clip_retrieval --probe --device cuda` | RTX 5070 Ti Laptop，驱动 616.56，计算能力 12.0，CUDA 13.0 构建，GPU 矩阵计算通过 |
| `python -X utf8 -m experiments.clip_retrieval --device cuda` 和 `--device cpu` | 每模型 12 张合成图、24 条中英文查询，两端名次逐一相同。两组向量均为 512 维 float32。中文首位命中分别为 1/12 和 12/12，英文均为 12/12。GPU 每批前向耗时中位数为 24.33 和 81.95 毫秒，PyTorch 峰值显存为 645.1 和 892.5 MiB |
| 异常分支 | 缺少模型目录时报告缺失文件，不创建目录。隐藏 CUDA 设备时自动选 CPU，强制选 CUDA 时明确失败。验证向量归一化及对非法维度、零向量、NaN 和无穷值的拦截 |
| 基础环境 `python -X utf8 -m pytest -q -rs --tb=short -W error` | 157 项通过，1 项因已安装 PySide6 跳过。包含合成样本、目标排名、快照校验及缺少 PyTorch 的用例 |
| 两环境 `python -m pip check`、实验依赖离线 dry-run、`python -X utf8 -m compileall -q src scripts tests experiments` | 依赖和编译检查通过。未安装 PyTorch 的基础环境可运行 `python -m iris --version`。README 4 段示例和本地文档链接已核对 |

直接运行 `pytest -q tests/unit/test_clip_experiment.py` 首次因项目根目录未加入导入路径导致收集失败。仅调整 pytest 的 `pythonpath`，重跑 4 项通过。正式包仍仅从 `src` 构建。

**边界与下一步**

几何图结果不代表绘画场景效果，未确定产品默认模型。模型卡缺少独立的权重许可字段，不随软件分发。未实现桌面语义搜索或索引。下一任务为 M3-02，定义模型接口、模型与预处理版本、向量持久化和任务状态。

## 2026-12-17 · M3-02 · 模型接口、向量持久化与编码任务

**变更**

- 定义图像与图文编码器协议、加载和卸载流程。`LocalClipEncoder` 延迟导入可选运行库，使用 M3-01 的可信本地快照。两套候选均支持分开编码图像与文本。透明图按白底合成。模型标识覆盖权重、版本、预处理、维度、类型和归一化方式，详见[AI 设计](ai_design.md)。
- 新增 `EmbeddingService` 和 SQLite 仓储。数据库第 6 版保存模型、任务、图像向量，完成状态和向量在同一事务提交。单张任务通过素材与模型组合去重。取消、重试和中断恢复都校验当前任务状态。回收站隐藏已有向量，永久删除级联清理。详见[数据库设计](database_design.md)。
- 使用独立编码锁防止开库时误判活跃任务。耗时的推理不占用 SQLite 事务。基础环境不增加 AI 依赖。验证仅使用临时库、合成图和已授权的本地模型，无新增模型下载。

**实测**

Windows 11，Conda `iris` 和独立实验环境 `local_data/m3-01` 均为 Python 3.12.16。`git pull --ff-only` 确认本地基线 `f7ae2b6` 已包含远端更新。变更前 157 项通过、1 项跳过。

| 命令或场景 | 实际结果 |
| --- | --- |
| `python -X utf8 -m pytest -q -W error --tb=short tests/unit/test_embedding_types.py tests/integration/test_embeddings.py tests/integration/test_library_migration.py` | 57 项通过，包含浮点格式和非法值、模型隔离、并发去重、旧任务拒绝、失败重试、数据库写入故障、回收站清理、第 1 至 5 版迁移与失败回滚 |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 205 项通过，1 项因已安装 PySide6 跳过。覆盖缺少 AI 运行库时建库、开库和读取空模型列表 |
| 编码期间并发重开及子进程 `os._exit(73)` | 活跃任务保留运行状态，可同时编辑元数据。移入并立即恢复后拒绝旧结果。异常退出后重开只将运行中任务标为中断，新任务可显式重试，等待任务保持不变 |
| 使用 `f7ae2b6` 源码在独立进程创建第 5 版临时库 | 28 张可见、4 张在回收站。升级后保留 1 份第 5 版备份，无自动建模或编码。恢复、整库移动并重开后，32 张原图摘要、作者、备注、标签、评分和文件夹计数一致。SQLite 完整性与外键检查通过 |
| 独立环境设置 `$env:PYTHONPATH='src'` 后分别执行 `python -X utf8 -m experiments.clip_retrieval.verify_storage --device cpu` 和 `--device cuda` | 两种设备、两个模型均通过。每组以一张合成图和中英文两条文本对照联合推理，绝对与相对容差均为 `1e-5`。同一素材的两个 512 维小端 float32 向量各 2,048 字节，移动重开后逐字节一致。两种设备产生相同的模型标识 |
| 两环境 `python -m pip check`、`python -X utf8 -m compileall -q src tests experiments scripts`、README 示例 | 依赖、编译和 4 段 Python 示例通过，本地文档链接已核对 |

**问题与处理**

首次运行 `verify_storage` 时，Transformers 4.57.6 的 Chinese-CLIP 文本接口使用了禁用的池化层，CPU 和 CUDA 均向投影层传入了空值。适配器改为投影最后一层 CLS 向量，按该模型的联合推理结果复核通过。首次同时收集两个同名的 `test_embeddings.py` 时 pytest 报导入冲突，单元测试文件更名为 `test_embedding_types.py` 后重跑通过。

**边界与下一步**

每个素材与模型组合最多启动三次。取消会阻止结果落库，单次推理可能先完成。旧版程序无法打开第 6 版数据库。本次未测试 POSIX 编码锁，未接入桌面语义检索，也未评价真实绘画检索质量。下一步 M3-03 实现增量编码、归一化点积、Top-K、过滤和以图搜图。

## 2026-12-18 · M3-03 · 增量编码与相似度检索

**变更**

- `EmbeddingService.index_pending` 逐项处理当前模型的已排队及未索引素材，支持限量和中途停下。原图损坏时记录失败并继续，模型或存储故障会停止本轮。显式重试沿用 M3-02 的任务规则。
- `SearchService` 支持文本、库内素材和库外图片查询。复用关键词、文件夹、标签、评分、方向与格式条件。先过滤再计算 Top-K，分数相同按 UUID 升序。库内参考图默认排除自身，外部参考图可按文件摘要排除。外部图片仅经本地校验、方向校正与推理。详见[检索设计](ai_design.md)。
- 延迟导入可选的 NumPy，以 `math.sumprod` 支持缺少 NumPy 时的库内检索。核对现有独立环境中 NumPy 2.5.0 安装包的许可元数据和文件，记录在[架构文档](architecture.md)。未安装新包或下载权重。沿用第 6 版数据库，无迁移。

**实测**

Windows 11，Conda `iris` 和独立环境 `local_data/m3-01` 均为 Python 3.12.16。`git pull --ff-only` 确认本地基线 `7253485` 已包含远端更新。开发前 205 项通过、1 项跳过。全程使用临时库和合成数据。

| 命令或场景 | 结果 |
| --- | --- |
| `python -X utf8 -m pytest -q -rs --tb=short -W error tests/unit/test_ranking.py tests/integration/test_semantic_search.py tests/integration/test_embeddings.py tests/integration/test_search.py tests/integration/test_browsing.py::test_cache_preserves_alpha_and_does_not_decode_on_hit` | 40 项通过。含中途停止与再运行、模型隔离、推理中取消重试及参考图移入回收站、同分边界、组合筛选、损坏向量、外部 EXIF 和查询前后文件及数据库字节对照 |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 修正后 225 项通过，1 项因已安装 PySide6 跳过，含原有桌面与 NTFS 链接测试 |
| 独立环境设置 `$env:PYTHONPATH='src'` 后分别运行 `python -X utf8 -m experiments.clip_retrieval.verify_search --device cpu` 和 `--device cuda` | 两套模型在两种设备均通过。每个模型分 5 张、7 张、0 张编码。24 条双语查询和 12 条库内图片查询逐项核对点积与顺序，12 张库外图均在首位找到副本。按标签取第一名和移动重开后复用向量通过。详见[验证脚本](../experiments/clip_retrieval/verify_search.py) |
| 12 张几何图的首位命中 | 两种设备结果一致。CLIP 中文 1/12、英文 12/12，Chinese-CLIP 中文与英文均为 12/12。只验证小样本检索流程 |
| 内存排序对照 | 以 `Random(303)` 依次生成一条查询和 10,000 条 512 维随机向量并归一化。与逐条 `math.sumprod` 全排序的前 100 名一致。NumPy 和标准库的最大分数绝对误差分别为 `8.33e-17` 和 0。未涉及万张原图入库或端到端测速 |
| 两个环境执行 `python -m pip check` 和 `python -X utf8 -m compileall -q src tests experiments scripts`，基础环境执行 README 示例 | 依赖和编译通过，4 段 Python 示例正常运行，本地文档链接已核对 |

**问题与处理**

首次全量回归 224 项通过、1 项失败、1 项跳过。运行 `python -m pytest -q tests/integration/test_browsing.py::test_cache_preserves_alpha_and_does_not_decode_on_hit` 覆盖该场景。原测试仍拦截已迁出的 `cache._decode`，改为拦截缩略图实际调用的 `decode_verified`，保留缓存命中时禁止重新解码的断言。专项及完整复测通过。

**边界与下一步**

编码由调用方主动发起，单次处理一张。查询会读入筛选后的全部候选向量，内存随候选数量增长。未接入桌面 AI 搜索，尚未评价实际绘画素材或确定默认模型。下一步 M3-04 接入桌面检索、取消与重试，处理模型缺失和显存不足。

## 2026-12-18 · M3-04 · 桌面 AI 搜图与任务控制

**变更**

- 新增 [AISession](../src/iris/services/ai.py)、[AI 搜图面板](../src/iris/ui/ai_bar.py)及相似度网格。按模型显示覆盖数量，支持手动索引、取消、限次重试、文本与库内外图片查询、关键词和属性预过滤。回收站禁用 AI 查询。模型清单移入正式包，实验入口复用同一组校验规则。
- 默认 Chinese-CLIP 和自动设备。权重校验与加载延迟至推理，缺少本地模型或依赖时保留普通搜索。显存不足后可选择 CPU，再重新发起操作。重试仅处理失败与取消项。第 6 版数据库无需迁移。
- 本机独立模型环境内安装与基础环境同版的 PySide6 6.12.1 和可编辑 Iris。核对 PySide6、Essentials、Addons、WebEngine、Pdf、shiboken6 的许可元数据，均列出 LGPL-3.0-only、GPL-2.0-only 或 GPL-3.0-only。未改动 Conda 基础环境，未下载模型。

**实测**

Windows 11、Python 3.12.16。`git pull --ff-only` 确认基线 `ce1c768` 已包含远端更新。仅用合成图及临时库，模型加载使用本地文件。

| 命令或场景 | 结果 |
| --- | --- |
| 基础环境设置 `$env:QT_SCALE_FACTOR='1.5'` 后运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_ai_desktop.py tests/integration/test_ai_session.py tests/integration/test_desktop.py` | 39 项通过。覆盖主线程隔离、取消、重试上限、切库、缺失模型、过期结果、分数对齐、关闭、GPU 不可用与显存不足故障注入 |
| 独立环境 `python -X utf8 -m experiments.clip_retrieval.verify_desktop --device cuda` 和 `--device cpu` | 两个模型、两种设备均在 12 张合成图中完成 2 张后停止，继续补齐至 12 张，文本、库内查相似、外部图片查副本及关闭通过 |
| Windows 原生 Qt 隐藏窗口，1140 × 760、840 × 520 | 实测基础环境缺运行库提示。独立环境实测 CUDA 索引中止后续跑、中文查询「落日下的帆船」、相似图片、库外参考、评分筛选、设备和模型切换、CPU 英文检索及超长输入提示，正常退出 |
| 两环境 `python -m pip check`、`python -m iris --version` 与编译检查 | 依赖和入口可用，版本仍为 0.0.1。可从项目根目录用 `.\local_data\m3-01\Scripts\python.exe -m iris` 运行桌面 AI |

**问题与处理**

- 在单线程 Qt 线程池中，首次索引取消后继续曾阻塞在张量传输。原生和离屏窗口均复现，已结束挂起的临时验证进程。改由一个常驻 Python 工作线程持有模型会话，Qt 排队信号交付结果。加入跨调用线程状态断言和[真实窗口复测脚本](../experiments/clip_retrieval/verify_desktop.py)。复测通过。
- 旧的模型状态检查可能晚于设备切换返回。现在每次切换先使在途请求失效，覆盖数量以最新请求为准。
- 独立环境首次离线可编辑安装时，setuptools 解析含花括号的临时路径失败。将该次进程的 TEMP 和 TMP 指向忽略目录 `local_data` 后，`python -m pip install --no-index --no-deps --no-build-isolation -e .` 成功。

**边界与下一步**

停止索引会等待当前图片完成，取消查询时丢弃迟到结果。显存不足采用模拟故障，未主动耗尽设备显存。下一步 M3-05 固定测试集、质量与延迟评测。

## 2026-12-18 · M3-05 · 固定插画集检索评测

**变更**

- 新增[评测脚本与复现说明](../experiments/model_benchmark/README.md)。在每个临时库中生成 216 张原创插画，以版本、像素、查询和相关性标签的联合摘要锁定测试集。通过 Iris 应用服务，比较主体标签、双语语义检索、标签过滤与库内以图搜图。没有使用私人素材或新增依赖。
- 保存 [CPU 记录](benchmarks/m3-05-cpu.json)、[CUDA 记录](benchmarks/m3-05-cuda.json)和[实测报告](benchmarks/m3-05.md)，附上单独使用 12 张合成图的[桌面实测截图](benchmarks/m3-desktop.png)。两份 JSON 只调整了排版，已按解析后的对象与本机输出核对。

**实测**

| 命令或场景 | 结果 |
| --- | --- |
| `python -X utf8 -m pytest -q -W error tests/unit/test_model_benchmark.py tests/integration/test_model_benchmark_integration.py` | 7 项通过，覆盖固定集摘要、标注、指标、分位数、逐条复核与小型临时库流程 |
| 独立环境 `python -X utf8 -m experiments.model_benchmark --device cpu --output local_data/m3-05/cpu1.json`，另以 `--device cuda` 输出 `cuda1.json` | 两个模型在每种设备各索引 216 张。每种设备 702 组查询，每组首查与立即复查的前十名顺序一致 |
| `python -S -X utf8 -m experiments.model_benchmark.audit docs/benchmarks/m3-05-cpu.json docs/benchmarks/m3-05-cuda.json` | 仅用标准库从逐条记录复算，各 702 组的指标与延迟分位数核对通过 |
| Conda `iris` 环境 `python -X utf8 -m pytest -q -rs --tb=short -W error` | 最后一次全量回归用时 34.65 秒，256 项通过。已安装 PySide6，缺少该依赖的用例跳过 1 项 |
| README 的 Python 示例和文档相对链接 | 4 段示例运行通过，链接目标存在 |

**问题与处理**

- 临时库集成测试首次核对计时出现 1 项失败。原始计时分别保留 6 位和 3 位小数，对逐条值再次舍入偶尔差 0.001 ms。改为与排序后对应样本直接比较，允许 0.000501 ms 绝对误差，保留原有计时。按上表的两文件命令复测通过。
- 在限制 NTFS 链接的沙箱内执行全量命令，`test_preflight_rejects_unsafe_batch_before_touching_first_asset[hardlink]` 创建临时硬链接时遇到 WinError 5，247 项通过、9 项跳过、1 项失败。在允许硬链接与联接的环境中重跑同一命令通过，未放宽素材库保护。

**结论与边界**

Chinese-CLIP 中文 Recall@10 为 75.42%，CLIP 为 7.03%。CLIP 的库内图片 Recall@10 为 88.89%，Chinese-CLIP 为 79.01%。跨设备有 16 组查询的前十名正例位置不同。主体标签对照使用预先给定的正确标签。没有清空系统缓存，真实绘画与人工偏好仍需另行评测。M3 本轮任务完成，下一步为 M4-01 色板提取与颜色检索。

## 2026-12-18 · M4-01 · 色板提取与颜色检索

**变更**

- 新增[主色提取](../src/iris/analysis/colors.py)、[颜色值与仓储协议](../src/iris/domain/colors.py)、[色板服务](../src/iris/services/colors.py)和 [SQLite 仓储](../src/iris/infrastructure/database/colors.py)。在 Lab 空间聚类，按不透明度加权，以实际样本代表最多五种颜色。参数化筛选与关键词、虚拟文件夹、标签和 AI 候选共用，默认容差 15，容差 0 精确匹配色值。
- [第 7 版数据库](database_design.md)将色板完成记录与各主色分开，区分待处理和已处理的全透明图片。单张按事务保存，开库只升级结构。全库提取可取消，修复原图后可补齐。没有新增依赖、下载模型或操作个人素材库。
- 新增[桌面色板栏](../src/iris/ui/colors.py)，支持单选提色、查看比例、点击色块、中文取色器、容差滑块及批次进度。普通浏览与提色不需要模型。操作和限制见 [README](../README.md)。

**实测**

Windows 11、Python 3.12.16。起始提交 `beec5a9`，`git pull --ff-only` 确认已同步。仅使用独立临时库和合成图。

| 命令或场景 | 结果 |
| --- | --- |
| 设置 `$env:QT_SCALE_FACTOR='1.5'` 后运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/unit/test_colors.py tests/integration/test_palette_service.py tests/integration/test_palette_desktop.py tests/integration/test_ai_desktop.py tests/integration/test_library_migration.py tests/integration/test_library_service.py` | 72 项通过，覆盖颜色边界、透明度、确定性、事务回滚、取消、竞态、界面操作和迁移 |
| Conda `iris` 环境 `python -X utf8 -m pytest -q -rs --tb=short -W error` | 最终全量回归 285 项通过，35.07 秒。已安装 PySide6，跳过缺少该依赖的用例 1 项 |
| `python -X utf8 -m compileall -q src tests` | 通过 |
| 独立进程使用 `beec5a9` 源码创建第 6 版库，12 张 PNG、12 个测试向量、五星、标签，2 张在回收站 | 以当前源码升级到第 7 版，旧版备份、素材、任务和向量核对通过。先提取 10 张，恢复后补 2 张。4 线程重提同一张共 16 次，移动重开后原图摘要、色板、查询结果和外键均正常 |
| 用 [coast-v1](../experiments/model_benchmark/README.md) 生成 216 张图，核对固定摘要，批量提取，整库移动后重开 | 一轮提取 7.87 秒，共 1,080 个主色，数据库增加 176,128 B。再次补齐无待办。用 `#D67E6A`、`#FFF3B7`、`#173347` 各查容差 0、5、15、30、100，共 15 组命中 ID 与逐张 `math.dist` 计算一致。SQLite 完整性和外键检查通过 |
| Windows 原生 Qt 隐藏窗口，1140 × 760 和 840 × 520 | [单选一张后补齐另 11 张](benchmarks/m4-01.png)。按 `#D67E6A`、容差 15 命中 3 张。在同一文件夹用 Chinese-CLIP 和 CUDA 检索「落日下的帆船」，[帆船排在首位](benchmarks/m4-01-search.png)。另用 Qt 离屏模式验证真实中文取色器、色值提交和筛选 |

**问题与处理**

- 在输入关键词后 220 毫秒内立即启动批量提取，暂停分页可能吞掉首查。AI 查询在同一时段失败也可能让网格停在加载中。现于批次结束后恢复尚未显示的普通列表，并重新执行已激活的颜色筛选。两条路径已加入回归测试。
- 选图自动提取未提交时立即选色可能漏查。现在串行等待选图检查完成才允许选色，切库后丢弃迟到结果。缺失主色行的色板在单选时自动重建。调整双面板下的小窗口布局，复核 10,000 张计数、五个色块及文件夹操作无重叠。
- 新增桌面测试首次使用 `QTest.qWait` 轮询，5 个用例在开库等待时超时。改用项目已有的 `QEventLoop` 和定时器等待方式，运行 `python -X utf8 -m pytest -q -W error tests/integration/test_palette_desktop.py`，5 项通过。

**边界与下一步**

高色数图片的占比是抽样估计，细小笔触可能未入选。按解码后的 sRGB 数值分析，暂未单独转换嵌入 ICC 配置。合成图计时无法代表高分辨率绘画库的吞吐。下一任务 M4-02 为 pHash 近似重复候选。

## 2026-12-18 · M4-02 · 近似重复候选

从 `05f18bc` 开始，`git pull --ff-only` 确认已同步。新增 [64 位感知指纹](../src/iris/analysis/phash.py)、[扫描服务](../src/iris/services/duplicates.py)、[第 8 版数据库](database_design.md)和[并排核对窗口](benchmarks/m4-02.png)。按需扫描全库，支持取消、增量继续和失败详情。指纹只提供候选，确认移入回收站时再次校验两张原图。未添加依赖，未操作用户素材库。

| 验证 | 实测 |
| --- | --- |
| Windows 11、Conda `iris`，设置 `$env:QT_SCALE_FACTOR='1.5'` 后运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/unit/test_phash.py tests/integration/test_duplicate_service.py tests/integration/test_duplicate_desktop.py tests/integration/test_library_migration.py tests/integration/test_library_service.py` | 69 项通过，涵盖第 1 至 7 版迁移回滚、候选与穷举对照、透明及 EXIF、取消、错误恢复和关闭 |
| 用 `05f18bc` 源码建第 7 版临时库，导入四种格式的 12 张图 | 备份升级后 42 个主色、12 个测试向量与任务、24 条标签关联、2 张回收站素材均保留。验证并发写入、算法版本重算、整库移动、原图摘要和永久删除级联 |
| `coast-v1` 的 216 张合成图分别与 88 × 88 缩小图、质量 73 的 JPEG 对照 | 432 对指纹差异均不超过 3 位。另用 10,000 个相同指纹计算出 49,995,000 对，仅保留前 200 对 |
| 离屏 Qt、9 张临时图片，其中一张帆船图另有两份 JPEG 变体 | 找出 3 对，核对后移入回收站 1 张，剩余 1 对，关闭后网格显示 8 张。另验证确认框默认取消、恢复、失效后重扫与刷新 |

发现核对期间另一个窗口移走保留图时，拒绝本次操作后主网格可能仍显示旧内容。已在检测到失效后刷新，并补充回归断言。默认差异上限 6 位，窗口最多展示最近 200 对。相似构图可能误报，旋转或大幅裁切可能漏报。下一步 M4-03 用户确认式 AI 标签建议。

## 2026-12-18 · M4-03 · 用户确认式 AI 标签建议与 M4 验收

从 `fb610d5` 继续。新增[绘画词表](../src/iris/ai/tag_prompts.py)、[标签建议服务](../src/iris/services/suggestions.py)和[桌面确认窗口](benchmarks/m4-03.png)。沿用本地模型、AI 串行推理线程和第 8 版数据库。复用同模型图像向量，未索引时临时编码单图。48 个候选词按图文相似度排序，排除已有标签，最多显示 8 项，默认全不选。用户确认后在一个事务中追加选定关联并记录 `ai_confirmed`。无新增依赖，未下载或上传模型与图片，测试仅使用临时库及合成图。

| 验证 | 实测 |
| --- | --- |
| Windows 11、Conda `iris`，设置 `$env:QT_SCALE_FACTOR='1.5'` 后运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_ai_desktop.py tests/integration/test_ai_session.py tests/integration/test_tag_suggestions.py tests/integration/test_metadata.py` | 63 项通过。包含候选顺序、模型切换、取消、显存不足后转 CPU、回收站隔离、失败重试、事务回滚、并发手动标签保护、移库重开和筛选刷新 |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 全量 338 项通过，1 项因已安装 PySide6 跳过。另将 `PYTHONPATH` 指向 `src`，单独执行 `python -S -X utf8 -m iris`，确认无 Qt 时提示安装方式并返回 1 |
| `python -X utf8 -m compileall -q src tests`、README 的 Python 示例及文档相对链接检查 | 编译通过，4 段示例执行成功，所查链接目标均存在 |
| 独立 AI 环境，对[合成图集](../experiments/model_benchmark/README.md)中下标 4、69、102、121、167、189 的 6 张图，在 Chinese-CLIP 和 CLIP 下分别运行 CPU 与 CUDA | 每组先请求建议，再建索引后复查。24 次对照均为 8 项，组内前后名称与顺序一致，分数最大绝对差为 0。单独请求建议未将向量或标签写入数据库 |
| 840 × 520、150% 缩放，离屏 Qt 窗口，Chinese-CLIP 与 CUDA | 未建索引即可生成建议。先取消，再确认「帆船」「日落」，保留「个人参考」和四星。再次请求排除已采纳项。13 张图补齐色板后，`#D67E6A` 容差 0 与「帆船」联合筛选只命中原图。此时查重仍比较全库，找出与缩小 JPEG 差 1 位的唯一候选，关闭后 13 张均保留 |

**问题与边界**

- 生成建议期间打开查重窗口，旧任务结束后会丢弃结果，原先没有提示。现在进入其他占用主窗口的操作时主动取消建议并提示，已补充桌面回归用例。
- 帆船样例在两模型中首项均为「帆船」。木屋样例在 CLIP 中首项为「灯塔」，「木屋」第四。推荐受词表和构图限制，分数仅用于排序，真实绘画库的效果仍待验证。
- 查重最多显示差异最小的 200 对，相同素材与条件重扫会得到相同的前 200 对。查重和标签建议均需用户确认才会改变素材状态或标签。

M4-01 至 M4-03 本轮验收完成。下一任务为 M5-01 动态智能文件夹，本轮未开始该项。

## 2026-12-18 · R20、R21 · 补充素材收集与查看需求

根据实际使用反馈，在[需求说明](requirements.md)、[界面设计](ui_design.md)和[路线图](roadmap.md)补充直接拖入指定虚拟文件夹、库内多选归类及单击查看来源、配色、归属与基本信息的验收场景。两项均待开发。

当前拖放导入结束后回到全部素材，导入日志尚未记录目标文件夹。来源沿用已有文本字段，本地图片可能缺少网页出处。后续实现 R20 时需验证导入和归类之间的中断恢复，R21 需补充按素材读取全部直接归属的接口。

本轮仅更新规划文档，未修改程序或数据库，未运行应用测试。下一任务仍为 M5-01。

## 2026-12-18 · M5-01 至 M5-03 · 智能文件夹与绘画参考板

基于 `ecb7468`，开发前用 `git fetch origin main` 核对远端，确认 `origin/main` 已包含在本地历史中。沿用 Python 3.12、PySide6、SQLite 和现有缩略图，无新增依赖。只操作临时库与合成图。

- M5-01 新增[规则服务](../src/iris/services/smart_folders.py)和[规则编辑器](benchmarks/m5-01-rule.png)。保存当前筛选和可选的普通文件夹范围，按需重新计算[匹配结果](benchmarks/m5-01.png)。失效范围要求重新选择，按版次拒绝覆盖另一窗口的更新。
- M5-02 新增[参考板服务](../src/iris/services/boards.py)与[独立画布](benchmarks/m5-02.png)。支持多图摆放、缩放、旋转、调整层级、追加、移出、保存和重开。每板上限 500 个图块，视图缩放和平移不写库。
- M5-03 区分[回收站和永久删除占位](benchmarks/m5-03.png)。恢复后重新打开或刷新参考板即可显示素材，永久删除保留布局且不重绑同图。三张新表及第 9 版迁移见[数据库设计](database_design.md)。

**验证环境为 Windows 11、Python 3.12.16 和 Conda `iris`。**

| 验证 | 实测 |
| --- | --- |
| `$env:QT_SCALE_FACTOR='1.5'`，`python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_smart_folders.py tests/integration/test_smart_desktop.py tests/integration/test_boards.py tests/integration/test_board_desktop.py tests/integration/test_library_migration.py tests/integration/test_library_service.py tests/integration/test_trash.py` | 最终 104 项通过，覆盖迁移、回滚、动态筛选、画布操作、保存冲突、占位和删除中断恢复 |
| 默认缩放下 `python -X utf8 -m pytest -q -rs --tb=short -W error` | 388 项通过，1 项因已安装 PySide6 跳过。另将 `PYTHONPATH` 设为 `src` 并运行 `python -S -X utf8 -m iris`，验证缺少 Qt 时返回 1 且给出安装提示 |
| `python -X utf8 -m compileall -q src tests`、README 的 Python 代码块及相对链接 | 编译通过，5 段示例执行成功，所查文件目标均存在 |
| 用 `git archive --format=tar ecb7468 src` 的代码创建第 8 版临时库，四种格式各 4 张 | 第 9 版升级后，旧库 14 张表共 190 行在备份和新库中逐值一致，含 16 个指纹、16 份色板和 32 条标签关联。保存规则与 7 张图的参考板后移库，在新进程重开。移入回收站再恢复 1 张，命中数 7 → 6 → 7。原图及源图 SHA-256、清单、外键和完整性校验均通过。旧版拒绝打开新版库 |
| 108 张合成图，限定普通文件夹、作者、标签、4 星、横图、PNG 和主色 `#884422` | 提色前 0 张，提色后按名称分页为 96 + 8，移库重开后仍为 104 张。移入回收站 13 张后为 91 张，恢复并补齐其余 4 张的元数据后为 108 张 |
| Windows 原生 Qt 隐藏窗口及 150% 离屏窗口，18 张合成图 | 保存「四星剪影」匹配 12 张，从中取 6 张制作参考板，重开后逐图核对位置、旋转、比例和图层。移入回收站 2 张并永久删除其中 1 张，分别显示两种占位。恢复另一张并刷新后剩 1 个永久删除占位。840 × 520 窗口下色板、AI 面板同时展开仍可使用网格和文件夹 |

**复现与修复**

- 普通文件夹被另一窗口删除后，只请求导航刷新时，原规则的 UUID 仍相同，网格可能保留旧图片。现将规则可用性纳入刷新判断。打开带颜色的规则会清除旧选区，若已有提色写入尚未结束，结束后复核当前颜色条件。
- 过长关键词曾被 Qt 截断，连续刷新会累积旧子菜单。现完整回填关键词并复用管理菜单。最初空画布试运行使用了不兼容的 `QPen` 构造参数，已改用位置参数。临时截图脚本曾在窗口释放后读取错误控件，修正等待顺序后两种 Qt 平台均已跑通。
- 150% 专项复跑中 `test_color_rule_waits_for_old_inspection_to_publish` 曾在异步网格尚未填充时按行取图，引发 `IndexError`。等待导航结束且 3 行已经可用后再选择。`python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_smart_desktop.py` 连续 5 轮各 9 项通过，随后重跑专项和全量均通过。

画布使用缩略图，大幅放大后细节有限。旧库升级前的 SQLite 备份不含图片，下一项为 M6-01 一致性备份与恢复。

## 2026-12-18 · M6 · 整库备份、万张验证与本地候选版

本次推进 R17 和 R18。[使用手册](guide.md)包含从新建库到恢复的实际操作及三张离屏 Qt 截图。[测试报告](benchmarks/m6.md)汇总测试命令、适用范围和未完成的用户验收。[第三方清单](third_party.md)、[版本记录](../CHANGELOG.md)及路线图已同步。

**变更**

- `BackupService` 和 `LocalBackupStore` 按导入、编码、库事务的顺序取得锁，暂停 Iris 写入。SQLite backup API 生成 `snapshot.db`，复制库标识和已导入原图（含回收站）。生成独立 SHA-256 清单。校验时检查清单、身份、路径、文件摘要、导入日志、完整性和外键。数据库仍为第 9 版。
- 恢复仅在独立新目录或空目录执行，校验后最后发布入口文件。迁移仅操作副本。取消时按本次创建的文件身份回退。异常退出留下的非空目录禁止覆盖。桌面端加入后台任务、进度、取消和失败重试，恢复成功后由用户决定是否打开。
- 按 M6 的 v1.0 目标将本机测试版本设为 `1.0.0rc1`。`pyproject.toml` 通过 setuptools 读取 `iris.__version__`，刷新 Conda `iris` 和可选 AI 环境的可编辑安装。基础包在独立 venv 中非编辑安装，通过 PyInstaller onedir 构建。未捆绑 AI 运行库和模型，未签名，未发布。

**执行与结果**

| 本机验证 | 结果 |
| --- | --- |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 438 项通过，1 项因已安装 Qt 跳过，67.32 秒。单独使用 `PYTHONPATH=src` 和 `python -S -X utf8 -m iris` 验证缺少 Qt 时返回 1 并提示安装 |
| 150% 缩放下运行[六个专项测试文件](benchmarks/m6.md) | 101 项通过，14.30 秒。创建与恢复子进程各在复制第一张原图后强制退出，返回 73。源文件摘要不变，半成品无法打开，另选新目录可重试 |
| `python -X utf8 -m scripts.benchmark_m6`，再加 `--backup` | 两轮各导入 10,000 张 48 × 32 合成图，用时 292.445 和 295.657 秒。第二轮备份、校验、恢复用时分别为 47.307、9.306、49.032 秒。105 页、全部原图和导入日志复核通过。仅测同盘服务层，见[实测条件](benchmarks/m6-02.md) |
| D 盘临时库 → C 盘备份 → D 盘新库 | 四种格式各一张 3840 × 2160 合成图，共 25,491,302 字节。17 张表共 67 行逐值一致，含参考板、智能规则、标签、回收站、色板、指纹与四个模拟三维向量。核对四张原图 SHA-256 |
| `python -X utf8 -m compileall -q src tests scripts`，运行 README 示例和相对文件链接检查 | 编译通过，6 段 Python 示例执行成功，所查链接目标均存在 |
| 三个项目环境执行 `python -m iris --version`，独立打包环境另加 `-I` | 均输出 `Iris 1.0.0rc1`。核对安装源码与工作区 84 个 Python 文件、版本元数据和 ZIP 内容一致 |
| [Windows 打包与复验](benchmarks/m6-windows.md) | `dist/Iris-1.0.0rc1-windows-x64.zip`，34,791,744 字节，119 个文件。CRC、文档、截图和声明校验通过。在中文含空格目录解压，限制 PATH、屏蔽 CUDA，运行 `Iris.exe --smoke-test` 返回 0。另核对原生窗口标题和正常退出 |

**复现与调整**

- 首轮参考板断言把备份前已移入回收站的图片当作可用图块。改为与备份时的占位比较，并验证恢复原图后状态回到正常。
- 在关键词延迟加载期间打开备份窗口，关闭后可能停在读取页。关闭时重新发起未完成的普通检索。两个入口在默认及 150% 缩放均通过。
- 用损坏路径或时间戳运行 `test_reject_corruption_even_with_recomputed_digest`，曾在 Windows 残留 `library.db`。显式关闭未读完的 SQLite 游标后回滚正常。旧快照升级时同步登记迁移前副本，取消后原空目录保持为空。增加目标目录混入其他文件的检查。
- 刷新可编辑安装后，`PYTHONPATH=src` 仍可能先读取旧的 `.egg-info`。在项目根目录重新生成本机 setuptools `egg_info` 后，包元数据与命令行版本一致。打包初测问题与处理见[Windows 记录](benchmarks/m6-windows.md)。

**待办**

本机为既有 Windows 11 家庭版，未找到 Windows Sandbox 或可用的 Hyper-V 管理命令。独立 Python 环境、无模型依赖、软件渲染与隐藏 CUDA 的测试均已执行。M6-02 仍需全新 Windows 及实际无独显设备。M6-04 待用户验收、权属和许可核查，特别是 Qt 随附条款与原生依赖。未对外上传或准备正式申报材料。

## 2026-12-18 · R20 · 拖放导入与归类

按用户确认，先推进 R20，M6 验收独立跟踪。开发版 `1.0.0rc2.dev0`，原 RC1 ZIP 和验收环境均保留。操作和截图见[拖放说明](folder_drops.md)。

**实现**

- 从本地拖入普通文件夹行或当前普通文件夹网格，按 UUID 定向导入。核验原图后复用重复项，保留原有来源、归类、标签和评分。普通导入按钮与「全部素材」保持原有行为。取消只停止未完成项。
- 新增拖放提示、悬停展开、边缘滚动及禁放拦截。同库多选使用临时标记，拖动数据不含路径或素材 ID。归类仅新增关联，保留浏览位置及有效选区，刷新直接成员计数。
- 第 10 版数据库新增 `import_targets`。登记时保存目标，发布与归类共用事务。目标中途消失则保留原图和待办，重开时提示。可从「详情」逐张查看、重试归类，无需重新复制。重建同名文件夹不会自动接管任务。见[数据库说明](database_design.md)。

**验证**

| 范围 | 实际结果 |
| --- | --- |
| `python -X utf8 -m pytest -q -rs --tb=short -W error` | 最终 472 项通过，1 项因已安装 PySide6 跳过，113.85 秒。用 `PYTHONPATH=src` 与 `python -S -X utf8 -m iris` 单独核对缺少 Qt 时提示安装并返回 1 |
| 150% 缩放下[十一组专项测试](../tests/integration/README.md) | 最终 158 项通过，42.06 秒。覆盖拖放、无效落点、重复与损坏图片、回收站、事务回滚、进程强退、升级、备份恢复及原有桌面导入 |
| Qt offscreen 和 Windows 隐藏窗口，150% 缩放 | 在 18 张合成图中多选两张追加归类，原选区保留。向「光影」拖入一张新图和一张旧图，新增 1、复用 1。缩到 840 × 520 重复拖放，已归类 2。删除原目标后明确显示未归类，另测原图预览、重开、重试和无可用文件夹时新建 |
| 第 9 版实际代码迁移 | 从 `git archive 6a224cd src/iris` 的临时源码创建库与备份。开发版恢复后原 17 张表的 67 行逐值相等，备份文件摘要未变。旧库中另一个无目标的暂存导入升级后成功恢复。RC1 拒绝打开第 10 版库 |
| `python -X utf8 -m compileall -q src tests scripts`、README 示例与相对链接 | 编译通过，6 段示例均可执行，所查文件目标均存在 |
| 版本与包 | 刷新两个开发环境的可编辑安装，两处 `python -m iris --version` 及安装元数据均为 `1.0.0rc2.dev0`。M6 独立环境仍返回 `Iris 1.0.0rc1`，原 ZIP 摘要与[打包记录](benchmarks/m6-windows.md)一致 |

**问题与修复**

- 初次接入将导入完成信号的任务标识改为元组，旧分支未刷新网格，全量回归中 `test_m1_benchmark_smoke` 等待 `import` 标识 120 秒后超时。恢复原标识，改用 `ImportReport.folder_id` 传递目标。压测与 10 项桌面拖放测试合跑 11 项通过，再复跑全量和专项。
- 修复重复图校验期间取消仍追加归类、成功重试后返回已失效 UUID 的问题。更新旧拖放测试，使落点位于真实网格中心，避免固定坐标落在禁止放置的参考板上。按 Qt 6.12 事件接口使用 `QPointF`。临时迁移脚本初次未包含合成图工具路径，补入后复测通过。窄窗截图时先滚动到真实可见行，再发送事件。

**后续**

系统级拖放环节使用 Qt 事件模拟，未由用户在资源管理器中手动拖放。当前尚无常驻素材详情右栏，归类反馈以左栏计数、底栏与详情窗口为准。后续功能另行排期。M6 仍待全新 Windows、无独显设备、用户及许可验收，未重新打包或发布。

## 2026-12-18 · R20 反馈修订与 R16 参考板紧凑布局

**变更**

- 库内多选默认移动，按 Ctrl 追加归类。普通文件夹内的 Delete 仅移出当前归类，移至全库回收站另行确认。左栏和[图片右键菜单](benchmarks/r20-menu.png)共享原有服务，补充按名称筛选菜单、重命名、打开、复制、路径、创建副本等操作。已有多重归类不自动清理。
- [同图提示](benchmarks/r20-duplicate.png)显示新旧名称、尺寸、大小、原有归类和目标，支持移动、保留归类、从回收站恢复、独立副本、跳过和取消。常规和回收站、可移动和不可移动的选项分别记忆，仅在本批次生效。工作线程在等待期间释放库锁。确认后复核，恢复与目标归类同一事务提交。
- [数据库 11](database_design.md)保留旧图路径。显式副本用新 UUID 和独立原图，沿用暂存、校验、日志、备份及永久删除流程。未指定重复项回调的脚本沿用自动复用、遇回收站返回 `in_trash` 的规则。
- [参考板](benchmarks/r20-board.png)默认收起工具区，左上角固定菜单，右键可操作选中图块。Tab 切换工具区，F11 切换全屏，Ctrl+T 切换置顶。交互参考 [PureRef 官网](https://www.pureref.com/index.php)，仅核对本机 2.1.4 的版本信息，未读取其画板或复用资源。截图使用项目自有合成场景。

**验证**

| 范围 | 结果 |
| --- | --- |
| Conda `iris`，Python 3.12.16，PySide6 6.12.1，Qt offscreen，`python -X utf8 -m pytest -q -rs --tb=short -W error` | 485 通过，1 跳过，81.43 秒。已安装 PySide6，另以 `PYTHONPATH=src`、`python -S -X utf8 -m iris` 核对缺少 Qt 的提示及退出码 1 |
| `QT_SCALE_FACTOR=1.5`，按[专项命令](../tests/integration/README.md#r20-拖放归类与图片操作)运行 14 个文件 | 190 项通过，39.38 秒。覆盖多选拖放、默认移动与 Ctrl 追加、右键选区与筛选、Delete、重复项与取消、恢复、独立副本的备份与永久删除、迁移和参考板 |
| 第 10 版实际代码升级 | 以 `git archive 75f1830 src/iris` 的临时源码生成 6 张合成图，含多重归类、元数据、回收站、色板、规则和参考板。直接升级和旧备份恢复后均核对全部 18 表 40 行、6 份原图摘要及库内迁移前备份，完整性与外键检查通过。旧备份各文件摘要未变，第 10 版程序拒绝第 11 版库 |
| Windows 原生 Qt 隐藏窗口，150% 缩放 | 在 840 × 520 主窗口测得菜单 308 × 472、同图弹窗 808 × 484，确认按钮完整。894 × 542 参考板的画布与窗口客户区同尺寸。另在离屏环境模拟外部打开，核对路径、剪贴板及回收站确认和取消 |
| `python -X utf8 -m compileall -q src tests scripts`、`git diff --check` | 通过，命令行版本仍为 `1.0.0rc2.dev0` |

**排查记录**

- `test_m1_benchmark_smoke` 首次失败，重复对照额外生成了一档磁盘缩略图。改为读取限边内存预览，压测驱动操作真实弹窗并勾选本批次复用，后续通过。
- 初次执行 `test_context_menu_moves_copies_filters_and_respects_folder_delete` 和 `test_canvas_first_layout_keyboard_and_context_menu` 时，离屏弹出菜单后立即模拟快捷键，焦点尚未回到画布和网格。改为等到焦点切换完成再发送事件，两项单测和全量回归通过。
- 初次截图发现菜单随画布平移，改为固定在视图控件上。额外离屏探针直接链式调用确认按钮时，临时 Qt 包装对象提前释放。保留消息框引用后重测通过。

**后续**

原生外部程序启动、资源管理器跨窗口真机拖放及置顶跨应用表现仍待人工试用。未操作真实素材库，未重新打包或发布。原 RC1 候选包保留。升级试用前先用旧程序创建完整备份，再从开发版恢复到独立位置。

## 2026-12-18 · R01 自动打开上次素材库与 R16 参考板直接编辑

**变更**

- 桌面入口通过 `desktop_session.py` 在 `%LOCALAPPDATA%\Iris\session.ini` 保存成功打开的路径和库 ID。启动时使用工作线程，先比对清单 ID，再进行数据库检查、迁移与中断恢复。路径离线可在原位置恢复后重启重试，手动开库成功才会替换记录。测试窗口不使用真实设置。
- `main_window.py`、`boards.py` 和 `board_drops.py` 实现非模态参考板和网格拖入。可反复拖入同一素材，不改归类。网格右键可追加到已打开的板。外部文件复用 `ImportService` 的导入、重复项对照、恢复、进度与取消流程，禁用目录递归。只为已导入、复用或恢复的图片创建图块。
- `board_canvas.py`、`board_handles.py` 提供[角点缩放、边中点拉伸及圆柄旋转](benchmarks/r16-transform.png)，支持 Shift 吸附 15°、水平和垂直翻转、重置。主窗口回收和恢复素材可更新画布，切库前处理未保存的修改。示例图来自项目自有合成场景。
- `BoardItem`、SQLite 参考板仓储与[第 12 版迁移](database_design.md)保存图块独立的有符号横纵倍数。旧布局两轴默认 1.0。按引用保存，无需改动任何原图。更新了[操作说明](folder_drops.md)、需求、架构、界面说明与路线图。

**验证**

| 范围 | 结果 |
| --- | --- |
| Python 3.12.16，PySide6 6.12.1，Qt offscreen，`python -X utf8 -m pytest -q -rs --tb=short -W error` | 508 项通过，1 项跳过，80.18 秒。因已安装 PySide6 跳过缺依赖分支，另设 `PYTHONPATH=src` 运行 `python -S -X utf8 -m iris`，核对了安装提示与退出码 1 |
| `QT_SCALE_FACTOR=1.5`，[桌面专项命令](../tests/integration/README.md#r01-自动开库与-r16-参考板) | 67 项通过，35.61 秒。覆盖启动、拖放、参考板、近似重复候选、文件夹及桌面交互 |
| 临时库迁移与恢复 | 第 1 至 11 版升级、失败回滚、第 9 至 11 版已有图块、旧备份校验与恢复、图块独立变形及回收站占位均有测试 |
| Windows 原生 Qt 隐藏窗口，设备像素比 1.5 和 2.25 | 在 1080 × 710 及 853 × 710 画布上发送网格与本地文件拖放事件，验证中心坐标与落点相同、Shift 旋转至 60°、额外导入后保存与关闭 |
| `python -X utf8 scripts/iris_windows_entry.py --smoke-test`、`python -X utf8 -m compileall -q src tests scripts`、`git diff --check` | 通过。源码版本为 `1.0.0rc2.dev0` |

**范围与后续**

本次使用临时库和合成图片，未操作用户素材库，未重新构建或发布 RC1。拖放检查使用合成 Qt 事件，Windows 资源管理器实际跨窗口拖动和跨显示器操作仍需复验。旧库升级前请先用原程序创建并校验完整备份，推荐恢复到独立目录试用。

## 2026-12-19 · R21 右侧素材详情

在已有 R01、R16、R20 本地改动上增量开发。工作区起点为 `75f1830`，已有未提交的代码、测试和文档，未拉取、重置、暂存或提交这些改动。源码版本保持 `1.0.0rc2.dev0`，数据库保持第 12 版，未新增依赖。

**交付**

- [右栏](../src/iris/ui/details.py)和主窗口、网格、色板、信息编辑器联动。单选展示预览、主色与占比、文件名、作者、来源、备注、标签、归属、评分及基本信息。导入时间按本地时区显示。未记录源文件日期时省略该项。支持折叠、滚动、复制、按色筛选、跳转文件夹和批量编辑。见[操作说明](../README.md#在右栏查看素材详情)。
- [详情服务](../src/iris/services/details.py)仅查询该素材的标签和全部直接归属，保留原有 ID 查询接口。共享网格缩略图和顶部色板任务，校验库、素材 ID 和请求版本，清空选区、切库或进入回收站时丢弃旧结果。修改元数据后如需重新筛选或按评分排序，仅在刷新后首个加载页中仍有原素材时恢复单选。
- [本地出处读取](../src/iris/services/provenance.py)仅在库内来源为空时运行。候选限支持的 PNG 文本和 PNG、JPEG、WebP 的明确 XMP 来源字段。图片损坏或缺少来源时保留已存字段。「采用」进入编辑，确认保存时复核来源仍为空。若其他操作已填入来源，整笔编辑回滚，保留草稿。

**验证**

使用 Conda `iris` 环境，Python 3.12.16、PySide6 6.12.1、Pillow 13.0.0。素材均为临时生成的测试图。截图使用项目自有[合成插画](../experiments/model_benchmark/scenes.py)，未读取个人素材库，未下载模型或访问图片中的网址。

| 范围 | 实测结果 |
| --- | --- |
| Qt offscreen，`python -X utf8 -m pytest -q -rs --tb=short -W error` | 开发前 508 项通过、1 项跳过。最终 547 项通过、1 项跳过，91.14 秒。新增的 39 项均通过 |
| `QT_SCALE_FACTOR=1.5`，[专项命令](../tests/integration/README.md#r21-右侧素材详情) | 101 项通过，35.94 秒。覆盖反序返回、切库、重选同一 ID、出处优先级及保存冲突、归类刷新、透明图、损坏原图和窄窗 |
| Windows 原生 Qt 隐藏窗口，设备像素比 1.5 | 核对 [1260 × 864 详情](benchmarks/r21-details.png)和 [840 × 520 出处展开](benchmarks/r21-source.png)。窄窗收起、展开后网格视口宽分别为 580、278 逻辑像素，选中图仍可见，详情横向滚动范围为 0，能滚动至导入时间 |
| 入口与静态检查 | 已安装 PySide6，跳过缺依赖用例。另设 `PYTHONPATH=src` 运行 `python -S -X utf8 -m iris`，出现安装提示并按预期返回 1。`python -X utf8 scripts/iris_windows_entry.py --smoke-test`、`python -X utf8 -m compileall -q src tests scripts`、`git diff --check` 均通过 |

**排查记录**

首次运行 `test_desktop.py -k folder_filter_survives_paging` 时，默认展开右栏使原四列布局变成三列。该用例现先收起右栏，保留原四列断言。`test_details_desktop.py -k compact` 曾复现离屏字体下色值超宽和基本信息重叠，改为按实际宽度选择一列或两列并给字段标题预留宽度。原生窗口用连续 144 个字母的网址发现截断，已修复断行并检查复制全文。`-k adoption_conflict` 初测因未应答放弃草稿对话框而中止，测试现显式模拟放弃，原有未保存确认仍生效。

后续可在真实使用中复验跨显示器缩放及不同绘图软件写出的来源字段。未重新打包或发布。M6 的干净 Windows、无独显设备、用户验收和许可确认继续单独跟踪。

## 2026-12-19 · R04、R21 主窗口看图与 R16 参考板窗口

**变更**

- [主窗口](../src/iris/ui/main_window.py)在网格与[原图](../src/iris/ui/preview.py)间切换。双击、空格、Enter 和[右键菜单](benchmarks/r04-menu.png)共用同一入口。切图联动单选与右栏，返回时保留筛选并定位最后查看的素材。窄窗为右栏临时收起文件夹。放大超出视野时可拖动右下角[小地图](../src/iris/ui/preview_map.py)。
- [参考板](../src/iris/ui/boards.py)使用无边框窗口。鼠标进入顶边 10 个逻辑像素显示[浮动栏](../src/iris/ui/board_chrome.py)，离开后约 180 毫秒收起。支持 20% 到 100% 不透明度、置顶、拖动标题、窗口按钮和边缘缩放。空板引导及右键菜单可浏览本地图片，复用已有查重、取消和容量检查。拖到引导层的图片也按画布坐标放置。
- [画布](../src/iris/ui/board_canvas.py)在窗口尺寸变化时保持左上角和倍率。初次载入、主动按 F 可适应整板，迟到的缩略图不能撤销用户的视野调整。缩小后暂时看不见的图片仍保留在原位置。沿用第 12 版数据库，无新增依赖。
- 同步 README、[使用说明](folder_drops.md)、需求、UI 设计、架构、路线图和测试说明。截图取自项目自有合成插画和临时素材库。

**验证**

Conda `iris` 环境使用 Python 3.12.16、PySide6 6.12.1、Pillow 13.0.0。全部测试与截图使用临时数据。

| 范围 | 结果 |
| --- | --- |
| Qt offscreen，`QT_SCALE_FACTOR=1`，`python -X utf8 -m pytest -q -rs --tb=short -W error` | 562 项通过，1 项跳过，98.68 秒。已安装 PySide6，缺少依赖场景单独验证 |
| `QT_SCALE_FACTOR=1.5`，[看图与参考板专项命令](../tests/integration/README.md#主窗口看图与参考板窗口) | 98 项通过，40.44 秒。包含主窗口、详情、归类、参考板、导航、相似图对比和搜索交互 |
| Windows 原生 Qt 隐藏窗口，设备像素比 1.5 | 核对 [1320 × 850 主窗口](benchmarks/r04-inline.png)与 840 × 520 窄窗，验证[空板顶栏](benchmarks/r16-hover.png)悬停和收起。两张图同时在板时将窗口从 830 × 540 改为 420 × 280、1100 × 675，再还原。图块中心始终在 (221, 270) 和 (610, 270)，倍率保持 1.582375 |
| 入口和静态检查 | `python -X utf8 scripts/iris_windows_entry.py --smoke-test`、`python -X utf8 -m compileall -q src tests scripts`、`git diff --check` 通过。设置 `PYTHONPATH=src` 后执行 `python -S -X utf8 -m iris`，显示安装提示并按预期返回 1 |

**排查记录**

初测运行 `test_desktop.py` 和 `test_folder_drop_desktop.py`，发现弹窗关闭后焦点尚未恢复时 Esc 无法返回，以及尚未开库时文件夹栏提前显示。已补充看图控件自身的按键处理和库状态判断。全量测试还在连续关闭参考板时卡住，按 `test_backup_desktop.py test_board_chrome.py test_board_desktop.py` 的顺序复现。测试等待函数退出后仍有定时器轮询已销毁的窗口。显式停止轮询和超时定时器后，原顺序 25 项通过，随后全量通过。

后续在不同缩放比例的显示器间复验鼠标拖动和系统边框缩放。本轮交付源码开发版，未重新打包或发布 Windows 安装包。

## 2026-12-19 · R16 主窗口最小化后参考板保持独立

Windows 上用临时库复现。打开参考板再最小化主窗口，系统的 `IsWindowVisible` 对参考板返回 0，Qt 的 `isVisible()` 仍为真。置顶和普通模式都会发生。`GetWindow(GW_OWNER)` 显示参考板的所有者是 Iris 主窗口。

[参考板](../src/iris/ui/boards.py)改为独立顶层窗口，自行应用通用样式和图标。[主窗口](../src/iris/ui/main_window.py)仍持有参考板实例，负责重新唤起、退出与切库确认、关闭后的清理。未改动数据库或保存格式。同步更新 README、[操作说明](folder_drops.md#参考板)、需求、架构、路线图与集成测试。

- [桌面测试](../tests/integration/test_board_desktop.py)新增普通与置顶两种模式下的独立显示、主窗口最小化后编辑保存、单独最小化再唤回、取消退出和保存后退出。修复前 `-k "board_stays_independent or browser_close_respects"` 两项检测到主窗口仍是临时父窗口。退出测试清理还曾等待已关闭窗口的忙碌状态，现按关闭状态清理。修复后三项均通过。[窗口控件测试](../tests/integration/test_board_chrome.py)改为直接清理独立窗口。
- 原生 Windows Qt 使用透明测试窗口核对系统句柄。普通与置顶两种状态均无所有者。主窗口最小化、隐藏、恢复后参考板系统可见性均为 1，且未最小化。单独关闭参考板后，已最小化的主窗口仍在运行，恢复后可重开参考板。
- Qt offscreen，`QT_SCALE_FACTOR=1`，`python -X utf8 -m pytest -q -rs --tb=short -W error` 通过 565 项，跳过 1 项，108.35 秒。已安装 PySide6，缺依赖测试不适用。
- Qt offscreen，`QT_SCALE_FACTOR=1.5`，`python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_board_chrome.py tests/integration/test_board_desktop.py tests/integration/test_board_resize.py tests/integration/test_board_transforms.py` 通过 31 项，12.54 秒。
- `python -X utf8 scripts/iris_windows_entry.py --smoke-test`、`python -X utf8 -m compileall -q src tests scripts` 和 `git diff --check` 通过。未重新打包。后续实机复验 Windows 任务栏和多显示器切换。

## 2026-12-19 · R04、R05 动态缩略图与侧栏交互

- [缩略图网格](../src/iris/ui/grid.py)按图片宽高比排列，行内对齐，末行保留自然宽度。选中轮廓贴合图片，文件名与尺寸分行，窄图优先保留相似度分数。调整大小时保留当前可见选择或首行位置。[分行算法](../src/iris/ui/gallery_layout.py)使用模型已有的尺寸，[素材模型](../src/iris/ui/asset_model.py)在缩略图返回后识别 EXIF 横竖互换，排序、筛选和分页语义保持不变。
- [普通文件夹](../src/iris/ui/folders.py)、[智能文件夹](../src/iris/ui/smart_folders.py)和导航按钮共用[状态样式](../src/iris/ui/style.py)。展开箭头、名称与计数整行高亮，横纵滚动条统一。缩略图缓存仍使用 256 和 512 像素两档，数据库保持第 12 版。无新依赖。
- [桌面基准](../scripts/_m1_desktop.py)按每屏实际可见的连续条目遍历。原先用固定格宽计算步长会跳过不同行高的图片。[桌面用例](../tests/integration/test_desktop.py)按实际条目宽度验证缩放，跨页拼行用四张接近方形的图片。极宽、极高素材由[新布局用例](../tests/integration/test_gallery.py)另测。
- 同步 README、操作说明、需求、架构、界面设计、路线图和集成测试说明。[Windows 原生窗口截图](benchmarks/r04-gallery.png)使用项目合成插画及临时素材库，未读取用户素材。

**验证**

| 检查 | 实测结果 |
| --- | --- |
| Qt offscreen，`QT_SCALE_FACTOR=1`，`python -X utf8 -m pytest -q -rs --tb=short -W error` | 576 项通过，1 项跳过，107.65 秒。当前环境已安装 PySide6，缺依赖用例不适用 |
| `QT_SCALE_FACTOR=1.5`，[专项命令](../tests/integration/README.md#动态缩略图与侧栏) | 90 项通过，43.22 秒，覆盖网格、侧栏、详情、桌面基准、筛选、拖放与搜索 |
| `QT_SCALE_FACTOR=2.25`，`python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_gallery.py tests/integration/test_sidebar_appearance.py` | 11 项通过，2.13 秒 |
| `python -X utf8 -m scripts.benchmark_m1 --count 104` | 导入、重启和移动临时库三阶段均读取 2 页、104 张缩略图和 4 张原图。记录的 4 个重复项与 4 个损坏文件均为基准预设对照 |
| Windows 原生 Qt 隐藏窗口 | 1440 × 890 及 840 × 520 的第一行分别为 5 张和 3 张。核对选中与悬停、分辨率、侧栏计数和滚动条 |
| 入口与静态检查 | `python -X utf8 scripts/iris_windows_entry.py --smoke-test`、`python -X utf8 -m compileall -q src tests scripts` 和 `git diff --check` 通过 |

**排查记录**

初次用混排数据选中第 63 张再缩小缩略图，选中项顶部由视口内的 311 变为视口外的 −752。改用视口内素材作为重排锚点后，缩小和改变窗口宽度均保留在 311。侧栏测试初测六位数计数时，样式尚未生效，列宽估算不足。现按视口变化后的字体测量。高缩放下的边缘悬停用 Qt 事件核对整行像素。

下一步在不同缩放比例的显示器之间复验滚动和窗口移动。本轮交付源码开发版，未重新打包或发布。

## 2026-12-20 · R22 个人调色盘 · 第一阶段

在单图详情和大图右栏完成主色收藏。沿用 Python 3.12、PySide6、SQLite 和现有提色算法，未新增依赖。测试只使用临时库、合成图和隔离设置。未启动会自动重开个人库的桌面入口。

- [个人调色盘领域对象](../src/iris/domain/saved_palettes.py)、[应用服务](../src/iris/services/saved_palettes.py)和 [SQLite 仓储](../src/iris/infrastructure/database/saved_palettes.py)独立保存组、盘、色块及首次来源。复用主色的 HEX 校验和素材可见性检查。建组、建盘和按占比追加一次提交。只对同盘同 RGB 去重。撤销前核对库、盘、版本与盘尾色块 ID。
- [右栏](../src/iris/ui/details.py)加入[收藏区](../src/iris/ui/saved_palettes.py)。支持无修饰键多选、全部收藏、重名预览、组名和盘名搜索、原位建组建盘、重试、已存标记与单步撤销。与顶部色板共享提色。主窗口串行提交写入并等待切库和退出。[桌面设置](../src/iris/ui/desktop_session.py)按库 UUID 记住目标。
- [数据库第 13 版](database_design.md#19-个人调色盘数据库版本-13)沿用原有备份迁移机制。同步 README、变更记录、需求、界面设计、架构、升级提示、路线图和[集成测试说明](../tests/integration/README.md#个人调色盘)。

**验收记录**

| 检查 | 结果 |
| --- | --- |
| Windows 原生 Qt 隐藏窗口，1440 × 920 逻辑像素，150% 显示缩放 | 临时库导入 16 张项目 `coast-v1` 合成图。直接抓取运行窗口或详情控件，见[首次收藏](benchmarks/r22-first.png)、[大图快速建盘](benchmarks/r22-quick.png)、[勾选三色](benchmarks/r22-collect.png)、[结果](benchmarks/r22-saved.png)和[撤销](benchmarks/r22-undo.png) |
| 「海岸光影 / 黄昏」已有 `#362339` | 勾选第 1、3、4 色后新增 `#D67E6A` 和 `#A96466`，跳过 1 个重复色。撤销后只剩最初的 `#362339` |
| [服务测试](../tests/integration/test_saved_palettes.py)及[桌面测试](../tests/integration/test_saved_palette_desktop.py) | 6 项服务、8 项桌面用例通过。验证跨图超过五色、近似色保留、并发去重、写入或撤销中途失败回滚、重复提交、提色重建、原图永久删除、备份恢复、设置失败、快速切图、切库和退出等待 |
| `git archive 1718d31 src/iris` 提取旧代码，新进程生成第 12 版库和备份 | 直接升级及恢复副本后，原 18 表共 55 行逐值一致，含回收站、提色、归类、标签、智能文件夹和变形参考板。6 份原图摘要、外键、完整性、库内旧版快照及源备份均核对通过。新版另起进程核对两盘中的目标及其 6 个色块的 ID、顺序、色值和来源。旧程序拒绝打开第 13 版且未写入 |
| Conda `iris`，Python 3.12.16，PySide6 6.12.1，Qt offscreen 100%，`python -X utf8 -m pytest -q -rs --tb=short -W error` | 598 项通过，1 项跳过，最终一轮 106.31 秒。已安装 PySide6，缺少该依赖的用例不适用 |
| Qt offscreen，`QT_SCALE_FACTOR=1.5` 和 `2.25`，按专项命令运行收藏、详情、原色板桌面测试 | 两轮各通过 27 项，含 840 × 520 窄窗、色条筛选和复制 HEX |
| `python -X utf8 scripts/iris_windows_entry.py --smoke-test`、`python -X utf8 -m compileall -q src tests scripts` 和 `git diff --check` | 通过 |

**排查**　首次运行 `test_details_desktop.py::test_compact_details_scroll_and_collapsed_grid` 时，离屏字体下 HEX 按钮最小宽度导致横向溢出 62 像素。改为按布局分配宽度，复测为 0。首次全量回归的 `test_library_service.py::test_create_and_reopen_library` 仍断言新库为第 12 版，实际为 13。更新预期并保留第 12 版旧库和旧备份用例，随后全量通过。

**限制与下一步**　当前只允许撤销本次会话当前盘最近一次有新增的收藏，撤销建盘首批颜色后保留空盘。未用实体数位板实测。下一阶段做管理页、手动加色、排序、色名和来源回看。ACO 导出及 CSP、Photoshop 实际导入在第三阶段。未重新打包或发布。

## 2026-12-20 · R22 个人调色盘 · 第二、三阶段

完成[分组与整理、ACO 导出](../README.md#整理调色盘)。沿用 PySide6 和第 13 版数据库，无额外依赖或迁移。只用临时素材库、独立设置与合成图运行测试。经授权在本机 CSP 和 Photoshop 各追加一个专用测试色板，未替换已有色组，未接触个人 Iris 或 Eagle 库。

- [管理窗](../src/iris/ui/palette_manager.py)接在「参考板」旁。复用侧栏树、中文选色器、原图预览及主窗队列。浏览盘和收藏目标分离，返回右栏保留建盘草稿和勾选。[表单](../src/iris/ui/palette_controls.py)支持分组、移盘、命名、手动加色和确认删除。[网格](../src/iris/ui/palette_grid.py)支持拖动、左右移动、复制、移除与撤销。
- [应用服务](../src/iris/services/saved_palettes.py)与 [SQLite 仓储](../src/iris/infrastructure/database/saved_palettes.py)加入空组、空盘、移组、解散、色名、顺序与恢复原位。用分组 UUID 防止同名重建后误改，改盘操作检查版次，移动用临时序号区间避免唯一约束冲突。原图回收或删除后色块仍保留。
- [导出服务](../src/iris/services/aco.py)按快照写入 RGB v1 和命名 v2，未命名色用 HEX。[文件发布](../src/iris/infrastructure/storage/aco.py)检查目标位置、文件标识和内容摘要，在同目录写完校验后再替换。替换确认过程中发生变化时停止写入。
- 增加[临时试用脚本](../scripts/preview_palettes.py)、[运行截图、样本与实机记录](benchmarks/r22.md)。同步 README、变更记录、架构、数据库、需求、UI 设计、路线图、脚本及集成测试说明。

**验收记录**

| 检查 | 结果 |
| --- | --- |
| Windows 原生 Qt，150% 缩放 | 临时库内 13 张图、5 个盘，主窗及管理窗直接抓取[收藏](benchmarks/r22-browser.png)、[管理](benchmarks/r22-manager.png)、[加色](benchmarks/r22-add.png)、[溯源](benchmarks/r22-trace.png)和[导出](benchmarks/r22-aco.png)。窗内导出与实测样本逐字节相同 |
| CSP EX 5.0.2.0 与 Photoshop 2026 27.0.0.25 | 相同 248 字节样本依次追加导入并单独回导，8/8 的 8 位 RGB、顺序与中文名一致。CSP 每个色名多一个结尾空字符，Photoshop 组名增加「0」，16 位通道最大偏差 1，并附加分组信息。详见[逐格结果](benchmarks/r22.md#aco-逐色核对) |
| `QT_QPA_PLATFORM=offscreen`，`QT_SCALE_FACTOR=1`，`python -X utf8 -m pytest -q -rs --tb=short -W error` | 629 项通过，1 项跳过，160.87 秒。已安装 PySide6，缺少依赖的场景不适用。含 9 项管理服务、9 项管理窗、13 项 ACO 测试和原有提色、检索、参考板、迁移与备份回归 |
| 100%、150%、225% 缩放分别按[专项测试命令](../tests/integration/README.md#个人调色盘)运行五个桌面测试文件 | 每轮 39 项通过。覆盖 820 × 480 长盘名、八色宽窗、勾选区、拖动和按钮、切库、退出等待及原有侧栏 |
| `python -X utf8 scripts/iris_windows_entry.py --smoke-test`、`python -X utf8 -m compileall -q src tests scripts`、`git diff --check` | 通过 |

**排查与复现**　在 820 × 480 加色、在宽窗显示八色时，首次截图发现标题和数量重叠、滚动条出现后换行。修正标签尺寸策略和网格预留宽度，窄窗收起次要按钮。删除目标后重新进入管理窗编辑另一盘，原先可能把详情目标切到最近编辑盘。显式保留无目标状态并加入回归。模拟外部改名后只在管理窗刷新，最初关闭后右栏仍停在旧版次，改为比较返回的目录快照。覆盖保护联调时界面先传入 `existing`，服务参数尚未同步，两项导出测试失败。接入文件身份复核后重跑通过。Photoshop 首次回读遇到额外的 `8BIMphry` 区段，已单独核对标记及长度。

**限制与下一步**　收藏和移除各保留最近一步，受当前盘与版次限制。删除整盘无法撤销。手动色与来源已永久删除的颜色都显示「无关联原图」。选色和保存对话框在自动化测试中模拟返回，未实测实体数位板。建议用临时演示试用笔触落点、色块大小及连续采集，再按反馈微调。未重新打包或发布。

## 2026-12-20 · R22 右栏按需展开收藏

在[素材详情](../src/iris/ui/details.py)和[主色收藏区](../src/iris/ui/saved_palettes.py)加入「加入调色盘」二级入口。[默认查看](benchmarks/r22-inspect.png)保留主色、比例色条、HEX 复制与筛选，隐藏勾选框、已存标识、目标盘、收藏与撤销按钮。点击入口才[展开选色](benchmarks/r22-options.png)，开合本身不提交。收起时禁用表单，忽略迟到的回车提交。同图再开保留选择和草稿，换图或切库恢复收起。大图预览中，焦点位于主色区时按 Esc 逐层退出编辑、搜索或收藏选项。沿用原有服务、队列和第 13 版数据库。

- [样式](../src/iris/ui/style.py)补充展开箭头和 32 像素高的操作入口。第一次在 840 × 520 展开时，滚动区域自动居中遮住了收起按钮。调整滚动上限和间距，在五色样例中可同时看到收起、选盘与收藏按钮。见[窄窗](benchmarks/r22-compact.png)及[完整界面](benchmarks/r22-details.png)。
- 更新[收藏桌面测试](../tests/integration/test_saved_palette_desktop.py)和[管理窗测试](../tests/integration/test_palette_manager_desktop.py)，补充开合不写入、切换同名素材、预览分层退出及窄窗可见性。同步 README、需求、UI 设计、路线图、试用说明与变更记录。
- 在临时素材库和隔离设置中，`QT_QPA_PLATFORM=offscreen`、`QT_SCALE_FACTOR=1` 下运行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，630 项通过，1 项跳过，耗时 121.77 秒。已安装 PySide6，缺少依赖的用例不适用。150% 与 225% 的[桌面专项](../tests/integration/README.md#个人调色盘)各 40 项通过。`python -X utf8 -m compileall -q src tests scripts`、`python -X utf8 scripts/iris_windows_entry.py --smoke-test` 和 `git diff --check` 通过。
- Windows 原生 Qt 150% 缩放下用合成图抓取运行界面，比较开合前后调色盘快照一致。未打开或修改个人素材库，未触碰已运行的 Iris 窗口。下一步可用实体数位笔体验连续切图时的入口位置。

## 2026-12-20 · R21 / R22 精简详情栏与来源跳转

在[详情栏](../src/iris/ui/details.py)、[主色收藏区](../src/iris/ui/saved_palettes.py)和[样式](../src/iris/ui/style.py)将默认主色区收为一行，保留图片预览和元数据的空间。圆点按占比降序排列，悬停显示 HEX 与百分比，单击筛选，右键复制。点调色盘加号才展开多选、目标盘和收藏操作。未填写的作者和备注隐藏，仍可从「编辑」补录。

点来源文字复制完整内容，长网址有独立的展开箭头。已有来源和图片候选复用[出处服务](../src/iris/services/provenance.py)的 HTTP(S) 校验。点链环才把完整网址传给系统浏览器，切图立即清除旧目标。非网页出处、含凭据或无效地址不提供跳转。浏览器返回失败时就地提示。未更改存储结构、原图、用户设置或提色算法。

**界面复核**　在 Windows 原生 Qt、150% 缩放的[演示库](../scripts/preview_palettes.py)上检查[完整窗口](benchmarks/r22-inspector.png)、[短网址](benchmarks/r22-link.png)、[长网址展开](benchmarks/r22-url.png)、[挑选三色](benchmarks/r22-pick.png)及 [840 × 520 窄窗](benchmarks/r22-compact-pick.png)。最初在高窗口下，来源框会占用多余高度。首次专项测试 31 项通过、1 项失败，链环按钮实际高度为 26 像素。调整来源文字的尺寸策略及按钮样式后，单行来源恢复紧凑，按钮可点击区域达到 32 × 32 逻辑像素。选择、展开、收起和换图后，临时库中的调色盘快照未发生变化。

**回归结果**　补充[详情栏](../tests/integration/test_details_desktop.py)与[主色收藏](../tests/integration/test_saved_palette_desktop.py)测试，用 Qt 鼠标事件分别命中来源文字、展开箭头和链环。拦截浏览器及剪贴板调用，核对完整网址、快速切换、候选未采纳、打开失败和非法来源。两份测试复测 32 项通过。

- `QT_QPA_PLATFORM=offscreen`、`QT_SCALE_FACTOR=1` 下运行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，639 项通过，1 项跳过，耗时 186.10 秒。本机已安装 PySide6，缺失依赖用例不适用。
- 150% 和 225% 缩放下的[桌面专项](../tests/integration/README.md#个人调色盘)各 49 项通过，分别耗时 34.09 秒、31.07 秒。`python -X utf8 -m compileall -q src tests scripts`、`python -X utf8 scripts/iris_windows_entry.py --smoke-test` 和 `git diff --check` 通过。
- 同步操作说明、演示脚本、需求、架构、界面设计、路线图、变更记录和[验收截图](benchmarks/r22.md)。本轮只使用临时库和合成图，未访问个人素材库、实际打开网页、重启现有窗口或重新打包。下一步可用实体数位笔试用圆点、调色盘加号和链环的点击间距。

## 2026-12-21 · R16 参考板不透明度滑条

[参考板浮动栏](../src/iris/ui/board_chrome.py)原有滑条只在悬停提示中说明用途，默认从 100% 点击轨道中点只会降到 90%。现在在图钉左侧标明「不透明度」和实时百分比，窄于 460 个逻辑像素时只显示百分比。为滑条单独设置 Qt 点击定位样式，保留原有 20%–100% 范围和顶边悬停显隐。点击轨道即可从相应位置开始拖动，读数位数变化时轨道位置固定。只改变当前窗口的显示效果。切换板、置顶和全屏保留当前值，关闭窗口重开恢复 100%。未改动数据库或用户素材。

同步 [README](../README.md)、[使用说明](folder_drops.md#参考板)、需求、UI 设计和路线图。[顶栏截图](benchmarks/r16-opacity.png)来自 Windows 原生 Qt 临时库，只捕获控件本身。

**验证与排查**

- [窗口交互测试](../tests/integration/test_board_chrome.py)覆盖点击中点、拖出顶栏、释放后收起、两端数值、窄窗控件位置、置顶和全屏。初测 225% 缩放时，离屏显示区域仅宽 356 个逻辑像素，模拟指针移至屏幕外，且全屏仍使用窄窗读数。调整测试窗口宽度和宽窄状态断言后复测通过。
- 设置 `QT_QPA_PLATFORM=offscreen`，`QT_SCALE_FACTOR` 分别为 `1.5` 和 `2.25`。`python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_board_chrome.py tests/integration/test_board_desktop.py tests/integration/test_board_resize.py tests/integration/test_board_transforms.py` 分别通过 33 项，耗时 21.47 秒和 22.00 秒。
- Windows 原生窗口用 `GetLayeredWindowAttributes` 检查 60% 和 20% 时的透明通道值，分别为 153 和 51。置顶切换后仍为 153，拖回最右端恢复不透明。离屏临时库另测从已存参考板切换至新板仍为 60%，关闭窗口重新打开恢复 100%。
- 100% 缩放运行 `python -X utf8 -m pytest -q -rs --tb=short -W error`。沙箱初测 629 项通过、10 项跳过，ACO、备份和回收站的 3 个测试在创建临时硬链接时收到 `WinError 5`。在允许创建硬链接的临时目录重跑全套，641 项通过，1 项跳过，耗时 124.75 秒。已安装 PySide6，缺依赖用例不适用。
- `python -X utf8 scripts/iris_windows_entry.py --smoke-test`、`python -X utf8 -m compileall -q src tests scripts` 和 `git diff --check` 通过。未重新打包。后续实机复验跨显示器连续拖动时的手感。

## 2026-12-21 · M6-04 软著准备情况内部评估

更新[内部评估](copyright/README.md)和[路线图](roadmap.md)。对照 RC1、提交 `1718d31` 和当前工作区，数据库版本分别为 9、12、13。后两者显示相同的应用版本。工作区 `src/iris` 下 106 个 Python 文件共 17,323 个物理行，包含空行、注释及未跟踪文件。此统计只说明工程规模。未改程序、素材库、包或版本号，未制作或提交登记申请。

在 Conda `iris` 环境使用临时目录、合成图片和离屏 Qt。以下专项测试 133 项通过，耗时 34.01 秒，随后源码自检通过。语义检索用例使用模拟编码器，本轮未运行全量测试或实际模型。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_SCALE_FACTOR = '1'
python -X utf8 -m pytest -q -rs --tb=short -W error `
  tests/integration/test_import_recovery.py tests/integration/test_semantic_search.py `
  tests/integration/test_palette_service.py tests/integration/test_saved_palettes.py `
  tests/integration/test_palette_management.py tests/integration/test_palette_manager_desktop.py `
  tests/integration/test_aco.py::test_design_eight_colors_reordered_reopened_and_exported `
  tests/integration/test_boards.py tests/integration/test_backup.py::test_round_trip_keeps_trash_annotations_boards_and_rebuilds_cache `
  tests/integration/test_library_migration.py tests/unit/test_package_windows.py
$env:PYTHONPATH = 'src'
python -X utf8 scripts/iris_windows_entry.py --smoke-test
```

- `Get-FileHash -LiteralPath 'dist/Iris-1.0.0rc1-windows-x64.zip'` 与[打包记录](benchmarks/m6-windows.md)一致。用 `ZipFile.testzip()` 核对 CRC，包内原手册的相对文件链接均存在。另在临时空目录调用 `scripts.package_windows.include_guide`，按当前手册逐个解析相对路径，发现 `../README.md` 和 `folder_drops.md` 缺失。现有单元测试只核对三张图片，未检查这两处链接。
- 在临时库导入三张 100 × 100 PNG，底色 `#173A62`，分别将 20、80、0 列设为 `#EE8940`。调用 `PaletteService.index_pending()` 后按橙色零容差筛选，前两张均命中且占比分别为 20% 和 80%。按占比检索仍是建议。
- 下一步先确定版本与权属范围，按同一版本核对离线文档和验收记录。M6-02、M6-04 保持未完成。

## 2026-12-21 · M7 目标规划

将 R23 多色组合和占比检索、R24 局部参考提取与检索、R25 明度光影与构图分析列入[下一阶段路线图](roadmap.md#m7-绘画参考检索与分析)，暂以 V1.1 为目标。同步 README、项目总体方案、[需求与验收示例](requirements.md#绘画参考检索与分析)、[技术验证方案](ai_design.md#9-m7-检索与分析验证)和内部评估中的规划状态。

本轮仅更新文档。用 Python 逐项核对新增相对链接、标题锚点、三个需求编号及八项待办，按样例比例复算 R23 的四组预期结果。`git diff --check` 对本轮文档通过。未运行应用测试，尚未改动程序、数据库或发布版本。

M6-02、M6-04 仍待验收。M7 的工期和局部选区存储方案待定。进入 M7 后，先用临时库和合成色块验证 M7-01 的双色占比规则，再扩展到 2–5 色。

## 2026-12-21 · M6 本地开发收尾

按用户要求先完成 M6 工程工作。基于 `1718d31` 和已有本地改动，保留 R22、数据库第 13 版和 RC1 包。实现旧库开库门槛、独立整库备份与二次校验、版本和身份复核。自动重开也须确认，取消不会写旧库。沿用脚本开库接口，无新增依赖或迁移。同步当前离线手册、打包校验、八张图和组件清单。完整输入快照与便携包摘要见[打包记录](benchmarks/m6-windows.md)。

- Conda `iris` 执行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，680 项通过、1 项因已安装 PySide6 跳过。设 `PYTHONPATH=src` 再运行 `python -S -X utf8 -m iris`，缺依赖提示和退出码 1 正确。150% 缩放下执行 `test_upgrade_dialog.py`、`test_startup_desktop.py`、`test_backup_desktop.py`、`test_desktop_upgrade.py`、`test_windows_smoke.py`，42 项通过。
- `python -X utf8 -m scripts.benchmark_m6 --backup` 全部万张通过核对，[本轮耗时](benchmarks/m6-02.md)高于历史记录，需在固定负载下另行比较。独立 venv 离线安装、`pip check`、无 AI 运行库自检、打包、解压复测和 `git diff --check` 通过。
- 个别硬链接测试在沙箱内遇到 WinError 5，获准后在沙箱外复测通过。升级测试初稿在持锁回调内读取库清单失败，改为释放锁后核对目录。离屏截图首次缺少中文字体，加载本机字体后复核。只用合成图和临时库。
- 本地开发完成。全新 Windows、真实无独显设备、用户操作、第三方许可及权属仍在[独立验收清单](roadmap.md#独立跟踪-m6-02m6-04)，未发布或提交。下一项仅推进 M7-01。

## 2026-12-21 · M6 修订包复验

复查时发现，旧库迁移提交后若恢复任务或文件夹加载失败，确认窗口仍允许重试升级，晚到的 Esc 还可能隐藏错误。现在 `LibraryService.open_desktop` 在提交成功后通知调用方，桌面端区分升级前失败与升级后无法打开。后者关闭升级窗口、显示任务详情并提示重新开库。用旧版临时库在恢复与导航处分别注入异常，第二组同时按 Esc，再打开时只有一份迁移副本。

保留首包，使用首份构建输入快照和上述 M6 修订文件生成[独立修订包](benchmarks/m6-windows.md)，核对安装源码、手册、截图、ZIP 完整性和摘要。已确认该包不含 `search_pair`。独立 venv 离线安装、`pip check`、打包、默认与 150% 缩放解压自检通过。分别使用当前源码和修订快照源码执行[升级、启动、备份、自检及打包专项](../tests/integration/README.md)，150% 缩放下两次均为 68 项通过。对外验收仍按同一修订包单独进行。

## 2026-12-21 · M7-01 双色占比检索

新增 `ColorRange`、`ColorPairHit`、`ColorPairPage` 和 [`PaletteService.search_pair`](../README.md#双色占比检索m7-01)。[色板仓储](../src/iris/infrastructure/database/colors.py)复用 R13 单色筛选的 HEX 与 ΔE76 计算，按可见占比闭区间选出两块不同代表色，完整配对后再去重和分页。多解按两项的主色序号取首对，返回各自实际命中及占比。待提色数量与命中来自同一读事务。沿用第 13 版数据库，未修改原图、单色入口、模型、智能文件夹或依赖。

- [专项测试和复现命令](benchmarks/m7-01.md)覆盖输入校验、蓝橙占比互换、零容差、容差重叠、区间端点、透明与未提色、删除恢复、单色及搜索回归，58 项通过。README 示例在三张合成图上命中蓝 80%、橙 20% 的图片，互换范围命中另一张。
- `PYTHONPATH=src` 下运行 `python -X utf8 -W error -m experiments.verify_color_pair` 两次。192 张临时图片、五组查询与独立枚举的完整结果、总数、命中色和分页均相同。记录两轮 P50/P95，限于此规模的合成图。
- 最终执行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，Qt 离屏环境 **689 通过、1 跳过**，183.40 秒。跳过项为缺少 GUI 依赖的提示。单独执行 `python -S -X utf8 -m iris` 复核，提示安装 PySide6 并返回 1。`python -m iris --version` 为 `Iris 1.0.0rc2.dev0`。`git diff --check` 与文档相对链接、标题锚点核对通过。
- M7-01 完成，仅提供源码服务。后续 M7-02 再扩展到 2–5 色、调色盘和筛选界面，并验证文件夹与标签组合。工作区已有改动保留，未提交或推送。

## 2026-12-21 · M7-02 多色组合和占比检索

本次仅完成 R23。`AssetQuery.color_ranges` 接受 2–5 项独立颜色、容差和闭区间。共享查询规则先过滤再分页或取 Top-K，按查询顺序回读不同的实际命中色和整图占比。保留单色与 M7-01 双色接口。复用第 13 版的 `palettes`、`colors`，无新增依赖、迁移或原图改写。智能文件夹保存组合仍在 M7 范围外，明确提示以免丢条件。

顶部色板和个人调色盘共用[多色编辑器](../src/iris/ui/color_ranges.py)，确认后保留当前文件夹和其他筛选。网格新增命中色与占比，右栏对照目标色、命中色和可见面积。新增[操作示例](../README.md#按多色和占比找图)和四张合成图库实测截图。`scripts.preview_palettes` 在打开窗口前为临时库全部 13 张图提色。实测黄昏三色查询和 README 接口示例均命中 4 张。

- 初次连续执行 `tests/integration/test_multicolor_desktop.py` 时，第三色有一次未选中，并出现未停计时器访问已销毁控件的异常。停止测试轮询后复测。另一次在调色盘查找后立即选择结果，迟到的全库数量读取触发二次刷新并清空选区。改为只在存在可能写入色板的检查时复查，新增延迟读取用例。旧三项在默认、150% 缩放各连续复验两次通过。
- 840 像素宽窗口下，五项长小数导致条件文字截断。缩窄后改显示色序，保留完整悬停信息。首次 150% 缩放专项中 119 项通过、1 项失败，离屏字体下最小宽度为 861 像素。缩短色序文案后，重跑[专项命令](benchmarks/m7-02.md#复现命令)全部 120 项通过。
- `python -X utf8 -W error -m experiments.verify_color_ranges` 在无 AI 环境用 144 张临时图片对照完整枚举，七组命中、计数、权重、顺序与分页一致。五项容差重叠时，2,880 组分配对应 24 张图，每图只返回一次。详见[实测记录](benchmarks/m7-02.md)。AI 仅用测试编码器和模拟会话验证。
- `python -X utf8 -m pytest -q -rs --tb=short -W error` 在 Qt 离屏环境执行，705 项通过、1 项跳过，123.41 秒。已安装 PySide6，另以 `PYTHONPATH=src`、`python -S -X utf8 -m iris` 验证缺少依赖提示和退出码 1。`python -m iris --version` 输出 `Iris 1.0.0rc2.dev0`。未重建 M6 包，未提交或推送 Git。
- `git diff --check` 通过。复核 21 份文档中的 651 个本地链接、76 个标题锚点和四张 M7-02 截图，M6 修订包及其源码快照摘要保持不变。
- 下一项是 M7-03，在主窗口大图框选并提取局部颜色。本轮未开展局部分析、真实模型推理或 M6 外部设备验收。

## 2026-12-21 · M7-03 主窗口框选与局部提色

在 `main` 的 `1718d31` 及工作区已有 R22、M6、M7-01 和 M7-02 改动上继续开发。保留已有改动，未拉取、暂存、提交或推送。仅推进 R24 的框选与局部提色。源码版本保持 `1.0.0rc2.dev0`，数据库第 13 版，无新增迁移、依赖或模型。未重建 M6 测试包。

- 新增 `ImageRegion` 和 [`PaletteService.extract_region`](../src/iris/services/colors.py)。以 EXIF 转正后的整数像素边界描述选区。复用原图校验、解码和 R13 提色，仅在内存中裁切，局部结果不写库。每次松开后重读原图，避免长期保留第二份完整像素。
- [主窗口大图](../src/iris/ui/preview.py)接入[矩形选区与底部色板](../src/iris/ui/preview_region.py)，支持移动、拖角调整、重选、取消和复制 HEX。沿用预览串行队列，过期结果按选区请求身份丢弃。同步[操作说明](../README.md#框选局部提色)、需求、架构、数据库说明、UI 与分析设计、计划、路线图、版本记录和[验收截图](benchmarks/m7-03.md)。
- [服务测试](../tests/integration/test_region_palette.py)核对八种 EXIF 方向、边缘单像素、透明度、原图摘要和整图色板。[交互测试](../tests/integration/test_preview_region.py)覆盖缩放、平移、反向拖框、调整、异常重试、取消、切图、切库与同坐标重画。两张截图另按原图逐像素计数，选区分别为 102,214 和 205,824 个像素，五色及占比均与服务结果一致。
- 初测运行 `python -X utf8 -m pytest -q tests/integration/test_preview_region.py -x`，当前 PySide6 未提供 `QTest.qWaitFor`，改用 `qWait` 轮询后又出现开库等待超时。改用项目现有的 Qt 事件循环和主动停止的计时器。840 像素宽窗口中五色并排有按钮宽度小于建议宽度 1 像素，收紧边距并保留窄窗缩放滑块后通过。
- Conda `iris`，Qt 离屏。运行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，沙箱内 718 通过、10 跳过、3 失败。可在禁止创建硬链接的临时目录用 `test_aco.py::test_reject_links`、`test_backup.py::test_reject_corruption_even_with_recomputed_digest[linked]` 和 `test_trash.py::test_preflight_rejects_unsafe_batch_before_touching_first_asset[hardlink]` 复现 `WinError 5`。获准后在沙箱外同命令复测，**730 通过、1 跳过**，167.86 秒。[150% 缩放专项](benchmarks/m7-03.md#复现命令) 96 通过，74.92 秒。
- 唯一跳过项为当前环境已安装 PySide6。设置 `PYTHONPATH=src` 后用 `python -S -X utf8 -m iris` 验证缺少依赖提示和退出码 1。`python -X utf8 -m compileall -q src tests` 通过。所有验证使用临时库和合成图，未做跨显示器手动验收。
- 下一项为 M7-04，使用本地模型临时编码选区并在整图索引中查找。局部图块持久化与原图定位按 M7-05 单独推进。

## 2026-12-21 · M7-04 局部搜图

在 `main` 的 `1718d31` 及工作区已有改动上继续 R24。保留 M6、R22 和 M7-01 至 M7-03 的工作。未拉取、暂存、提交或推送。源码版本保持 `1.0.0rc2.dev0`，数据库保持第 13 版。未新增依赖、下载模型或重建 M6 测试包。

- [原图服务](../src/iris/services/images.py)统一校验、转正和裁切，供原有局部提色与 [`SearchService.by_region`](../src/iris/services/search.py) 共用。[AI 会话](../src/iris/services/ai.py)接受来源 UUID 和矩形，临时编码裁片，排除来源后在同模型的整图索引中筛选排序。来源无需已有向量。
- [大图](../src/iris/ui/preview.py)底栏接入「局部搜图」和「取消搜图」，复用[现有 AI 栏](../src/iris/ui/ai_bar.py)与串行工作线程。首次查询成功才切换到结果网格，避免取消或失败时丢失选区、颜色与原排名。重画、切图和切库丢弃过期结果。同步[操作说明](../README.md#局部搜图)、需求、架构、数据库说明、UI 与 AI 设计、计划、路线图、版本记录和[验收截图](benchmarks/m7-04.md)。
- 首次运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_preview_region.py -k failure_keeps` 出现 3 项失败。窄窗下缺少模型和无索引提示高度不足，首次编码失败后 AI 控件未恢复。按可用宽度计算换行高度，在编码前传回索引状态。修复后连同旧排名下失败重试用例，使用 `-k "existing_ai or failure_keeps"` 复测 4 项通过。
- [真实模型验证](../experiments/clip_retrieval/verify_region.py)在本机 CLIP、Chinese-CLIP 的 CPU 和 CUDA 模式下，用两种选区完成 8 组对照。裁片像素、分数、名次、筛选及查询前后的库文件摘要均符合预期。Qt 离屏主窗口另以两套模型的 CPU 模式对 13 张临时插画实测，各返回其余 12 张，加关键词「灯塔」后均剩 3 张。基础桌面环境另验证缺少模型运行库时的提示。
- Conda `iris` 环境中使用 Qt 离屏平台。全量在沙箱外运行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，**750 通过、1 跳过**，153.65 秒。[150% 缩放专项](benchmarks/m7-04.md#复现命令) **128 通过**，95.07 秒。唯一跳过项因已安装 PySide6，另设 `PYTHONPATH=src` 并运行 `python -S -X utf8 -m iris`，确认缺依赖提示和退出码 1。`python -X utf8 -m compileall -q src tests experiments/clip_retrieval` 通过。
- `git diff --check` 通过。复核 15 份文档的本地链接与标题锚点及 4 张实测截图。仅验收临时合成图库，未评估真实绘画库的准确率或跨屏交互。下一项为 M7-05，先确定参考板局部图块的存储和兼容方案，再实现上板与回看原图位置。

## 2026-12-21 · M7-05 局部参考图块与原图定位

在 `main` 的 `1718d31` 及已有工作区改动上继续 R24，保留 M6、R22 和 M7-01 至 M7-04。未拉取、暂存、提交或推送。源码版本仍为 `1.0.0rc2.dev0`。未重打 M6 包，未新增依赖或运行模型。所有升级、删除和恢复测试均使用临时库。

- [图块](../src/iris/domain/boards.py)增加可选的转正后原图矩形。采用[第 14 版独立选区表](database_design.md#20-参考板选区数据库版本-14)，按图块 UUID 关联。无需改写旧板或存储裁片。新增选区按来源校验原图并核对实际尺寸，写事务复核来源、版次和选区，整板原子保存。回收站和永久删除占位均保留矩形。
- [主窗口大图](../src/iris/ui/preview_region.py)可把选区放入已打开的板，或只带入选区新建草稿。复用[画布](../src/iris/ui/board_canvas.py)的缩略图队列与变形操作。局部先裁再缩，不写整图缓存。[回看窗口](../src/iris/ui/board_source.py)按 UUID 读取来源，复用原图预览，支持高亮和聚焦，不改动网格筛选或画布视角。
- 首次按顺序运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_board_region_canvas.py tests/integration/test_board_chrome.py tests/integration/test_board_desktop.py tests/integration/test_board_transforms.py tests/integration/test_board_resize.py`，32 通过、4 失败。模拟双击后未释放鼠标，导致后续浮动栏悬停超时。补发释放事件并核对按键状态后，同顺序在 100% 和 150% 缩放下各 36 项通过。
- 延迟原图解码，点击返回后立即关闭参考板，原先会提前释放持有线程池的父窗口，离屏事件循环卡住。改为等待回看任务退出再释放参考板。用 `python -X utf8 -m pytest -q tests/integration/test_board_region_desktop.py -k dismiss_source` 覆盖返回、直接切库和关板再切库，已在两种缩放下通过。
- 生成第 13 版临时库，桌面取消后目录和文件内容一致。再次确认备份并升级，独立备份保留第 13 版，目标升到第 14 版。另在 13 张演示插画中框选帆船和落日，分别调整布局、保存重开。仅筛选「灯塔」时仍能回看帆船。原图摘要、素材总数与筛选均保持不变。同步操作、架构、数据设计、需求、计划、路线图、变更记录及[截图和复现命令](benchmarks/m7-05.md)。
- Conda `iris`，Qt 离屏。新增局部图块专项 **17 通过**。沙箱外执行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，**775 通过、1 跳过**，145.29 秒。[150% 缩放专项](benchmarks/m7-05.md#复现命令) **116 通过**，67.84 秒。唯一跳过项因已安装 PySide6，另设 `PYTHONPATH=src`，运行 `python -S -X utf8 -m iris` 确认缺依赖提示和退出码 1。`python -X utf8 -m compileall -q src tests`、README 参考板接口示例及 `git diff --check` 通过。
- 已完成 R24。画布拥挤时新增局部可能重叠，未做大量局部图块的加载压测或真机跨屏验收。下一项是 M7-06，先用灰阶、黑白镜像与透明样本验证明度分阶和区域统计。

## 2026-12-21 · M7-06 明度分阶、面积与九宫格统计

在 `main` 的 `1718d31` 和已有工作区改动上开始 R25，保留 M6、R22 和 M7-01 至 M7-05。未拉取、暂存、提交或推送。源码版本仍为 `1.0.0rc2.dev0`，数据库保持第 14 版。仅使用合成图和临时库，未新增依赖或使用模型。

- [明度分析](../src/iris/analysis/lightness.py)复用 [R13 的 sRGB 和 CIELAB 转换](../src/iris/domain/colors.py)。原分辨率逐像素计算，保留小面积亮点和空间位置。先按连续 L\* 等宽分阶再转成显示灰度，恰在分界值时归较亮一阶。灰度、三阶、五阶共享三段面积、整图及九格均值，按不透明度加权，空区域返回无数据。
- [图像服务](../src/iris/services/images.py)复用原图校验、EXIF 转正与选区裁切，返回 `Raster` 和统计值。支持请求取消。参考板图块只使用来源和选区，变形不影响结果。临时库复查整图、帆船和落日两个选区，三种模式统计一致，分析前后文件内容不变。已用验收页附图复跑 [README 示例](../README.md#明度分析接口m7-06)，核对统计表和三张输出图的像素。
- `python -X utf8 -W error -m experiments.verify_lightness` 以独立公式核对 8 组样本、24 次输出。693,207 个输出像素和所有面积占比均一致，均值及各格最大绝对误差为 `3.55e-14`。同步需求、架构、数据库说明、算法设计、计划、路线图、变更记录和[验收对照图及复现命令](benchmarks/m7-06.md)。
- Conda `iris`，Qt 离屏。执行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/unit/test_lightness.py tests/integration/test_lightness_service.py`，**26 通过**。沙箱外运行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，**801 通过、1 跳过**，182.76 秒。已安装 PySide6，唯一跳过的缺依赖场景另设 `PYTHONPATH=src`，运行 `python -S -X utf8 -m iris` 验证提示和退出码 1。`python -X utf8 -m compileall -q src tests experiments`、文档本地链接和 `git diff --check` 通过。
- 本次完成算法和服务。大图逐像素分析的耗时和内存随像素数增加，正在进行的解码无法立即取消。尚未进行大图交互压测。下一项 M7-07 在大图与参考板接入分析模式和构图线，检查局部、窗口透明度、切图和退出后的视图状态。

## 2026-12-21 · M7-07 大图和参考板明度分析

在 `main` 的 `1718d31` 和已有工作区改动上继续 R25，保留 M6、R22 和 M7-01 至 M7-06。未拉取、暂存、提交或推送。仍为 `1.0.0rc2.dev0`，数据库第 14 版。未重打 M6 包、增加依赖或运行模型。测试与截图均使用临时库和合成图。

- [共享面板](../src/iris/ui/lightness.py)通过各自的串行队列调用 M7-06 的 `ImageService.lightness`，在主线程更新图片、面积和九格均值。使用独立取消标记识别每次请求。点原图保留统计和构图线，来回对照时只保留最近一种分析图。切换目标时退出，关窗等待在途任务结束。
- [大图](../src/iris/ui/preview.py)保留原场景和缩放，分析时[小地图](../src/iris/ui/preview_map.py)移至右上角。[主窗口](../src/iris/ui/main_window.py)将分析队列纳入关闭检查。[参考板](../src/iris/ui/boards.py)可单选后按 L 或用菜单进入。[图块](../src/iris/ui/board_canvas.py)沿用已有变形，构图线随图块绘制，局部只计算选区。调节窗口不透明度不改变数据，布局保持独立。
- 首次运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_preview_lightness.py`，6 通过、1 失败。只检查蓝色像素的红通道时，加载中的原图和三阶黑色都返回 0。改为等待分析图到达再逐通道检查，补测快速切换、平移和首次分析中对照原图。
- 拖动画面时，挂在滚动视口上的面板跟随移动，改为挂在视图上。随后运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_board_lightness.py`，7 通过、1 失败。宽窗切换工具栏后缩至 320 × 220，横排改纵排仍沿用旧宽度，面板左缘为 −50。更新统计区尺寸提示后恢复到 298 × 116，左右各留 11 像素。
- 合并复测 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_preview_lightness.py tests/integration/test_board_lightness.py`，一度 15 通过、1 失败。提前绑定服务方法使模拟读取错误结束后重试仍调用旧函数。改为保留服务与来源参数，提交时取当前方法。补充原图对照测试后，100% 和 225% 缩放各 **17 通过**。[150% 缩放相关回归](benchmarks/m7-07.md#复现命令) **103 通过**。
- Conda `iris`，Qt 离屏。沙箱外执行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，**818 通过、1 跳过**，180.19 秒。已安装 PySide6，另设 `PYTHONPATH=src`，运行 `python -S -X utf8 -m iris` 核对缺依赖提示和退出码 1。`python -X utf8 -m compileall -q src tests experiments` 和 `git diff --check` 通过。同步操作、需求、架构、界面设计、项目计划、路线图、变更记录及[验收截图与命令](benchmarks/m7-07.md)。
- 「落日归帆」整图和变形帆船选区的读数均与 M7-06 一致。1920 × 1080 随机图首次灰度分析单次约 3.2 秒，期间可操作构图线。未验证超大图峰值内存、真机跨屏及系统窗口合成效果。R25 专项完成，下一项为 M7-08 联合验收。

## 2026-12-22 · R01 精简主窗口左上角

从[主工具栏](../src/iris/ui/controls.py)移除重复的花形图标、Iris 字样和竖分隔线，清理[品牌文字样式](../src/iris/ui/style.py)。系统标题栏仍显示应用图标和名称。左侧首个控件是[素材库菜单](benchmarks/r01-header.png)，保留开库、切库、备份和恢复入口。

Qt 离屏环境运行 `python -X utf8 -m pytest -q --tb=short -W error tests/integration/test_desktop.py::test_desktop_create_drop_select_preview_and_sort tests/integration/test_startup_desktop.py::test_restart_reopens_last_successful_selection tests/integration/test_backup_desktop.py::test_verify_and_open_restored_library_from_welcome`，3 项通过。另用临时库在 150% 缩放下核对启动页、1140 像素宽窗口和 840 像素宽窄窗。长库名省略后仍可通过提示查看全文，导入按钮未被遮挡。本轮只检查工具栏相关流程，未重新打包。后续随联合验收复核实际桌面显示。

## 2026-12-22 · R01 主菜单与 R05 父文件夹浏览

- [主菜单](../src/iris/ui/app_menu.py)放在[素材库入口](../src/iris/ui/controls.py)左侧，复用新建、开库、备份、导入、编辑、查找、整理、显示和退出操作，提供快捷键和归类说明。`Ctrl+,` 打开[两项偏好](benchmarks/r01-menu.png)。[窗口](../src/iris/ui/main_window.py)通过[本机设置](../src/iris/ui/desktop_session.py)异步读写，启动重开和包含子文件夹默认开启。关闭窗口会等待提交的设置保存完毕。
- [父文件夹](benchmarks/r05-parent.png)浏览包含本级和所有后代。[筛选](../src/iris/infrastructure/database/search.py)和[计数](../src/iris/infrastructure/database/folders.py)按素材 ID 去重，排除回收站。普通搜索、颜色和 AI 结果共用范围。[侧栏](../src/iris/ui/folders.py)就地切换数量，保留展开状态。文件夹选择器和智能规则仍按直接归类。移出只解除当前关联，移动时如有图片未直接归入当前文件夹，整批回滚。数据库仍为第 14 版，无新增迁移或依赖。同步 README、需求、架构、数据库说明、界面设计、操作文档和路线图。
- Python 3.12.16、PySide6 6.12.1，Qt 离屏，临时库与合成图。150% 缩放首次运行四项新增桌面测试时 3 通过、1 失败。修复前的复现入口为 `python -X utf8 -m pytest -q tests/integration/test_desktop.py::test_hamburger_menu_routes_commands_and_mirrors_controls`。窗口激活前立即点击主菜单，关闭菜单后测试窗口没有键盘焦点，`Ctrl+,` 未送达。等待窗口激活再点击，补测在弹出的偏好菜单中点击开关，四项复测通过。另在 840、960 和 1140 像素宽窗口检查长库名、主菜单和导入按钮。
- `python -X utf8 -m pytest -q -rs --tb=short -W error` 全量 **825 通过、1 跳过**，178.63 秒。已安装 PySide6，跳过缺依赖分支，另设 `PYTHONPATH=src` 运行 `python -S -X utf8 -m iris` 核对缺依赖提示及退出码 1。`python -X utf8 -m compileall -q src tests` 和 `git diff --check` 通过。补充帮助文字后，150% 缩放重跑四项桌面测试、`tests/integration/test_folder_subtree.py` 和 `tests/unit/test_package_windows.py`，**31 通过**。
- 本次交付源码，未改动实际素材库或重新打包。AI 范围用模拟检索会话验证。菜单只提供 Iris 已支持的功能。下一步随桌面联合验收检查不同显示器上的子菜单定位及大型素材库的汇总速度。

## 2026-12-22 · M7-08 配色、局部参考与明度分析联合验收

- 联调发现局部搜图成功会返回网格，原先只有大图里能把衣袖选区放进参考板。现在[AI 栏](../src/iris/ui/ai_bar.py)显示「原选区上板」，沿用局部查询的素材 ID 和矩形，由[主窗口](../src/iris/ui/main_window.py)转交现有上板入口。选中另一张图或没有结果都可以继续。清除搜索或换库后收起按钮。未增加依赖，数据库保持第 14 版。
- 新增[海边插画样本](../experiments/m7_scenes.py)与[桌面验收脚本](../experiments/verify_m7.py)。`python -X utf8 -m experiments.verify_m7` 分别带 `--mode offline`、`--mode chinese --device cpu`、`--mode clip --device cuda` 通过。配色从 6 张筛出 3 张，两套本地模型均排除来源并把「花枝绣袖」排在首位。无模型时保留选区，仍能上板。独立核对全图、选区的明度和九格均值。重开时筛选掉原图，再双击回看，准确定位原选区。6 张原图摘要、整图色板和索引记录均保持不变。
- [联合验收报告](benchmarks/m7-08.md)记录 9 张截图、分步耗时、环境、复现和限制。同步 README、版本记录、项目计划、路线图、需求、架构、界面设计和测试说明。使用 Qt 离屏及临时库，未读取用户素材、下载模型、重新打包或发布。合成图共享绘制模板，样本量小，检索结果仅用于流程核对。
- Python 3.12.16，PySide6 6.12.1。`python -X utf8 -m pytest -q -rs --tb=short -W error` 全量 **827 通过、1 跳过**（143.15 秒）。因环境已有 PySide6 跳过缺依赖测试，另设 `PYTHONPATH=src` 运行 `python -S -X utf8 -m iris`，缺依赖提示和退出码 1 符合预期。150% 缩放下同一测试命令追加 `tests/integration/test_board_region_desktop.py tests/integration/test_preview_region.py`，**27 通过**。`python -X utf8 -m compileall -q src tests experiments` 和 `git -c core.safecrlf=false diff --check` 通过。
- M7-01 至 M7-08 本轮验收完成。下一步仍按[独立清单](roadmap.md#独立跟踪-m6-02m6-04)跟踪设备复验、用户试用和发布许可，其他功能扩展待另行确认。

## 2026-12-22 · 纳入 M9 资源导航与创作资源管理规划

- 依据用户提供的《Iris_M9_资源导航规划.md》，在[路线图](roadmap.md#m9-资源导航与创作资源管理)保留 M9-01～07 的原编号和顺序，全部列为未开始、未排期。M7-08 联合验收结果和 M6 独立复验清单保持不变。
- [项目总体方案](project_plan.md#m9-资源导航与创作资源管理)记录创作场景、首版边界和跨库个人资料建议。[需求说明](requirements.md#m9-资源导航与创作资源管理)列出导航页、搜索与收藏、自定义网站及[六项待验收场景](requirements.md#m9-首版验收场景)。来源关联、画师收藏和绘画工具联动留作扩展。内嵌浏览与采集只列评估，实施另议。
- 本次只增补四份文档。用 `git -c core.safecrlf=false diff --check` 和工作区前后比对检查格式、原文保留、链接锚点、任务编号及验收场景数量。未改动程序、数据库、依赖或用户素材，未运行功能测试。
- 下一步仍按原计划跟踪设备、用户和发布验收。M9 等待单独排期，届时再确认个人数据归属和导入合并细节。

## 2026-12-22 · M9-01～03 资源导航首版

- 在[主窗口](../src/iris/ui/main_window.py)和侧栏接入[资源导航](../src/iris/ui/resource_page.py)。[网站卡片](../src/iris/ui/resource_cards.py)和[编辑、导入对话框](../src/iris/ui/resource_dialogs.py)支持按分类浏览、独立搜索、收藏置顶、最近访问及自定义链接管理。保留原素材网格、预览和编辑器以恢复选中项、缩放和草稿。主菜单增加入口，导航页不接收素材拖入。
- [内置目录](../src/iris/services/resources.py)含 9 类 28 个入口，沿用来源网址校验，仅主动打开时请求系统浏览器。[个人网站服务](../src/iris/services/resource_links.py)和[文件存储](../src/iris/infrastructure/storage/resource_links.py)按本机桌面用户跨库共用。独立 JSON 版本 1，显式导出排除访问历史，导入预览不覆盖已有个人资料。没有新增外部依赖，素材库数据库仍为 14。
- 初测 `python -X utf8 -m pytest -q tests/unit/test_resource_links.py::test_builtin_refresh_updates_description_and_retains_notes` 时，测试假定只读刷新会改写内置条目的快照。按只读约定调整断言，核对目录更新保留备注，已下架项目保留上次实际保存的内容。复测通过。
- 新增两组单元测试和三组桌面测试。见[验收报告、五张截图和命令](benchmarks/m9.md)。100%、150%、225% 缩放分别 **77 通过**。`python -X utf8 -m pytest -q -rs --tb=short -W error` 全量 **904 通过、1 跳过**，165.33 秒。另设 `PYTHONPATH=src` 运行 `python -S -X utf8 -m iris`，缺少 PySide6 的提示与退出码 1 符合预期。`python -X utf8 -m compileall -q src tests` 和 `git -c core.safecrlf=false diff --check` 通过。
- 同步操作说明、版本记录、需求、路线图、项目规划、架构、界面和数据文档。仅用临时库测试，未改动真实素材库或重新打包。下一步在实体设备试用数位笔和默认浏览器跳转。M9-04 来源关联及其后续扩展尚未启动，M6 独立验收仍单列。

## 2026-12-22 · M9-04 来源关联

- 新增[来源服务](../src/iris/services/resource_sources.py)，在[素材仓储](../src/iris/infrastructure/database/assets.py)汇总和分页查询当前库已保存的来源。按规范化主机名匹配、按素材 ID 计数，排除未完成导入和回收站。沿用素材库第 14 版及个人网站资料第 1 版，无新依赖和迁移。
- [网站卡片](../src/iris/ui/resource_cards.py)显示本库数量。[资源页](../src/iris/ui/resource_page.py)独立执行统计。[主窗口](../src/iris/ui/main_window.py)接入[只读图片列表](../src/iris/ui/source_gallery.py)，通过[分页模型](../src/iris/ui/asset_model.py)复用动态缩略图及大图预览，保留导航筛选、滚动和原素材编辑草稿。同步操作说明、需求、架构、数据、界面、规划、路线图及版本记录。
- 首次执行 `python -X utf8 -m pytest -q tests/integration/test_resource_sources_desktop.py` 时，带未保存草稿的测试结束后弹出确认框，离屏测试等待输入。调整测试夹具清理顺序并显式取消临时草稿后重跑通过。产品的放弃编辑确认保持不变。
- [验收记录、截图和复测命令](benchmarks/m9-04.md)涵盖同站匹配、跨页预览、切库、故障恢复和万条模拟数据查询。100%、150%、225% 缩放下各 **104 通过**。`python -X utf8 -m pytest -q -rs --tb=short -W error` 全量 **931 通过、1 跳过**（153.28 秒）。跳过的 PySide6 缺依赖分支另设 `PYTHONPATH=src` 运行 `python -S -X utf8 -m iris`，提示和退出码 1 符合预期。`python -X utf8 -m compileall -q src tests` 通过。
- 仅使用临时库，未改动用户素材或重新打包。其他窗口修改来源后可按 F5 刷新。下一步为 M9-05 画师收藏，待 M9 目标完成后再统一调整界面和操作体验。

## 2026-12-22 · M9-05～07 画师收藏、绘画工具联动与内嵌浏览评估

- 在已有 M9-01～04 的工作区继续开发。保留原有改动，源码版本仍为 `1.0.0rc2.dev0`。未新增依赖、迁移、打包或发布。测试素材均在临时库生成。
- M9-05 [画师服务](../src/iris/services/artists.py)复用[个人文件存储](../src/iris/infrastructure/storage/resource_links.py)的写锁与原子替换，新增独立 [artists.json 第 1 版](database_design.md#m9-05-画师资料)。选择按桌面用户共享画师名、主页和备注，按库 UUID 隔离作品和调色盘，避免随库备份或网站导出分享个人记录。素材库仍为第 14 版。[画师窗口](../src/iris/ui/artists.py)和[作品页](../src/iris/ui/artist_works.py)支持草稿、手动关联、预览与失效关联清理。检查截图后调整同名显示和勾选框对比度。初次离屏截图缺字，在截图进程加载本机字体后重新核对。
- M9-06 [调色盘](../src/iris/ui/palette_manager.py)和[参考板](../src/iris/ui/boards.py)经[主窗口](../src/iris/ui/main_window.py)打开[主题资源页](../src/iris/ui/resource_page.py)，按[分类和标签优先的规则](../src/iris/services/resource_links.py)筛选。共用收藏和访问记录，保留主导航筛选及原工具草稿。
- M9-07 [评估报告](benchmarks/m9-07.md)对照系统浏览器、Qt WebEngine 和 WebView2，记录本机包体与三轮离屏单页测量、登录隔离、站点条款和来源记录。建议继续使用系统浏览器，暂缓内嵌和通用网页采集。未在 Iris 中接入浏览器内核或下载功能。
- [联合验收记录与复测命令](benchmarks/m9-05-06.md)附五张截图。M9 专项在 100%、150%、225% 缩放各 **126 项通过**。另用 101 张合成图核对跨页预览、整库备份恢复和空白配置隔离。最终 `python -X utf8 -m pytest -q -rs --tb=short -W error` 全量 **953 通过、1 跳过**（172.43 秒）。已安装 PySide6，另设 `PYTHONPATH=src` 运行 `python -S -X utf8 -m iris` 验证缺依赖提示与退出码 1。`python -X utf8 -m compileall -q src tests` 通过。
- 同步 README、版本记录、规划、需求、架构、数据库、界面、集成测试说明与路线图。下一步统一评审 M9 的操作体验，实机复验数位笔与默认浏览器交接。未测试个人图库、真实网页或账号。M6 独立验收事项不变。

## 2026-12-22 · M9-05 画师资料交接准备

- 针对逐张关联不便，在本机 Git 忽略的 `local_data/artist_inbox` 准备分批录入模板、Skydive 与 Codex 使用说明及独立离线整理工具。按账号区分头像和作品，按作品编号对应原帖。仅保留用户指定 X 存档中的关注 ID 名单。资料夹需单独备份，不随仓库分发。
- 使用临时目录复现首轮模拟测试的分片顺序错误，按编号排序后执行 `.venv\Scripts\python.exe -B -X utf8 local_data\artist_inbox\test_organize.py`，5 项通过。另用 11 个模拟分片核对 11,000 个 ID 的顺序，执行空目录启动检查。未运行 Iris 全量测试，未访问真实账号、存档或素材库。
- 未修改应用、数据库、画师配置格式或界面。下一步用少量真实样本核对署名和作品归属，再评审批量关联需求。关注名单本身无法提供完整画师资料。

## 2026-12-22 · M9-08～09 画师展示、批量导入与作品关联

- [画师窗口](../src/iris/ui/artists.py)改为[目录](benchmarks/m9-08-directory.png)与[详情](benchmarks/m9-08-profile.png)两页。使用单幅本库作品作封面，提供圆形头像、署名、主页快捷入口、资料编辑、作品挑选及封面设置。素材右键菜单可带入当前选择。离屏检查 1070×680 和 740×480 的界面，修正滚动条切换时空出一列的问题。文档截图使用临时库、自制风景测试图和示例署名。
- [资料夹预览](benchmarks/m9-08-import.png)按账号和平台识别重复、补全、重名或冲突。换资料夹即清空旧选择。画师配置兼容第 1 版，保存为[第 2 版](database_design.md#m9-05-画师资料)，头像独立保存。跨库资料与分库作品继续隔离，SQLite 仍为第 14 版。
- [来源匹配](benchmarks/m9-09-matching.png)从选择集或全库生成建议，逐项显示依据。提交前重新核对来源、已有署名和画师关联。浏览器拖入沿用普通导入与去重，保留实际收到的原帖、图片直链和图注。仅收到网址时提示选择本地文件。
- 使用本机资料夹与独立临时库、临时配置验证。2,012 个账号中 11 条标注同名，读到 126 张本地头像和 5 条作品原帖。先单独导入 126 条有头像的记录，另在空配置导入全部，再重新载入和预览，同批 2,012 条均已存在且无法勾选。分类只用于筛选，未核实全部作者身份。未修改个人素材库、正式画师配置或资料夹。首次大批预览测试脚本的等待超时，改用允许 Python 工作线程执行的事件循环后验证通过。
- 在 iris 环境设置 `QT_QPA_PLATFORM=offscreen`、`PYTHONPATH=src;tests/integration;.`。执行 `python -X utf8 -m pytest -q --tb=short -W error tests/integration/test_artists.py tests/integration/test_artists_desktop.py tests/integration/test_artist_directory.py tests/integration/test_artist_import.py tests/integration/test_artist_import_desktop.py tests/integration/test_artist_matching.py tests/integration/test_artist_matching_desktop.py tests/integration/test_browser_drop.py tests/integration/test_folder_drop_desktop.py`，最终 **79 项通过**。已修正缺失头像用例的路径，使其在允许的头像目录内验证缺文件回退。执行 `python -X utf8 -m compileall -q src tests` 通过。
- 全量执行 `python -X utf8 -m pytest -q -rsf --tb=short -W error`，**993 通过、10 跳过、3 失败**。在 `test_aco.py::test_reject_links`、`test_backup.py::test_reject_corruption_even_with_recomputed_digest[linked]`、`test_trash.py::test_preflight_rejects_unsafe_batch_before_touching_first_asset[hardlink]` 准备样本时，Windows 对 `Path.hardlink_to` 返回 WinError 5，未到应用判断。保留原测试和安全校验，需在允许硬链接的 Windows 环境用同一命令复验。全量运行开始后的卡片间距调整及切换资料夹保护已由专项复测覆盖。
- 已更新使用说明、规划、需求、架构、存储和界面文档。未打包发布。拖放测试使用模拟 Qt 数据，下一步实测 Chrome 在 X、Pixiv 等站点传递的内容，再确定扩展要补充的字段和交互。

## 2026-12-22 · R19-01 Chrome 单图收藏

- 新增 [Chrome 扩展](../extensions/iris-chrome/manifest.json)、[使用与验收说明](chrome_extension.md)和[自制示例包](benchmarks/iris-demo.irisclip)。工具栏支持粘贴或选择文件，图片右键可读所选图片与附近的出处。支持核对后拖入和另存图片包。未安装到个人浏览器，未打包或发布。
- 桌面端更新 [拖放控制](../src/iris/ui/drops.py)、[格式适配](../src/iris/ui/browser_drop.py)与[文件选择](../src/iris/ui/main_window.py)，通过[单图解码](../src/iris/services/extension_clip.py)复用原导入。保留图像字节和用户确认的来源。更新[查询](../src/iris/infrastructure/database/artist_matching.py)和[匹配](../src/iris/services/artist_matching.py)，显式画师主页可作为建议依据，提交前核对变化和冲突。无需数据库迁移。
- 独立 Chrome 和 Qt WebEngine 测试进程在当前 Windows 环境启动时退出，代码为 0x80000003。改用浏览器打开仅含自制图片和模拟扩展事件的本地核对页面，检查预览、X 账号联动、Pixiv 作品链接误填为主页时禁用导出及修正后恢复。未在真实站点或个人账号上做跨窗口拖放。临时页面服务已退出。
- Node.js 20 执行 `node --test tests/chrome`，最终 **19 项通过**。首次断言预期用语与实际提示不同，另有测试控件缺少 setAttribute，已修正测试并重跑。按站点请求权限、拒绝后可手动输入、换图失败停用旧图、过大数据和来源歧义均有覆盖。
- 在 iris 环境、`QT_QPA_PLATFORM=offscreen` 下执行 `python -X utf8 -m pytest -q -rsf --tb=short -W error`，全量 **1029 通过、10 跳过、3 失败**。与上次相同，test_aco、test_backup、test_trash 的三项硬链接样本在 Path.hardlink_to 返回 WinError 5。需在允许创建硬链接的 Windows 环境复验，未放宽检查。此轮全量启动后另增两项跨语言与示例包测试。
- 专项命令 `python -X utf8 -m pytest -q --tb=short -W error tests/integration/test_artists.py tests/integration/test_artists_desktop.py tests/integration/test_artist_directory.py tests/integration/test_artist_import.py tests/integration/test_artist_import_desktop.py tests/integration/test_artist_matching.py tests/integration/test_artist_matching_desktop.py tests/integration/test_browser_drop.py tests/integration/test_folder_drop_desktop.py tests/integration/test_chrome_contract.py tests/integration/test_extension_clip.py tests/integration/test_extension_clip_desktop.py`，含新增两项，**117 项通过**。确认扩展生成内容、Qt Unicode 拖入、指定文件夹、手动确认关联、重读画师资料和重复导入保护。执行 `python -X utf8 -m compileall -q src tests` 通过。
- 仅使用临时测试库和配置，未写入个人素材库。下一步在独立 Chrome 配置下实测 X 和 Pixiv 的右键菜单、权限与跨窗口拖放。

## 2026-12-22 · R19-02 与 R19-03 网页内拖放和一次授权

- 更新 [Chrome 扩展](../extensions/iris-chrome/manifest.json)至 0.3.0。移除逐站列表和配对码输入。普通 HTTP 和 HTTPS 顶层页面默认加载拖放脚本，右下角保留全部素材、层级目录和新建或选择入口。[离线演示](benchmarks/iris-drag-demo.html)使用相同面板，已在浏览器确认预览及 Esc 关闭。自动化浏览器无法完成对封闭 Shadow DOM 内元素的实际拖入，放下动作使用模拟浏览器事件与真实桌面临时库联调。
- [本机服务](../src/iris/services/clip_bridge.py)和[桌面端](../src/iris/ui/clip_bridge.py)在打开库时监听本机端口 41583。扩展主动发起，桌面明确允许后才提供目录和会话令牌。按库记录本机扩展身份摘要，支持撤销、拒绝、超时和同库重连。停止或换库时关闭监听并丢弃旧会话。未新增 SQLite 字段。
- [来源提取](../extensions/iris-chrome/origin.mjs)保存可用的页面地址、图片地址、图注及可信的作品与画师链接。同图多次出现时，拖动使用所选元素位置消歧。跨域重试限定于已经核对的图片。保留手工核对、右键收藏和离线包。操作和权限见[说明](chrome_extension.md)。
- 使用 `node --test tests/chrome`，最终 **34 项通过**。服务端、Qt 及模拟拖动联调再次运行 **55 项通过**。检查了未授权请求、自动重连、跨站图片、取消、同名子目录、来源和重复处理。测试没有安装或更新用户个人浏览器扩展。
- 在 iris 环境设置 `QT_QPA_PLATFORM=offscreen`，运行 `python -X utf8 -m pytest -q -W error --tb=short tests/integration/test_clip_bridge.py tests/integration/test_clip_bridge_desktop.py tests/integration/test_chrome_overlay.py tests/integration/test_chrome_contract.py tests/integration/test_extension_clip.py tests/integration/test_extension_clip_desktop.py tests/integration/test_startup_desktop.py tests/integration/test_folder_drop_desktop.py tests/integration/test_browser_drop.py tests/integration/test_artist_matching.py`。首次并行执行 154 通过、1 失败。复现另一窗口占用端口导致连接错误覆盖导入详情。错误改为在专用菜单和弹窗显示，测试库使用临时端口并清理遗留的 Qt 轮询计时器，复测 **155 项通过**。
- 全量 `python -X utf8 -m pytest -q --tb=short -W error` 在修复前记录 **1084 通过、10 跳过、4 失败**。其中三项在 test_aco、test_backup、test_trash 的临时样本上调用 `Path.hardlink_to` 返回 WinError 5，在项目临时目录复测仍失败。需在允许创建硬链接的 Windows 环境再验。未放宽文件安全校验。
- 另一项 test_m1_benchmark 在重开或移动后数据库签名偶发变化。临时库对比定位到预览详情异步新增一条色板和五条颜色。调整 [M1 测试驱动](../scripts/_m1_desktop.py)使用临时端口并仅在只读预览阶段收起详情，保留完整数据库签名和素材一致性检查。修复后单独执行 `python -X utf8 -m pytest -q -W error --tb=short tests/integration/test_m1_benchmark.py` 连续三次通过。未再运行第二轮全量。
- 下一步在独立 Chrome 配置中验证真实 X、Pixiv 及普通站点的权限提示、网站图片限制与原图尺寸。当前没有发布扩展或修改个人素材库。

## 2026-12-23 · R19-04 Chrome 拖图未显示面板

- 截图所示的旧空白核对窗口可由工具栏点击路径触发。原始处理程序还依赖浏览器产生原生拖动事件，网页禁用拖动、遮罩挡住图片或未连接时会看不到面板。模拟带遮罩的 X 帖子复现了旧脚本的漏触发，未直接检查用户浏览器中的那个帖子。
- 更新 [扩展清单](../extensions/iris-chrome/manifest.json)至 0.3.1。工具栏点击时在当前普通网页尝试恢复监听，进入带版本号的连接状态页。保留独立手动收藏和右键核对。连接失败会有提示。
- [网页面板](../extensions/iris-chrome/overlay.js)优先使用原生拖放，另支持按住左键移动约 8 像素。按坐标确认 X 遮罩下唯一媒体图，先显示面板再填入文件夹。原生与指针事件共用一次拖动，支持取消、失焦和过期清理。[后台](../extensions/iris-chrome/drag.mjs)将来源核对延迟至放下时，读取失败后仅在用户点击「手动补图」时打开带目标的表单。
- `node --test tests/chrome` 共 **44 项通过**。在 iris 环境离屏执行 `python -X utf8 -m pytest -q --tb=short -W error tests/integration/test_chrome_overlay.py tests/integration/test_chrome_contract.py tests/integration/test_clip_bridge.py tests/integration/test_clip_bridge_desktop.py tests/integration/test_extension_clip.py tests/integration/test_extension_clip_desktop.py` 共 **90 项通过**。两条路径分别验证取消、同名子目录、单次入库与来源保留。扩展脚本 `node --check` 和已跟踪文档 `git diff --check` 通过。
- 在浏览器打开[演示页](benchmarks/iris-drag-demo.html)勾选「模拟网页禁用原生拖动」，确认图片拖动被识别及取消反馈，并检查面板布局。自动化浏览器无法在封闭 Shadow DOM 上完成松手，完整落点使用模拟事件接入真实 Qt 临时库验证。临时服务已退出。未动个人浏览器与素材库。下一步在真实 Chrome 加载 0.3.1 后刷新 X，检查原帖及详情大图。

## 2026-12-23 · R19-05 网页图片命名与详情栏双击编辑

- [Chrome 扩展 0.3.2](chrome_extension.md)从与所选作品账号对应的唯一主页链接取得昵称。拖放、右键核对和离线包支持可选昵称与手选文件名。[桌面解包](../src/iris/services/extension_clip.py)仍接受旧五字段包。先重启新版源码桌面端，再重新加载扩展并刷新页面。
- [网页导入](../src/iris/services/browser_drop.py)按[精确账号](../src/iris/services/artist_matching.py)与可确认的昵称生成名称。没有明确作者时优先保留文件名。通过现有导入事务保存显示名，允许重名，复用与恢复已完成的素材保留旧名。不改原图、旧素材或用户署名，不需要迁移。
- [详情栏](../src/iris/ui/details.py)默认呈现一行备注，双击[原位编辑](../src/iris/ui/detail_fields.py)名称、署名、备注、来源、标签和评分。按原素材 ID 后台保存，网格及大图标题同步更新。用自制示例图在 Windows 隐藏窗口查看[紧凑预览](benchmarks/iris-fields-summary.png)与[完整备注](benchmarks/iris-fields-edit.png)。
- 首次新增用例发现长来源需要展开后核对全文，重复输入的大小写标签应保留首种写法。已调整测试与标签处理，补测切图、改名后筛选、关闭时保存和错误草稿保留。
- `node --test tests/chrome` 共 **48 项通过**。扩展脚本 `node --check` 和项目默认换行设置下的 `git diff --check` 通过。Conda 的 iris 环境使用 `QT_QPA_PLATFORM=offscreen` 执行 `python -X utf8 -m pytest -q --tb=short -W error tests/integration/test_extension_clip.py tests/integration/test_chrome_contract.py tests/integration/test_chrome_overlay.py tests/integration/test_browser_drop.py tests/integration/test_extension_clip_desktop.py tests/integration/test_clip_bridge.py tests/integration/test_clip_bridge_desktop.py tests/integration/test_drop_targets.py tests/integration/test_folder_drop_desktop.py tests/integration/test_imports.py tests/integration/test_import_recovery.py tests/integration/test_import_decisions.py tests/integration/test_asset_service.py tests/integration/test_folder_imports.py tests/integration/test_artist_matching.py tests/integration/test_metadata.py tests/integration/test_details_desktop.py tests/integration/test_desktop.py tests/integration/test_artist_matching_desktop.py tests/integration/test_smart_desktop.py`，20 个模块共 **304 项通过**。
- 以上验证使用模拟网页、真实 Qt 控件与临时素材库，未加载个人 Chrome 配置或写入实际素材库。本轮没有重打 Windows 发行包。下一步用独立测试配置复核真实 X、Pixiv 页面的昵称和来源，页面结构不明确时仅保留可核对的账号或文件名。

## 2026-12-23 · R22 分组操作、跨组移动与圆角

保留当前工作区的全部已有改动。只使用程序生成的图片、临时库与临时桌面设置，未进入个人 Iris 或 Eagle 素材库。沿用现有 PySide6 和数据库第 14 版。没有增加依赖、重打 Windows 包或发布。

- [调色盘管理窗](../src/iris/ui/palette_manager.py)与[目录、分组总览](../src/iris/ui/palette_controls.py)区分分组、当前盘和收藏目标。原先点非空组会自动打开首盘，「未分组」直接跳过菜单。现在选组可看各盘预览，右键或行尾「…」管理所点对象，系统组也可新建盘。左右两处均可拖盘到另一组，支持移组子菜单、双击或 F2 改名、Delete 进入确认、Esc 取消拖动。
- [色块](../src/iris/ui/palette_grid.py)提供右键编辑色名、复制 HEX、来源回看、前后或首尾移动和移除。[圆角浮窗](../src/iris/ui/palette_popups.py)用于各级菜单及分组下拉框，并复用到[右栏建盘](../src/iris/ui/saved_palettes.py)。同步[列表样式](../src/iris/ui/style.py)、操作说明、需求、架构、数据库说明、路线图和变更记录。
- [领域接口](../src/iris/domain/saved_palettes.py)、[管理服务](../src/iris/services/saved_palettes.py)和[仓储](../src/iris/infrastructure/database/saved_palettes.py)支持管理窗传入目标组 UUID。建盘或移组时在写事务内核对，拒绝已删除、改名或同名重建的目标组。无迁移。
- 首轮管理窗专项出现 2 项失败。临时库在窗口外新建盘后，首次刷新错误保留空组视图，导致长盘名和拖动测试未定位到盘。已区分空目录首次加载和分组内刷新。另一轮像素测试在 Qt Fusion 下发现下拉框左上角仍不透明。单独设置原生弹窗底层后复测通过。
- 补充[管理窗测试](../tests/integration/test_palette_manager_desktop.py)、[色块菜单测试](../tests/integration/test_palette_grid_menu.py)与[分组身份测试](../tests/integration/test_palette_management.py)。在 Conda iris 环境、`QT_QPA_PLATFORM=offscreen`、`QT_SCALE_FACTOR=1` 下运行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，**1152 项通过，1 项跳过**，耗时 213.52 秒。已安装 PySide6，缺失依赖测试不适用。150% 和 225% [桌面专项](../tests/integration/README.md#个人调色盘)各 44 项通过。`python -X utf8 -m compileall -q src tests scripts`、`python -X utf8 scripts/iris_windows_entry.py --smoke-test` 和 `git diff --check` 通过。
- [验收记录与运行截图](benchmarks/r22.md#分组和移动验收)包括标准和窄窗、菜单、移组及拖动反馈。Windows 150% 下验证菜单与下拉窗四角透明。测试覆盖鼠标和键盘，未实测实体数位板。后续可用数位笔复核拖动阈值与行尾按钮触达。

## 2026-12-25 · M9-01 网站卡片图标

- [网站卡片](../src/iris/ui/resource_cards.py)的站名和域名左侧改为 42 × 42 圆角图标。[导航页](../src/iris/ui/resource_page.py)移除首字配色参数，复用不可变链接来更新卡片，保留原来的收藏、来源和打开按钮。
- [图标匹配](../src/iris/ui/resource_icons.py)按来源主机名识别网站，CSP ASSETS 按用途区分四个入口。[五个品牌图形](../src/iris/ui/resource_brands.py)和[其余 23 个专属图形](../src/iris/ui/resource_marks.py)随应用提供，未知域名生成本地图案。浏览不联网，无资料迁移，未访问真实素材库。同步 README、需求、界面、架构、路线图、变更记录及[图形来源清单](third_party.md)。
- [桌面测试](../tests/integration/test_resource_icons.py)覆盖离线、透明圆角、内置图形及自定义链接变化。[运行截图与复测](benchmarks/m9.md#网站图标复测)来自独立桌面配置和临时空库。初次离屏截图的文本缺字，改用 Windows 平台插件重新截取并核对中文。另用示例域名在 Windows 150% 和 225% 下检查图标、标题和星标互不遮挡，两档下图标分别为 63 和 95 物理像素。
- Conda iris，`QT_QPA_PLATFORM=offscreen`、`QT_SCALE_FACTOR=1`，运行 `python -X utf8 -m pytest -q -rs --tb=short -W error`，**1155 项通过，1 项跳过**，耗时 265.18 秒。已安装 PySide6，缺失依赖测试不适用。150% 和 225% 导航专项各 23 项通过。`python -X utf8 -m compileall -q src tests scripts`、`python -X utf8 scripts/iris_windows_entry.py --smoke-test` 和 `git diff --check` 均通过。
- [Windows 构建清单](../scripts/iris_windows.spec)保留现有 PySide6 Essentials 的 Qt Svg 模块。临时 PyInstaller 最小示例验证 100%、150%、225% 的 SVG 绘制。未生成或替换 Iris 整包。后续构建时复核第三方图形使用条件和打包版导航页面。

## 2026-12-25 · R13 快捷颜色搜索

- [搜索栏](../src/iris/ui/search.py)和[显示菜单](../src/iris/ui/app_menu.py)改为「颜色」。[下拉选色板](../src/iris/ui/color_picker.py)支持 13 个常用色、[HSV 方块与竖条](../src/iris/ui/color_field.py)、六位 HEX 和可选的 RGB 取色器。[颜色条件](../src/iris/ui/colors.py)和[主窗口](../src/iris/ui/main_window.py)沿用原来的提色与筛选服务。选色即查，拖动时合并请求，向右提高准确度。收起面板保留筛选，点「×」单独清除。未新增依赖、数据表或迁移。
- 首轮运行 `tests/integration/test_palette_desktop.py` 和 `tests/integration/test_multicolor_desktop.py` 时两项旧断言等待点击颜色按钮后自动清除。改以「×」验证清除和迟到分页，新增收起后保留条件的断言。合并拖动事件时，初次创建窗口的隐藏事件曾早于计时器初始化，运行下面的专项测试即可复现该旧版错误。将隐藏操作移至初始化末尾，复测通过。
- 在 Conda iris Python 3.12.16、PySide6 6.12.1、`QT_QPA_PLATFORM=offscreen` 下，`python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_palette_desktop.py tests/integration/test_multicolor_desktop.py tests/integration/test_color_field.py tests/integration/test_quick_color_desktop.py` 在 100%、150%、225% 缩放下各 **20 项通过**。覆盖实际像素与色相方向、拖动、键盘、HEX、精度、切库、回收站、多色恢复和窄窗。`python -X utf8 -m pytest -q -rs --tb=short -W error` 全量 **1165 项通过，1 项跳过**（206.03 秒）。已安装 PySide6，另设 `PYTHONPATH=src` 运行 `python -S -X utf8 -m iris`，缺依赖提示和退出码 1 符合预期。语法编译、`python -X utf8 scripts/iris_windows_entry.py --smoke-test` 均通过。
- Windows 平台插件下使用临时库核对[下拉面板](benchmarks/r13-quick-picker.png)和[搜索结果](benchmarks/r13-quick-full.png)。1250 × 750 与 840 × 520 下均在窗口内。依次点击 13 种预设，红色返回 4 张、青色 6 张，单独清除恢复 13 张。`#D9856B` 返回 4 张黄昏插画。仅检索已提取主色的图片，未自动启动全库提色。未接触个人素材或重新打包。下一步可用实体数位笔复核拖动手感。

## 2026-12-25 · 文本搜图、拖出文件与主题

- [AI 搜图栏](../src/iris/ui/ai_bar.py)在现有模型线程中先检查覆盖，再增量补齐和执行同一次文字查询。重复搜索复用完成项，取消不提交迟到的结果。保留手动索引、重试和原有图片查询规则。普通导入和浏览不启动 AI。
- [网格](../src/iris/ui/grid.py)和[文件准备服务](../src/iris/services/drag_files.py)通过后台校验、独立临时副本及只复制文件 URL 支持向 Windows 拖出。保留库内令牌校验。测试覆盖多选、同名、损坏原图、修改副本、文件夹和参考板。Qt 测试替代了系统拖放循环，尚未在桌面和资源管理器手动落盘。临时目录需要额外空间，外部复制返回后约 60 秒清理，慢速异步目标需另测。
- [主菜单](../src/iris/ui/app_menu.py)、[本机偏好](../src/iris/ui/desktop_session.py)、主窗口、[主题](../src/iris/ui/theme.py)、样式和各自绘控件支持深浅切换。未改变素材库结构和依赖。临时库 13 张合成图从零开始直接提交中文搜索，CUDA 完成 13 / 13，核对[浅色](benchmarks/theme-light.png)和[深色](benchmarks/theme-dark.png)截图。该组图没有落日帆船，首图返回了月夜帆船，说明相似度排序无法保证描述中每个条件都满足。
- 经明确授权，从 Hugging Face 下载 Qwen3-VL-Embedding-2B 固定版本，通过分段传输和 SHA-256 校验。权重仅在忽略目录中。最初直接加载 Qwen3VLModel 时快照的 model 前缀与权重键不匹配，完整性检查中止。改用快照声明的类加载后取主干。原组合处理器需要额外的视频依赖，静态实验使用本机已有的图像处理器和分词器。通过 AI 环境运行 `python -m experiments.model_benchmark.compare_qwen` 加 `chinese`、`clip`、`qwen`、`qwen-task` 四种参数，结果见[评测](benchmarks/qwen-vl.md)。保留 Chinese-CLIP 为默认模型，未将实验权重接入桌面。下一步建议在经授权的绘画样本上复验。
- Conda iris 离屏运行 `python -m pytest -q --tb=short -rs`。沙箱内 ACO、备份和回收站三个用例创建硬链接时被拒绝（WinError 5）。沙箱外第一轮有一次 `tests/integration/test_clip_bridge.py::test_connect_disallows_web_preflight_duplicates_and_nonempty_bodies` 连接重置（WinError 10054）。该模块未修改。增加取消与同名副本用例后，沙箱外全量 **1170 通过，1 跳过**，217.52 秒。已安装 PySide6，缺依赖用例不适用。随后调整参考板和预览背景、准备阶段取消及手动取色，复测 `python -m pytest -q tests/integration/test_{drop_targets,board_chrome,board_desktop,folder_drop_desktop,ai_desktop,startup_desktop,palette_management,preview_region,clip_bridge}.py`（文件名逐个展开），**162 通过**。AI 环境 `python -m experiments.clip_retrieval.verify_desktop --device cuda` 两模型均通过中止后直接文本查询补齐、库内及外部图片检索。`python -m compileall -q src experiments tests`、`git diff --check` 通过。未重新打包或发布。

## 2026-12-25 · Qwen3-VL 桌面接入与默认 AI 启动

- 此前 Qwen 只在评测脚本中可用。[快照清单](../src/iris/ai/checkpoints.py)、[图文编码器](../src/iris/ai/qwen.py)、[AI 会话](../src/iris/services/ai.py)和[搜图栏](../src/iris/ui/ai_bar.py)现已接入 Qwen3-VL-Embedding-2B。保留 Chinese-CLIP 为默认模型。沿用 2048 维独立索引和绘画检索指令，未新增依赖、数据表或迁移。评测脚本共用正式编码器。
- [项目入口](../iris/__main__.py)和[源码入口](../src/iris/__main__.py)支持从根目录直接运行 `python -m iris`。用离屏 Qt、隔离设置和临时库验证默认 Conda 基础解释器转入本机 m3-01 环境，列表显示三款模型。选 Qwen 并提交中文描述，CUDA 从零完成 13 / 13，见[实际结果](benchmarks/qwen-desktop.png)。未修改全局环境，未读取个人素材。
- Conda iris 离屏执行 `python -m pytest -q tests/unit/test_entrypoint.py tests/unit/test_clip_experiment.py tests/unit/test_embedding_types.py tests/integration/test_ai_session.py tests/integration/test_ai_desktop.py tests/integration/test_startup_desktop.py tests/integration/test_region_search.py tests/integration/test_preview_region.py -rs`，113 通过，1 跳过（已安装 PySide6）。AI 环境执行 `python -m experiments.clip_retrieval.verify_desktop --device cuda --include-qwen`，三模型均通过 12 张合成图的取消、续建、文本及库内外图片检索。另用三张临时合成图确认 Qwen 局部查询排除来源、8 条标签建议及跨模型索引隔离。运行 `python -m experiments.model_benchmark.compare_qwen qwen-task`，216 张合成图的中英文首图命中 29/66 和 31/66，与前次结果一致。
- 未重新打包，未实测 Qwen 的 CPU 推理及旧显卡上的 float16 回退。下一步可验证不同设备的启动耗时和内存峰值。

## 2026-12-25 · 源码同步前验证

基线为 `1718d31`。本次同步桌面端、Chrome 扩展、检索实验、测试与配套文档。保留本机环境、模型、个人配置、素材库及安装包，不随源码上传。

- Conda `iris`、Python 3.12.16、Qt 离屏、缩放 1。运行 `python -X utf8 -m pytest -q -rs --tb=short`，1,174 项通过，1 项因已安装 PySide6 跳过。另用 `python -S -X utf8 -m iris` 确认缺少 PySide6 时显示安装提示并返回 1。
- `node --test tests/chrome` 通过 48 项。`python -X utf8 scripts/iris_windows_entry.py --smoke-test` 和 `python -X utf8 -m compileall -q iris src scripts tests experiments` 均通过。未重新打包。
- 上述 pytest 命令加 `-W error` 后，1,171 项通过、1 项跳过、1 项失败、2 项设置错误。模拟拖放结束后，部分 `Iris-drag-*` 临时目录由 Python 隐式清理，触发 `ResourceWarning`。常规测试与严格测试结果分别记录。后续需核对窗口关闭时的延迟清理。

在同一环境按以下顺序可复现严格模式的三个异常。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_SCALE_FACTOR = '1'
python -X utf8 -m pytest -q --tb=short -W error `
  tests/integration/test_board_desktop.py::test_open_empty_then_drag_from_grid_without_moving_assets `
  tests/integration/test_board_desktop.py::test_file_drop_imports_at_cursor_duplicates_and_restore `
  tests/integration/test_drop_targets.py::test_real_grid_gesture_keeps_multiple_items_and_expires_token `
  tests/integration/test_drop_targets.py::test_model_reset_cancels_drag_without_retargeting `
  tests/integration/test_folder_drop_desktop.py::test_grid_ctrl_drag_adds_then_plain_drag_moves_multi_selection `
  tests/integration/test_folder_drop_desktop.py::test_stale_tree_item_rejects_import_into_a_same_named_replacement
```
