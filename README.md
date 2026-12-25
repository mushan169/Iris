# Iris · 智能视觉资产管理系统

面向绘画学习者、插画师和视觉创作者的本地优先桌面素材管理工具。

**当前源码 `1.0.0rc2.dev0` · 素材详情、图片整理与参考板。** 横图和竖图按比例[自动排版](docs/folder_drops.md#按图片比例浏览)。单击网格图片即可[查看出处、配色和全部归属](#在右栏查看素材详情)，双击在主窗口看大图。拖动移动，Ctrl 拖动追加归类。支持右键菜单、同图比对和直接恢复。启动时自动重开上次使用的库。参考板可直接拖入图片，单选后能缩放、拉伸、翻转和旋转。见[操作说明与截图](docs/folder_drops.md)。

**个人调色盘**　在右栏[收藏图片主色](#收藏图片主色)，再从「参考板」旁打开[调色盘](#整理调色盘)，按主题分组、手动加色、拖动排序、回看来源，最后[导出到 CSP 和 Photoshop](#导出到-csp-和-photoshop)。在已安装桌面依赖的项目根目录运行 `python -X utf8 -m scripts.preview_palettes` 即可用临时库试用。

**兼容性提醒**　当前源码使用第 14 版数据库。桌面端打开或自动重开第 1 至 13 版旧库时会先[请求升级确认](docs/benchmarks/m7-05-upgrade.png)，默认先创建并校验整库备份。取消会保留原库。**M6 测试包无法打开升级后的库**。若需继续使用旧程序，请先复制整个库，在副本上试用。

**M6 本地测试版 `1.0.0rc2.dev0`**　使用 [`dist/m6-verified` 下的修订包](docs/benchmarks/m6-windows.md)。[离线手册](docs/guide-current.md)覆盖旧库保护、个人调色盘和 ACO 导出。完整解压后运行 `Iris.exe --smoke-test` 可在临时目录自检。候选包不含模型，未签名，未对外发布。

**M6 · 本地候选版 `1.0.0rc1`** 支持备份整个素材库、单独校验和恢复到新目录。Windows x64 基础包用于离线试用，未签名、未对外发布。参阅[使用手册](docs/guide.md)、[测试报告](docs/benchmarks/m6.md)、[第三方清单](docs/third_party.md)和[版本记录](CHANGELOG.md)。

**M2-04 已支持回收站、批量恢复和确认后永久删除。** 桌面端支持建库、批量导入、查重、多重归类、批量编辑、关键词搜索、组合筛选、缩略图网格和原图预览。

**M3-04 已接入桌面 AI 搜图。** 支持本地增量索引、中英文语义搜索和以图搜图。CLIP 和 Chinese-CLIP 已分别在本机 CPU 和 GPU 上验证。日常管理和关键词搜索无需安装 PyTorch 或下载模型。

**M4-01 已支持色板与颜色检索。** 点击搜索栏的[颜色](#用色板找参考图)，直接选色查图。也可查看单张图的五种主色和占比。基础桌面环境即可使用，也可以和 AI 搜图组合。查看[选色搜索截图](docs/benchmarks/r13-quick-full.png)和[联合查询截图](docs/benchmarks/m4-01-search.png)。

**M4-02 已支持近似图片查重。** 在全库中找出可能经过缩放或压缩的近似图片，逐对查看后决定是否移入回收站。查看[对比截图](docs/benchmarks/m4-02.png)。

**M4-03 已支持 AI 标签建议。** 单选图片即可请求本地建议，无需先给整库建索引。只添加你选中并确认的标签。查看[确认窗口](docs/benchmarks/m4-03.png)。

**M5 已支持智能文件夹和绘画参考板。** 保存常用筛选，按最新素材动态匹配。在独立画布中摆放参考图、调整大小和层级，保存后随库重开。两项功能均可使用基础桌面环境。查看[智能文件夹](docs/benchmarks/m5-01.png)与[参考板](docs/benchmarks/m5-02.png)。

- 产品核心：素材导入、组织、预览与检索。
- AI 增强：自然语言搜图、以图搜图、相似图推荐；基础功能不依赖 AI。
- [M7 绘画参考检索与分析](docs/roadmap.md#m7-绘画参考检索与分析) 已支持[按 2–5 种颜色和占比找图](#按多色和占比找图)、[框选局部提色](#框选局部提色)、[局部搜图](#局部搜图)、[把选区放入参考板](#把选区放入参考板)和[用明度分析比较构图](#用明度分析比较构图)。
- 目标环境：Windows 11（其他 Windows 版本后续验证），Python 3.12，PySide6；GPU 为可选增强，目标测试设备 RTX 5070 Ti Laptop / 12 GB。
- Iris 为暂定开发代号，名称及发布许可尚未核查或确定。

**[M9 资源导航](#用资源导航查找绘画网站)**　从左栏进入 9 类绘画资源，搜索、收藏、整理个人链接，从网站卡片回看同站图片，也可以[收藏画师](#收藏画师)或[从绘画工具查找网站](#从绘画工具查找网站)。目录离线可用，打开网页使用系统默认浏览器。此功能已进入源码，现有 M6 测试包不包含它。

## 从这里开始

| 文档 | 用途 |
| --- | --- |
| [项目总体方案](docs/project_plan.md) | 产品方向、完整功能路线与开发流程 |
| [需求说明书](docs/requirements.md) | 功能边界、优先级和验收 |
| [技术架构](docs/architecture.md) | 分层、依赖、后台任务与性能 |
| [数据库与素材库](docs/database_design.md) | 文件结构、数据模型、一致性和迁移 |
| [智能检索](docs/ai_design.md) | CLIP 接入、向量检索与评测 |
| [界面设计](docs/ui_design.md) | 主界面、交互和组件规划 |
| [迭代路线](docs/roadmap.md) | M0–M7 的进度与验收、M9 资源导航 |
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

## 切换主题和拖出图片

点左上角 **☰ → 主题**，选择[浅色](docs/benchmarks/theme-light.png)或[深色](docs/benchmarks/theme-dark.png)，立即切换。首次启动默认深色，选择保存在本机，换库或重启后仍生效。

在主网格选中一张或多张图，按住左键拖到 Windows 桌面或资源管理器文件夹，松开即可复制。准备大图时请等数量标记出现。副本使用素材显示名和真实图片格式，同批重名自动加序号。回收站不支持拖出。拖到 Iris 左栏文件夹和参考板仍执行库内操作。详见[拖出文件](docs/folder_drops.md#从网格拖出文件)。

## 启动 AI 桌面版

在项目根目录执行以下命令。本机源码版会自动使用已配置的 `local_data\m3-01` AI 环境，无需手动激活。

```powershell
python -m iris
```

原来的 `.\local_data\m3-01\Scripts\python.exe -m iris` 也可继续使用。未配置项目 AI 环境时使用当前 Python，仍需安装桌面依赖。在新机器上，先按[离线环境说明](experiments/clip_retrieval/README.md)安装依赖并准备已获授权的固定快照。程序只使用当前工作目录的 `models/`，不会自动下载模型。

打开「AI 搜图」，点击左下角的「Chinese-CLIP」下拉框，选择 **Qwen3-VL 2B**。[查看桌面截图](docs/benchmarks/qwen-desktop.png)。该选项使用 Qwen3-VL-Embedding-2B 和绘画检索指令。首次文本搜索自动建立独立索引，耗时比 CLIP 长，建议选择自动设备或 CUDA。默认模型依然是 Chinese-CLIP，见[本机评测](docs/benchmarks/qwen-vl.md)。

1. 打开素材库，点击搜索栏右侧的「AI 搜图」。默认选择 Chinese-CLIP，设备为自动，优先尝试可用的 CUDA。展开面板时先检查文件、运行环境和当前模型的索引覆盖。
2. 文本搜图可直接提交。首次搜索和导入新图后，Iris 自动补齐当前模型在全库的待处理索引，然后执行原查询。首次可能较慢，点「取消」可停止，已完成的向量保留。也可以提前点「更新索引」，尤其是首次使用以图搜图时。不同模型分别建索引，同一模型可切换 CPU 和 CUDA。
3. 在第二行输入画面描述，例如「落日下的帆船」，按 Enter 或点击「语义搜索」。也可以选中一张图点击「查找相似」，或点「库外图片」选择参考文件。库内查找默认排除自身，库外图片不会导入，允许找到库内相同副本。
4. 可选前 20、50 或 100 张。上方关键词、标签、评分、方向、格式、颜色和左侧文件夹会先缩小范围。网格按相似度从高到低显示，数值为点积，不能当作概率。点击「清除 AI」保留普通筛选，收起面板会卸载模型。
5. 失败时排查原图、模型和设备。点「重试」仅处理失败或已取消的任务，每张图每个模型累计最多启动三次。显存不足或 CUDA 不可用时点「切换 CPU」，再选择重试失败项、继续更新或重新查询。普通搜索始终可单独使用。

## 为一张图片添加 AI 建议的标签

1. 启动 AI 桌面版，在回收站以外单选一张素材，展开「AI 搜图」，点击「标签建议」。有当前模型的索引时直接复用，没有时临时编码这张图。计算过程中可以取消。
2. 对照预览和文件名，逐个点击要添加的标签。再次点击可取消选择。最多显示 8 个新标签，默认全部未选。数字表示图文相似度，分数高也可能判断错误。
3. 点击「添加 N 个标签」确认。原有标签、评分和备注均保留。未确认前按 Esc 或点击「取消」即可放弃。保存失败时可在原窗口重试，之后也可用 `Ctrl+E` 手动编辑。

## 桌面端快速上手

1. 激活 Conda 环境 `iris` 后运行 `python -m iris`。选择「新建素材库」并指定一个空文件夹，或点击「打开素材库」选择含有 `library.json` 的 Iris 库根目录。点左上角库名切换素材库。点旁边的 [☰ 主菜单](docs/benchmarks/r01-menu.png)可访问常用命令。在「偏好设置」中可控制启动时是否重开上次的库，默认开启。库已移动时请手动打开新目录。
2. 点击「导入图片」多选图片，点击「导入文件夹」递归扫描，或拖入本地文件和文件夹。Iris 在库内保存副本。底栏显示进度、重复和失败数，点击「详情」查看失败项。取消后已完成的图片会保留。
3. 在网格中单击选图，按住 Ctrl 或 Shift 可多选。右上角按导入时间、文件名或文件大小排序。拖动右下角滑块调整缩略图大小。[网格](docs/benchmarks/r04-gallery.png)会按图片宽高比和窗口宽度重新分行，尽量保留当前浏览位置。缩略图按需生成，缓存丢失时会从原图重建。
4. 双击图片或按空格、Enter 在[主窗口查看原图](docs/folder_drops.md#在主窗口查看原图)。滚轮缩放，拖动平移。点「1:1」按实际像素查看，点「适应窗口」查看全图。左右方向键切换图片，Esc 返回网格并选中最后查看的图片。
5. 在左栏「虚拟文件夹」旁点击「＋」新建顶层文件夹。右键点击文件夹，或选中后点击「⋯」，可以新建子文件夹、重命名、移动或删除。移动时选择「顶层」可将子文件夹移到最外层。
6. 在网格选图，拖到左栏普通文件夹可移动归类。按住 Ctrl 拖动或点「添加到文件夹…」可保留原有归类。右键图片可搜索常用操作，包含重命名、复制文件与创建独立副本。外部拖到文件夹行或当前普通文件夹网格，完成后打开目标并清除临时筛选。使用导入按钮或拖到「全部素材」时仍回到全库。
7. [点击父文件夹](docs/benchmarks/r05-parent.png)默认可看各级子文件夹，同一素材只显示和计数一次。按 `Ctrl+,` 可关闭「在父文件夹中显示子文件夹图片」。移出只会解除当前的直接归类，要移动或移出子文件夹中的图片，请先点素材详情中的所属路径。删除文件夹需确认，原图及其他归类会保留。有子文件夹时，请先移走或删除子文件夹。
8. 选图后按 `Ctrl+E`，或点击左下角「编辑素材信息」或「批量编辑信息」。右侧可点选 1–5 星，清空评分即为未评分。作者、来源支持单行文本，备注支持多行。来源可以填网址或出处，Iris 不会访问该地址。
9. 新标签用中英文逗号分隔，按 Enter 加入或随表单一起保存。带勾的标签表示全部选中素材都有，带加号的表示都没有。显示 `1/2` 表示两张中有一张带此标签。连续点击部分已有的标签可依次切换为全部添加、全部移除、保留原状。
10. 多选时内容不同的字段留空会保留各自原值，点「清空」才统一清除。`Ctrl+S` 保存整批修改，`Esc` 取消。有未保存的修改时会询问是否放弃。保存失败可直接在面板重试。
11. 按 `Ctrl+F` 搜索，在左侧下拉框选择全部字段、文件名、标签、作者、备注或来源。例如输入「光影」能找到「光影练习」。输入停顿后自动搜索，按 Enter 可立即查询。整段文字按连续子串匹配，`%` 和 `_` 按普通字符处理。
12. 右侧可选择完整标签、评分、横图或竖图等方向、图片格式。所选条件需同时满足。搜索沿用当前文件夹的浏览范围。左栏计数保持不变，底栏显示匹配数。右上角可选「评分最高」，滚动到底部加载下一页。
13. 点击「清除」或在搜索栏按 Esc 重置搜索和属性筛选，保留当前文件夹及排序。需要跨文件夹搜索时点击「全部素材」。导入完成或切换素材库后重置搜索范围。
14. 在普通文件夹网格按 `Delete` 仅移出当前文件夹。选「移至回收站」并确认，才会在全库隐藏这条素材。全部素材、智能文件夹中的 `Delete` 仍会移至回收站。
15. 点左栏「回收站」可单独搜索、筛选和预览。进出回收站会清除筛选。选图点「恢复素材」，校验通过后会保留原来的信息、标签和仍存在的归类。再次导入同图可在[重复添加提示](docs/benchmarks/r20-duplicate.png)中恢复，或选择「保留两者」创建独立副本。
16. **「永久删除…」不可撤销。** 仅在回收站内可用。核对数量和文件名后单独确认，默认取消。将删除库内原图及其信息，原始导入来源和已有备份不受影响。若中断，请重新打开素材库核对结果。仍有库内原图的条目保留在回收站，需再次确认才能永久删除。

常用快捷键包括 `Ctrl+N` 新建、`Ctrl+O` 打开、`Ctrl+I` 导入图片、`F5` 刷新列表。网格中按 `Esc` 可清除选择。若原图缺失或损坏，请先保留原库，核查原图后刷新。缩略图不能替代原图。

## 用资源导航查找绘画网站

打开任意素材库，点击左栏「参考板／调色盘」下方的 [**资源导航**](docs/benchmarks/m9-site-icons.png)。也可从主菜单「文件」进入。目录包含 9 类、[28 个带独立图标的网页入口](docs/benchmarks/m9-site-icons-all.png)。点左侧「CSP 素材」，可通过画笔、人形、立方体和四色格分别找到笔刷、姿势、3D 模型和色板。

图标在本机显示，无需联网。自定义链接会沿用已识别网站的图标，其他网站按域名生成彩色图案。改名、换分类或收藏后，图标保持一致。

1. 按 `Ctrl+F` 输入[「手部」](docs/benchmarks/m9-hands.png)。按名称、用途、标签或域名搜索，配合左侧分类、语言和费用筛选。导航中的搜索不影响原素材列表。
2. 点卡片右上角的星标收藏，再点取消。**打开** 才会将该网址交给默认浏览器。目录、搜索和收藏无需联网或启动 AI。网站本身的开放范围、收费和授权条件可能变化。
3. 点卡片的 **…** 置顶、编辑标签和备注或复制网址。置顶会调整「资源发现」和「我的收藏」的顺序。「最近访问」显示最近成功交给浏览器的 100 个不同网址，可单独清空。系统接受打开请求后，网页仍可能因网络或登录要求无法显示。
4. 点 [**添加网站**](docs/benchmarks/m9-editor.png)，填写名称、网址和分类。可直接输入新分类。同站不同页面可以共存。到「自定义网站」清除筛选后，点 **…** 上下移动、编辑或移除链接。移除时会一并清除该链接的收藏、备注和访问记录。
5. 按 `Esc`、点击返回箭头或再次点击「资源导航」回到原素材视图。可以继续原先的筛选、选中项、滚动位置或未提交的素材编辑。

**从网站回看本库图片**　选中素材，按 `Ctrl+E`，在「来源」填入完整网址并按 `Ctrl+S` 保存。进入资源导航后，点网站卡片「打开」左侧的[图片数量](docs/benchmarks/m9-04-sites.png)，即可按最新导入顺序[查看同站图片](docs/benchmarks/m9-04-gallery.png)。双击或按空格看大图，按 `Esc` 逐层返回列表和原来的导航结果。查看本库图片无需联网，也不会写入最近访问。

- `https://www.example.org/art/1` 与 `http://example.org/art/2` 计入同一网站，`art.example.org` 单独统计。同一素材归入多个文件夹仍只计一次。普通文字、尚未保存的来源和回收站图片不计入。
- 显示「0 张」时，先检查图片来源是否已保存、网址的主机名是否匹配。按 `F5` 可刷新当前页面。切换素材库后，网站收藏仍在，数量按新库重新计算。

![资源发现页面和按分类排列的网站卡片](docs/benchmarks/m9-discover.png)

**换电脑或备份个人链接**　同一桌面用户在不同素材库间共用网站资料。整库备份不含这份资料。用左下角「导出」选择一个新的 JSON 文件，包含自定义网站、收藏、置顶、标签和备注，不含访问历史。用「导入」打开 Iris 导出文件，先[预览新增和跳过的条目](docs/benchmarks/m9-review.png)，再决定是否合并。已有个人资料优先，取消不会写入。其他窗口修改了同一份资料时，按 `F5` 重新读取。

### 收藏画师

1. 在「资源导航」左下角点 **画师收藏**，或在素材网格选中图片，右键选择「关联画师与匹配作品」。[画师卡片](docs/benchmarks/m9-08-directory.png)可按署名、账号、主页或备注查找，也能筛出未关联作品、缺少头像或主页的画师。点卡片进入[画师详情](docs/benchmarks/m9-08-profile.png)，点左上角或按 `Alt+←` 返回。
2. 点「导入资料 → 选择资料夹」，选择整理好的 `artist_inbox` 根目录、其 `output` 或具体批次 `output/x_YYYYMMDD`。优先读取「画师资料_含头像.json」，兼容「画师资料.json」和旧版 `index.json`。按分类、处理方式或是否有新头像筛选，勾选后确认。切换筛选会保留勾选，请留意筛选外的数量。重复导入只补缺项，身份冲突需要核对。此步骤只复制本地头像和导入资料，原帖网址供后续匹配。
3. 点「新增画师」可手动填写。已收藏的画师在「个人资料」中编辑署名、画师主页、作品原帖和备注，网址每行一个。点圆形头像更换本地图片，点「恢复默认头像」改用首字。点击主页按钮会用系统浏览器打开链接。
4. 点「匹配作品」核对主窗口所选图片或当前库。在列表中检查缩略图、候选画师和依据，勾选后确认。只处理当前筛选下勾选的建议。署名或归属冲突的记录需人工核对。Pixiv 作品编号和用户编号分开处理。可为画师登记该作品原帖，也可在 Chrome 扩展中核对作品对应的画师主页。
5. 手动绑定时，在画师的「本库作品」点「从本库挑选」，搜索后用 Ctrl 多选，再点「关联所选」。也可以先在素材网格选图，进入这里后点「关联主窗口所选」。单选一张已关联图片可「设为封面」。双击或按空格看大图，按 Esc 返回。
6. 在「本库调色盘」按组名或盘名查找，勾选要关联的盘。点 **保存画师** 或按 `Ctrl+S` 一起保存资料、手动关联和封面。即使同名或共用网站，也不会自动合并。
7. 要解除关联，选中作品点「解除关联」或取消勾选调色盘，再保存。回收站中的作品暂不显示，保留关联并恢复作品后，点「重新加载」即可看到。**解除失效关联** 也会清除回收站作品的关联。确认「移除画师」会移除这位画师在所有库中的关联和个人资料，保留作品和调色盘。

画师资料和头像由本机用户跨库共用，作品和调色盘按库关联。整库备份和网站导出均不含画师资料。换机时请关闭 Iris，一起备份 [`artists.json`](docs/database_design.md#m9-05-画师资料) 与同级 `artist_avatars` 目录，Windows 默认位于 `%LOCALAPPDATA%\Iris` 下。旧版资料首次保存时会升级，回退旧版应用前请保留原配置。

### 从浏览器拖入单张图片

将网页中的一张图片拖到左侧目标文件夹、全部素材或普通素材网格。Iris 优先保存原帖网址，在备注中保留收到的图注和不同的图片直链。浏览器只提供网址时，可核对来源并选取本地图片。复用同图会保留已填写的来源和备注。导入后可在素材右键菜单打开画师收藏并匹配作品。当前不需要浏览器插件，不会主动访问远程图片。

### 用 Chrome 扩展收藏图片

开发版支持[单图收藏扩展](extensions/iris-chrome/manifest.json)。可先把[离线示例包](docs/benchmarks/iris-demo.irisclip)单独拖入临时库的普通文件夹，检查原图、图注和演示来源。示例为自制风景图，演示网址只是占位，不关联真实画师。

1. 在 Chrome 打开 `chrome://extensions/`，启用「开发者模式」，点「加载已解压的扩展程序」，选择项目中的 `extensions/iris-chrome` 目录。源码更新后在此页重新加载扩展。
2. 启动源码版 Iris，打开库。点击 Chrome 工具栏的 Iris 图标，在状态页点「连接 Iris」，回到桌面端点「允许连接」。同一安装实例在该库可自动重连。点「文件 → Chrome 拖放」可查看或撤销授权。
3. 先重启新版源码桌面端，再重新加载扩展。确认是 0.3.2 后刷新原网页，直接按住图片拖动。网页拦截原生拖放时，按住左键移动约 8 像素也可调出右下角面板。面板左侧加入全部素材，右侧归入文件夹，底部可搜索或新建。普通 HTTP 和 HTTPS 网站默认启用。可用 [离线演示](docs/benchmarks/iris-drag-demo.html) 预览，不写入素材库。
4. 选中素材，右键选择「关联画师与匹配作品 → 匹配作品」。核对后勾选确认。缺少可用主页时可手动填写或批量指定画师。

也可右键选择「收藏图片到 Iris…」核对尺寸、出处和画师。站点限制读取时可粘贴或选图。核对窗口可向桌面端拖入最多 8 MiB 的图片，网页直接拖放和离线图片包支持最多 32 MiB。图片可能是缩略图，建议先打开需要的尺寸。浏览器权限、离线用法和验收方法见[扩展说明](docs/chrome_extension.md)。

### 从绘画工具查找网站

- 在调色盘管理窗口顶部点[配色资源](docs/benchmarks/m9-06-palette.png)。在参考板画布右键或打开顶栏菜单，选[姿势资源](docs/benchmarks/m9-06-board.png)或「光影资源」。
- 主题窗口只显示相关网站。给自定义网站添加「配色」「姿势」「光影」等标签，方便在对应窗口找到。搜索、收藏和打开方式与资源导航相同。
- 点左上角返回或按 `Esc` 继续编辑。手动加色草稿、参考板中的选区和布局都会保留。主题窗口的搜索不会改动主导航筛选。

## 在右栏查看素材详情

双击后，[大图](docs/benchmarks/r04-inline.png)会占据网格区域。右栏随切图更新，可直接编辑。放大到看不全时，可拖动右下角小地图里的白框定位。窗口宽度小于 1040 个逻辑像素时，大图模式暂时收起左栏为详情留出空间。点大图右上角的详情按钮可收起右栏，重新显示文件夹。

单击一张图，右栏随选区更新。窗口较窄时默认收起，点右下角「素材详情」可随时切换。多选后点「批量编辑」，取消选择可查看当前范围和数量。回收站沿用恢复和永久删除操作。

双击右栏的名称、作者、备注、来源、标签或评分可以直接修改。单行按 `Enter` 保存，备注按 `Ctrl+Enter` 保存，`Esc` 取消。也可以点击「保存」。标签用中英文逗号分隔。文件名只需编辑主体，图片后缀会保留。

从浏览器导入时，已识别的 X 画师作品可显示为 `@sspqdn ててて.jpg`。同一位画师的多张作品可重名。没有可靠作者时沿用原图片名。[查看紧凑详情](docs/benchmarks/iris-fields-summary.png)或[展开完整备注](docs/benchmarks/iris-fields-edit.png)。

- **配色**　预览下方的圆点按主色占比从高到低排列。悬停看 HEX 和占比，单击筛选，右键复制 HEX。点最右边的调色盘加号可以多选收藏。与顶部「颜色」共用本机提色结果。要按颜色查找全库，请先[补齐色板](#用色板找参考图)。
- **来源**　点来源文字复制全文。长网址可用下箭头[展开查看](docs/benchmarks/r22-url.png)。点右侧[链环图标](docs/benchmarks/r22-link.png)才会在默认浏览器打开完整网址。只有有效的 HTTP 或 HTTPS 网址显示链环，普通文字仍可复制。Iris 不会自动访问来源。
- **补录出处**　已保存的出处优先显示。如果图片自带出处候选，点「采用」将它放入编辑框。核对后按 `Ctrl+S` 写入库内记录，按 `Esc` 可取消。打开候选网址不会保存出处。没有出处时点「补充来源」。这些操作不会改写原图。
- **归类**　每个直接所属的文件夹单独列出。点「光影 / 落日」等路径会清除临时筛选、退出相似度结果并打开对应文件夹。没有直接归属时显示「未分类」。
- **信息**　向下滚动查看评分、尺寸、大小、格式和本地导入时间。点「编辑」或按 `Ctrl+E` 修改信息。原图缺失时，库内已保存的信息仍可查看。

出处候选仅取自明确标注的字段，包括 PNG 头部的 `Source`、`URL`、`Source URL`，以及 PNG、JPEG、WebP 的 XMP `dc:source` 和 `photoshop:Source`。未识别的字段、BMP、路径或无效数据均不会自动填入来源。网页采集不在本次范围内。

## 框选局部提色

双击网格中的图片，点大图顶部的 **局部提色**，拖出矩形后松开。底部显示选区尺寸和最多五种主色，右栏仍显示整张图的配色。下图中框住落日与倒影后，浅黄色占选区可见面积的 43.41%。

![大图框选落日和倒影，下方列出局部颜色，右栏展示整图主色](docs/benchmarks/m7-03.png)

- **调整范围**　拖动框内移动选区，拖动四角调整大小。在框外重新拖动或点「重选」可重新框选。滚轮缩放，放大后可用小地图平移。
- **复制颜色**　悬停底部色块查看 HEX 和占比，单击复制色值。[窄窗](docs/benchmarks/m7-03-narrow.png)会优先显示占比。透明像素不计入面积，半透明像素按不透明度加权。颜色丰富的选区采用抽样估算。
- **退出**　再点「局部提色」或按一次 `Esc` 恢复拖动平移，再按 `Esc` 返回网格。切图或退出时清空选区。全透明选区会提示重选。

当前源码无需模型即可使用。在项目根目录运行 `python -X utf8 -m scripts.preview_palettes`，可用临时库的「落日归帆」试用。局部提色不新增素材、不覆盖整图色板。回收站、待归类预览及调色盘的来源回看仅提供原有看图功能。M6 测试包不含此功能。

## 局部搜图

想找更多帆船参考时，可以只框住船，减少画面中落日和倒影的影响。

1. 用已配置本地模型的环境[启动 AI 桌面版](#启动-ai-桌面版)。在网格展开 **AI 搜图**，选好模型，首次使用先点 **更新索引**。每套模型的索引独立。
2. 双击普通素材，点 **局部提色**，拖框并松开。底部出现主色后，点 **局部搜图**。仅框选和提色无需模型。
3. 成功后[网格按相似度展示整张图片](docs/benchmarks/m7-04-results.png)，自动排除来源素材。可继续按文件夹、关键词、标签或颜色缩小范围，或调整返回数量。
4. 想保留刚才框选的部分，在清除搜索前点 AI 栏的 [**原选区上板**](docs/benchmarks/m7-08-results.png)。即使选中了其他结果，或没有匹配图，也能把原选区放入参考板。按 `Ctrl+S` 保存。点 **清除 AI** 会收起这个入口，保留普通筛选。

查看[从蓝橙配色找图到衣袖明度练习的完整示例](docs/benchmarks/m7-08.md)。

![在「落日归帆」中框住帆船，点击底栏的局部搜图](docs/benchmarks/m7-04-selection.png)

搜索时可点 **取消搜图** 保留选区和颜色。重画、按 `Esc` 退出框选、切图或切库会让本次请求失效。缺少模型、尚无索引或首次编码失败时，大图会显示原因，保留选区供调整或重试。

每次查询只在本机临时编码选区，不新增素材，也不替换整图向量。结果来自当前模型已索引的整图，无法标出相似物体的位置，小物体也可能被背景影响。详见[双模型对照和试用步骤](docs/benchmarks/m7-04.md)。M6 测试包不含此功能。

## 把选区放入参考板

1. 双击普通素材，点 **局部提色**。拖框并松开，等主色出现后点底栏的 [**放入参考板**](docs/benchmarks/m7-05-selection.png)。[窄窗](docs/benchmarks/m7-05-narrow.png)中按钮显示为「上板」。全程无需 AI 模型。
2. 参考板已打开时，选区会加到当前画布。还没打开时会新建一块草稿，只带入这块选区。想加入已有的板，可先打开并切换到目标板。回到大图重画矩形，就能继续添加同一张图的其他局部。
3. 拖动、缩放、拉伸、翻转或旋转各个图块。按 **Ctrl+S** 保存布局和选区。图块引用库内原图，不会生成新的素材。要换选区，可移出旧图块后重新框选。
4. 双击局部图块，或单选后右键点 **回看原图选区**。独立窗口会在[整张原图上高亮这个位置](docs/benchmarks/m7-05-source.png)。点 [**聚焦选区**](docs/benchmarks/m7-05-focus.png) 查看细节，按 `Esc` 返回。即使当前筛选隐藏了来源素材也能回看。

![从同一张落日归帆中分别框选船和太阳，保存后重新打开参考板](docs/benchmarks/m7-05-board.png)

局部图块沿用[参考板的回收站与占位规则](#用参考板摆放绘画素材)。选区随整库备份恢复。可用 `python -X utf8 -m scripts.preview_palettes` 启动临时插画库，关闭调色盘窗口后用「落日归帆」试用。详见[验收记录](docs/benchmarks/m7-05.md)。

## 用明度分析比较构图

双击普通素材，点大图左上方的 **明度分析**。要单独观察局部，先[把选区放入参考板](#把选区放入参考板)，单选已载入的图块，右键选 **明度分析**，或在画布上按 `L`。这两种入口都无需模型。

![参考板中保留左侧整图，右侧帆船局部显示三阶明度和构图线](docs/benchmarks/m7-07-board.png)

1. 默认进入[灰度](docs/benchmarks/m7-07-preview.png)。点 **三阶** 看大块明暗，点 [**五阶**](docs/benchmarks/m7-07-five.png) 区分更接近的色调。点 [**原图**](docs/benchmarks/m7-07-original.png) 对照原色，保留统计和构图线。分析大图可能需要几秒，按钮带省略号时暂时显示原图。
2. 点 **构图线** 叠加九宫格。面板显示暗、中、亮各占多少可见面积，以及九格平均明度（0–100）。悬停查看两位小数。透明像素不计入面积，半透明按不透明度加权。没有可见像素的格子显示「—」。
3. 参考板只分析选中的图块。局部按选区单独计算。旋转、拉伸或翻转时，构图线跟随图片，面板九格保持原图方向。调节窗口不透明度不会改变读数。
4. 在[小窗口](docs/benchmarks/m7-07-board-small.png)可点下箭头[收起统计](docs/benchmarks/m7-07-board-fold.png)。点 **×** 或按 `Esc` 退出，保留当前缩放、位置和图块变形。切图、切库、改选图块也会退出。大图的局部提色与明度分析一次只能打开一种，切换时会清除临时选框。

分析不会写入色板或参考板布局。可用 `python -X utf8 -m scripts.preview_palettes` 打开临时库，关闭调色盘窗口后用「落日归帆」试用。另见[桌面验收](docs/benchmarks/m7-07.md)和[明度分析接口](#明度分析接口m7-06)。

## 收藏图片主色

在网格中单选图片或打开大图，右侧[素材详情](docs/benchmarks/r22-inspector.png)会显示一排主色圆点。窗口较窄时，点「素材详情」展开右栏。首次提色在本机完成，无需先提取全库色板。

点圆点右侧的 **调色盘加号** 展开「加入调色盘」，再选颜色和目标盘。只有确认收藏才保存颜色。点上箭头可收起选项，同图再次展开保留勾选和建盘草稿。

| 默认查看 | 展开后选色 |
| --- | --- |
| ![主色圆点和来源链接](docs/benchmarks/r22-color-dots.png) | ![选择三种主色并核对目标](docs/benchmarks/r22-pick.png) |

1. **整组收藏**　不勾选时点「收藏全部」。[第一次收藏](docs/benchmarks/r22-first.png)可直接点「新建并收藏」，默认放入「未分组」，用去掉扩展名的文件名建盘。
2. **挑选几色**　点每行左边的勾选框或小色块，再点「收藏已选」。无需按 Ctrl。点「清空选择」恢复整组收藏。圆点仍可筛选，点列表中的 HEX 可直接复制色值。
3. **另建一盘**　点「修改名称」或「另存新盘」，[在右栏输入盘名](docs/benchmarks/r22-quick.png)。下拉选择分组或直接输入新组名。默认名称遇到同组重名会加上序号。回车提交，点「取消」或按 Esc 保留勾选和原目标。
4. **连续采集**　换图会收起选项并清空勾选，再点「加入调色盘」仍沿用上次的目标。点目标可按组名或盘名搜索。各批按收藏先后追加，每批按主色占比从高到低排列。可以跨图收藏超过五色。
5. **核对与撤销**　同盘只跳过 RGB 完全相同的颜色。「已存」表示当前盘已有该色。例如[勾选三色](docs/benchmarks/r22-collect.png)，其中 `#362339` 已存，实际[新增两色](docs/benchmarks/r22-saved.png)。点「撤销上次」[只移除这两色](docs/benchmarks/r22-undo.png)。整批重复不会覆盖上一次可撤销的记录。

右栏仅支持撤销当前会话、当前目标盘最近一次新增的色块。切换到其他盘、重新开库或盘已被修改后，旧操作不能再撤销。撤销首次收藏会保留空盘。收藏随素材库备份，重新提色和删除原图都保留已收藏的颜色。

## 整理调色盘

在[素材库左栏](docs/benchmarks/r22-inspector.png)点「调色盘」。单击组名查看[组内各盘的配色预览](docs/benchmarks/r22-group-overview.png)，点一个盘才会打开它。点组名前的箭头可折叠列表。右键或点行尾「…」操作对应的组或盘，数位笔单击也可使用。按 `Shift+F10` 可打开当前行的菜单。

![右键海岸光影分组，组内调色盘仍在右侧显示](docs/benchmarks/r22-group-menu.png)

浏览、移动、改名和导出都不会切换收藏目标。点「设为收藏目标」、切换右栏「存入」或成功新建调色盘后，本机会按库记住目标。

| 要做的事 | 操作 |
| --- | --- |
| 按配色找图 | 在有颜色的盘中点「多色筛选」，[点选 2–5 种颜色](#按多色和占比找图)。查找不会修改盘中色序或收藏目标 |
| 整理分组 | 右键组名可在该组建盘、重命名或解散分组。解散前会要求确认，组内各盘保留并移到「未分组」。[「未分组」菜单](docs/benchmarks/r22-default-menu.png)可新建盘或分组，系统保留的组名不能修改或解散 |
| 移动调色盘 | 把左侧盘名或右侧预览行[拖到目标分组](docs/benchmarks/r22-move-drag.png)。松手前可按 `Esc` 取消。也可右键盘名，选[「移到分组」中的目标](docs/benchmarks/r22-move-menu.png)。如果目标组已有同名盘，请先改名 |
| 改名与删除 | 双击左侧的组名、盘名，或选中后按 `F2` 改名。按 `Delete` 会按当前对象进入解散组或删除盘的确认栏，按 `Esc` 取消 |
| 补充颜色 | 点「手动加色」，[输入六位 HEX 和可选色名](docs/benchmarks/r22-add.png)，如 `7CA9B2` 或 `#7CA9B2`。也可点输入框左侧按钮打开选色器。重复或无效时保留输入 |
| 调整色序 | 拖动色块排序，或[右键色块](docs/benchmarks/r22-swatch-menu.png)前移、后移、移到最前或最后。双击色块或按 `F2` 命名，留空则显示 HEX。用 `Ctrl+C` 复制 HEX |
| 查看原图 | 点击下方来源文件名[查看原图](docs/benchmarks/r22-trace.png)，按 `Esc` 返回。显示「来源在回收站」时请先恢复素材。手动色与来源已永久删除的颜色均显示「无关联原图」 |
| 移除与撤销 | 点「移除」或按 `Delete`，用「撤销移除」或 `Ctrl+Z` 恢复最近一次移除的颜色和位置。换盘、关闭窗口或继续修改该盘后失效。删除整个盘需确认名称和色数，无法撤销 |

## 导出到 CSP 和 Photoshop

打开需要导出的调色盘，点「导出 .aco」，[检查色带顺序](docs/benchmarks/r22-aco.png)后选「选择位置并保存」。空盘不能导出。请选择素材库和备份以外的位置，替换同名文件需再次确认。一个文件保存一个盘的 RGB 与色名，未命名时使用 HEX，不含图片、来源路径或分组结构。

- 在 [CLIP STUDIO PAINT 的色板面板](https://help.clip-studio.com/en-us/manual_en/300_color/Color_Set_palette.htm)中，打开菜单，选「载入色板」并选择文件。
- 在 [Photoshop 的色板面板](https://helpx.adobe.com/cn/photoshop/using/customizing-color-pickers-swatches.html)中，选「导入色板」。使用追加方式，保留原有色组。

用同一份[黄昏八色样本](docs/benchmarks/Iris-黄昏-8色.aco)在 CSP EX 5.0.2 和 Photoshop 2026 实测，回导后八位 RGB、顺序与中文色名一致。详见[逐色验收](docs/benchmarks/r22.md)。

## 用色板找参考图

1. 点击搜索栏的 **颜色**，在[下拉选色板](docs/benchmarks/r13-quick-picker.png)中点常用色块或渐变区，图片会立即按选色筛选。竖条调色相，方块左右调饱和度、上下调明度。拖动后松手即可查看结果。
2. 也可输入六位 HEX，带或不带 `#` 均可。填完整就开始搜索。点输入框右侧的彩色圆环可打开 RGB 取色器。单击素材详情里的主色同样可以筛选。
3. **准确度** 可以按需调整。向右缩小颜色范围，最右端只匹配相同色值。向左可找到更多相近颜色。默认 Lab 容差为 15，可调范围为 0–100。
4. 按 `Esc` 或点击面板外保留结果，再点「颜色」可继续试色。点「×」只解除颜色筛选，保留关键词、文件夹、标签、评分及 AI 搜图。搜索栏「清除」会重置全部普通筛选。回收站不显示颜色入口。

**图片没搜到时**　颜色搜索使用已提取的主色，命中任意一种即可。单选素材时，Iris 会在后台读取或提取该图的主色。如果全库已提取数小于总数，点「提取色板」补齐，完成后会刷新当前颜色结果。底栏可查看进度、取消和失败详情，取消会等待当前图片完成。

[查看实测效果](docs/benchmarks/r13-quick-full.png)　运行 `python -X utf8 -m scripts.preview_palettes`，关闭调色盘窗口，在「颜色」中输入 `#D9856B`，默认准确度下可从 13 张合成图中找到 4 张黄昏插画。

主色按不透明度加权，全透明图片记为已处理且没有主色。高色数图片使用抽样估计，细小色点可能没有进入色板。按解码后的 sRGB 数值计算，暂未单独转换嵌入式 ICC 配置。屏幕上的整数占比会因舍入略有误差。

### 按多色和占比找图

适合找主色和点缀色比例接近的参考图。需要补齐色板时，在「颜色」中点「提取色板」。查询只读取已有的代表色。桌面功能随当前源码提供，M6 便携包仍使用单色筛选。

1. 在[调色盘](docs/benchmarks/m7-02-manager.png)中点「多色筛选」，按希望对照的顺序点击色块，再点一次可取消选色。长调色盘可以水平滚动。也可以从顶部「颜色 → 多色筛选」进入，输入六位 HEX 或点击左侧色块取色。已有的单色条件会填入第一行。
2. 为每种颜色分别填写容差和占比上下限。「添加颜色」最多加到 5 项。容差为 0 时要求色值相同，默认 15。占比可填小数，`20` 表示 20%。每项都要匹配不同的代表色。上下限含端点，所有下限之和不能超过 100%。可留出面积给其他颜色。
3. 点「查找素材」。原有排序、关键词、文件夹、标签和评分继续生效。结果下方按条件顺序显示命中色与估算占比。缩略图太窄时只显示色块，悬停或打开右栏「素材详情」可核对实际 HEX 和占比。
4. 点条件色块或「编辑」修改组合。点旁边的「×」仅清除颜色条件。点搜索栏「清除」重置全部普通条件，保留当前普通文件夹。单击右栏主色可切回单色筛选。智能文件夹暂不保存多色组合。

**试用黄昏配色**　在项目根目录运行 `python -X utf8 -m scripts.preview_palettes`。临时库的 13 张合成图已提色。打开「黄昏」调色盘，依次点选「霞光」「倒影」「晚霞」，保持容差 15，分别填入 20%–40%、5%–35%、5%–40%。应找到落日归帆、暮色灯塔、晚霞松影和日落小屋。

![从黄昏调色盘选择三种颜色并设置占比](docs/benchmarks/m7-02-search.png)

![四张结果与右栏中的目标色、命中色和可见占比](docs/benchmarks/m7-02-results.png)

普通筛选显示当前文件夹和其他条件范围内待提色数量，AI 排名时标明全库待提色数量。「提取色板」始终补齐全库可见素材。全透明图提色后没有主色。占比按整图可见面积估算，细小色块可能未进入前五个主色。

## 查找近似重复图片

1. 在回收站以外的视图点击顶栏「查重」，选择最大指纹差异，点击「扫描全库」。扫描范围包括所有已导入且未移入回收站的素材，不受当前筛选影响，无需 AI 环境。
2. 首次扫描生成本地指纹。取消后可再次扫描，已完成的指纹会保留。原图损坏时查看「失败详情」，修复后重新扫描。最大差异默认 6 位，可选 0–16 位。即使差异为 0，两张图片也可能不同。
3. 窗口显示候选总数，按差异从小到大最多展示 200 对。暂不支持翻到第 201 对，素材和条件不变时重扫会返回相同结果。用「上一对」「下一对」或左右方向键切换。滚轮缩放，拖动平移。对比图长边上限 1,440 像素，细节有疑问时可回到主界面查看原图。
4. 保留两张可直接跳到下一对。只有点击指定图片下的「移入回收站…」并再次确认，才会移动那一张。涉及它的其他候选会从当前列表移除。可从回收站恢复，查重窗口没有永久删除操作。

## 用智能文件夹保存常用筛选

1. 在全部素材或某个普通文件夹里设置筛选。例如，选择「海岸线」文件夹、标签「剪影」、评分「4 星」。
2. 点击左栏「智能文件夹」旁的「＋」。在[规则窗口](docs/benchmarks/m5-01-rule.png)填写名称，核对范围和条件，点「保存并打开」。至少选一个普通文件夹或设置一项筛选。智能文件夹指定范围时只查直接归入的素材，独立于父文件夹浏览偏好。
3. 从左栏下拉菜单切换规则。打开时按当前库里的素材重新匹配，编辑标签、评分或移动到回收站后会刷新。其他窗口的改动可按 `F5` 读取。主色只匹配已提取色板的图片。打开规则会退出 AI 搜图，排序和 AI 排名不写入规则。
4. 临时调整顶部筛选后，名称旁出现 `*`。重新打开可恢复原条件，点击「＋」可另存为新规则。在菜单的「编辑或删除…」中可修改或删除已有规则。删除规则保留素材及原有归类。若原范围已被删除，请重新选择范围，同名新文件夹不会自动接替。

## 用参考板摆放绘画素材

1. 直接点左栏「参考板」，打开最近保存的板或[空白画布](docs/benchmarks/r16-hover.png)。空板中央的「浏览…」可以选择本地图片导入当前库。如果事先选了图片，会用这些图片新建一块板。参考板和素材网格可同时操作。最小化主窗口后，参考板仍可独立使用。需要让它显示在绘画软件上方时，按 `Ctrl+T` 置顶。
2. 从网格拖一张或多张图到画布，归类保持不变。也可从资源管理器拖入本地图片，Iris 会先复制导入当前库，同图可选择复用、恢复或保留两者。详见[拖入说明](docs/folder_drops.md#参考板)。
3. [单选一张图](docs/benchmarks/r16-transform.png)，拖四角等比缩放，拖边中点调整宽度或高度，拖圆形手柄自由旋转，按住 Shift 以 15° 为步长旋转。右键可翻转、重置变形、调整层级或移出。按住 Ctrl 点击多选，Ctrl 加滚轮缩放所选。画布内按 Delete 只移出图块。
4. 鼠标移到窗口顶边，在图钉左侧点击或拖动[不透明度滑条](docs/benchmarks/r16-opacity.png)，可在 20% 到 100% 之间调节整个参考板窗口。向左拖能看到下方的绘画软件，拖到最右端恢复不透明。移开鼠标后顶栏自动收起。
5. 拖动空白平移，滚轮缩放视图。调整窗口大小时，画布左上角和图片比例固定。若有图片超出窗口，按 `F` 适应全板。按 `Tab` 切换面板，`F11` 全屏，`Ctrl+T` 置顶。按 `Ctrl+S` 保存名称、位置、缩放、拉伸、翻转、旋转和层级。
6. 素材移入回收站后，参考板保留[占位](docs/benchmarks/m5-03.png)。同一窗口恢复素材后图片会重新显示，其他窗口变更可刷新参考板。永久删除后占位仍保留，可手动移出。删除参考板需确认，库内原图和其他参考板均保留。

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

`LibraryService.open` 首次打开第 1 至 13 版数据库时，会将原数据库备份到库内 `backups/`，再自动升级到第 14 版。需要事先确认时使用 `open_desktop`。库 UUID 和 `library.json` 格式版本不变。旧版程序无法打开升级后的数据库。库内备份仅含 SQLite 数据，完整备份还需保留清单和原图。

### 智能文件夹与参考板

下面的示例在临时库里保存动态筛选和一张图的布局，再重开核对。后续编辑用 `dataclasses.replace` 修改读回的记录，并保留服务返回的最新 `revision`。若另一窗口已更新记录，请重新读取后再编辑。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image
from iris.services import (
    AssetQuery, Board, BoardItem, BoardService, ImageRegion, ImportService, LibraryService, SmartFolderService,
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
    detail = BoardItem(uuid4(), asset.id, 380, 80, 1, 0, 1, region=ImageRegion(10, 5, 60, 40))
    board = BoardService(library).save(Board(uuid4(), "构图", 0, (item, detail)))
    reopened = LibraryService().open(library.root)
    assert BoardService(reopened).get(board.id) == board
```

`BoardItem.region` 默认为 `None`，表示整图。局部使用[转正后的原图坐标](#局部提色接口m7-03)。创建图块后，来源和选区固定。首次保存新选区会校验原图摘要和边界，桌面端在后台执行。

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
| `AssetQuery(color=ColorFilter("#D67E6A", tolerance=15))` | 作为 `query` 传给 `AssetService.list_assets` 或 `SearchService` 的四种查询，和其他条件取交集 |

### 双色占比检索（M7-01）

以下接口仅在当前源码中可用。使用已打开的 `library`，先按需[补齐色板](#用色板找参考图)。查询只读整图色板，不触发提色或加载模型。

```python
from iris.services import ColorFilter, ColorRange, PaletteService

blue = ColorRange(ColorFilter("#173A62", tolerance=0), 0.70, 0.90)
orange = ColorRange(ColorFilter("#EE8940", tolerance=0), 0.10, 0.30)
page = PaletteService(library).search_pair(blue, orange, offset=0, limit=100)
print("命中", page.total, "尚未提色", page.pending)
for hit in page.items:
    print(hit.asset_id, hit.first.hex, hit.first.weight, hit.second.hex, hit.second.weight)
```

每个条件的占比区间默认 `0–1`，含两端。容差沿用单色筛选。两种颜色必须命中不同的代表色，其他颜色可以占据剩余面积。调换示例中的两个占比区间即可找橙色为主、蓝色点缀的图片。占比以整图可见面积为准，小色块可能未进入前五个代表色。

每张图最多返回一次，按导入时间从新到旧排列，同时间按素材 ID 升序。`limit` 取 1–500。`pending` 只统计全库可见且尚未提色的图片。全透明图提色后无命中，也不再计入 `pending`。M6 测试包不含此接口。

### 多色查询接口（M7-02）

使用 `AssetQuery.color_ranges` 传入 2–5 项元组，留空表示清除组合。它和单色 `color` 互斥。排序、文件夹及分页参数与普通列表一致。返回的 `matched_colors` 按查询顺序排列，`page.pending` 统计同一文件夹内符合其他条件的待提色素材。以下代码可在已打开的 `library` 上独立执行。

```python
from iris.services import AssetQuery, AssetService, ColorFilter, ColorRange

query = AssetQuery(color_ranges=(
    ColorRange(ColorFilter("#D9856B"), 0.20, 0.40),
    ColorRange(ColorFilter("#372339"), 0.05, 0.35),
    ColorRange(ColorFilter("#C76766"), 0.05, 0.40),
))
page = AssetService(library).list_assets(query=query, order="name", limit=96)
print("命中", page.total, "待提色", page.pending)
for asset in page.items:
    print(asset.image.name, [(c.hex, f"{c.weight:.2%}") for c in asset.matched_colors])
```

### 局部提色接口（M7-03）

从 `iris.services` 导入 `ImageRegion` 和 `PaletteService`。对已打开的库和可见素材调用 `PaletteService(library).extract_region(asset_id, ImageRegion(460, 72, 803, 370))` 可复现上图「落日归帆」的选区。四个参数依次为转正后原图的左、上、右、下像素边界，含左上、不含右下。空矩形和越界输入会引发 `ValueError`。返回值为按占比排序的 `ColorSwatch` 元组，全透明返回空元组。该调用同步校验并解码原图，桌面端在后台执行。

### 明度分析接口（M7-06）

对已打开的库和可见素材调用 `ImageService.lightness`。默认分析转正后的整图，传入 `region` 可单独分析选区。参考板图块可直接传入保存的 `item.region`。下面使用[「落日归帆」对照图](docs/benchmarks/m7-06.md)中的帆船选区。

```python
from iris.services import ImageRegion, ImageService

images = ImageService(library)
whole = images.lightness(asset_id)
boat = images.lightness(asset_id, "five", region=ImageRegion(195, 92, 451, 435))
print(whole.stats.mean, boat.stats.mean)  # 整图约 69.52，帆船约 48.80
if boat.stats.areas is not None:
    print(f"帆船暗部 {boat.stats.areas.dark:.2%}")  # 37.64%
print(boat.stats.grid[4])  # 中央格约 26.29
```

- `gray`、`three`、`five` 分别输出连续灰度、三阶和五阶。返回值的 `image` 是保留透明度的 `Raster`，含 `width`、`height` 和 `rgba` 字节。
- 三种模式共享同一统计口径。`mean` 是 0–100 的平均明度，`areas.dark / mid / light` 分别是暗、中、亮占可见面积的比例（0–1）。`grid` 从左上角开始逐行排列九个均值。全透明时均值和占比为 `None`，没有可见像素的格子也为 `None`。
- 调用会同步校验、解码和逐像素分析原图，桌面调用方应在工作线程执行。可传入 `cancel=threading.Event()`，置位后在检查点抛出 `concurrent.futures.CancelledError`。无需模型，不保存分析结果。[大图和参考板](#用明度分析比较构图)共用此接口。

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
| `search.by_region(asset_id, ImageRegion(195, 92, 451, 435), encoder, top_k=20)` | 从 `iris.services` 导入 `ImageRegion`。用已加载的编码器临时编码原图选区，排除来源 UUID。来源可以尚未索引。可传 `cancel=threading.Event()` 请求取消 |

四种查询均接受 `folder_id`、`query`、`top_k`。`query.text` 仍用于元数据关键词过滤。空结果时可先检查 `progress(model)` 和过滤条件。可选依赖 `.[search]` 提供 NumPy 点积，已有模型环境包含 NumPy。未安装时，库内已索引图片可用 Python 3.12 标准库计算。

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

`FolderService.list_folders()` 按上级在前的顺序返回文件夹、直接归类数 `asset_count` 和包含子文件夹的去重数量 `subtree_count`。按文件夹列图时，`AssetQuery(include_subfolders=True)` 可包含后代，服务默认查直接归类。添加或移出素材时传入素材 UUID，返回实际变化的数量。以下示例演示如何在临时库中将一张图归入两个文件夹。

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
