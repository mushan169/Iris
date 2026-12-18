在 Conda `iris` 环境运行 `python -m pytest -q tests/integration -rs`。M1-01 使用 `tmp_path` 验证素材库创建、移动、格式与数据库检查、并发创建和写入失败回滚。Windows 链接测试需要临时目录允许创建 NTFS 联接和硬链接。禁止操作真实素材库。

M1-02 使用合成图片验证资产登记、并发查重、完成与失败状态、旧库迁移及回滚。测试在临时目录模拟最终文件落盘。格式和损坏图片用例见 [test_images.py](../unit/test_images.py)。

M1-03 在 [test_imports.py](test_imports.py) 中实际复制合成图片，验证递归导入、查重、后台进度、取消、写入失败与重试。[test_import_recovery.py](test_import_recovery.py) 覆盖暂存和发布后的中断、整库移动、并发开库、目标冲突和恢复幂等性。[test_library_safety.py](test_library_safety.py) 另检查重定向暂存目录和原图目录不会向库外写入。

M1-04 的 [test_browsing.py](test_browsing.py) 检查分页、原图校验、缓存重建、透明度和 EXIF 方向。[test_desktop.py](test_desktop.py) 在 Qt 离屏事件循环下验证桌面交互，未安装 PySide6 时跳过该模块。可单独运行 `python -X utf8 -m pytest -q tests/integration/test_desktop.py -W error`。通过 `$env:QT_SCALE_FACTOR='1.5'` 可在独立 PowerShell 会话中额外测试高 DPI。

M1-05 的 [test_m1_benchmark.py](test_m1_benchmark.py) 在安装 PySide6 时使用 8 张独立图片和 8 个对照文件，验证压测脚本的进程重启、整库移动、重复导入、报告和临时目录清理。日常测试只检查正确性，不设置耗时阈值。完整 1,000 张验收单独运行 `python -X utf8 -m scripts.benchmark_m1`，见[复现说明](../../scripts/README.md)。

M2-01 的 [test_folders.py](test_folders.py) 验证多级文件夹、同名冲突、循环、并发移动、批量归类回滚、整库移动和原图保护。[test_library_migration.py](test_library_migration.py) 覆盖第 1、2 版数据库备份升级到第 3 版和失败回滚。[test_desktop.py](test_desktop.py) 验证侧栏、对话框、筛选分页及切库。可运行 `python -X utf8 -m pytest -q -W error tests/integration/test_folders.py tests/integration/test_library_migration.py tests/integration/test_desktop.py`。

M2-02 的 [test_metadata.py](test_metadata.py) 验证评分、标签、字段差异、并发和事务回滚。迁移测试覆盖第 1 至 3 版升级。桌面测试覆盖单选、批量、保存重试和放弃确认。

M2-03 的 [test_search.py](test_search.py) 验证关键词范围、大小写、中文子串、特殊字符、过滤、标签去重与稳定分页。桌面测试还覆盖切库、筛选中编辑、取消条件与过期查询。

M2-04 的 [test_trash.py](test_trash.py) 验证软删除、批量恢复、原图校验、关联清理、批次中断和独立进程在删除文件前后退出时的恢复。迁移测试覆盖第 1 至 4 版升级到第 5 版。安全测试覆盖重定向目录。桌面测试覆盖回收站选区、确认与取消。

M3-02 的 [test_embeddings.py](test_embeddings.py) 使用测试编码器和临时库验证模型版本隔离、单次任务、可见性、并发、进程中断、写入回滚和回收站清理。[单元测试](../unit/test_embedding_types.py) 验证模型标识、浮点格式、生命周期和无 AI 运行时的导入。可执行 `python -X utf8 -m pytest -q -W error --tb=short tests/unit/test_embedding_types.py tests/integration/test_embeddings.py tests/integration/test_library_migration.py`。另在独立环境运行[双模型实测](../../experiments/clip_retrieval/README.md)。

M3-03 的 [test_semantic_search.py](test_semantic_search.py) 验证按需补齐、重试、库内外图片、组合过滤、候选损坏和参考图可见性。与[精确排序测试](../unit/test_ranking.py)一起执行 `python -X utf8 -m pytest -q -W error tests/unit/test_ranking.py tests/integration/test_semantic_search.py`。基础环境无需 NumPy 或权重。CPU 与 CUDA 离线验证见[检索验证脚本](../../experiments/clip_retrieval/README.md)。

