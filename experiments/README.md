科研实验与正式业务代码分离。禁止提交用户原图、模型权重及不具备许可的素材。

- [clip_retrieval](clip_retrieval/README.md) 已完成 M3-01 的 CPU 和 CUDA 检查、离线 CLIP 与 Chinese-CLIP 对比。仅使用内存合成图。查看[实测结果](../docs/benchmarks/m3-01.md)。
- M3-02 的 [verify_storage.py](clip_retrieval/verify_storage.py) 复用上述快照，验证编码器协议、向量写入与整库移动重开。
- M3-03 的 [verify_search.py](clip_retrieval/verify_search.py) 在临时库验证增量编码、双语文本搜图、库内外图片查询、筛选和移动重开。
- M3-04 的 [verify_desktop.py](clip_retrieval/verify_desktop.py) 使用 Qt 事件循环验证两套模型的取消、继续和三种查询。
- M3-05 的 [model_benchmark](model_benchmark/README.md) 生成 216 张固定插画，评测检索质量、延迟和资源消耗。见 [CPU 与 CUDA 实测报告](../docs/benchmarks/m3-05.md)。
- M7-01 的 [verify_color_pair.py](verify_color_pair.py) 在临时库生成 192 张色带图，逐一枚举两块不同代表色的分配，核对服务查询与分页，记录 P50/P95。[复现步骤和数据](../docs/benchmarks/m7-01.md)。
- M7-02 的 [verify_color_ranges.py](verify_color_ranges.py) 在 144 张合成图上枚举 2–5 色完整分配，核对七组检索、计数和分页，记录[耗时与验收结果](../docs/benchmarks/m7-02.md)。只需 Python 3.12 和 Pillow。
- M7-06 的 [verify_lightness.py](verify_lightness.py) 用独立公式核对 8 组样本的三种明度输出、面积与九格均值。只需 Python 3.12 和 Pillow。见[对照图、复现命令和实测结果](../docs/benchmarks/m7-06.md)。
- M7-08 的 [verify_m7.py](verify_m7.py) 在临时素材库里用[六张合成插画](m7_scenes.py)复测配色、局部搜图、上板、分析与定位。支持基础 GUI 环境和两套本地模型。见[截图、耗时和复现命令](../docs/benchmarks/m7-08.md)。
