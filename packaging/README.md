# Windows x64 便携发行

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
