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

SQLite 迁移 `0 → 1` 在事务中创建 `library_metadata` 表并插入一行，`singleton` 为固定值 1 的整数主键，`library_id` 为与清单相同的 UUID 文本。`PRAGMA user_version` 与表结构在同一事务提交。双份标识用来识别误放入的其他库数据库。

创建时在内存中生成空数据库，以独占新建方式写入 `library.db`，最后写入 `library.json`。所有库内路径来自固定的相对目录和文件名。遇到异常时按逆序检查本次新建项的文件身份，只回收仍属于此次操作的文件和空目录。意外中断可能留下不完整目录，重试时拒绝覆盖。

打开时检查库内目录。自 M1-04 起允许缺少 `thumbnails/` 及其子目录，其余固定目录仍须存在。拒绝经过符号链接、目录联接的路径及存在硬链接的核心文件。获得库锁后发现 `-journal`、`-wal` 或 `-shm` 文件时保留现场并拒绝打开。连接前检查数据库头的读写版本，仅支持回滚日志模式，避免 SQLite 打开 WAL 库时创建旁文件。参见 [SQLite 文件头格式](https://www.sqlite.org/fileformat.html#file_format_version_numbers)。

### M1-02 数据库版本 2

新库按顺序执行 `0 → 1 → 2`。打开旧库时，先以只读连接核对清单、库身份、数据库版本、`quick_check` 和外键。确认是第 1 版后开启 `BEGIN IMMEDIATE` 并复核版本与身份，通过独立只读连接调用 SQLite 备份 API，将原库保存为 `backups/library-v1-<随机标识>.db`。建表、建索引和更新 `user_version` 在同一事务中完成。迁移出错时回滚并保留已有备份，未知版本拒绝写入。

| 表 | 已实现字段和约束 |
| --- | --- |
| `assets` | `id` 为 UUID 主键。`sha256` 为唯一的 64 位小写十六进制摘要，`relative_path` 唯一。其余字段为 `name`、`format`、`width`、`height`、`byte_size`、`created_at` 和 `imported_at`。`imported_at` 为空时，常规查询隐藏这条资产。 |
| `file_operations` | `id` 为操作 UUID，`kind` 当前为 `import`，`asset_id` 外键引用资产。记录 `staged_path`、`target_path`、`state`、`error` 和 `updated_at`。部分唯一索引限定每个资产最多一条待处理或已完成操作。 |

导入登记只保存文件名和元数据，源文件绝对路径不入库。目标位置为 `assets/<摘要前两位>/<摘要>.<规范后缀>`，暂存位置为 `staging/<操作 UUID>.part`。读取记录时重新推导并比对路径。检查和复用已完成素材时，原图须为库内独立普通文件，且实际内容与登记信息一致。

`prepare_import` 在写事务内查重。已有 `pending` 记录时返回 `in_progress`，已完成时返回 `duplicate`。新任务返回 `reserved` 并写入 `pending`。`complete_import` 在原图校验通过后同步写入 `imported_at` 和 `completed`。`fail_import` 将操作标为 `failed` 并记录短错误码，重试保留资产 ID 和失败日志，分配新操作 ID。相同的终态可重复确认，已失败的操作不能发布后续重试的结果。

## 2. 后续核心表与字段

| 表 | 主要字段及约束 | 版本 |
| --- | --- | --- |
| assets | 扩展 deleted_at、rating、note、author、source_url | 0.2 |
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

## 4. M1-03 导入与中断恢复

沿用数据库第 2 版的 `assets` 和 `file_operations`，无需迁移。每个文件独立完成以下步骤。

1. 读取与验证静态图像，计算原始文件 SHA-256，保留源图。
2. 在同一事务内查重并登记待处理操作。相同内容共享一个资产 ID，预登记成功后才分配文件复制工作。
3. 以独占新建方式打开该操作的 `.part` 文件。每次最多复制 1 MiB，校验复制过程中计算的摘要，刷新缓冲并执行 `fsync`。若最终文件已存在则直接核验它。
4. 重新读取暂存文件，核对大小和 SHA-256 后发布。Windows 在同卷内重命名，POSIX 先创建硬链接再移除暂存名。目标已被占用时不覆盖。
5. 复核最终图片内容和元数据，事务内写入 `imported_at` 和 `completed`。重试相同内容时复用已验证的原图。

取消、复制失败或源文件发生变化时，只清理身份仍与本次新建文件一致的暂存项。已登记的操作记为 `failed`，错误码分别为 `cancelled`、`copy_failed` 或 `source_changed`。发布开始后不再中断本项，已完成的素材保留。

本地库通过清单和数据库检查后，按日志检查 `pending` 导入。恢复不依赖源文件原路径，整库移动后仍可执行。

| 检查结果 | 处理 |
| --- | --- |
| 目标存在且校验通过 | 补做完成登记。若专属暂存文件也匹配，仅清理这份多余副本 |
| 目标不存在，暂存完整 | 发布原图并完成登记 |
| 两者均缺失 | 标为 `failed`，记录 `missing_payload`，可重新导入 |
| 仅有不匹配的暂存文件 | 记录 `staged_mismatch`，保留文件并允许重新导入 |
| 目标内容冲突 | 记录 `target_conflict`，保留目标和已有暂存文件，等待人工核查 |
| 发布或提交时发生未能确认结果的错误 | 返回 `recovery_pending`，保留待办以便下次恢复 |

恢复只处理日志指定的路径，不清扫未知暂存文件。数据库检查未通过时仍按第 1 节拒绝打开，文件操作恢复不处理 SQLite 旁文件。

## 5. M1-04 分页读取与缩略图

沿用数据库第 2 版，无需迁移。浏览只读取 `imported_at IS NOT NULL` 的记录。缩略图属于可重建数据，无单独的数据库记录。

- 缓存路径为 `thumbnails/<small 或 medium>/<摘要前两位>/<摘要>.png`。两档长边上限分别为 256 和 512 像素，保持宽高比，校正 EXIF 方向，保留透明通道。PNG 的 `Iris` 文本字段记录原图 SHA-256。
- 读取时检查原图路径、文件类型和大小。缓存缺失、损坏或标记不匹配时，重新校验原图摘要并解码。先在内存中编码，再核对库身份，以同目录独占临时文件写入并原子替换缓存。链接或目录重定向会被拒绝。磁盘空间不足时仍可显示本次生成的像素。
- 已命中的缩略图不会反复计算原图摘要。原图预览始终读取实际原图并校验摘要，拒绝用缓存填补缺失或损坏的原图。磁盘缓存暂未设置自动淘汰配额。

## 6. 删除与备份

软删除保留原图、标签、文件夹关联；恢复后重新出现。永久删除由用户确认，先持久化操作记录，处理引用和物理文件，记录可恢复状态；参考板中的已删除资产需明确占位或提示，不静默破坏布局。近似重复检测不得自动删除。

备份暂停写入，使用 SQLite backup API 而非直接复制运行中的数据库；复制 library.json 与全部核心原图，生成清单与哈希验证。缩略图/向量索引可选择不备份，恢复后重建。恢复至新空目录，验证版本、相对路径、哈希和数据库 integrity_check，再由用户切换。实际备份建议放在另一块磁盘，不依赖库内 backups/。
