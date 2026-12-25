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

M6 修订包的[升级服务](test_desktop_upgrade.py)、[确认窗口](test_upgrade_dialog.py)和[自检入口](test_windows_smoke.py)覆盖旧库只读预检、取消、备份校验、版本复核和迁移完成后开库失败的提示。运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_upgrade_dialog.py tests/integration/test_startup_desktop.py tests/integration/test_backup_desktop.py tests/integration/test_desktop_upgrade.py tests/integration/test_windows_smoke.py tests/unit/test_package_windows.py`。

M7-01 的[输入校验](../unit/test_color_pair.py)和[双色查询](test_color_pair_service.py)覆盖比例互换、容差重叠、不重复分配、闭区间、无色板、透明图、回收站、总数、分页和单色回归。与搜索及智能文件夹联测的命令见[验证记录](../../docs/benchmarks/m7-01.md)。

M7-02 的[服务层](test_color_ranges.py)、[编辑器](test_color_ranges_dialog.py)、[桌面联调](test_multicolor_desktop.py)及 [AI 排名回归](test_ai_desktop.py)覆盖 2–5 色检索、分配冲突、条件校验、切库和分页。可从项目根目录运行 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_color_ranges.py tests/integration/test_color_ranges_dialog.py tests/integration/test_multicolor_desktop.py tests/integration/test_ai_desktop.py`。见[150% 缩放和独立枚举记录](../../docs/benchmarks/m7-02.md)。

M7-03 的[局部提色](test_region_palette.py)和[主窗口框选](test_preview_region.py)可用 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_region_palette.py tests/integration/test_preview_region.py` 复测。覆盖原图转正后逐像素对照、透明度与完整性、拖框与调整、迟到结果及错误后重试。见[验收记录和截图](../../docs/benchmarks/m7-03.md)。

M7-04 的[局部搜图服务](test_region_search.py)与[桌面交互](test_preview_region.py)可用 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_region_search.py tests/integration/test_preview_region.py` 复测。使用测试编码器或模拟会话，覆盖来源排除、整图筛选、取消、切换、缺少模型、空索引、失败重试和保留原排名。另见[真实模型对照和缩放专项](../../docs/benchmarks/m7-04.md)。

M7-05 的[保存与恢复](test_board_regions.py)、[局部图块](test_board_region_canvas.py)和[桌面联调](test_board_region_desktop.py)可用 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_board_regions.py tests/integration/test_board_region_canvas.py tests/integration/test_board_region_desktop.py` 复测。覆盖原图转正、同图多框、缩略图隔离、变形重开、筛选外回看、移库、删除占位、解码期间关窗与切库。另见[升级、备份及缩放验收](../../docs/benchmarks/m7-05.md)。

M7-06 的[明度算法](../unit/test_lightness.py)和[图像服务](test_lightness_service.py)可用 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/unit/test_lightness.py tests/integration/test_lightness_service.py` 复测。覆盖分界点、透明度、镜像与小尺寸、EXIF 转正、已保存的局部图块、原图损坏、回收站、取消和文件内容不变。另见[逐像素对照](../../docs/benchmarks/m7-06.md)。

