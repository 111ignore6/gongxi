# COSEAT v2 本机身份模块

状态：后端开发模块，尚未接入日常产品启动流程。没有独立启动器或临时身份页面。

## 设计边界

- 默认 HTTP setup 禁用；v2 owner 初始化仅允许受信本机开发工具执行。
- Windows 凭证通过 CurrentUser DPAPI 保护，不提供明文回退。DPAPI 凭证与当前 Windows 用户绑定，不保证跨设备恢复。
- 浏览器会话与 Harness bearer 凭证分离；会话只存随机摘要，绑定原始 credential，源 credential 撤销后关联会话失效。
- 配对票据短时、一次性；只有有效人类 owner 能批准。当前配对 API 仍是后端开发接口，尚未接入简洁的产品确认流程。
- API 限定 loopback Host、同源写入与跨站请求防护。不是公网部署模式。
- 不自动启动、唤醒或关闭 Harness，不新增模型调用。

## 开发测试

使用临时数据目录和自动化测试，不要连接旧版 `data/gongxi.sqlite3`：

```text
python -m unittest discover -s tests -p "test_coseat_local_*.py" -v
python -m unittest discover -s tests -p "test_coseat_windows_credentials.py" -v
```

Windows 本机身份初始化工具仅供开发测试：

```text
python scripts/coseat_local.py init
python -m uvicorn backend.coseat:app --host 127.0.0.1 --port 4285 --no-proxy-headers --no-access-log
```

真实浏览器配对与恢复流程尚未验收。不得把上述开发步骤交给普通用户，也不得称为免密码一键启动。最终用户流程应由唯一的 `start.cmd` 统一承载，不应再出现第二个启动器、配对码复制或额外终端。
