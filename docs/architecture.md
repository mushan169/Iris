# 技术架构设计

## 1. 分层与依赖方向

| 层 | 目录 | 职责 |
| --- | --- | --- |
| 表现 | ui/ | Qt Widgets、Model/View、对话框和信号 |
| 应用 | services/ | 用例、事务边界、任务调度、返回 DTO |
| 领域 | domain/ | 实体、规则和仓储协议；不依赖 Qt 或 PyTorch |
| 基础设施 | infrastructure/ | SQLite、磁盘、缩略图、后台执行器 |
| AI | ai/ | 模型接口、编码、向量查询 |
| 分析 | analysis/ | 色彩及重复检测 |

依赖方向：UI → services → domain。领域层不反向依赖基础设施。入口 `main.py` 处理版本和帮助，按需加载 PySide6 桌面浏览器。AI 与 analysis 后续通过服务接口调用。

## 2. 应用服务设计

- LibraryService 已实现 `create` 和 `open`。服务使用领域层的 `LibraryStore` 协议，默认由 `LocalLibraryStore` 负责目录、标识文件、SQLite 校验与旧库迁移。每次调用返回不可变的 `Library`。
- AssetService 通过 `AssetRepository` 协议调用 `SQLiteAssetRepository`。Pillow 解码和 SHA-256 计算在数据库事务外完成。登记时以一笔事务保存资产及待办日志，完成前复核原图，在另一笔事务中更新日志并发布资产。可按 UUID 或 SHA-256 查询已发布资产。
- ImportService 通过 `AssetService` 登记、完成和记录失败，通过 `infrastructure/storage/imports.py` 扫描输入、暂存复制和发布原图。`import_file` 处理一张图片，`import_paths` 按顺序处理多项，`submit` 在后台执行批次。`LibraryService.open` 校验本地库后调用 `recover_pending`，可通过 `on_recovery` 收集结果。

M1-04 扩展 `AssetService.list_assets`。在同一读事务中查询可见总数与当前页，按导入时间、文件名或大小排序，用 UUID 作为同值时的第二排序键。排序表达式来自固定映射。`ImageService.thumbnail` 和 `preview` 只接受已发布的资产 ID，交由存储层读取图片，返回不依赖 Qt 的 RGBA 像素。

以下服务待实现。

- AssetService 后续增加元数据编辑、回收站和恢复。
- FolderService / TagService：组织关系管理、禁止循环层级。
- SearchService：普通过滤、语义检索、以图搜图；统一返回资产 ID 与可选分数。
- EmbeddingService：按模型版本进行编码、增量索引和重建；向量不与资产 CRUD 强耦合。
- BackupService：一致性备份、临时位置恢复、校验后切换。

## 3. Qt UI 与并发

M1-04 网格采用 `QListView`、`QAbstractListModel` 和 `QStyledItemDelegate`。`fetchMore` 默认每页读取 96 条元数据，绘制可见单元格时才请求缩略图。导入期间暂停请求下一页，批次结束后刷新，避免新增记录改变分页偏移量。为滚动条预留固定宽度，避免列数随滚动条显隐变化。

`ui/tasks.py` 封装 `QThreadPool`。开库与导入共用一个串行队列，调用同步服务并用 Qt 信号转发进度，避免再嵌套一个线程池。列表和缩略图使用 3 个工作线程，分页优先，当前尺寸最多挂起 24 个缩略图请求。原图预览单独串行解码，避免与缩略图队列互相阻塞。主线程通过排队信号接收结果并创建 `QPixmap`。切库、排序、切换尺寸或预览图片后，根据请求版本丢弃过期结果。

网格按最近使用顺序淘汰内存中的缩略图，按每像素 4 字节估算，上限 128 MiB。磁盘保存 256 和 512 像素两档 PNG，按网格宽度与设备像素比选取。原图预览使用 `QGraphicsView`，独立读取并核对原图摘要，关闭后释放场景图片。关闭应用时请求取消导入、清除排队任务，通过定时器等待执行中的任务退出。

M1-03 使用标准库 `ThreadPoolExecutor`，最多同时运行两个批次，使导入服务可在无 Qt 环境下使用。每批先收集源路径，再逐项处理。`ImportProgress` 携带已处理数、扫描到的文件总数和单项结果。`submit` 的回调在工作线程执行，Qt 接入时须经信号转到主线程。打开库可能触发文件校验，也应放在工作线程。调用方设置 `threading.Event` 请求取消，已进入发布步骤的文件继续完成登记。

后续模型推理使用独立串行 worker（一个 GPU 模型实例、分批编码）。

SQLite 每线程独立连接，启用外键和 busy_timeout；写操作经统一协调器，事务保持短小。WAL 可在本地磁盘验证后启用，不把 WAL 数据库放在不可靠网络盘。日志不记录敏感路径和全文元数据（默认）。

M1-02 按库协调短事务。各进程先锁定只读打开的 `library.json`，再检查数据库旁文件，防止将其他 Iris 进程正在使用的回滚日志当作异常残留。Windows 使用字节锁，其他平台使用 `flock`。等待上限为 5 秒。当前线程每次新建连接，在写事务中复核库 UUID 和版本，关闭连接后释放文件锁。解码、计算哈希和复制原图期间不持有数据库事务锁。

M1-03 为同一个库的导入和恢复增加独立的互斥锁，避免重开库时误处理正在复制的文件，同时允许短事务读取库信息。Windows 锁定清单大小上限以外的一个字节，POSIX 使用库根目录的 `flock`。锁随文件描述符关闭释放。单文件导入最多等 5 秒，超时返回 `library_busy`。恢复尝试立即获取锁，若已有任务持锁则跳过本次恢复。需要两类锁时先获取导入锁，再短暂取得事务锁。

## 4. 健壮性

数据库与磁盘无法共享原子事务：导入使用 staging + 持久化操作记录；崩溃后按记录恢复。备份先暂停写入，通过 SQLite backup API 获取一致快照，复制核心文件并校验；恢复到新目录，不直接覆盖当前库。派生数据可清理重建。

AI 为可选依赖，在首次使用时延迟导入。检测 CPU/CUDA，失败时报告原因并允许用户选择 CPU 或关闭 AI；基础管理在未安装 PyTorch 时照常可用。

## 5. 测试策略

领域规则/路径/SQL 单元测试；临时素材库集成测试（导入、去重、软删除、迁移、崩溃恢复、备份）；Qt smoke 与交互测试；AI 使用 fake encoder 验证索引逻辑，再运行实际模型测试。Windows 目标设备额外做 1k/10k 素材压测、CPU/GPU 推理和干净环境安装测试。

## 6. 依赖与发布

M1-02 使用 Pillow 检查图片，GUI 和开发工具沿用可选依赖。V0.3 单独验证 Python、PyTorch、CUDA、模型兼容性并锁定版本。安装包优先 PyInstaller onedir（待测试），模型权重不与基础包捆绑。第三方许可和产品许可发布前审核。