M3-04 的 [会话测试](test_ai_session.py) 和 [桌面测试](test_ai_desktop.py) 覆盖预检、重试上限、设备异常、结果排序、过期请求、切库和关闭。运行 `python -X utf8 -m pytest -q -W error tests/integration/test_ai_session.py tests/integration/test_ai_desktop.py`。另用[离屏模型验证](../../experiments/clip_retrieval/verify_desktop.py)检查真实模型取消后继续与三种检索。

M3-05 的 [临时库评测测试](test_model_benchmark_integration.py) 用 12 张合成图与测试编码器核对标签对照、五种检索模式、参考图排除和计时。配套[单元测试](../unit/test_model_benchmark.py)核对 216 张图的摘要与标注、指标公式和记录复核。完整实测见[评测说明](../../experiments/model_benchmark/README.md)。

M4-01 的[色板服务测试](test_palette_service.py)覆盖颜色阈值、分页、透明图片、已校验原图、移动、回滚、删除恢复和语义候选过滤。[桌面测试](test_palette_desktop.py)覆盖选图、点击色块、选色器、取消、重试及切库。另在 [AI 桌面测试](test_ai_desktop.py)中复现批量提取时 AI 查询失败的恢复过程。[迁移测试](test_library_migration.py)覆盖第 1 至 6 版库的备份升级与回滚。运行 `python -X utf8 -m pytest -q -W error tests/unit/test_colors.py tests/integration/test_palette_service.py tests/integration/test_palette_desktop.py tests/integration/test_ai_desktop.py tests/integration/test_library_migration.py tests/integration/test_library_service.py`。

M4-02 的[指纹测试](../unit/test_phash.py)、[扫描测试](test_duplicate_service.py)与[桌面测试](test_duplicate_desktop.py)覆盖 DCT、缩放与压缩、距离阈值、结果截断、取消、重扫、预览失效、两份原图核验和确认后恢复。运行 `python -X utf8 -m pytest -q -W error tests/unit/test_phash.py tests/integration/test_duplicate_service.py tests/integration/test_duplicate_desktop.py tests/integration/test_library_migration.py tests/integration/test_library_service.py`。

M4-03 的[标签建议服务测试](test_tag_suggestions.py)使用二维模拟编码器和临时素材库，覆盖词表排序、模型隔离、未索引图片、确认校验、手动标签来源和事务回滚。[桌面测试](test_ai_desktop.py)覆盖单选、取消与迟到结果、确认、失败重试、CPU 切换和筛选刷新。无需下载模型。运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_ai_desktop.py tests/integration/test_ai_session.py tests/integration/test_tag_suggestions.py tests/integration/test_metadata.py`。

M5 的[规则服务](test_smart_folders.py)与[桌面测试](test_smart_desktop.py)覆盖动态筛选、分页、普通文件夹范围失效、色板任务并发和版次冲突。[参考板存储](test_boards.py)与[画布测试](test_board_desktop.py)验证多图拖动、布局重开、原图保护、回收站恢复和永久删除占位。迁移测试从第 1 至 8 版升级到第 9 版。可在 PowerShell 中设置 `$env:QT_SCALE_FACTOR='1.5'` 后运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_smart_folders.py tests/integration/test_smart_desktop.py tests/integration/test_boards.py tests/integration/test_board_desktop.py tests/integration/test_library_migration.py tests/integration/test_library_service.py tests/integration/test_trash.py`。

M6 的[备份服务](test_backup.py)覆盖并发写入、强制退出、旧版升级、取消、校验和新目录保护。[桌面流程](test_backup_desktop.py)验证后台执行和手动切库。[压测脚本用例](test_m6_benchmark.py)只使用小型临时库。测试命令及验收结果见[M6 报告](../../docs/benchmarks/m6.md)。

## R20 拖放归类

[服务测试](test_folder_imports.py)验证目录导入、重复图、目标 UUID、并发和中断恢复。[落点测试](test_drop_targets.py)覆盖拖动手势、标记校验、禁区、展开与滚动。[桌面测试](test_folder_drop_desktop.py)使用临时合成图，核对目标打开、交集筛选清空、选区保留和未归类重试。内部拖放测试替换操作系统拖动循环，保留真实的 Qt 事件处理与后台服务。

```powershell
$env:QT_SCALE_FACTOR = '1.5'
python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_folder_imports.py tests/integration/test_folder_drop_desktop.py tests/integration/test_drop_targets.py tests/integration/test_imports.py tests/integration/test_import_recovery.py tests/integration/test_folders.py tests/integration/test_desktop.py tests/integration/test_library_migration.py tests/integration/test_library_service.py tests/integration/test_backup.py tests/integration/test_m1_benchmark.py
```
