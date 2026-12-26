# Dorothy

[简体中文](README.md) · [MIT license](LICENSE) · [Model card](MODEL_CARD.md) · [Contributing](CONTRIBUTING.md)

A local-first Windows desktop companion for studying how different histories change the behavior of a shared model. C# and WPF handle the interface. Python and PyTorch handle prediction, memory and learning from confirmed interactions. Original code and weights are available under MIT.

![Welcome screen](Dorothy/evidence/01-welcome.png)

## Quick start

Windows x64, PowerShell 7, Python 3.14, .NET 10 Desktop Runtime, Git and Git LFS. The interface and most research notes are in Chinese.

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

Run the environment check on the original checkout. For source builds install the .NET 10 SDK, then run:

~~~powershell
dotnet publish .\Dorothy\src\Dorothy.csproj -c Release -o .\Dorothy\build-local --configfile .\Dorothy\NuGet.Config
& $env:DOROTHY_PYTHON -I -B -X utf8 .\Dorothy\tests\run_all.py
~~~

## What the experiments show

The system starts with trained prediction weights and no personal history. It learns from confirmed outcomes, not from a hard-coded relationship score. It primarily chooses between listening and offering ideas. The [V5E experiments](Dorothy_runs/V5E/结论.md) distinguish labels attached to earlier episodes from the cost of displaying a response. Behavior changing with experience is not evidence of subjective feelings.

Cloud assistance is optional and disabled by default. Keep profiles and backups private. Use synthetic data when reporting issues. See [privacy notes](SECURITY.md).
