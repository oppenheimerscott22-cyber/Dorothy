# 参与 Dorothy 开发

请先按 [README](README.md) 安装环境并验证原始发行版。不要直接在日常使用的目录里开发。使用独立克隆，打开个人分支：

~~~powershell
git switch -c feat/short-description
~~~

## 开发 2.0 桌面版

当前版本以 [continuity/build_v5f.py](continuity/build_v5f.py) 为打包入口，在副本上接入环境管理、星图和个人层。单独构建 `Dorothy/src` 只会得到历史基线。不要到已安装的 `engine` 目录里改代码。

1. 备好 Git LFS、Windows x64、CPython 3.14.7（含 Tk 9）、.NET 10 SDK 和 Node。运行 `git lfs pull`，核对 [模型卡](MODEL_CARD.md) 中的共享权重摘要。构建和回归使用独立环境，不复制用户的 `local`。
2. 按[构建说明](packaging/README.md)安装固定数值测试依赖，执行 `py -3.14 -I -B -X utf8 -m unittest discover -s continuity` 和 `py -3.14 -I -B -X utf8 packaging/test_updates.py`。发行前执行 `py -3.14 -I -B -X utf8 continuity/build_v5f.py release`。验证的是打包后再解压的程序，不是把源码目录当作发行包。
3. 个人层改动应检查动作编号镜像、不奖励某种身体变化、过往错误先评分后学习、对话对象隔离、撤回与更正、快照失效、休眠锁、备份及冷启动。参考 [接线位置](continuity/wire_growth.py) 与 [测试](continuity/test_growth.py)。
4. [实验 2001](continuity/V2_PROTOCOL.md) 已经开封。`verify_growth.py` 用于重现封存结果，不再作为选参盲测。后续比较请新建独立协议、种子和留出环境，保留历史结果及其失败项。[完整引擎补测](continuity/GROWTH_FOLLOWUP.md) 和数值实验分开报告。

## 仅重现 1.4.0 基线

另装 .NET 10 SDK，安装 WindowsDesktop 定向包。NuGet.Config 默认关闭外部包源。根目录执行，保留原始 release 和实验清单：

~~~powershell
$env:DOROTHY_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
dotnet publish .\Dorothy\src\Dorothy.csproj -c Release -o .\Dorothy\build-local --configfile .\Dorothy\NuGet.Config
.\Dorothy\build-local\Dorothy.exe
~~~

release 下的程序是冻结基线，不会随源码编辑自动更新。新构建和旧构建默认共用同一克隆的 local，别在同一份档案上并发运行。

## 测试与评审

~~~powershell
& $env:DOROTHY_PYTHON -I -B -X utf8 .\Dorothy\tests\run_all.py
$qa = Join-Path $env:TEMP ("Dorothy-" + [guid]::NewGuid())
$p = Start-Process .\Dorothy\build-local\Dorothy.exe -ArgumentList ('--verify-ui "' + $qa + '"') -WindowStyle Hidden -PassThru -Wait
if ($p.ExitCode) { throw "UI 检查失败: $qa" }
Get-Content (Join-Path $qa 'ui.json') -Raw
~~~

1. 对每个修复附上最小可复现的合成输入，覆盖取消、确认、重复回执、恢复和切换对象等适用情况。
2. 保持本地决策先于语言请求；外部服务不得写入身体或学习状态。默认离线，不用私人对话做测试。
3. 对学习算法做同输入、同时间、同抽样对照。把概率变化、实际改选和文字变化分开报告。不要预填人格、关系或奖励方向。
4. `检查环境.ps1` 和 V5E 核对的是原始文件摘要，修改后请在干净基线上复验原结果，另报新结果。不要覆盖现有清单来消除差异。
5. 提交前查看 `git diff --cached --stat` 和 `git lfs ls-files`。禁止提交 local、密钥、聊天原文、备份或含账号信息的截图。

推送个人分支后向 main 发起 PR，列明复现步骤、实际测试环境、失败项和回滚方式。
