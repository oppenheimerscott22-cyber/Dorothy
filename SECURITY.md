# 隐私与问题反馈 / Privacy and reporting

- 便携版默认每天向 GitHub 检查一次正式版，后台下载并核对 SHA-256，正常退出、下次启动时备份并试读档案，成功后切换。点击「版本 · 更新」可关闭自动检查。更新请求不发送聊天或记忆。GitHub 会看到请求来源 IP。更新依赖发布仓库和 GitHub 的可信性，摘要不等于独立签名。请保护 .dorothy-updates/backups 内的未加密档案。

- 默认关闭云端。主动开启后，当轮文字会交给所选服务；启用额外共享后，部分旧用户原话也可能被发送。详见[接入说明](Dorothy/docs/接入模型.md)。
- 本地档案与备份含个人记录。不要公开 local、数据库、备份、真实账号、请求头或含密钥的日志。备份本身未加密。
- 公开 Issue 只使用合成输入。涉及私人信息的问题请通过 GitHub 的私密报告功能（若仓库已开启）联系维护者；未启用时，只公开请求私密联系方式，不附细节。
- Keep local profiles and backups private. Use synthetic examples in public issues. Never post API keys or personal conversations.