M7-07 的[大图](test_preview_lightness.py)和[参考板](test_board_lightness.py)可用 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_preview_lightness.py tests/integration/test_board_lightness.py` 复测。核对实际渲染、局部图块变形、模式与构图线、窗口透明度、缩放平移、窄窗、关闭等待与迟到结果。另见[截图与高 DPI 复测](../../docs/benchmarks/m7-07.md)。

M7-08 在[桌面联调](test_board_region_desktop.py)中覆盖选中其他结果后放入原选区、空结果追加到已有板、清除查询及切库。复测命令为 `python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_board_region_desktop.py tests/integration/test_preview_region.py`。真实模型和无模型环境另见[联合验收](../../docs/benchmarks/m7-08.md)。

## R20 拖放归类与图片操作

[重复选择](test_import_decisions.py)覆盖保留两者、回收站恢复、并发变更和副本恢复。[参考板](test_board_desktop.py)覆盖紧凑画布、右键、全屏和工具区切换。[服务测试](test_folder_imports.py)验证目录导入、重复图、目标 UUID、并发和中断恢复。[落点测试](test_drop_targets.py)覆盖拖动手势、标记校验、禁区、展开与滚动。[桌面测试](test_folder_drop_desktop.py)使用临时合成图，核对目标打开、交集筛选清空、选区保留和未归类重试。内部拖放测试替换操作系统拖动循环，保留真实的 Qt 事件处理与后台服务。

```powershell
$env:QT_SCALE_FACTOR = '1.5'
python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_folder_imports.py tests/integration/test_folder_drop_desktop.py tests/integration/test_drop_targets.py tests/integration/test_imports.py tests/integration/test_import_recovery.py tests/integration/test_folders.py tests/integration/test_desktop.py tests/integration/test_library_migration.py tests/integration/test_library_service.py tests/integration/test_backup.py tests/integration/test_m1_benchmark.py tests/integration/test_import_decisions.py tests/integration/test_board_desktop.py tests/integration/test_trash.py
```

## R21 右侧素材详情

[归属查询](test_memberships.py)覆盖同名路径、直接归属和层级变化。[出处读取](test_provenance.py)核对 PNG、JPEG、WebP 字段，以及损坏包、路径、过长信息和原图校验。[桌面交互](test_details_desktop.py)在临时库里验证编辑、回滚、复制、过滤、快速切换、迟到结果和布局。下列命令还会回归网格、色板、归类与搜索。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_SCALE_FACTOR = '1.5'
python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_details_desktop.py tests/integration/test_memberships.py tests/integration/test_provenance.py tests/integration/test_desktop.py tests/integration/test_palette_desktop.py tests/integration/test_folder_drop_desktop.py tests/integration/test_smart_desktop.py tests/integration/test_ai_desktop.py
```

## R01 自动开库与 R16 参考板

[桌面启动](test_startup_desktop.py)将设置和素材库都放在临时目录中，含单独进程启动、切换、离线重连、库身份检查和设置写入失败。[参考板窗口](test_board_desktop.py)使用真实 Qt 视口和合成拖放事件，覆盖网格持续添加、本地文件、同图恢复、批次取消、非法载荷、容量及切库保护。[手柄测试](test_board_transforms.py)使用非对称图案核对镜像像素，检查拖动锚点、角度吸附、拉伸边界和重开结果。[旧库迁移](test_library_migration.py)、[备份恢复](test_backup.py)和[布局仓储](test_boards.py)验证旧版缺省值与有符号拉伸的往返。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_SCALE_FACTOR = '1.5'
python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_board_desktop.py tests/integration/test_board_transforms.py tests/integration/test_startup_desktop.py tests/integration/test_duplicate_desktop.py tests/integration/test_folder_drop_desktop.py tests/integration/test_drop_targets.py tests/integration/test_desktop.py
```

## 主窗口看图与参考板窗口

[大图与详情](test_details_desktop.py)覆盖双击、切图、返回选区、窄窗、编辑与迟到结果。[小地图](test_preview_map.py)覆盖缩放、拖动与清理。[窗口控件](test_board_chrome.py)、[视口位置](test_board_resize.py)和[参考板集成](test_board_desktop.py)覆盖顶边悬停、置顶、主窗口隐藏与最小化、尺寸调整、延迟加载、浏览导入、取消与重开。独立窗口测试同时核对 `transientParent()`，防止 Windows 隐藏所属窗口时 Qt 的 `isVisible()` 仍返回真。原生跨屏拖动和系统边缘调整需在实机另行复验。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:QT_SCALE_FACTOR='1.5'
python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_desktop.py tests/integration/test_folder_drop_desktop.py tests/integration/test_details_desktop.py tests/integration/test_board_desktop.py tests/integration/test_board_chrome.py tests/integration/test_board_resize.py tests/integration/test_board_transforms.py tests/integration/test_preview_map.py tests/integration/test_ai_desktop.py tests/integration/test_duplicate_desktop.py
```

## 个人调色盘

