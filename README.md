# Iris · 智能视觉资产管理系统

面向绘画学习者、插画师和视觉创作者的本地优先桌面素材管理工具。

**当前源码 `1.0.0rc2.dev0` · 素材详情、图片整理与参考板。** 横图和竖图按比例[自动排版](docs/folder_drops.md#按图片比例浏览)。单击网格图片即可[查看出处、配色和全部归属](#在右栏查看素材详情)，双击在主窗口看大图。拖动移动，Ctrl 拖动追加归类。支持右键菜单、同图比对和直接恢复。启动时自动重开上次使用的库。参考板可直接拖入图片，单选后能缩放、拉伸、翻转和旋转。见[操作说明与截图](docs/folder_drops.md)。

**兼容性提醒**　首次打开旧库会升级至数据库第 12 版。RC1 和第 11 版及更早的程序无法再打开升级后的库。建议先使用原版本完成整库备份，再用开发版将备份恢复到独立目录试用。下方 RC1 候选包继续单独验收。

**M6 · 本地候选版 `1.0.0rc1`** 支持备份整个素材库、单独校验和恢复到新目录。Windows x64 基础包用于离线试用，未签名、未对外发布。参阅[使用手册](docs/guide.md)、[测试报告](docs/benchmarks/m6.md)、[第三方清单](docs/third_party.md)和[版本记录](CHANGELOG.md)。

**M2-04 已支持回收站、批量恢复和确认后永久删除。** 桌面端支持建库、批量导入、查重、多重归类、批量编辑、关键词搜索、组合筛选、缩略图网格和原图预览。

**M3-04 已接入桌面 AI 搜图。** 支持本地增量索引、中英文语义搜索和以图搜图。CLIP 和 Chinese-CLIP 已分别在本机 CPU 和 GPU 上验证。日常管理和关键词搜索无需安装 PyTorch 或下载模型。

**M4-01 已支持色板与颜色检索。** 选图查看最多五种主色和占比，点击色块筛选相近配色。基础桌面环境即可使用，也可以和 AI 搜图组合。查看[色板截图](docs/benchmarks/m4-01.png)和[联合查询截图](docs/benchmarks/m4-01-search.png)。

**M4-02 已支持近似图片查重。** 在全库中找出可能经过缩放或压缩的近似图片，逐对查看后决定是否移入回收站。查看[对比截图](docs/benchmarks/m4-02.png)。

**M4-03 已支持 AI 标签建议。** 单选图片即可请求本地建议，无需先给整库建索引。只添加你选中并确认的标签。查看[确认窗口](docs/benchmarks/m4-03.png)。

**M5 已支持智能文件夹和绘画参考板。** 保存常用筛选，按最新素材动态匹配。在独立画布中摆放参考图、调整大小和层级，保存后随库重开。两项功能均可使用基础桌面环境。查看[智能文件夹](docs/benchmarks/m5-01.png)与[参考板](docs/benchmarks/m5-02.png)。

- 产品核心：素材导入、组织、预览与检索。
- AI 增强：自然语言搜图、以图搜图、相似图推荐；基础功能不依赖 AI。
- 长期特色：色彩、构图、姿态分析与绘画参考板。
- 目标环境：Windows 11（其他 Windows 版本后续验证），Python 3.12，PySide6；GPU 为可选增强，目标测试设备 RTX 5070 Ti Laptop / 12 GB。
- Iris 为暂定开发代号，名称及发布许可尚未核查或确定。

## 从这里开始

| 文档 | 用途 |
| --- | --- |
| [项目总体方案](docs/project_plan.md) | 产品方向、完整功能路线与开发流程 |
| [需求说明书](docs/requirements.md) | 功能边界、优先级和验收 |
| [技术架构](docs/architecture.md) | 分层、依赖、后台任务与性能 |
| [数据库与素材库](docs/database_design.md) | 文件结构、数据模型、一致性和迁移 |
| [智能检索](docs/ai_design.md) | CLIP 接入、向量检索与评测 |
| [界面设计](docs/ui_design.md) | 主界面、交互和组件规划 |
| [迭代路线](docs/roadmap.md) | 16 周参考路线、里程碑和任务 |
| [开发日志](docs/development_log.md) | 已完成、未验证、下一步 |
| [M1 验收报告](docs/benchmarks/m1-05.md) | 千张导入、网格遍历、进程重启和整库移动的实测结果 |
| [M3 检索评测](docs/benchmarks/m3-05.md) | 216 张合成插画的中英文查询、以图搜图、标签对照、延迟与资源占用 |
| [M6 万张压测](docs/benchmarks/m6-02.md) | 导入、重开、分页、关键词检索和原图核验 |
| [Windows 候选包](docs/benchmarks/m6-windows.md) | 安装、构建、离线验收和已知限制 |
| [决策记录](docs/decisions/0001-baseline.md) | 当前架构选择及权衡 |
| [AGENTS.md](AGENTS.md) | Codex / AI 编程协作约束 |
| [软著准备](docs/copyright/README.md) | 证据留存和材料规划 |

## 备份与恢复

左上角点库名 →「备份当前素材库…」，建议另选一块磁盘上的空目录。备份包含回收站的原图、元数据和数据库中的向量。完成后可点「校验备份」。首页也能从「素材库」→「校验或恢复备份…」选择含 `backup.json` 的备份。恢复到独立新目录，核对完成后再点「打开恢复的素材库」。详见[操作截图与故障处理](docs/guide.md)。

使用 Python 服务时，`BackupService.create`、`verify`、`restore` 可接收 `cancel` 事件和 `on_progress` 回调。示例仅操作临时目录。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from iris.services import BackupService, LibraryService

with TemporaryDirectory() as work:
    root = Path(work)
    library = LibraryService().create(root / "绘画参考")
    service = BackupService()
    backup = service.create(library, root / "备份")
    assert service.verify(backup.root) == backup
    result = service.restore(backup.root, root / "恢复的库")
    assert LibraryService().open(result.root).id == library.id
```

## Windows 开发环境（Conda + PowerShell）

首次获取项目时，在准备存放代码的目录中克隆 [Iris 仓库](https://github.com/mushan169/Iris)。已有本地仓库可直接进入项目根目录。

```powershell
git clone https://github.com/mushan169/Iris.git
Set-Location Iris
```

安装 Miniconda 或 Anaconda 后，打开支持 Conda 的 PowerShell，在 Iris 根目录执行一次以下命令。如果已有本项目的 `iris` 环境，跳过第一条。

```powershell
conda env create -f environment.yml
conda run -n iris python -m pip install -e ".[gui,dev]"
```

Conda 根据 [environment.yml](environment.yml) 安装 Python 3.12 和 pip。pip 按 [pyproject.toml](pyproject.toml) 中的声明安装项目及依赖。从 M1-01 更新时，重新运行上面的 pip 命令即可安装 Pillow。只运行无 Qt 的测试时，可将安装命令中的 `.[gui,dev]` 换成 `.[dev]`。

日常开发时，在新终端激活环境后即可运行测试或启动应用。

```powershell
conda activate iris
python -m iris --version
python -m pytest -q
python -m iris
```

若终端未启用 Conda 激活功能，可直接运行 `conda run -n iris python -m pytest -q` 或 `conda run -n iris python -m iris`。IDE 请选择 Conda 环境 `iris` 的解释器，避免继续使用旧的 `.venv`。

可选的模型验证使用独立环境。普通建库、导入和浏览不触发编码。

## 启动 AI 桌面版

本机已经在独立环境安装了 Iris、PySide6 和模型运行库。在项目根目录执行以下命令。

```powershell
.\local_data\m3-01\Scripts\python.exe -m iris
```

在新机器上，先按[离线环境说明](experiments/clip_retrieval/README.md)安装依赖并准备已获授权的固定快照。程序只使用当前工作目录的 `models/`，不会自动下载模型。普通 Conda 环境缺少运行库时，仍可使用关键词和筛选。

1. 打开素材库，点击搜索栏右侧的「AI 搜图」。默认选择 Chinese-CLIP，设备为自动，优先尝试可用的 CUDA。展开面板时先检查文件、运行环境和当前模型的索引覆盖。
2. 点击「更新索引」补齐全库待处理素材。首次使用会校验权重并加载模型。可点击「取消」，当前图片处理结束后停止，再次更新会保留已完成的结果。导入新图后按需再次更新。不同模型分别建索引，同一模型可切换 CPU 和 CUDA。
3. 在第二行输入画面描述，例如「落日下的帆船」，按 Enter 或点击「语义搜索」。也可以选中一张图点击「查找相似」，或点「库外图片」选择参考文件。库内查找默认排除自身，库外图片不会导入，允许找到库内相同副本。
4. 可选前 20、50 或 100 张。上方关键词、标签、评分、方向、格式、颜色和左侧文件夹会先缩小范围。网格按相似度从高到低显示，数值为点积，不能当作概率。点击「清除 AI」保留普通筛选，收起面板会卸载模型。
5. 失败时排查原图、模型和设备。点「重试」仅处理失败或已取消的任务，每张图每个模型累计最多启动三次。显存不足或 CUDA 不可用时点「切换 CPU」，再选择重试失败项、继续更新或重新查询。普通搜索始终可单独使用。

## 为一张图片添加 AI 建议的标签

1. 启动 AI 桌面版，在回收站以外单选一张素材，展开「AI 搜图」，点击「标签建议」。有当前模型的索引时直接复用，没有时临时编码这张图。计算过程中可以取消。
2. 对照预览和文件名，逐个点击要添加的标签。再次点击可取消选择。最多显示 8 个新标签，默认全部未选。数字表示图文相似度，分数高也可能判断错误。
3. 点击「添加 N 个标签」确认。原有标签、评分和备注均保留。未确认前按 Esc 或点击「取消」即可放弃。保存失败时可在原窗口重试，之后也可用 `Ctrl+E` 手动编辑。

## 桌面端快速上手

1. 激活 Conda 环境 `iris` 后运行 `python -m iris`。选择「新建素材库」并指定一个空文件夹，或点击「打开素材库」选择含有 `library.json` 的 Iris 库根目录。首次成功打开后，下次启动自动重开。可通过左上角的库名切换。库已移动时请手动打开新目录。
2. 点击「导入图片」多选图片，点击「导入文件夹」递归扫描，或拖入本地文件和文件夹。Iris 在库内保存副本。底栏显示进度、重复和失败数，点击「详情」查看失败项。取消后已完成的图片会保留。
3. 在网格中单击选图，按住 Ctrl 或 Shift 可多选。右上角按导入时间、文件名或文件大小排序。拖动右下角滑块调整缩略图大小。[网格](docs/benchmarks/r04-gallery.png)会按图片宽高比和窗口宽度重新分行，尽量保留当前浏览位置。缩略图按需生成，缓存丢失时会从原图重建。
4. 双击图片或按空格、Enter 在[主窗口查看原图](docs/folder_drops.md#在主窗口查看原图)。滚轮缩放，拖动平移。点「1:1」按实际像素查看，点「适应窗口」查看全图。左右方向键切换图片，Esc 返回网格并选中最后查看的图片。
5. 在左栏「虚拟文件夹」旁点击「＋」新建顶层文件夹。右键点击文件夹，或选中后点击「⋯」，可以新建子文件夹、重命名、移动或删除。移动时选择「顶层」可将子文件夹移到最外层。
6. 在网格选图，拖到左栏普通文件夹可移动归类。按住 Ctrl 拖动或点「添加到文件夹…」可保留原有归类。右键图片可搜索常用操作，包含重命名、复制文件与创建独立副本。文件夹只计直接归入的图片。外部拖到文件夹行或当前普通文件夹网格，完成后打开目标并清除临时筛选。使用导入按钮或拖到「全部素材」时仍回到全库。
7. 「从当前文件夹移出」只解除选中图片与该文件夹的关联。删除文件夹需确认，原图及其他归类会保留。有子文件夹时，请先移走或删除子文件夹。
8. 选图后按 `Ctrl+E`，或点击左下角「编辑素材信息」或「批量编辑信息」。右侧可点选 1–5 星，清空评分即为未评分。作者、来源支持单行文本，备注支持多行。来源可以填网址或出处，Iris 不会访问该地址。
9. 新标签用中英文逗号分隔，按 Enter 加入或随表单一起保存。带勾的标签表示全部选中素材都有，带加号的表示都没有。显示 `1/2` 表示两张中有一张带此标签。连续点击部分已有的标签可依次切换为全部添加、全部移除、保留原状。
10. 多选时内容不同的字段留空会保留各自原值，点「清空」才统一清除。`Ctrl+S` 保存整批修改，`Esc` 取消。有未保存的修改时会询问是否放弃。保存失败可直接在面板重试。
11. 按 `Ctrl+F` 搜索，在左侧下拉框选择全部字段、文件名、标签、作者、备注或来源。例如输入「光影」能找到「光影练习」。输入停顿后自动搜索，按 Enter 可立即查询。整段文字按连续子串匹配，`%` 和 `_` 按普通字符处理。
12. 右侧可选择完整标签、评分、横图或竖图等方向、图片格式。所选条件需同时满足。左栏文件夹限定直接归类的范围，文件夹计数保持不变，底栏显示匹配数。右上角可选「评分最高」，滚动到底部加载下一页。
13. 点击「清除」或在搜索栏按 Esc 重置搜索和属性筛选，保留当前文件夹及排序。需要跨文件夹搜索时点击「全部素材」。导入完成或切换素材库后重置搜索范围。
14. 在普通文件夹网格按 `Delete` 仅移出当前文件夹。选「移至回收站」并确认，才会在全库隐藏这条素材。全部素材、智能文件夹中的 `Delete` 仍会移至回收站。
15. 点左栏「回收站」可单独搜索、筛选和预览。进出回收站会清除筛选。选图点「恢复素材」，校验通过后会保留原来的信息、标签和仍存在的归类。再次导入同图可在[重复添加提示](docs/benchmarks/r20-duplicate.png)中恢复，或选择「保留两者」创建独立副本。
16. **「永久删除…」不可撤销。** 仅在回收站内可用。核对数量和文件名后单独确认，默认取消。将删除库内原图及其信息，原始导入来源和已有备份不受影响。若中断，请重新打开素材库核对结果。仍有库内原图的条目保留在回收站，需再次确认才能永久删除。

常用快捷键包括 `Ctrl+N` 新建、`Ctrl+O` 打开、`Ctrl+I` 导入图片、`F5` 刷新列表。网格中按 `Esc` 可清除选择。若原图缺失或损坏，请先保留原库，核查原图后刷新。缩略图不能替代原图。

## 在右栏查看素材详情

双击后，[大图](docs/benchmarks/r04-inline.png)会占据网格区域。右栏随切图更新，可直接编辑。放大到看不全时，可拖动右下角小地图里的白框定位。窗口宽度小于 1040 个逻辑像素时，大图模式暂时收起左栏为详情留出空间。点大图右上角的详情按钮可收起右栏，重新显示文件夹。

单击一张图，右栏随选区更新。窗口较窄时默认收起，点右下角「素材详情」可随时切换。多选后点「批量编辑」，取消选择可查看当前范围和数量。回收站沿用恢复和永久删除操作。

![在右栏查看暮色灯塔的五种主色、出处及两处归类](docs/benchmarks/r21-details.png)

- **配色**　色条宽度表示主色占比。点色条按该颜色筛选，点下方的 HEX 色值复制。首次查看在本机提取，使用与顶部「色板」相同的缓存。要按颜色查找全库，请先[补齐色板](#用色板找参考图)。
- **来源**　已保存的出处优先显示。长网址点「展开」，「复制」会复制全文。如果图片自带[出处候选](docs/benchmarks/r21-source.png)，点「采用」将它放入编辑框。核对后按 `Ctrl+S` 写入库内记录，按 `Esc` 可取消。没有出处时点「补充来源」。Iris 不访问网址，也不改写图片。
- **归类**　每个直接所属的文件夹单独列出。点「光影 / 落日」等路径会清除临时筛选、退出相似度结果并打开对应文件夹。没有直接归属时显示「未分类」。
- **信息**　向下滚动查看评分、尺寸、大小、格式和本地导入时间。点「编辑」或按 `Ctrl+E` 修改信息。原图缺失时，库内已保存的信息仍可查看。

出处候选仅取自明确标注的字段，包括 PNG 头部的 `Source`、`URL`、`Source URL`，以及 PNG、JPEG、WebP 的 XMP `dc:source` 和 `photoshop:Source`。未识别的字段、BMP、路径或无效数据均不会自动填入来源。网页采集不在本次范围内。

## 用色板找参考图

1. 打开素材库，点击搜索栏右侧的「色板」。单选一张图会在后台提取或读取它的主色。色块按可见占比从高到低排列，悬停可查看十六进制色值和更精细的百分比。
2. 第一次按颜色查找全库图片时，先点「提取色板」。右侧显示已处理数和全库可见总数。仅已提取且有可见主色的图片参与颜色检索。导入新图或修复失败的原图后，再点一次即可补齐。底栏可查看进度、取消和失败详情，取消会等待当前图片完成。
3. 点击素材的某个色块，或点「选择颜色」在取色器中选择颜色、填写 HTML 色值（如 `#D67E6A`）。容差默认 15，范围 0–100。设为 0 时只匹配色板中相同的色值，调大可包含更远的 Lab 颜色。任一主色命中即可。
4. 可以叠加关键词、文件夹、标签、评分及 AI 搜图。点色值旁的「×」或收起「色板」仅解除颜色筛选。点搜索栏「清除」会重置全部普通筛选。回收站不显示色板，恢复后已有色板可复用。

主色按不透明度加权，全透明图片记为已处理且没有主色。高色数图片使用抽样估计，细小色点可能没有进入色板。按解码后的 sRGB 数值计算，暂未单独转换嵌入式 ICC 配置。屏幕上的整数占比会因舍入略有误差。

## 查找近似重复图片

1. 在回收站以外的视图点击顶栏「查重」，选择最大指纹差异，点击「扫描全库」。扫描范围包括所有已导入且未移入回收站的素材，不受当前筛选影响，无需 AI 环境。
2. 首次扫描生成本地指纹。取消后可再次扫描，已完成的指纹会保留。原图损坏时查看「失败详情」，修复后重新扫描。最大差异默认 6 位，可选 0–16 位。即使差异为 0，两张图片也可能不同。
3. 窗口显示候选总数，按差异从小到大最多展示 200 对。暂不支持翻到第 201 对，素材和条件不变时重扫会返回相同结果。用「上一对」「下一对」或左右方向键切换。滚轮缩放，拖动平移。对比图长边上限 1,440 像素，细节有疑问时可回到主界面查看原图。
4. 保留两张可直接跳到下一对。只有点击指定图片下的「移入回收站…」并再次确认，才会移动那一张。涉及它的其他候选会从当前列表移除。可从回收站恢复，查重窗口没有永久删除操作。

## 用智能文件夹保存常用筛选

1. 在全部素材或某个普通文件夹里设置筛选。例如，选择「海岸线」文件夹、标签「剪影」、评分「4 星」。
2. 点击左栏「智能文件夹」旁的「＋」。在[规则窗口](docs/benchmarks/m5-01-rule.png)填写名称，核对范围和条件，点「保存并打开」。至少选一个普通文件夹或设置一项筛选。普通文件夹只包含直接归入的素材。
3. 从左栏下拉菜单切换规则。打开时按当前库里的素材重新匹配，编辑标签、评分或移动到回收站后会刷新。其他窗口的改动可按 `F5` 读取。主色只匹配已提取色板的图片。打开规则会退出 AI 搜图，排序和 AI 排名不写入规则。
4. 临时调整顶部筛选后，名称旁出现 `*`。重新打开可恢复原条件，点击「＋」可另存为新规则。在菜单的「编辑或删除…」中可修改或删除已有规则。删除规则保留素材及原有归类。若原范围已被删除，请重新选择范围，同名新文件夹不会自动接替。

## 用参考板摆放绘画素材

1. 直接点左栏「参考板」，打开最近保存的板或[空白画布](docs/benchmarks/r16-hover.png)。空板中央的「浏览…」可以选择本地图片导入当前库。如果事先选了图片，会用这些图片新建一块板。参考板和素材网格可同时操作。最小化主窗口后，参考板仍可独立使用。需要让它显示在绘画软件上方时，按 `Ctrl+T` 置顶。
2. 从网格拖一张或多张图到画布，归类保持不变。也可从资源管理器拖入本地图片，Iris 会先复制导入当前库，同图可选择复用、恢复或保留两者。详见[拖入说明](docs/folder_drops.md#参考板)。
3. [单选一张图](docs/benchmarks/r16-transform.png)，拖四角等比缩放，拖边中点调整宽度或高度，拖圆形手柄自由旋转，按住 Shift 以 15° 为步长旋转。右键可翻转、重置变形、调整层级或移出。按住 Ctrl 点击多选，Ctrl 加滚轮缩放所选。画布内按 Delete 只移出图块。
4. 鼠标移到窗口顶边显示菜单、透明度、置顶和窗口按钮，移开后自动收起。拖动空白平移，滚轮缩放视图。调整窗口大小时，画布左上角和图片比例固定。若有图片超出窗口，按 `F` 适应全板。按 `Tab` 切换面板，`F11` 全屏，`Ctrl+T` 置顶。按 `Ctrl+S` 保存名称、位置、缩放、拉伸、翻转、旋转和层级。
5. 素材移入回收站后，参考板保留[占位](docs/benchmarks/m5-03.png)。同一窗口恢复素材后图片会重新显示，其他窗口变更可刷新参考板。永久删除后占位仍保留，可手动移出。删除参考板需确认，库内原图和其他参考板均保留。

每块参考板最多 500 个图块。同一素材可重复摆放。画布采用缩略图，大幅放大后细节有限，需要检查原画时可返回网格双击预览。

## Python 接口

### 创建和打开素材库

激活 `iris` 环境后运行 `python`，可用以下示例在临时目录验证整库移动。退出 `with` 时，系统会清理这个临时库。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from iris.services import LibraryService

service = LibraryService()
with TemporaryDirectory() as folder:
    root = Path(folder) / "参考图.irislib"
    library = service.create(root, name="光影参考")
    moved = root.rename(Path(folder) / "新位置.irislib")
    reopened = service.open(moved)
    assert reopened.id == library.id
    print(reopened.name, reopened.format_version)
```

持久使用时，将 `root` 指向计划保存素材库的新目录或空目录。首次调用 `create(root)`，以后调用 `open(root)`。省略 `name` 时默认取目录名并去掉 `.irislib` 后缀。两者都返回包含当前位置、UUID、名称和格式版本的 `Library` 对象，调用完成后数据库连接即关闭。

无效路径、非空建库目标和损坏的库会触发 `iris.domain.library.LibraryError`。不支持的版本会触发其子类 `UnsupportedVersionError`。具体格式与检查规则见[数据库设计](docs/database_design.md)。

首次打开第 1 至 11 版数据库时，Iris 会将原数据库备份到库内 `backups/`，再升级到第 12 版。库 UUID 和 `library.json` 格式版本不变。旧版程序无法打开升级后的数据库。库内备份仅含 SQLite 数据，完整备份还需保留清单和原图。

### 智能文件夹与参考板

下面的示例在临时库里保存动态筛选和一张图的布局，再重开核对。后续编辑用 `dataclasses.replace` 修改读回的记录，并保留服务返回的最新 `revision`。若另一窗口已更新记录，请重新读取后再编辑。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image
from iris.services import (
    AssetQuery, Board, BoardItem, BoardService, ImportService, LibraryService, SmartFolderService,
)

with TemporaryDirectory() as folder:
    root = Path(folder)
    library = LibraryService().create(root / "习作.irislib")
    smart = SmartFolderService(library)
    rule = smart.create("横向参考", AssetQuery(orientation="landscape"))
    assert smart.list_assets(rule.id).total == 0
    source = root / "海岸.png"
    with Image.new("RGB", (120, 80), "teal") as image:
        image.save(source)
    ImportService(library).import_file(source)
    asset, = smart.list_assets(rule.id).items
    item = BoardItem(uuid4(), asset.id, x=120, y=80, scale=1.25, rotation=15, z_order=0)
    board = BoardService(library).save(Board(uuid4(), "构图", 0, (item,)))
    reopened = LibraryService().open(library.root)
    assert BoardService(reopened).get(board.id) == board
```

### 近似重复候选

使用 `iris.services.DuplicateService(library).scan(threshold=6, limit=200)`。可传入 `cancel` 事件和 `on_progress(stage, completed, total)` 回调。`hash` 阶段按需生成指纹，`compare` 阶段比较已完成的可见图片。报告提供 `scanned`、`failures`、`cancelled`、匹配总对数 `total` 和按距离排序的 `pairs`。可指定 1–1,000 对返回上限。每对含 `left`、`right` 两个素材 UUID 和 `distance`。扫描不会移动或删除图片。

### 色板与颜色条件

从 `iris.services` 导入 `PaletteService`、`ColorFilter` 和 `AssetQuery`。`palettes = PaletteService(library)` 提供下列同步接口，桌面端通过工作线程调用。

| 调用 | 作用 |
| --- | --- |
| `palettes.counts()` | 返回已处理数和可见素材总数 |
| `palettes.get(asset_id)` | 只读已保存的色板。未处理返回 `None`，全透明返回空元组。每个主色含 `hex`、`lab`、`weight` |
| `palettes.ensure(asset_id)` | 复用已有结果，缺失或色板记录无效时从已校验的原图重新提取 |
| `palettes.extract(asset_id)` | 强制重新提取单张，写入失败时保留旧结果 |
| `palettes.index_pending(cancel=stop)` | 迭代时逐张补齐，产生含 `asset_id`、`name` 和 `error` 的结果。`stop` 为可选的 `threading.Event` |
| `AssetQuery(color=ColorFilter("#D67E6A", tolerance=15))` | 作为 `query` 传给 `AssetService.list_assets` 或 `SearchService` 的三种查询，和其他条件取交集 |

### 向量与单张编码任务

`EmbeddingService(library)` 提供按模型隔离的任务与图像向量。`list_models()` 返回库内登记的模型信息，`progress(model)` 统计可见素材的各项状态。`job(asset_id, model)` 和 `get(asset_id, model)` 分别读取当前任务和已完成的图像向量。没有记录或素材不可见时返回 `None`。这些查询都不加载权重。

使用 `iris.ai.loaded_encoder` 管理编码器生命周期。取得 `encoder.model_info()` 后，`enqueue(asset_id, model)` 显式登记单张素材，重复调用返回已有任务。只将排队中的任务传给 `run(job, encoder)`。调用为同步操作，应在工作线程执行。`cancel(job)` 使未完成的结果失效。`retry(job)` 让失败或取消的任务重新排队，每个素材与模型组合至多启动三次。重开库会把中断的运行中任务标为失败，保留已排队任务。详见[接口与边界](docs/ai_design.md)。

已准备 M3-01 本地快照和独立环境时，可从项目根目录执行以下命令。脚本只处理临时生成的测试图，分别验证两套权重和移动重开后的向量。可将 `cpu` 换为 `cuda`。

```powershell
$env:PYTHONPATH = "src"
.\local_data\m3-01\Scripts\python.exe -X utf8 -m experiments.clip_retrieval.verify_storage --device cpu
```

### 增量编码和相似度检索

从 `iris.services` 导入 `EmbeddingService`、`SearchService` 和 `AssetQuery`。在工作线程中使用已加载的 `encoder`，先遍历 `EmbeddingService(library).index_pending(encoder)`，每处理完一张就会返回该任务。只创建迭代器不会开始编码。可用 `limit=50` 限制单轮候选数量。中途停止遍历会保留已完成的结果，下次继续。新导入的图片在下一轮加入。失败和取消项需先显式 `retry`。

创建 `search = SearchService(library)` 后，可按以下方式查询。检索只读，返回由 `SearchHit(asset_id, score)` 组成的元组，默认最多 20 条，按点积由高到低排列。仅已完成当前模型编码的可见素材参与排序。

| 调用 | 用途 |
| --- | --- |
| `search.by_text("夜晚路灯下的人物", encoder, top_k=10, query=AssetQuery(tag="光影", orientation="landscape"))` | 先筛选带「光影」标签的横图，再按文本相似度取前 10 张 |
| `search.by_asset(asset_id, model)` | 用库内已有向量查找相似图。`model` 可从 `EmbeddingService(library).list_models()` 选择，无需加载权重。默认排除自身，可指定 `exclude_self=False` |
| `search.by_asset(asset_id, encoder)` | 若参考图还没索引，仅在内存中编码一次。已索引则复用向量 |
| `search.by_file(path, encoder, exclude_self=True)` | 读取库外静态图片，按原文件 SHA-256 排除同一文件的副本。默认保留副本，外部图片不会导入 |

三种查询均接受 `folder_id`、`query`、`top_k`。`query.text` 仍用于元数据关键词过滤。空结果时可先检查 `progress(model)` 和过滤条件。可选依赖 `.[search]` 提供 NumPy 点积，已有模型环境包含 NumPy。未安装时，库内已索引图片可用 Python 3.12 标准库计算。

已准备本地快照后，可在项目根目录运行[完整检索示例](experiments/clip_retrieval/verify_search.py)。脚本仅使用临时库和合成图，不访问个人素材。

```powershell
$env:PYTHONPATH = "src"
.\local_data\m3-01\Scripts\python.exe -X utf8 -m experiments.clip_retrieval.verify_search --device cpu
```

### 回收站

从 `iris.services` 导入 `TrashService`。`TrashService(library).move_to_trash(ids)` 和 `restore(ids)` 接受素材 UUID 序列，返回实际处理数。`AssetService(library).list_assets(trashed=True)` 只读取回收站。永久删除前先展示选区并获取用户确认，再调用 `delete_permanently(ids, confirmed=True, expected=选中的素材元组)`。传入的素材顺序须与 ID 一致，确认期间条目发生变化会中止。开库时可通过 `on_purge_recovery` 回调读取已补完和保留的条目数。

### 编辑素材信息

对已打开的 `library`，使用 `MetadataService(library).read(ids)` 读取所选素材的共同值及每个标签的命中数。`ids` 是已导入素材的 UUID 列表。字段值不同会返回 `None`。调用 `update(ids, MetadataPatch(rating=4, add_tags=("逆光",), remove_tags=("待整理",)))` 可批量修改。两个类均从 `iris.services` 导入。省略的字段保持原样，空字符串清空文本，0 清空评分。更新返回去重后处理的素材数。

### 关键词搜索与筛选

打开库后将 `AssetQuery` 传给 `AssetService(library).list_assets`。例如 `query=AssetQuery(text="逆光", field="note", tag="人像", rating=4, orientation="portrait", format="PNG")` 会匹配备注含「逆光」、带完整标签「人像」、恰好四星的竖版 PNG。两个类均从 `iris.services` 导入。

`field` 可选 `all`、`name`、`tag`、`author`、`note`、`source_url`。方向可选 `landscape`、`portrait`、`square`，按入库时记录的原始像素宽高判断。`folder_id`、`order`、`offset` 和 `limit` 直接传给 `list_assets`。`order` 可选 `newest`、`oldest`、`name`、`size`、`rating`。默认从 0 开始，每页 96 张，单页最多 500 张。返回值 `items` 为当前页，`total` 为全部匹配数。

### 虚拟文件夹

`FolderService(library).membership_paths(asset_id)` 返回可见素材的直接归属，每项含文件夹 `id` 与完整显示路径 `path`。未分类返回空元组。原有 `memberships` 接口仍只返回 UUID。

`FolderService.list_folders()` 按上级在前的顺序返回文件夹及直接归类数量。添加或移出素材时传入素材 UUID，返回实际变化的数量。以下示例演示如何在临时库中将一张图归入两个文件夹。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from iris.services import AssetService, FolderService, ImportService, LibraryService

with TemporaryDirectory() as folder:
    base = Path(folder)
    source = base / "暖光.png"
    Image.new("RGB", (64, 48), "orange").save(source)
    library = LibraryService().create(base / "练习.irislib")
    ImportService(library).import_file(source)
    assets = AssetService(library)
    image = assets.list_assets().items[0]
    folders = FolderService(library)
    light = folders.create("光影")
    sunset = folders.create("日落", parent_id=light.id)
    colors = folders.create("配色")
    folders.add_assets(sunset.id, [image.id])
    folders.add_assets(colors.id, [image.id])
    assert assets.list_assets(folder_id=sunset.id).items == (image,)
    folders.remove_assets(sunset.id, [image.id])
    assert assets.list_assets(folder_id=colors.id).items == (image,)
```

### 批量导入图片

使用 `ImportService(library)` 导入单个文件、多个文件或整个文件夹。`import_file(path)` 返回单项结果，`import_paths(paths)` 同步返回批次报告，`submit(paths)` 在后台执行并返回 `Future`。

默认服务调用复用正常素材，遇到回收站同图返回 `in_trash`。交互式调用可向 `ImportService(library, resolve_duplicate=回调)` 传入接收 `DuplicateMatch` 的函数。返回 `reuse` 保留原有归类并复用或恢复，`move` 从明确的唯一原归类移动到本次目标，`copy` 独立复制，`skip` 跳过，`cancel` 结束批次。恢复和跳过的状态为 `restored`、`skipped`。

三个入口都支持 `folder_id=folder.id`。`ImportResult.status` 表示文件处理结果。`assignment` 的 `added` 表示已添加新关联，`existing` 表示已有该归类，`unassigned` 表示文件已入库但需要重试归类，`None` 表示没有执行归类。`AssetService(library).unassigned_imports()` 可查导入途中丢失目标的已入库条目。用户选定新目标后，调用 `FolderService(library).add_assets(folder.id, ids)` 重试即可。以下示例会生成两份内容相同的测试图，临时库中只保留一份原图。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from PIL import Image
from iris.services import ImportService, LibraryService

with TemporaryDirectory() as folder:
    base = Path(folder)
    source = base / "参考图"
    source.mkdir()
    image = source / "光影.png"
    Image.new("RGB", (32, 24), "orange").save(image)
    copy = base / "改名.png"
    copy.write_bytes(image.read_bytes())
    library = LibraryService().create(base / "练习.irislib")
    stop = Event()
    job = ImportService(library).submit(
        [source, copy],
        cancel=stop,
        on_progress=lambda p: print(p.processed, p.total, p.result.status),
    )
    report = job.result(timeout=30)
    assert [r.status for r in report.results] == ["imported", "duplicate"]
```

- 文件夹会递归扫描，跳过识别出的素材库、目录联接和链接目录。逐项报告 `imported`（成功）、`duplicate`（复用）、`in_progress`（已有待办）、`failed`（失败）或 `cancelled`（取消）。损坏图片会返回 `invalid_image`，其余文件继续处理。
- 在任务完成前调用 `stop.set()` 请求取消。扫描目录、切换文件和分块复制时会检查请求。已经发布的原图会完成登记。`report.cancelled` 表示批次是否提前停止，`report.results` 只含已处理项。用新的 `Event` 重试同一批次可复用已完成的素材。
- `submit` 的进度回调在工作线程执行。上例在命令行等待结果，Qt 界面应通过信号接收进度和完成通知，避免在界面线程等待 `job.result()`。

重新打开本地库时，`LibraryService().open(root, on_recovery=print)` 可查看每条恢复结果。也可调用 `ImportService(library).recover_pending()`。恢复成功返回 `recovered`。发生冲突时请先保留现场并查看 `result.error`。`recovery_pending` 表示尚未确认完成，可在排除文件占用等问题后再次恢复。详见[中断恢复规则](docs/database_design.md)。

### 检查图片和登记导入

`AssetService.inspect(path)` 只读检查静态 JPEG、PNG、WebP、BMP 图片。格式取决于文件内容。相同文件改名后仍会命中同一 SHA-256，重新编码或修改内嵌信息可能产生不同指纹。

下面的示例在临时库里登记同一张合成图片两次，演示并发任务如何共享一条待处理记录。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from iris.services import AssetService, LibraryService

with TemporaryDirectory() as folder:
    source = Path(folder) / "色块.png"
    Image.new("RGB", (32, 24), "purple").save(source)
    service = AssetService(LibraryService().create(Path(folder) / "测试.irislib"))
    info = service.inspect(source)
    first = service.prepare_import(source)
    second = service.prepare_import(source)
    assert first.operation.id == second.operation.id
    assert service.find_by_sha256(info.sha256) is None
    print(info.format, first.status, second.status)
```

`prepare_import` 会写入数据库。`reserved` 表示本次获得导入任务，`in_progress` 表示已有任务，`duplicate` 表示复用已完成且原图校验通过的素材。可用 `pending_imports()` 查看待处理任务。检查单个文件时直接调用 `inspect` 即可。

`prepare_import` 仅用于底层登记。实际导入直接调用 `ImportService`，它会自行登记、暂存复制、校验并调用 `complete_import`。只有最终原图通过复核，素材才会出现在查询结果中。仅登记且没有写入文件的任务会在重开库时标记为 `missing_payload`。

## 开发流程

默认分支为 `main`。开始工作前，在工作区干净的 `main` 上执行 `git pull --ff-only` 同步远端。提交前用 `git diff --cached` 核对暂存内容，确保不包含个人素材、模型权重、数据库或密钥。

阅读需求和里程碑 → 定义单个可验收任务 → 编写实现与测试 → 本地验证 → 更新文档及日志 → Git 提交。不要一次实现所有功能。

在项目根目录运行 `python -X utf8 -m scripts.benchmark_m1` 可复现 M1 完整验收。脚本只处理临时生成的数据。小样本与结果说明见[开发辅助脚本](scripts/README.md)。

M3-05 已完成[固定插画集评测](docs/benchmarks/m3-05.md)。可按[复现说明](experiments/model_benchmark/README.md)复核分数或在本地重跑。M4 的视觉分析与 M5 的绘画辅助均已完成本轮验收。后续计划见[迭代路线](docs/roadmap.md)。
