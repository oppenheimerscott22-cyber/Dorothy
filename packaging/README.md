# Windows 便携版构建与更新

**Windows x64 · 2.4.0** 在 Windows x64 上准备 CPython 3.14.7（含 Tk 9）、.NET 10 SDK、Visual Studio x64 CRT、Node 和 Git LFS。下列两种方式使用同一个[集成构建器](../continuity/build_v5f.py)，不会直接安装、标记版本、上传或改写旧基线。

### 独立验收，推荐先用这一项

在仓库根目录运行。输出目录必须不存在，不得放在任何已安装的 Dorothy 内。

~~~powershell
git lfs pull
py -3.14 -I -B -X utf8 continuity\build_v5f.py preview .\dist-preview
py -3.14 -I -B -X utf8 continuity\verify_240.py .\dist-preview\Dorothy
~~~

通过所有检查后才生成 `Dorothy-2.4.0-preview-windows-x64.zip` 及同名 `.sha256`。新目录中还有可直接运行的 `Dorothy\Dorothy.exe`。验收版 EXE 和 Python 面板都固定使用独立路径；丢失标识文件也不会自动转为正式版。只有 `.dorothy-preview\local` 和 `.dorothy-preview\DorothyChannelsPilot` 存放本次的档案和专号设置。不要复制已安装版的档案或登录状态。不要上传运行过的文件夹。验收版关闭自动更新。

[check_preview.py](check_preview.py) 只对自己构建的验收 ZIP 运行：用真实解压器在临时目录验证残缺子目录不可借用父级安装，正常首次启动零对话；删除临时副本的辅助标识后再启动，仍为同一独立个体、不继承专号。不会打开或关掉用户的正式程序。

### 标准包（本地构建）

在根目录运行 `py -3.14 -I -B -X utf8 continuity/build_v5f.py release`，产物为 `dist/Dorothy-2.4.0-windows-x64.zip` 和校验文件。此命令只构建和验证文件。标准包使用正常更新和数据路径，不能当作隔离验收包。参阅[专号使用说明](../continuity/README.md)、[版本说明](release-2.4.0.md)与[现有发行工作流](../.github/workflows/portable.yml)。

维护者执行仓库测试时，先在构建用 Python 中运行 `py -3.14 -I -B -m pip --isolated install --require-hashes --only-binary=:all: --no-deps -r packaging/test-numeric.txt`。发行包独立携带 NumPy。2.4 的构建门槛包含重新解压、至少 203 项界面检查、各面板、个人适配、情境与反馈闭环、五组兼容检查、模拟 IPC 和同包模拟升级。[完整实验](../continuity/SITUATED.md)和[旧版兼容验收](../continuity/verify_upgrade.py)与日常构建分开。使用真实旧程序测试时传入旧版和新版的程序目录，档案由脚本在临时目录中从头创建。

### 已发布标准版的更新（不适用于验收版）

旧版首次升级：先备份并退出，将新版解压到全新目录。首次运行前，把旧版完整的 local 文件夹复制到新版 Dorothy.exe 旁边（不是 local/local），保留原目录。请使用同一 Windows 账户。以后始终启动最外层 Dorothy.exe。

便携版默认每天向 GitHub 检查一次正式版，后台下载并核对 SHA-256，正常退出、下次启动时备份并试读档案，成功后切换。点击「版本与更新」可关闭自动检查。更新请求不发送聊天或记忆。启动器从 .dorothy-updates/active 选择程序，数据始终在最外层 local。备份在 .dorothy-updates/backups，未加密。不要共享整个安装目录。手动回退时先退出、另存整个目录，再在新目录解压旧版并复制兼容的备份为 local；旧备份不含之后的对话。

运行 `python -I -B -X utf8 packaging/test_updates.py` 测试更新保护。构建还用新包生成双档案并模拟版本切换；跨版复测用 `python -I -B -X utf8 packaging/check_migration.py OLD_FOLDER NEW_ZIP v1.4.1`，OLD_FOLDER 是已解压的旧版目录。

桌面用户应直接下载 [GitHub Releases](https://github.com/oppenheimerscott22-cyber/Dorothy/releases) 的 **windows-x64.zip**。以下只用于维护者复现构建。

## 仅复现 1.4.2 基线的本地构建

准备 Windows x64、Git LFS、CPython 3.14 x64 和 pip、.NET SDK 10.0.400，以及 Visual Studio 中有权随应用分发的 x64 VC++ CRT。在仓库根目录运行：

~~~powershell
git lfs pull
py -3.14 -I -B -X utf8 packaging/portable.py
~~~

脚本在临时目录复制 WPF 源码并固定使用随包解释器，保留原始开发模式。构建器只按发行清单复制引擎和模型，核对 CPython 嵌入包、[11 个 wheel 的摘要](wheels.sha256)和主权重后再打包。发行 EXE 自包含 .NET Desktop；压缩包中的 runtime 文件夹包含 Python 及 app-local CRT。构建缓存与产物位于 .portable-cache 和 dist，不进入 Git。

使用短路径和本地可写的临时目录。首次下载时请允许访问官方 Python、PyPI 和 NuGet。可执行文件的时间戳、编译器和 VC++ 运行库可能不同，不同机器生成的 ZIP 不要求逐字节相同。

## 基线验收与发布

- 用受限 PATH 及无效的外部 Python 设置验证内置解释器。首次 IPC 回执应显示零对话、云协作关闭、40,202,627 个共享参数。
- 重新解压到包含中文和空格的目录，复测离线引擎，启动随包 EXE 的隔离界面验收。至少通过 149 项，且没有在程序路径生成用户档案。只在全部通过后生成同名 .sha256 文件。
- [发布工作流](../.github/workflows/portable.yml) 将构建与写入 Releases 分成两个任务。手动从普通分支运行只生成测试产物。升级时需同步修改版本、标签条件、压缩包名和发布说明，用新标签，避免重写已发布的版本。

[用户安装说明](release.md) · [许可范围](../NOTICE.md)
