"""Developer-only v2 local identity maintenance; not a product launcher."""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.coseat.db import Store
from backend.coseat import service, local_access, windows_credentials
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
    if existing:
        return initialize(store, "", "")
    name = (supplied_name if supplied_name is not None else input("显示名称（仅首次使用）：")).strip()
    workspace = workspace.strip()
    if not 1 <= len(name) <= 80 or not 1 <= len(workspace) <= 120:
        raise RuntimeError("名称长度无效")
    return initialize(store, name, workspace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--name")
    init.add_argument("--workspace", default="共席")
    approve = sub.add_parser("approve")
    approve.add_argument("code")
    args = parser.parse_args()
    if os.name != "nt":
        print("本机凭证目前只支持 Windows；拒绝明文回退。", file=sys.stderr)
        return 2
    store = Store(args.data_dir)
    try:
        if args.command == "init":
            display = ensure_owner(store, args.name, args.workspace)
            print("本机身份已就绪：" + display)
        else:
            if not store.path.is_file():
                raise RuntimeError("本机数据库不存在，请先初始化")
            token = windows_credentials.load(store.data_dir / "owner.dpapi")
            with store.transaction(write=True) as db:
                local_access.approve_pairing(db, token, args.code)
            print("已批准。")
        return 0
    except service.DomainError as exc:
        print(exc.detail, file=sys.stderr)
    except (OSError, ValueError, RuntimeError):
        print("本机凭证或数据无法读取；拒绝自动重置。请检查原凭证及数据目录。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
