<div align="center">

# Dorothy

**从经历中学习的本地桌面伙伴 · A local-first desktop companion that learns from experience**

### [下载 Windows x64 免安装版 · v2.4.0](https://github.com/oppenheimerscott22-cyber/Dorothy/releases/download/v2.4.0/Dorothy-2.4.0-windows-x64.zip)

[发布说明与 SHA-256](https://github.com/oppenheimerscott22-cyber/Dorothy/releases/tag/v2.4.0) · [专号值守与记忆](continuity/README.md) · [便携版构建与验收](packaging/README.md)

![Windows](https://img.shields.io/badge/Windows-x64-0078D4)
![Python](https://img.shields.io/badge/Python-3.14-3776AB)
![WPF](https://img.shields.io/badge/WPF-.NET%2010-512BD4)
![CPU](https://img.shields.io/badge/inference-CPU-13795b)
![Version](https://img.shields.io/badge/desktop-2.4.0-173b37)
[![MIT](https://img.shields.io/badge/license-MIT-13795b)](LICENSE)

简体中文 · [English](README.en.md) · [更新记录](CHANGELOG.md) · [报告问题](../../issues/new/choose)

</div>

> **只想直接使用？** 下载上面的 ZIP，右键“全部提取”，打开解压后的 Dorothy 文件夹，双击 **Dorothy.exe**。无需安装 Python、.NET 或 PyTorch。请勿只复制 EXE，也不要下载 Source code 代替。

便携版默认每天向 GitHub 检查一次正式版，后台下载并核对 SHA-256，正常退出、下次启动时备份并试读档案，成功后切换。点击「版本与更新」可关闭自动检查。更新请求不发送聊天或记忆。

## 2.3 + 2.4 联合更新 · 同一个人，不同话题

**有时我想让你听我说，有时我想听你的建议。你能从相处中分辨吗？** 在 2.4.0 按 **Ctrl+3**，打开「情境与巩固」，也可以直接问「你在不同情况下会怎么回应？」「我们相处久了有什么变化？」「你睡醒后学到了什么？」。

![Dorothy 2.4.0 · 合成档案，证据不足时保留原判断](continuity/context-preview.png)

- **分清话题。** 同一个联系人在两个情境里的确认和纠正反复呈现相反趋势，才按情境调整原来的回应概率。一次需要核对的误解优先，不和话题偏好重复加权。QQ、抖音私信分别选择加入，默认关闭。
- **回头核对。** 先记录判断，再用之后 12 条新的桌面反馈检验。相处史能显示支持、反转、证据不足和到期搁置，不把沉默当成不喜欢。
- **睡醒再验证。** 醒来整理回访时的精力、负荷预测偏差。只有新观测胜过原来的两种预测才采用修正，既不改身体，也不额外抽取动作。

**沿用原个体，也可以新建一个空白个体。** 从 2.2 升级时先正常关闭旧值守面板。睡眠时经历只读，撤回评价后原话仍留在本地。改显示号或换联系人不会重置对方的拒收。40,202,627 个共享参数和每个对象 2,270 个可学习参数均不变。受控实验显示话题可以改变选择，但睡醒修正对全部合格回访的平均收益仅约 0.062%。这些不是对真人相处质量的测量。

[实验结果与复验](continuity/SITUATED.md) · [中文反馈](continuity/LANGUAGE230.md) · [睡醒修正](continuity/CONSOLIDATION.md) · [四轮未接入的 V6A 研究](research/v6a/README.md) · [独立验收版构建](packaging/README.md)

## 2.1 + 2.2 联合更新 · 经历学习、自我认知与自主目标

**她能说清自己在哪件事上理解错了吗？** 按 **Ctrl+3** 打开「生长」，或直接问「你怎么看自己？」「你现在有什么目标？」。如果没有足够的经历，她会如实说明。一次明确的纠正可以留下一个待核对的目标；只有你重新提到相关话题，她才有机会核对。你可以叫停，也能点编号找到原话并排除它。

![Dorothy 2.2.0 · 在合成档案中查看一件事从纠正到确认的过程](continuity/self-preview.png)

**经历也能改变本地预测。** 每位联系人新增一个 1,826 参数的小型神经网络，和原有 444 个系数一起工作。新网络先旁观，反复预测得更准才参与。反馈则单独比较两种回应的表现。它们都不负责改写生理状态、指定人格、为价值观打分或开启账号权限。

[怎么使用、证据与局限](continuity/JOINT.md) · [非线性网络的留出试验](continuity/EXPERIENCE_NET.md) · [模型卡](MODEL_CARD.md) · [在线演示](https://oppenheimerscott22-cyber.github.io/Dorothy/#goals)

## 其他功能与早期试验

**2.0 · [持续学习与个体成长](continuity/README.md#个人适配)**：按 **Ctrl+3** 打开「生长」。个人权重从零开始，先预测下次回访时的精力和负荷变化，再用实测误差修正。积累足够证据后，经历能改变她下次先倾听还是给出思路的概率。每位对话对象单独积累，可查看来源、暂停或重新开始。没有预设人格、价值排序或偏好的动作。

**这和多给语言模型一段历史有什么区别？** 关掉云端，保持同一个身体状态、输入和随机数，只切换个人适配，桌面模型也能改选。120 轮合成相处中有 12 次这样的差异。它说明机制有作用，不代表回应更好。[内部结构、对照实验和失败案例](continuity/GROWTH.md)

**[2.0 模拟年复核](continuity/GROWTH_FOLLOWUP.md)**：同一份第 180 天的档案走两种后续规律，到第 365 天，两个个体各自的倾听概率平均相差 10.87 和 12.33 个百分点。稳定条件下 23/24 个探针保持相对方向，变化条件下 18/24 个反向。短期对照没有出现反转。这是两份合成档案，不是 24 位用户。

![2.0 个人适配 · 使用合成档案的桌面实测](continuity/growth-preview.png)

**1.9 · [记忆星图](continuity/README.md#记忆星图)**：从左侧打开或按 Ctrl+8。查一条原话，沿相连片段回看来源。不同日期的独立经历能加强线索，久未出现的线索会淡出但不会被删除。不同说法会并列待核对，不自动认定哪条正确。

![记忆星图 · 使用独立合成档案的桌面实测](continuity/atlas-preview.png)

**1.8 · [环境管理中心](continuity/README.md#环境管理中心)**：与 1.9 合并发行。可查 Edge、FFmpeg、ComfyUI Desktop 版本，逐项确认升级或修复，选择新装位置、校验 H3 权重，设置本机制片时段和空闲门槛。只聊天无需安装这些工具。

**公开创作**：打开「专号与创作 · 2.4」，可分别开启观看、生成评论、自主选题与制作、公开发布。她从过滤后的字幕和公开经历里找素材，不再从候选句里选评论，也不再等你挑一条 MP4。由本地决定是否行动；文字交给已开启的语言服务，制片另需本机 ComfyUI MiniMax H3 和 FFmpeg。默认关闭，旧权限不自动升级。真实账号仍需单独联调。详见[使用说明](continuity/README.md)。

已有「版本与更新」的版本请优先使用内置更新，正常退出后重新打开。没有内置更新时，先备份并退出，将新版解压到全新目录。首次运行前，把旧版完整的 local 文件夹复制到新版 Dorothy.exe 旁边（不是 local/local），保留原目录。请使用同一 Windows 账户。以后始终启动最外层 Dorothy.exe。

Windows 桌面应用，C# / WPF 界面 + Python / PyTorch 本地引擎。这个项目研究一个问题：**同样的基础模型，如果积累了不同的经历，下次会做出不同选择吗？**

[快速上手](Dorothy/README.md) · [七层结构](Dorothy/docs/训练与七层验收.md) · [模型接入](Dorothy/docs/接入模型.md) · [实测与局限](Dorothy/docs/变更与复核.md) · [参与开发](CONTRIBUTING.md)

![Dorothy 初次见面](Dorothy/evidence/01-welcome.png)

## 有什么不同

- 新个体从零经历开始，共用 40,202,627 个已训练参数。每个个体与对象组合另有 2,270 个可学习的个人参数，行为证据和快慢记忆随相处更新，不在每轮聊天时重训主干。
- 代码负责身体、精力消耗、时间与约束；本地模型提供预测。当前自主回应主要在「先听」和「提供思路」之间选择。睡着后，要先明确叫醒才能聊天和进食。
- 云端默认关闭。可选 GPT、Gemini、DeepSeek、GLM 等接口做理解、知识和表达。外部资料先进入待审区，不自动当作个人经历。
- 描述词不是人格参数。实验显示慢记忆会改变部分选择，但没有证明模型具有人类主观体验。[V5E 配对试验](Dorothy_runs/V5E/结论.md)区分了命名、实际显示和后续反应。

## 看一次对话怎样改变下一次选择

~~~mermaid
flowchart LR
  A[输入与身体状态] --> B[情境和过去的经历]
  B --> C[本地预测与动作选择]
  C --> D[本地表达或可选语言服务]
  D --> E{确认显示}
  E -->|是| F[身体消耗与记忆更新]
  E -->|撤回| G[丢弃草稿]
  F -->|下次接触| B
~~~

| 感受与关系 | 外界资料审核 |
|---|---|
| ![关系回顾](Dorothy/evidence/10-relations.png) | ![资料筛选](Dorothy/evidence/27-review.png) |

## 开发者：从源码仓库运行 1.4.0 基线

源码和自有模型权重均以 [MIT 许可](NOTICE.md) 开放。在 Windows x64 安装 Git、[Git LFS](https://git-lfs.com/)、[.NET 10 Desktop Runtime](https://dotnet.microsoft.com/download/dotnet/10.0)、Python 3.14 x64 和 PowerShell 7。在可写的工作目录执行以下命令；已克隆的开发者从仓库根目录的 `git lfs pull` 开始。

~~~powershell
git lfs install
git clone https://github.com/oppenheimerscott22-cyber/Dorothy.git
cd Dorothy
git lfs pull
py -3.14 -m venv .venv
$env:DOROTHY_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $env:DOROTHY_PYTHON -m pip install -r requirements.txt
.\Dorothy\检查环境.ps1
.\Dorothy\release\Dorothy.exe
~~~

首次只用 CPU，不需要 CUDA、Docker、Coze、Qwen 或云端密钥。使用虚拟环境时，每次新开终端先重新设置上面的 DOROTHY_PYTHON。安装依赖与首次下载权重需要联网。主权重约 153 MiB，如果环境校验报 full.npz 摘要不符，先执行 `git lfs pull`。本机验证版本为 Python 3.14.7、NumPy 2.5.2、PyTorch 2.15.0+cpu、Windows Desktop Runtime 10.0.10。

## 代码地图

| 路径 | 职责 |
|---|---|
| [2.4 集成入口](continuity/build_v5f.py) | 在干净副本里接入个人适配、情境与巩固、记忆星图、环境管理和渠道，构建独立验收或标准 ZIP |
| [本地学习](continuity/personal_growth.py) | 证据配对、[个人预测层](continuity/plasticity.py)、[快照与重建](continuity/growth_state.py)、[生长页](continuity/PersonalGrowth.cs) |
| [验证数据](continuity/GROWTH_FOLLOWUP.md) | 真实引擎的合成对照，区分偏好强弱变化、方向反转与测量局限 |
| [src](Dorothy/src) | WPF、进程通信、显示确认、档案与七个页面 |
| [engine](Dorothy/engine) | 从 [core.py](Dorothy/engine/core.py) 进入感知、决策、表达和确认事务 |
| [model](Dorothy/model) | 冻结推理权重、专家路由、CPU 加载与状态恢复 |
| [tests](Dorothy/tests) | 临时档案回归测试，基线 45 组 439 项 |
| [evidence](Dorothy/evidence) | 基线 UI 的 149 项检查、实测报告和截图 |
| [V5E](Dorothy_runs/V5E/复验.md) | 12 组描述词对照、轨迹、重算和模拟请求测试 |

这里提供当前桌面版运行、二次开发及 V5E 复验所需文件，不是从零预训练主干的完整数据集。发行清单和实验记录对应原始基线，不代表后续代码也已通过相同验证。

## 协作与数据

用独立分支和 Pull Request 修改。优先欢迎：本地自由问法识别、跨措辞的经历迁移、可解释的长期学习、外部资料质量和桌面可用性。请使用合成案例，勿上传聊天、个人档案、备份、账号信息或模型密钥。

[贡献指南](CONTRIBUTING.md) · [隐私与问题反馈](SECURITY.md) · [模型卡](MODEL_CARD.md) · [使用许可](NOTICE.md)
