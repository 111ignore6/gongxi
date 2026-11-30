# 共席日常运行

## 启动与停止

Windows 用户只需双击仓库根目录的 `start.cmd`。

- 首次启动：自动创建项目虚拟环境并安装锁定依赖。
- 日常启动：直接打开浏览器；若本项目实例已经运行，则复用，不重复启动。
- 停止服务：运行 `start.cmd stop`。
- 查看状态：运行 `start.cmd status`。
- 环境修复：仅在依赖损坏或升级后，手动运行 `scripts/setup.cmd`。

服务只监听本机 `127.0.0.1`。端口被其他程序占用时会明确报错，不会结束或覆盖其他进程。讨论数据保存在项目 `data/` 目录。

macOS / Linux 可使用项目虚拟环境运行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock.txt
.venv/bin/python scripts/runtime.py start
```

## 数据安全

完整备份使用 SQLite 在线备份接口，不要在服务运行时只复制主数据库文件而忽略 WAL。

```text
python scripts/backup.py create --output PRIVATE-BACKUP.zip
python scripts/backup.py verify PRIVATE-BACKUP.zip
python scripts/backup.py restore PRIVATE-BACKUP.zip --data-dir NEW-EMPTY-DIRECTORY
```

恢复只写入新的空目录，不覆盖已有数据。备份不加密，只恢复可信来源；明文成员凭证须单独保管。

## 当前版本边界

根目录 `start.cmd` 启动现有稳定界面。v2 后端仍在开发，暂不作为日常启动入口。不要混用两套数据库、凭证或 API。
