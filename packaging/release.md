## Windows x64 · 解压即用

**请下载下方 Assets 中的 `Dorothy-1.4.2-windows-x64.zip`**，不是 GitHub 自动生成的 Source code，也不是 .sha256 文件。

1. 右键 ZIP → **全部提取**到有写入权限的短路径，例如 D:\Apps。
2. 打开解压出的 Dorothy 文件夹，双击 **Dorothy.exe**。首次加载本地模型请稍等，不用填密钥。
3. 以后请保留旁边的 engine、model、runtime 和使用后生成的 local 文件夹。

内置 .NET 10 桌面运行时、CPython 3.14、PyTorch CPU、NumPy、VC++ 运行库与本地模型权重。无需安装依赖，不依赖 Docker、GPU 或在线模型。建议 Windows 10/11 x64，预留至少 2 GB 可用空间。程序未做代码签名。

便携版默认每天向 GitHub 检查一次正式版，后台下载并核对 SHA-256，正常退出、下次启动时备份并试读档案，成功后切换。点击「版本 · 更新」可关闭自动检查。更新请求不发送聊天或记忆。

**旧版首次升级：先备份并退出，将新版解压到全新目录。首次运行前，把旧版完整的 local 文件夹复制到新版 Dorothy.exe 旁边（不是 local/local），保留原目录。请使用同一 Windows 账户。以后始终启动最外层 Dorothy.exe。**

请勿公开 local 或 .dorothy-updates，其中含未加密的档案备份。

### 校验下载（可选）

在下载目录运行 `Get-FileHash .\Dorothy-1.4.2-windows-x64.zip -Algorithm SHA256`，对照同名 .sha256 文件。

### English

Download **Dorothy-1.4.2-windows-x64.zip**, extract the entire archive to a writable folder and launch **Dorothy.exe**. No runtime installation or API key required. This is a packaging update, not a new model. The interface is in Chinese.
