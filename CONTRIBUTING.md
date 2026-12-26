# 参与 Dorothy 开发

请先按 [README](README.md) 安装环境并验证原始发行版。不要直接在日常使用的目录里开发。使用独立克隆，打开个人分支：

~~~powershell
git switch -c feat/short-description
~~~

## 从源码构建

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
