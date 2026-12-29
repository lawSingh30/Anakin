import sys
import argparse
import json
import sqlite3
from pathlib import Path

from anakin import __version__
from anakin.instance import gui_instance
from anakin.journal import Journal
from anakin.worker import launch, run


def main():
    if sys.version_info < (3, 11):
        raise SystemExit("ANAKIN requires Python 3.11 or newer.")
    parser = argparse.ArgumentParser(description="ANAKIN local task assistant")
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parent.parent / ".anakin")
    parser.add_argument("--version", action="version", version="ANAKIN " + __version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("gui")
    commands.add_parser("desktop")
    submit = commands.add_parser("submit")
    submit.add_argument("--authorize", action="store_true", help="Authorize the fixed sample report")
    commands.add_parser("status")
    worker = commands.add_parser("worker")
    worker.add_argument("--task")
    worker.add_argument("--sample")
    commands.add_parser("restart")
    for action in ("approve", "deny", "pause", "resume", "cancel"):
        commands.add_parser(action).add_argument("id")
    args = parser.parse_args()
    directory = args.data_dir.resolve()
    try:
        if args.command in ("gui","desktop"):
            with gui_instance(directory) as acquired:
                if not acquired:
                    parser.exit(2, "ANAKIN is already running for this data directory.\n")
                try:
                    if args.command == "desktop":
                        from anakin.desktop import open_desktop
                        open_desktop(directory)
                        return
                    from anakin.gui import open_app
                    open_app(Journal(directory), directory)
                except Exception as error:
                    parser.exit(1, f"ANAKIN could not open: {error}\n")
            return
        journal = Journal(directory)
        if args.command == "worker":
            run(journal, task_id=args.task, sample_id=args.sample)
        elif args.command == "restart":
            launch(directory)
        elif args.command == "submit":
            task_id = journal.submit(args.authorize)
            print(task_id, flush=True)
            if args.authorize:
                launch(directory, sample_id=task_id)
        elif args.command == "status":
            print(json.dumps(journal.list(), indent=2))
        else:
            journal.transition(args.id, args.command)
            if args.command in ("approve", "resume"):
                launch(directory, sample_id=args.id)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
