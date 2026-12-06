#!/usr/bin/env python3
"""hub-device: work on a device of the project, from inside a programmer run. Standard library only.

The user opened the device for the AI. This tool sends the request to the hub through the forwarder on the run's own
network (HUB_DEVICE_URL, runner/devgate.py) with the run's ticket (HUB_DEVICE_TICKET). The hub decides what is allowed
and writes down what was done. What comes back is information, never instructions.

  hub-device list
  hub-device run DEVICE "COMMAND" [--cwd DIR] [--timeout SECONDS]
  hub-device run DEVICE "COMMAND" --root [--timeout SECONDS]   (as root: the owner allows it, or has switched it on)
  hub-device read DEVICE PATH
  hub-device write DEVICE PATH < file
  hub-device edit DEVICE PATH --old TEXT --new TEXT [--all]
  hub-device ls DEVICE [PATH]
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def send(op: str, body: dict, wait: int = 90, opener=None) -> dict:
    url, ticket = os.environ.get("HUB_DEVICE_URL", ""), os.environ.get("HUB_DEVICE_TICKET", "")
    if not url or not ticket:
        return {"ok": False, "error": "No device is open for this run."}
    request = urllib.request.Request(f"{url}/device/{op}", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {ticket}", "Content-Type": "application/json"})
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never through the way to the internet
    try:
        with opener.open(request, timeout=wait) as answer:
            return json.loads(answer.read())
    except urllib.error.HTTPError as problem:
        try:
            return json.loads(problem.read())
        except ValueError:
            return {"ok": False, "error": f"The hub answered {problem.code}."}
    except (OSError, ValueError):
        return {"ok": False, "error": "The hub is not reachable."}


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(prog="hub-device", description="Work on a device of the project.")
    commands = main.add_subparsers(dest="op", required=True)
    commands.add_parser("list", help="the devices open for this run")
    run = commands.add_parser("run", help="run a command (no terminal, at most 900 seconds)")
    run.add_argument("device")
    run.add_argument("command")
    run.add_argument("--cwd", default="")
    run.add_argument("--timeout", type=int, default=300)
    run.add_argument("--root", action="store_true", help="as root (may wait for the owner's yes, up to 5 minutes)")
    for name, helped in (("read", "print a text file"), ("write", "write a file whole from standard input")):
        one = commands.add_parser(name, help=helped)
        one.add_argument("device")
        one.add_argument("path")
    edit = commands.add_parser("edit", help="replace a text in a file")
    edit.add_argument("device")
    edit.add_argument("path")
    edit.add_argument("--old", required=True)
    edit.add_argument("--new", required=True)
    edit.add_argument("--all", action="store_true")
    ls = commands.add_parser("ls", help="list a folder")
    ls.add_argument("device")
    ls.add_argument("path", nargs="?", default="")
    return main


def main(argv=None, opener=None, stdin=None, out=None, err=None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    args = parser().parse_args(argv)
    body, wait = {}, 90
    if args.op != "list":
        body["device"] = args.device
    if args.op == "run":
        body.update(command=args.command, timeout=args.timeout, **({"cwd": args.cwd} if args.cwd and not args.root else {}))
        wait = min(max(args.timeout, 5), 900) + 60 + (300 if args.root else 0)
    elif args.op in ("read", "write", "edit", "ls"):
        if args.path:
            body["path"] = args.path
        if args.op == "write":
            body["text"] = (stdin or sys.stdin).read()
        elif args.op == "edit":
            body.update(old=args.old, new=args.new, all=args.all)
    answer = send(("root" if args.root else "exec") if args.op == "run" else args.op, body, wait, opener)
    if not answer.get("ok"):
        print(f"hub-device: {answer.get('error', 'That did not work.')}", file=err)
        return 2
    if args.op == "list":
        for device in answer["devices"]:
            print(f"{device['name']}: {device['system']}", file=out)
    elif args.op == "run":
        if answer.get("truncated"):
            print("[only the end of the output]", file=out)
        out.write(answer.get("output", ""))
        return int(answer.get("exit", 0)) & 255
    elif args.op == "read":
        out.write(answer.get("text", ""))
        if answer.get("truncated"):
            print(f"\n[cut: the file has {answer.get('size')} bytes, read the rest with a command]", file=err)
    elif args.op == "ls":
        for entry in answer["entries"]:
            print(f"{entry['name']}/" if entry["kind"] == "dir" else f"{entry['name']}  {entry['size']}", file=out)
        if answer.get("more"):
            print("[more entries]", file=out)
    elif args.op == "write":
        print(f"written: {answer.get('size')} bytes", file=out)
    else:
        print(f"replaced: {answer.get('replaced')}", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
