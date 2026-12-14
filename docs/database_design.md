# 素材库与数据库设计（草案）

## 1. 目录结构

```text
Drawing.irislib/
  library.json          # UUID、名称、格式版本
  library.db            # SQLite 核心元数据
  assets/ab/<sha256>.<ext>  # 不可变原图，路径以库根目录为基准
  thumbnails/small/     # 可重建
  thumbnails/medium/
  indexes/              # 模型相关可重建索引
  staging/              # 未完成文件操作
  backups/              # 可选本地快照，不是唯一备份
```

模型权重独立应用级缓存；回收站以数据库软删除实现，原图保留至永久删除。目录内只保存相对路径；不从用户输入直接拼接路径，拒绝目录逃逸/符号链接风险。库根目录可移动；创建库时不覆盖非空未知目录。

### M1-01 已实现的库格式与迁移

`library.json` 使用 UTF-8 编码，大小上限为 64 KiB。`id` 为 UUID 字符串，`name` 为非空显示名称，`format_version` 为整数 `1`。解析时拒绝重复字段。目录位置由本次打开的路径决定，名称只用于显示，因此移动或重命名整个目录后仍可核对原库身份。

新库使用 SQLite 迁移 `0 → 1`。事务中创建 `library_metadata` 表并插入一行，`singleton` 为固定值 1 的整数主键，`library_id` 为与清单相同的 UUID 文本。`PRAGMA user_version` 与表结构在同一事务提交。双份标识用来识别误放入的其他库数据库。后续迁移沿用独立的数据库版本号。

创建时在内存中生成空数据库，以独占新建方式写入 `library.db`，最后写入 `library.json`。所有库内路径来自固定的相对目录和文件名。遇到异常时按逆序检查本次新建项的文件身份，只回收仍属于此次操作的文件和空目录。意外中断可能留下不完整目录，重试时拒绝覆盖。

打开时要求上述目录完整，包括 `assets/` 和各缓存目录。拒绝经过符号链接、目录联接的路径及存在硬链接的核心文件。版本 1 只读取已关闭的数据库，发现 `-journal`、`-wal` 或 `-shm` 文件时保留现场并拒绝打开。只读连接检查数据库版本、`quick_check`、身份表与 UUID，遇到未知版本直接返回错误。引入常驻写连接或 WAL 时需同步调整打开协议。

## 2. 后续核心表（按里程碑逐步实施）

| 表 | 主要字段及约束 | 版本 |
| --- | --- | --- |
| assets | id UUID PK, sha256 UNIQUE, relative_path UNIQUE, name, format, width, height, byte_size, created_at, imported_at, deleted_at, rating, note, author, source_url | 0.1/0.2 |
| file_operations | id PK, kind, asset_id, staged_path, target_path, state, error, updated_at | 0.1 |
| folders | id PK, parent_id FK nullable, name, sort_order | 0.2 |
| asset_folders | asset_id FK, folder_id FK, composite PK | 0.2 |
| tag_groups | id PK, name | 0.2 |
| tags | id PK, name, group_id FK nullable, color | 0.2 |
| asset_tags | asset_id FK, tag_id FK, source, composite PK | 0.2 |
| models | id PK, provider, checkpoint, revision, preprocessing_signature, dimension, dtype | 0.3 |
| embeddings | asset_id FK, model_id FK, vector BLOB, status, updated_at, error, composite PK | 0.3 |
| jobs | id PK, kind, state, payload_json, progress, attempt, error | 0.3 |
| colors | asset_id FK, rank, lab_l, lab_a, lab_b, hex, weight | 0.4 |
| smart_folders | id PK, name, rule_json, rule_version | 0.5 |
| boards | id PK, name, updated_at | 0.5 |
| board_items | id PK, board_id FK, asset_id FK, x, y, scale, rotation, z_order | 0.5 |

第一版向量采用 SQLite BLOB 按资产和模型保存（float32 little-endian，长度=4×维度），可读入 NumPy 内存矩阵；与早期 vectors.npy + asset_ids.npy 方案相比，便于原子更新和 ID 一致性。后期如需独立索引，使用可重建快照和版本号，而不是两个独立数组作为核心记录。该细化属于初始化建议，V0.3 前复核。

## 3. 关系与约束

```mermaid
erDiagram
  ASSETS ||--o{ ASSET_FOLDERS : belongs
  FOLDERS ||--o{ ASSET_FOLDERS : contains
  FOLDERS o|--o{ FOLDERS : parent
  ASSETS ||--o{ ASSET_TAGS : tagged
  TAGS ||--o{ ASSET_TAGS : labels
  TAG_GROUPS o|--o{ TAGS : groups
  ASSETS ||--o{ EMBEDDINGS : encodes
  MODELS ||--o{ EMBEDDINGS : provides
  ASSETS ||--o{ BOARD_ITEMS : referenced
  BOARDS ||--o{ BOARD_ITEMS : contains
```

评分 0–5；删除时间 NULL 表示正常。文件夹关系不导致原图重复或删除。防止文件夹形成循环，约束同级规范化名称唯一（根目录单独处理 NULL）。搜索排除软删除数据。索引按常用过滤列、关联表反向查询列设置；中文关键词初期使用安全的子串搜索，后期评估 FTS5/分词。所有时间采用 UTC ISO 8601，UI 本地化显示。schema 版本用 PRAGMA user_version 加上 library.json 的库格式版本；迁移前备份，失败回滚，未知新版本拒绝写入。

## 4. 导入一致性协议

1. 读取与验证图像，计算 SHA-256；源图不修改。复制至 staging 后再次确认哈希。
2. 查重，使用数据库 UNIQUE 防止并发重复；存在则按策略复用/跳过，软删除素材需提示恢复或跳过。
3. 在数据库写持久化操作记录（pending）和必要元数据；暂不让未完成资产显示。
4. 同卷原子重命名临时文件至目标路径（不可覆盖不同内容）；持久化检查完成。
5. 事务内登记资产为可见，标记操作 completed；生成缩略图并可选创建 AI 任务。
6. 启动时扫描未完成记录：根据 staged/final 文件、哈希与数据库状态恢复或隔离；无法自动确认的文件不擅自删除。

数据库和磁盘并非原子事务。通过操作日志、唯一约束和可重试步骤实现最终一致性。取消只在安全边界生效。

## 5. 删除与备份

软删除保留原图、标签、文件夹关联；恢复后重新出现。永久删除由用户确认，先持久化操作记录，处理引用和物理文件，记录可恢复状态；参考板中的已删除资产需明确占位或提示，不静默破坏布局。近似重复检测不得自动删除。

备份暂停写入，使用 SQLite backup API 而非直接复制运行中的数据库；复制 library.json 与全部核心原图，生成清单与哈希验证。缩略图/向量索引可选择不备份，恢复后重建。恢复至新空目录，验证版本、相对路径、哈希和数据库 integrity_check，再由用户切换。实际备份建议放在另一块磁盘，不依赖库内 backups/。
