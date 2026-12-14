# Iris · 智能视觉资产管理系统

面向绘画学习者、插画师和视觉创作者的本地优先桌面素材管理工具。

**当前状态：阶段 0 / v0.0.1，工程骨架与规划；未实现素材库、CLIP 推理等正式功能。**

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
| [决策记录](docs/decisions/0001-baseline.md) | 当前架构选择及权衡 |
| [AGENTS.md](AGENTS.md) | Codex / AI 编程协作约束 |
| [软著准备](docs/copyright/README.md) | 证据留存和材料规划 |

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

Conda 根据 [environment.yml](environment.yml) 安装 Python 3.12 和 pip。pip 按 [pyproject.toml](pyproject.toml) 中的声明安装项目及依赖。只运行无 Qt 的单元测试时，可将安装命令中的 `.[gui,dev]` 换成 `.[dev]`。

日常开发时，在新终端激活环境后即可运行测试或启动应用。

```powershell
conda activate iris
python -m iris --version
python -m pytest -q
python -m iris
```

若终端未启用 Conda 激活功能，可直接运行 `conda run -n iris python -m pytest -q` 或 `conda run -n iris python -m iris`。IDE 请选择 Conda 环境 `iris` 的解释器，避免继续使用旧的 `.venv`。

当前 GUI 仅为启动骨架，无素材导入或 AI 功能。暂不安装 PyTorch/CUDA/FAISS，V0.3 再按实际兼容性选型。

## 开发流程

默认分支为 `main`。开始工作前，在工作区干净的 `main` 上执行 `git pull --ff-only` 同步远端。提交前用 `git diff --cached` 核对暂存内容，确保不包含个人素材、模型权重、数据库或密钥。

阅读需求和里程碑 → 定义单个可验收任务 → 编写实现与测试 → 本地验证 → 更新文档及日志 → Git 提交。不要一次实现所有功能。

下一任务：M1-01（素材库目录与元数据初始化），详见 roadmap。
