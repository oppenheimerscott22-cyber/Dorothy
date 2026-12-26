# QQ 好友私聊接收器（本机实验）

这不是 QQ 登录器。它只接收同一台电脑上的 OneBot v11 客户端主动上报的好友私信；单独登录 QQ 不会接通。模块不读取已登录账号、不联系 QQ 服务器、不补抓历史、不发消息，也没有管理或发布接口。

## 接入约定

- 由宿主调用 `qq_source.serve(port, account, peers, secret, accept)`。先设置一个固定的未占用端口、专号和允许的好友白名单（均为十进制字符串，列表不得包含专号）。端口 0 仅用于测试。关闭时从宿主线程依次调用 `server.shutdown()` 和 `server.server_close()`。
- 在本机已有的客户端中将反向 HTTP 上报地址设为 `http://127.0.0.1:端口/`。两端配置同一独立随机密钥，建议至少 32 个随机字节的十六进制文本，宿主传入该文本的 UTF-8 字节（至少 16 字节）。不要提交密钥、账号清单、消息、数据库或完整请求。无签名的客户端不接入。
- 按 [OneBot v11 HTTP POST](https://github.com/botuniverse/onebot-11/blob/master/communication/http-post.md) 验证原始请求体的 HMAC-SHA1。仅接收 [好友私聊事件](https://github.com/botuniverse/onebot-11/blob/master/event/message.md)，必须有 `sub_type=friend` 和正确的 `self_id`；若有 `X-Self-ID` 也须一致。拒绝群聊、临时会话、自己发出的消息、非白名单来信、媒体或混合消息及 CQ 码。正文最多 2,000 字符、32 个文本段，JSON 请求体最多 32 KiB。超过 5 分钟或超前 30 秒的事件不会进入队列。
- 通过检查后后台线程串行调用 `accept(peer, event_id, text, ts)`，时间为 Unix 秒。回调应使用自身线程的连接，以“个体、渠道、本人专号、对端、消息 ID”做持久去重；同一消息重试应正常返回。这里不持有聊天档案，也不做跨好友合并。
- **来信只作为未可信观察。** 白名单不是控制权。包括“醒醒”“查资料”在内的原话不得转交桌面命令入口。持久化前仍需执行宿主的垃圾过滤、隐私和限额策略；不要让来信直接训练权重。
- 正常返回 HTTP 204 空响应，不使用 OneBot 快速操作。格式或验签失败返回 4xx；回调异常返回 503，不表示已入库。重试由发送端决定。本模块没有持久补偿队列。

## 离线验证

在仓库根目录运行下列命令。测试只在 127.0.0.1 的随机端口投递合成报文，不需要 QQ 客户端或账号。

```powershell
py -3.14 -I -B -X utf8 -m unittest discover -s continuity -p test_qq_source.py -v
```
