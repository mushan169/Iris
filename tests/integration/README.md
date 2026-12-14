在 Conda `iris` 环境运行 `python -m pytest -q tests/integration -rs`。M1-01 使用 `tmp_path` 验证素材库创建、移动、格式与数据库检查、并发创建和写入失败回滚。Windows 链接测试需要临时目录允许创建 NTFS 联接和硬链接。禁止操作真实素材库。

M1-02 使用合成图片验证资产登记、并发查重、完成与失败状态、旧库迁移及回滚。测试在临时目录模拟最终文件落盘。格式和损坏图片用例见 [test_images.py](../unit/test_images.py)。
