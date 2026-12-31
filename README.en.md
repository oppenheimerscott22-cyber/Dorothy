# Dorothy

**[Download Windows x64 portable ZIP · v2.4.0](https://github.com/oppenheimerscott22-cyber/Dorothy/releases/download/v2.4.0/Dorothy-2.4.0-windows-x64.zip)** · [Release notes and SHA-256](https://github.com/oppenheimerscott22-cyber/Dorothy/releases/tag/v2.4.0)

## 2.4.0 · Context, reassessment and sleep

This release combines 2.3 and 2.4. Close the old channel panel before updating, and keep the entire `local` folder. The regular ZIP includes the runtime and the frozen shared model. An optional [isolated preview build](packaging/README.md) uses separate data and never upgrades an installed copy.

Press **Ctrl+3**. Dorothy can distinguish two topics when the same contact gives consistently opposite feedback, test an earlier conclusion on 12 later observations and compare two bodily predictions after waking. A topic replaces, rather than stacks with, the pooled signal. Private feedback needs separate opt-in per channel. The same seven layers make one decision. No persona, value or preferred action is supplied.

In synthetic desktop comparisons the topic changed the selected response at a controlled draw. Sleep corrections reduced prediction error by 3.20% on 89 affected pairs but only 0.062% across all 1,560 eligible pairs. These are not measurements of human satisfaction. None of the four V6A experiments qualified for the app. [Methods and results](continuity/SITUATED.md) · [V6A research](research/v6a/README.md)

Memory edits are locked until Dorothy wakes up. Withdrawing an evaluation does not expose its private source to a cloud service. A private recipient's opt-out survives local rebinding and an account rename. Conflicting delivery receipts require review in the original profile rather than an automatic retry.

**2.2.0 · Experience learning, self-assessment and short-term goals** (2.1 + 2.2). Press **Ctrl+3** to inspect a correction, a later attempt to check the same topic, and the evidence for its result. The desktop can answer “你怎么看自己？” and “你现在有什么目标？” locally. Silence is not a verdict. Withdrawing a source removes dependent claims, not the conversation.

A 1,826-parameter network can now learn nonlinear corrections per individual/contact, alongside 444 existing coefficients. It must outperform both alternatives before it can influence predictions. Explicit conversational feedback is evaluated separately; no persona, values or action preference are seeded. This is evidence-based self-monitoring, not a claim of sentience. [Design, tests and limits](continuity/JOINT.md) · [Numerical holdout](continuity/EXPERIENCE_NET.md)

![Dorothy 2.2.0 · a synthetic feedback chain in the desktop app](continuity/self-preview.png)

**Introduced in 2.0 · Continual learning** (Ctrl+3). The shared model stays frozen. Each individual/contact pair starts with 444 zeroed prediction coefficients inside the model's readout. Confirmed returns provide measured energy and load changes. When the evidence supports it, learned predictions and action associations change the probability of listening vs. offering ideas. There are no preset personas, value rankings or preferred actions. Inspect the sources, pause adaptation or restart without erasing chat.

With the language service off, an isolated 120-turn synthetic test of the 2.0 engine found 12 choices that differed at the same random draw without the personal path. This demonstrates a mechanism, not a benefit for real users. [Protocol](continuity/V2_PROTOCOL.md) · [Evidence, limitations and reproduction](continuity/GROWTH.md) · [Raw synthetic results](continuity/evidence/growth-2001.json)

![2.0 personal adaptation · synthetic profile](continuity/growth-preview.png)

**Included in 1.9 · Memory Atlas** (Ctrl+8). Browse source-linked memories per contact. Independent observations on different days can reinforce a cue. Faded entries remain searchable, conflicts are held for review and corrections retain provenance. This is a local projection of confirmed user utterances, not an additional model, persona or source of action labels. [Design and verification](continuity/ATLAS.md)

![Memory Atlas · synthetic profile](continuity/atlas-preview.png)

**Included 1.8 milestone · Environment Center**. Opt in to WinGet version checks, confirm individual upgrades or repairs, request a new installation directory, verify local H3 weights and schedule resource-intensive renders. Accounts, optional API access and large video models remain separate.

**Public creation** · [Public studio](continuity/README.md) replaces reply lists and manual uploads. A local policy may abstain, select a topic or comment based on public observations. The enabled language service writes and checks text; local ComfyUI MiniMax H3 and FFmpeg are optional dependencies for making videos. Publishing needs a separate grant. Earlier grants do not enable these actions. Live platform integrations remain experimental. The panel is in Chinese.

Extract the entire ZIP to a writable folder and double-click **Dorothy.exe**. Python, PyTorch, .NET and model weights are bundled. No installation or cloud account needed. Keep all folders next to the EXE. The portable app checks GitHub daily by default (opt out in the version menu). Verified downloads are applied on next launch after backing up and testing a copy of your profiles. Never share local or .dorothy-updates. For the first upgrade from older builds, exit, extract to a fresh directory and copy the entire old local folder next to Dorothy.exe before launching.

[简体中文](README.md) · [MIT license](LICENSE) · [Model card](MODEL_CARD.md) · [Contributing](CONTRIBUTING.md)

A local-first Windows desktop companion for studying how different histories change the behavior of a shared model. C# and WPF handle the interface. Python and PyTorch handle prediction, memory and learning from confirmed interactions. Original code and weights are available under MIT.

![Welcome screen](Dorothy/evidence/01-welcome.png)

## Building this branch (2.4.0)

The portable entry point is [continuity/build_v5f.py](continuity/build_v5f.py). It integrates features into a clean copy without overwriting the baseline. Follow the [Windows build instructions](packaging/README.md) and [release workflow](.github/workflows/portable.yml) for pinned prerequisites and offline verification. [Desktop follow-up experiments](continuity/GROWTH_FOLLOWUP.md) distinguish changes in the strength of a learned association from actual reversals. The numerical holdout does not measure human conversations.

## Developer quick start (1.4.0 baseline)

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
