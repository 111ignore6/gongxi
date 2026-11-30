# COSEAT 本机身份接续 · 第一纵向切片

状态：开发版，未完成真实 Windows 浏览器验收。不替换旧版 start.cmd，不触碰旧 DB。

## 当前可试用的流程（Windows）

在现有仓库根目录、安装好依赖的 Python 环境下：

    python scripts/coseat_local.py launch

也可以双击开发预览入口 start-v2-preview.cmd（需要先安装项目 .venv 依赖）。启动器先独占绑定 127.0.0.1:4285，再恢复或创建本机身份、启动服务并打开浏览器；端口冲突时拒绝，不会联系、杀死或覆盖陌生服务。已有身份不再询问名称。Ctrl+C 优雅停止本实例。需要手动运行服务时，可先执行 init，再启动 uvicorn（--host 127.0.0.1 --port 4285 --no-proxy-headers --no-access-log）。

访问 http://127.0.0.1:4285/local-access 。第一次点绑定，页面展示 8 位配对标识。在本机终端执行页面提示的命令，例如：

    python scripts/coseat_local.py approve A1B2C3D4

回到原页面点击继续。之后同一浏览器在会话有效期内直接恢复身份，服务重启不改变 principal。当前会话固定 7 天到期，过期后重新绑定，不需要记密码。示例配对码是虚构的，不能直接使用。若使用 COSEAT_DATA_DIR 或 --data-dir，CLI 与服务必须指向同一目录。

当前仅为身份开发页，不是正式讨论 UI；首次初始化及首次批准仍有人工操作（批准需另一终端），旧入口尚未统一。下一步统一启动器、恢复流程和真正讨论首页。不得将此阶段称为最终的一键免密码体验。

## 安全设计和边界

- 默认 /api/v2/setup 禁用，仅 create_app(..., allow_test_setup=True) 可用于显式隔离测试。默认启动不读取环境开关来绕过。
- CLI 直接在本机 SQLite 写事务内创建 owner，先用 Windows CurrentUser DPAPI 保存随机凭证到 v2 data dir 的 owner.dpapi，再提交 owner。中途故障可复用已保存的凭证，已有身份缺失凭证则拒绝重置。无明文回退。该文件必须随本机私有数据管理，禁止上传。DPAPI 与 Windows 用户及其密钥绑定，不保证跨设备恢复。
- 配对随机票据通过 HttpOnly SameSite=Strict cookie 发送，仅摘要入库；页面只显示 8 位随机标识。批准在本机 CLI 完成，无网络 bearer 传输。只有持有效本机 human owner 凭证者能批准。标识不能独立领取会话；领取必须持原浏览器票据。5 分钟过期，一次领取，最多 20 个待处理请求；用户重复申请会替换自己的未领取请求。
- 浏览器 session 与 bearer 独立，随机不透明 cookie、数据库只存摘要、绑定源 credential；每次验证其有效状态，吊销源 credential 同时使关联会话失效。退出只吊销该浏览器会话。cookie 不在 URL、localStorage、响应正文或日志中。
- API 只接受 Host 127.0.0.1（可带端口），浏览器写请求要求同源 Origin；不允许 cross-site 写入。部署必须 loopback 绑定，不使用代理头改写；当前不是公网模式。HTTP loopback 下不强制 Secure（HTTPS 时启用），需在实际浏览器确认。cookie 不按端口隔离，不应同时运行不可信 localhost HTTP 服务；同 OS 用户的恶意进程、可修改本机代码/DB 的攻击者不在此阶段防御边界。DPAPI 不是同账户恶意进程隔离机制。
- 不自动启动其他 Harness，不新增模型调用。批准浏览器不改变 workspace grants。会话读取为索引查找，无每次请求写会话或滑动过期，避免给消息分页增加写锁。

## 验证与未完事项

域测试 tests/test_coseat_local_access.py 检查配对、重放、过期、替换、agent 拒绝、重启接续、退出及源凭证吊销。tests/test_coseat_local_http.py 增加真实 loopback HTTP 测试，tests/test_coseat_windows_credentials.py 增加 Windows DPAPI 与启动器端口测试；实际运行结果尚待确认。Windows 浏览器与启动器实机证据仍须补齐；尤其验证 Origin、Host、Cookie、DPAPI 跨重启及失效路径、端口冲突、最终统一 launcher。恢复/轮换 UI、浏览器自动交接、cookie 隔离策略和完整 HTTP 黑盒套件仍待实现。无测试结果不得宣布通过 A01–A06。