[管理窗操作](test_palette_manager_desktop.py)和[色块菜单](test_palette_grid_menu.py)用 Qt 鼠标和键盘事件复现组内有盘、空组、未分组、右键非当前对象、F2 改名与 Delete 确认。覆盖从左侧和右侧拖盘、Esc 取消、目标冲突、刷新和选中保护。用抓取的菜单和下拉框像素验证四角透明。新版移动及圆角专项可单独运行。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
foreach ($scale in '1.5', '2.25') {
    $env:QT_SCALE_FACTOR = $scale
    python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_palette_manager_desktop.py tests/integration/test_palette_grid_menu.py tests/integration/test_saved_palette_desktop.py tests/integration/test_multicolor_desktop.py tests/integration/test_palette_desktop.py
}
```

[详情栏](test_details_desktop.py)与[主色收藏](test_saved_palette_desktop.py)覆盖等大的主色点击区域、悬停文字、右键复制、筛选、展开后多选和收起防误存。使用 Qt 鼠标事件验证来源文字、展开箭头和链环分别命中对应控件。拦截剪贴板与 `QDesktopServices.openUrl`，核对长网址、切图、候选未采纳、非网页来源、含凭据的地址和默认浏览器打开失败。

[管理服务](test_palette_management.py)覆盖空组、同名组重建、冲突回滚、排序与移除撤销、来源删除、并发和恢复。[管理窗](test_palette_manager_desktop.py)从左栏入口验证目标与浏览分离、建盘草稿、窄窗长名称、拖动、来源、关闭等待、文件取消与覆盖。选色器和保存对话框在测试中返回指定值，复制由测试拦截。[ACO](test_aco.py)独立解析两个区段，校验 Unicode、色序、文件边界、目录限制、写入失败和覆盖确认期间的文件变化。实际导入与回导见[实机记录](../../docs/benchmarks/r22.md)。

[服务测试](test_saved_palettes.py)检查跨图追加、精确去重、并发、回滚、撤销冲突、提色重建、备份与删除来源。[桌面测试](test_saved_palette_desktop.py)使用临时库、合成图和临时设置，覆盖多选、快速建盘、搜索目标、重启、窄窗、提取失败重试、关闭与切库时等待已提交的写入。迁移另见[旧库](test_library_migration.py)及[备份恢复](test_backup.py)测试。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_SCALE_FACTOR = '1'
python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_saved_palettes.py tests/integration/test_palette_management.py tests/integration/test_aco.py tests/integration/test_library_migration.py tests/integration/test_library_service.py tests/integration/test_backup.py
foreach ($scale in '1', '1.5', '2.25') {
    $env:QT_SCALE_FACTOR = $scale
    python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_palette_manager_desktop.py tests/integration/test_saved_palette_desktop.py tests/integration/test_details_desktop.py tests/integration/test_palette_desktop.py tests/integration/test_sidebar_appearance.py
}
```

## 动态缩略图与侧栏

[网格测试](test_gallery.py)覆盖不同宽高比、极端长图、末行留白、EXIF 转正、视口内的缩略图请求、选择和调整窗口时的定位。[侧栏测试](test_sidebar_appearance.py)在真实 Qt 控件中核对两列高亮、滚动、计数与展开。桌面基准按实际可见范围逐屏遍历。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:QT_SCALE_FACTOR='1.5'
python -X utf8 -m pytest -q -rs --tb=short -W error tests/integration/test_desktop.py tests/integration/test_details_desktop.py tests/integration/test_folder_drop_desktop.py tests/integration/test_drop_targets.py tests/integration/test_m1_benchmark.py tests/integration/test_gallery.py tests/integration/test_sidebar_appearance.py tests/integration/test_smart_desktop.py tests/integration/test_ai_desktop.py
python -X utf8 -m scripts.benchmark_m1 --count 104
```

## M9 资源导航与创作资源管理

[画师服务](test_artists.py)与[桌面交互](test_artists_desktop.py)覆盖跨库隔离、手动关联、预览、回收站、确认和写入冲突。[绘画工具](test_resource_tools.py)覆盖主题入口、收藏、草稿、画布和退出等待。使用独立临时用户目录或内存配置，模拟浏览器，见[联合复测命令](../../docs/benchmarks/m9-05-06.md)。
