"""Local owner initialization and browser approval (Windows, DPAPI).

No HTTP calls, secrets in command line, or plaintext credential files.
Run from the repository root using the same data directory as the v2 server.
"""
import argparse
import os
from pathlib import Path
import socket
import sys
import threading
import time
import webbrowser

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.coseat.db import Store
from backend.coseat import service, local_access, windows_credentials
from backend.coseat.api import create_app
from backend.coseat.security import issue_token


def initialize(store, name, workspace):
    store.initialize()
    credential_path = store.data_dir / "owner.dpapi"
    with store.transaction(write=True) as db:
        count = db.execute("SELECT COUNT(*) FROM principals").fetchone()[0]
        if count:
            if not credential_path.exists():
                raise RuntimeError("已有身份但本机凭证缺失；拒绝重新初始化，请恢复原凭证")
            actor = service.authenticate(db, windows_credentials.load(credential_path))
            owner = db.execute(
                "SELECT 1 FROM memberships WHERE principal_id=? AND role='owner' AND status='active'",
                (actor["id"],),
            ).fetchone()
            if actor["kind"] != "human" or owner is None:
                raise RuntimeError("本机凭证不是有效的人类 owner")
            return actor["display_name"]
        if credential_path.exists():
            # Resume a first initialization interrupted after safe credential storage.
            token = windows_credentials.load(credential_path)
        else:
            token = issue_token()
            windows_credentials.save_new(credential_path, token)
        owner = service.setup_owner(db, name, workspace, token)
        return owner["principal"]["display_name"]


def ensure_owner(store, supplied_name=None, workspace="共席"):
    store.initialize()
    with store.transaction() as db:
        existing = db.execute("SELECT 1 FROM principals LIMIT 1").fetchone()
    # Do not request a name on subsequent launches.
    if existing:
        return initialize(store, "", "")
    name = (supplied_name if supplied_name is not None else input("显示名称（首次使用）：")).strip()
    workspace = workspace.strip()
    if not 1 <= len(name) <= 80 or not 1 <= len(workspace) <= 120:
        raise RuntimeError("名称长度无效")
    return initialize(store, name, workspace)


def bind_local(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(128)
        return sock
    except BaseException:
        sock.close()
        raise


def launch(store, port, name, workspace, no_browser):
    # Reserve the port before initializing credentials; never inspect, contact,
    # kill, or replace an unrelated service on an occupied port.
    try:
        sock = bind_local(port)
    except OSError:
        print("本机端口已占用或不可用。请关闭你自己的旧实例，或指定其他端口。", file=sys.stderr)
        return 1
    with sock:
        display = ensure_owner(store, name, workspace)
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}/local-access"
        print("本机身份已就绪：" + display)
        print("共席开发版：" + url)
        print("首次浏览器绑定请按页面提示，在另一终端批准；Ctrl+C 停止本实例。")
        app = create_app(store.data_dir)
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=port, proxy_headers=False,
            access_log=False, log_level="warning",
        ))
        stop = threading.Event()
        def open_when_ready():
            while not stop.wait(.05):
                if server.started:
                    if not no_browser:
                        try:
                            webbrowser.open(url)
                        except Exception:
                            print("请手动打开：" + url)
                    return
        thread = threading.Thread(target=open_when_ready, daemon=True)
        thread.start()
        try:
            server.run(sockets=[sock])
        finally:
            stop.set()
            thread.join(timeout=1)
        return 0 if server.started else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--name")
    init.add_argument("--workspace", default="共席")
    approve = sub.add_parser("approve")
    approve.add_argument("code")
    run = sub.add_parser("launch")
    run.add_argument("--port", type=int, default=4285)
    run.add_argument("--name")
    run.add_argument("--workspace", default="共席")
    run.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if args.command == "launch" and not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if os.name != "nt":
        print("本机凭证目前只支持 Windows；拒绝明文回退。", file=sys.stderr)
        return 2
    store = Store(args.data_dir)
    try:
        if args.command == "init":
            display = ensure_owner(store, args.name, args.workspace)
            print("本机身份已就绪：" + display)
        elif args.command == "launch":
            return launch(store, args.port, args.name, args.workspace, args.no_browser)
        else:
            if not store.path.is_file():
                raise RuntimeError("本机数据库不存在，请先初始化")
            token = windows_credentials.load(store.data_dir / "owner.dpapi")
            with store.transaction(write=True) as db:
                local_access.approve_pairing(db, token, args.code)
            print("已批准，请返回原浏览器完成绑定。")
        return 0
    except service.DomainError as exc:
        print(exc.detail, file=sys.stderr)
    except (OSError, ValueError, RuntimeError):
        print("本机凭证或数据无法读取；拒绝自动重置。请检查原凭证及数据目录。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
