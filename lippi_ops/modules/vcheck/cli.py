import argparse

from .db import SessionLocal, init_db
from .service import run_check


def main():
    parser = argparse.ArgumentParser(prog="lippi-vcheck")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db")
    run_parser = sub.add_parser("run-check")
    run_parser.add_argument("vcenter_id", type=int)
    args = parser.parse_args()

    if args.command == "init-db":
        init_db()
        print("数据库初始化完成")
        return

    if args.command == "run-check":
        db = SessionLocal()
        try:
            run = run_check(db, args.vcenter_id)
            print(f"巡检完成: run_id={run.id}, status={run.status}, report={run.report_path or ''}")
        finally:
            db.close()


if __name__ == "__main__":
    main()
