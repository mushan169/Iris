# M3-01 本地图文检索实验

从项目根目录运行。实验只在内存中绘制 12 张几何图，用 24 条中英文提示词检查两组模型的排序。它不打开素材库，不使用桌面端，也不会自动下载模型。实测数据与许可核查见[实验报告](../../docs/benchmarks/m3-01.md)。

## 运行现有环境

在本机已准备好 `local_data/m3-01` 和 `models/` 后，直接在 PowerShell 运行以下命令。`--probe` 仅验证包版本、设备与矩阵计算，无需模型文件。指定 `--device cuda` 时会明确报告设备不可用，`auto` 在 CUDA 不可用时选择 CPU。

```powershell
$env:PYTHONPATH = "src"
$python = ".\local_data\m3-01\Scripts\python.exe"
& $python -X utf8 -m experiments.clip_retrieval --probe
& $python -X utf8 -m experiments.clip_retrieval --device cuda
& $python -X utf8 -m experiments.clip_retrieval --device cpu
```

输出为 JSON。每个模型各有一组 `zh` 和 `en` 结果，`top1` 和 `top3` 是 12 个查询中的命中数，`ranks` 是目标在各自候选列表中的名次，首位为 1。`median_ms` 是一批图文前向计算耗时中位数。可用 `--models` 指向其他包含相同目录结构的根目录。

## 在新机器上复现

以下为 Windows x64、Python 3.12、CUDA 13.0 构建的安装示例。请在新环境中执行一次。普通素材管理无需这些包。安装前先核对本机设备与[官方构建](https://pytorch.org/get-started/locally/)的兼容性。

```powershell
python -m venv local_data/m3-01
$env:PYTHONPATH = "src"
$python = ".\local_data\m3-01\Scripts\python.exe"
& $python -m pip install --only-binary=:all: -r experiments/clip_retrieval/requirements.txt
& $python -m pip install --only-binary=:all: --index-url https://download.pytorch.org/whl/cu130 "torch==2.12.1+cu130"
& $python -m pip check
& $python -X utf8 -m experiments.clip_retrieval --probe
```

首次获取模型必须经使用者同意。下列两条下载命令会联网访问 Hugging Face，合计约 1.36 GB。已有完整快照时跳过。请保留独立目录与固定版本号，不要混入其他模型、配置或第三方代码。

```powershell
$hf = ".\local_data\m3-01\Scripts\hf.exe"
$clip = "3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268"
$cn = "36e679e65c2a2fead755ae21162091293ad37834"
& $hf download openai/clip-vit-base-patch32 config.json merges.txt preprocessor_config.json pytorch_model.bin special_tokens_map.json tokenizer.json tokenizer_config.json vocab.json --revision $clip --local-dir "models/openai/clip-vit-base-patch32/$clip"
& $hf download OFA-Sys/chinese-clip-vit-base-patch16 config.json preprocessor_config.json pytorch_model.bin vocab.txt --revision $cn --local-dir "models/OFA-Sys/chinese-clip-vit-base-patch16/$cn"
```

[快照清单](../../src/iris/ai/checkpoints.py)包含完整版本号、权重 SHA-256 和配置摘要。配置摘要按文件名升序拼接 UTF-8 文件名、一个零字节和文件 SHA-256 原始 32 字节，再对整体计算 SHA-256。运行前检查两组文件，缺失或不匹配即停止。推理使用离线模式、指定的模型类和 `weights_only=True`。请勿载入来源不明的二进制权重。环境、权重和下载缓存均留在 Git 忽略目录内。

## M3-02 验证编码器和向量存储

[验证脚本](verify_storage.py)需要同一环境中的本地快照和项目源码。在仓库根目录的新 PowerShell 会话中执行以下命令。只使用临时库和一张合成图，无需另外下载模型。

```powershell
$env:PYTHONPATH = "src"
$python = ".\local_data\m3-01\Scripts\python.exe"
& $python -X utf8 -m experiments.clip_retrieval.verify_storage --device cpu
& $python -X utf8 -m experiments.clip_retrieval.verify_storage --device cuda
```

每次按顺序加载两个模型，将中文和英文独立编码结果、单张图片编码结果与 M3-01 的联合推理输出做数值对照。接着移动临时库并重新打开，核对两条记录的模型标识、维度和向量字节。这里只核验编码与持久化，检索效果请参考单独的 M3-01 对比实验。

## M3-03 验证增量编码和相似度检索

使用同一环境和已授权的快照，在仓库根目录运行[检索验证脚本](verify_search.py)。

```powershell
$env:PYTHONPATH = "src"
$python = ".\local_data\m3-01\Scripts\python.exe"
& $python -X utf8 -m experiments.clip_retrieval.verify_search --device cpu
& $python -X utf8 -m experiments.clip_retrieval.verify_search --device cuda
```

每次在临时库导入 12 张几何图。每个模型先编码 5 张、再补齐余下 7 张，并检查第三次调用没有重复工作。对 24 条中英文查询和 12 条库内图片查询逐项复算点积与完整排序，检查每张外部原图都能找到库内副本。最后验证按标签过滤后的第一名、整库移动和卸载模型后复用向量。控制台打印两种语言的首位命中数。几何图只用于检查检索流程，真实绘画质量另行评估。

## M7-04 验证局部搜图

在已配好两套快照的环境运行 [verify_region.py](verify_region.py)。脚本只读本地模型，在临时库中将带 EXIF 方向的原图选区与独立样图逐像素对照，再检查整图排名、筛选、来源排除和查询前后库文件摘要。无 CUDA 时只运行 CPU 命令。见[实测记录](../../docs/benchmarks/m7-04.md)。

```powershell
$env:PYTHONPATH = "src"
.\local_data\m3-01\Scripts\python.exe -X utf8 -u -m experiments.clip_retrieval.verify_region --device cpu
.\local_data\m3-01\Scripts\python.exe -X utf8 -u -m experiments.clip_retrieval.verify_region --device cuda
```

## M3-04 桌面与模型联合验证

在已有模型环境中首次加入 Qt 和 Iris 后运行[验证脚本](verify_desktop.py)。本机已完成安装，其他机器须先完成上文的运行库和快照准备。没有 CUDA 时只执行 CPU 验证。

```powershell
$python = ".\local_data\m3-01\Scripts\python.exe"
& $python -m pip install --only-binary=:all: PySide6==6.12.1
& $python -m pip install --no-index --no-deps --no-build-isolation -e .
& $python -m pip check
& $python -X utf8 -m experiments.clip_retrieval.verify_desktop --device cpu
& $python -X utf8 -m experiments.clip_retrieval.verify_desktop --device cuda
& $python -m iris
```

脚本使用 Qt 离屏模式。对两套模型分别在 12 张合成图上进行索引、取消、续跑、文本查询、库内外图片查询，最后关闭窗口。仅替代文件选择框的输入，推理与查询使用真实应用服务。
