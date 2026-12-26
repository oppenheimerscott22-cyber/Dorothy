# Changelog

## [1.4.2](https://github.com/oppenheimerscott22-cyber/Dorothy/releases/tag/v1.4.2) · 自动更新与档案保护

- 便携版默认每天向 GitHub 检查一次正式版，后台下载并核对 SHA-256，正常退出、下次启动时备份并试读档案，成功后切换。点击「版本 · 更新」可关闭自动检查。更新请求不发送聊天或记忆。
- 更新只切换程序目录，共用原 local；新增多档案、聊天、标注、睡眠和学习状态迁移测试。模型未更换。

## [1.4.1](https://github.com/oppenheimerscott22-cyber/Dorothy/releases/tag/v1.4.1) · Windows x64 免安装版

- 直接解压运行：自包含 WPF 桌面程序、内置 Python 3.14.7、PyTorch CPU、NumPy 与 VC++ 依赖。
- 沿用 1.4.0 模型与数据格式；不包括开发机的任何个人档案。源码开发模式仍使用独立解释器。
- 发布前从 ZIP 重新提取，验证空白档案、离线模型加载与 149 项窗口检查。附带整包 SHA-256。

## 1.4.0 · 首次公开基线

- Windows WPF 独立桌面版，七层本地反应路径和空白经历档案。
- 提供 CPU 权重、记忆巩固、个人预测更新、睡眠与进食控制。
- 17 个可选语言服务配置模板；资料进入待审区，默认不自动接入外部账号。
- 发行记录包含 [439 项引擎测试](Dorothy/evidence/engine-tests.json) 和 [149 项窗口检查](Dorothy/evidence/ui.json)。
- 附带 [V5E 描述词实验](Dorothy_runs/V5E/结论.md)。这是独立复验，不会替换桌面版模型。
