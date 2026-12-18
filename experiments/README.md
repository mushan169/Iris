科研实验与正式业务代码分离。禁止提交用户原图、模型权重及不具备许可的素材。

- [clip_retrieval](clip_retrieval/README.md) 已完成 M3-01 的 CPU 和 CUDA 检查、离线 CLIP 与 Chinese-CLIP 对比。仅使用内存合成图。查看[实测结果](../docs/benchmarks/m3-01.md)。
- M3-02 的 [verify_storage.py](clip_retrieval/verify_storage.py) 复用上述快照，验证编码器协议、向量写入与整库移动重开。
- M3-03 的 [verify_search.py](clip_retrieval/verify_search.py) 在临时库验证增量编码、双语文本搜图、库内外图片查询、筛选和移动重开。
- `model_benchmark/` 预留给后续检索质量、延迟和资源消耗评测。
