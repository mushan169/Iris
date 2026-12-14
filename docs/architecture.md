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

依赖方向：UI → services → domain；具体仓储/模型由入口组装注入服务，domain 不反向依赖基础设施。AI 与 analysis 通过服务接口被调用，不直接修改 UI。入口 main.py 负责初始化日志、设置与依赖；当前仅 CLI/GUI 启动骨架。

## 2. 应用服务设计

- LibraryService 已实现 `create` 和 `open`。服务使用领域层的 `LibraryStore` 协议，默认由 `LocalLibraryStore` 负责目录、标识文件、SQLite 校验与旧库迁移。每次调用返回不可变的 `Library`。
- AssetService 通过 `AssetRepository` 协议调用 `SQLiteAssetRepository`。Pillow 解码和 SHA-256 计算在数据库事务外完成。登记时以一笔事务保存资产及待办日志，完成前复核原图，在另一笔事务中更新日志并发布资产。可按 UUID 或 SHA-256 查询已发布资产。

以下服务待实现。

- ImportService：submit(paths, folder_id)、进度、取消、重试、去重策略。
- AssetService 后续增加分页列表、元数据编辑、回收站和恢复。
- FolderService / TagService：组织关系管理、禁止循环层级。
- SearchService：普通过滤、语义检索、以图搜图；统一返回资产 ID 与可选分数。
- EmbeddingService：按模型版本进行编码、增量索引和重建；向量不与资产 CRUD 强耦合。
- BackupService：一致性备份、临时位置恢复、校验后切换。

## 3. Qt UI 与并发

采用 QListView + QAbstractListModel + QStyledItemDelegate；初期图标网格固定单元格，瀑布流后续评估。不为每张图片创建 QWidget；延迟读取，分批 fetchMore，缩略图缓存按容量淘汰。工作线程生成 QImage/字节，GUI 线程创建 QPixmap、更新模型。

导入与缩略图任务可由 QThreadPool 执行，设置并发上限；模型推理使用独立串行 worker（一个 GPU 模型实例、分批编码），防止线程间共享模型引发竞争。统一任务状态 queued/running/succeeded/failed/cancelled，取消在安全边界生效。启动时恢复待处理任务；关闭时停止提交、完成或取消任务，关闭连接并释放资源。

SQLite 每线程独立连接，启用外键和 busy_timeout；写操作经统一协调器，事务保持短小。WAL 可在本地磁盘验证后启用，不把 WAL 数据库放在不可靠网络盘。日志不记录敏感路径和全文元数据（默认）。

M1-02 按库协调短事务。各进程先锁定只读打开的 `library.json`，再检查数据库旁文件，防止将其他 Iris 进程正在使用的回滚日志当作异常残留。Windows 使用字节锁，其他平台使用 `flock`。等待上限为 5 秒。当前线程每次新建连接，在写事务中复核库 UUID 和版本，关闭连接后释放文件锁。解码、计算哈希和等待文件落盘期间均不持有锁。

## 4. 健壮性

数据库与磁盘无法共享原子事务：导入使用 staging + 持久化操作记录；崩溃后按记录恢复。备份先暂停写入，通过 SQLite backup API 获取一致快照，复制核心文件并校验；恢复到新目录，不直接覆盖当前库。派生数据可清理重建。

AI 为可选依赖，在首次使用时延迟导入。检测 CPU/CUDA，失败时报告原因并允许用户选择 CPU 或关闭 AI；基础管理在未安装 PyTorch 时照常可用。

## 5. 测试策略

领域规则/路径/SQL 单元测试；临时素材库集成测试（导入、去重、软删除、迁移、崩溃恢复、备份）；Qt smoke 与交互测试；AI 使用 fake encoder 验证索引逻辑，再运行实际模型测试。Windows 目标设备额外做 1k/10k 素材压测、CPU/GPU 推理和干净环境安装测试。

## 6. 依赖与发布

M1-02 使用 Pillow 检查图片，GUI 和开发工具沿用可选依赖。V0.3 单独验证 Python、PyTorch、CUDA、模型兼容性并锁定版本。安装包优先 PyInstaller onedir（待测试），模型权重不与基础包捆绑。第三方许可和产品许可发布前审核。
