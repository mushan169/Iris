# Qwen3-VL-Embedding-2B 在 Iris 中的本地检索对比

2026-12-25，Windows，RTX 5070 Ti Laptop，PyTorch 2.12.1+cu130，Transformers 4.57.6。结论仅适用于这批合成插画。保留 Chinese-CLIP 作为桌面中文默认模型。Qwen 的英文首图命中和以图搜图前十召回值得在真实绘画上复验，现有证据不足以支持全库切换。

## 检索质量

沿用 [coast-v1 场景](../../experiments/model_benchmark/scenes.py) 的 216 张合成图。每种语言 54 条主体、光照和位置组合查询，另有 12 条主体与画法查询。以图搜图共 54 次，排除自身。首图命中指第一张满足该查询的所有标注条件。Recall@10 先对每条查询计算前十张覆盖的相关图片比例，再取平均。未使用个人素材、标签过滤或重排。

| 模型 | 中文首图 / 66 | 英文首图 / 66 | 以图首图 / 54 | 中文 Recall@10 | 英文 Recall@10 | 以图 Recall@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chinese-CLIP | 32 | 25 | 13 | 75.42% | 59.09% | 79.01% |
| CLIP | 6 | 26 | 21 | 7.03% | 68.60% | 88.89% |
| Qwen 默认指令 | 24 | 30 | 8 | 74.16% | 73.44% | 93.21% |
| Qwen 绘画检索指令 | 29 | 31 | 8 | 75.63% | 74.45% | 93.21% |

Qwen 的两次实验使用相同的图像编码设置，第二次只为文本增加英文任务指令，强调主体、位置、光照、颜色和绘画风格。该指令参考了测试集的构成，未在独立测试集上验证。以图搜图时，Qwen 前十张找回更多相关图，但第一张更少命中。前十召回与第一张是否有用应分开评估。

## 成本

| 模型 | 维数 | 单图编码中位耗时 | 文本编码中位耗时 | PyTorch 分配显存峰值 |
| --- | ---: | ---: | ---: | ---: |
| Chinese-CLIP | 512 | 32.4 ms | 20.3 ms | 763.6 MiB |
| CLIP | 512 | 36.8 ms | 11.0 ms | 619.5 MiB |
| Qwen 默认指令 | 2048 | 273.3 ms | 166.8 ms | 4111.8 MiB |
| Qwen 绘画检索指令 | 2048 | 276.7 ms | 173.1 ms | 4111.8 MiB |

每个模型独立进程，图像与文本各预热一次，逐条编码，结果回传 CPU。仅测编码，不含启动、文件解码、SQLite 写入和排序。测试期间机器还有其他任务，计时只作量级参考。模型分别使用 Iris 现行 float32 CLIP 适配器与 Qwen 的 bfloat16 主干，最终向量均归一化为 float32。完整维数下，Qwen 每张向量占 8 KiB，现有两模型各 2 KiB。即使降至相同维数，也要独立建索引。

## 复现

[Qwen 官方模型卡](https://huggingface.co/Qwen/Qwen3-VL-Embedding-2B) 和[参考实现](https://huggingface.co/Qwen/Qwen3-VL-Embedding-2B/blob/9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda/scripts/qwen3_vl_embedding.py)说明了指令与池化方式。实验使用固定快照 `9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda`，权重 SHA-256 为 `c73fa9caeddeb3ff831d46c085a7a5708343248ca777e90f2d486964464509c1`。本机无 torchvision，使用快照模板、Qwen2TokenizerFast 和 Qwen2VLImageProcessor 处理静态图文，无视频输入。320 × 320 图片使用 16 像素分块和 2 × 2 合并，得到 100 个图像令牌。取最后一个令牌的隐藏状态并归一化。

在模型已准备好的 AI 环境中运行[对比脚本](../../experiments/model_benchmark/compare_qwen.py)。脚本只读本地快照，独立计算相似度，不写素材库。完整统计见[实验结果](qwen-vl.json)。

```powershell
foreach ($name in 'chinese','clip','qwen','qwen-task') {
    .\local_data\m3-01\Scripts\python.exe -m experiments.model_benchmark.compare_qwen $name
}
```
