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
