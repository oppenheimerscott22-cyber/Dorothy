# Windows 便携版构建与更新

**2.2.0 主入口**：Windows x64 + CPython 3.14.7（含 Tk 9）+ .NET 10 SDK + Git LFS。在根目录运行 `py -3.14 -I -B -X utf8 continuity/build_v5f.py release`。脚本在干净副本上集成个人预测层、经历网络、自我核验与短期目标、星图、环境维护、面板、渠道、运行时与原引擎，校验 ZIP 解压、UI、IPC、隔离演练和模拟升级。参阅[专号使用说明](../continuity/README.md)与[发行工作流](../.github/workflows/portable.yml)。下面直接运行 portable.py 的说明仅用于重现 1.4.2 基线。

维护者执行仓库测试时，先在构建用 Python 中运行 `py -3.14 -I -B -m pip --isolated install --require-hashes --only-binary=:all: --no-deps -r packaging/test-numeric.txt`。发行包的运行环境独立携带 NumPy。详见[个人权重复验](../continuity/GROWTH.md#复验)。本版解压后实测包含至少 187 项界面检查、个人层与反馈闭环、权重恢复、五组兼容性检查与 2.0.1 升级演练。另见[联合版复验](../continuity/JOINT.md)和[非线性网络留出验证](../continuity/EXPERIENCE_NET.md)。

旧版首次升级：先备份并退出，将新版解压到全新目录。首次运行前，把旧版完整的 local 文件夹复制到新版 Dorothy.exe 旁边（不是 local/local），保留原目录。请使用同一 Windows 账户。以后始终启动最外层 Dorothy.exe。

便携版默认每天向 GitHub 检查一次正式版，后台下载并核对 SHA-256，正常退出、下次启动时备份并试读档案，成功后切换。点击「版本与更新」可关闭自动检查。更新请求不发送聊天或记忆。启动器从 .dorothy-updates/active 选择程序，数据始终在最外层 local。备份在 .dorothy-updates/backups，未加密。不要共享整个安装目录。手动回退时先退出、另存整个目录，再在新目录解压旧版并复制兼容的备份为 local；旧备份不含之后的对话。

运行 `python -I -B -X utf8 packaging/test_updates.py` 测试更新保护。构建还用新包生成双档案并模拟版本切换；跨版复测用 `python -I -B -X utf8 packaging/check_migration.py OLD_FOLDER NEW_ZIP v1.4.1`，OLD_FOLDER 是已解压的旧版目录。

桌面用户应直接下载 [GitHub Releases](https://github.com/oppenheimerscott22-cyber/Dorothy/releases) 的 **windows-x64.zip**。以下只用于维护者复现构建。

## 本地构建

准备 Windows x64、Git LFS、CPython 3.14 x64 和 pip、.NET SDK 10.0.400，以及 Visual Studio 中有权随应用分发的 x64 VC++ CRT。在仓库根目录运行：

~~~powershell
git lfs pull
py -3.14 -I -B -X utf8 packaging/portable.py
~~~

脚本在临时目录复制 WPF 源码并固定使用随包解释器，保留原始开发模式。构建器只按发行清单复制引擎和模型，核对 CPython 嵌入包、[11 个 wheel 的摘要](wheels.sha256)和主权重后再打包。发行 EXE 自包含 .NET Desktop；压缩包中的 runtime 文件夹包含 Python 及 app-local CRT。构建缓存与产物位于 .portable-cache 和 dist，不进入 Git。

使用短路径和本地可写的临时目录。首次下载时请允许访问官方 Python、PyPI 和 NuGet。可执行文件的时间戳、编译器和 VC++ 运行库可能不同，不同机器生成的 ZIP 不要求逐字节相同。

## 验收与发布

- 用受限 PATH 及无效的外部 Python 设置验证内置解释器。首次 IPC 回执应显示零对话、云协作关闭、40,202,627 个共享参数。
- 重新解压到包含中文和空格的目录，复测离线引擎，启动随包 EXE 的隔离界面验收。至少通过 149 项，且没有在程序路径生成用户档案。只在全部通过后生成同名 .sha256 文件。
- [发布工作流](../.github/workflows/portable.yml) 将构建与写入 Releases 分成两个任务。手动从普通分支运行只生成测试产物。升级时需同步修改版本、标签条件、压缩包名和发布说明，用新标签，避免重写已发布的版本。

[用户安装说明](release.md) · [许可范围](../NOTICE.md)
