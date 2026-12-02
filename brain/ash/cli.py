"""Command line: `ash keygen | chat | serve | ingest | extract | tick | status`."""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
from pathlib import Path

from .config import Settings
from .memory.crypto import Crypto


def cmd_keygen(args: argparse.Namespace) -> None:
    lines = [
        f"ASH_MASTER_KEY={Crypto.generate_key()}",
        f"ASH_API_TOKEN={secrets.token_urlsafe(32)}",
        f"ASH_VAULT_DEVICE_SECRET={secrets.token_urlsafe(32)}",
    ]
    if args.write:
        path = Path(args.write)
        existing = path.read_text() if path.exists() else ""
        if "ASH_MASTER_KEY=" in existing and "ASH_MASTER_KEY=\n" not in existing:
            sys.exit(f"{path} already has a master key. Changing it makes existing data unreadable.")
        with path.open("a") as f:
            f.write("\n" + "\n".join(lines) + "\n")
        print(f"Keys appended to {path}. Back up ASH_MASTER_KEY somewhere safe: without it the data is gone.")
    else:
        print("\n".join(lines))


def _ash(settings: Settings | None = None):
    from .app import Ash
    return Ash(settings or Settings())


async def _chat(args: argparse.Namespace) -> None:
    ash = _ash()
    ash.notifier.console = True
    if args.scheduler:
        ash.scheduler.start()
    print("ASH terminal chat. /help for commands, /quit to leave.")
    st = ash.router.status()
    print(f"backends: groq={'on' if st['groq'] else 'off'} ollama={'on' if st['ollama'] else 'off'} "
          f"interim_cloud={st['interim_cloud']}")
    loop = asyncio.get_running_loop()
    try:
        while True:
            try:
                text = (await loop.run_in_executor(None, input, "\nyou › ")).strip()
            except EOFError:
                break
            if not text:
                continue
            if text.startswith("/"):
                if await _slash(ash, text):
                    break
                continue
            mode = "passive" if args.passive else "typed"
            if mode == "passive":
                out = await ash.hear(text, "terminal", "passive")
                if not out["replied"]:
                    print(f"  (heard, not for ASH: {out['reason']})")
                    continue
                reply = out["reply"]
            else:
                reply = (await ash.orchestrator.turn(text, "terminal", "typed")).public()
            tag = f" [{reply['backend']}{', interim' if reply['interim_cloud'] else ''}]" if args.verbose else ""
            print(f"ASH ›{tag} {reply['text']}")
            for action in reply["actions"]:
                _print_action(action)
    finally:
        await ash.aclose()


def _print_action(action: dict) -> None:
    p = action["payload"]
    if action["kind"] == "vault_unlock":
        print("  [vault] unlock needed: use the phone app (fingerprint/PIN).")
        return
    to = p.get("to_name") or p.get("number") or p.get("email")
    print(f"  [confirm] {action['kind']} to {to}: {p.get('subject', '')} {p.get('body', '')!r}")
    print(f"            /confirm {action['id']}   or   /cancel {action['id']}")


async def _slash(ash, text: str) -> bool:
    cmd, _, arg = text[1:].partition(" ")
    tz = ash.tz
    if cmd in ("quit", "exit", "q"):
        return True
    if cmd == "help":
        print("/status /extract /tick /briefing /mem <person|commitment|event|fact> /search <q>\n"
              "/pending /confirm <id> /cancel <id> /forget <ref> /audit /quit")
    elif cmd == "status":
        print(json.dumps(ash.status(), indent=2, default=str))
    elif cmd == "extract":
        print((await ash.extractor.run()).__dict__)
    elif cmd == "tick":
        print(await ash.scheduler.tick())
    elif cmd == "briefing":
        print(await ash.orchestrator.briefing())
    elif cmd == "mem":
        for r in ash.memory.list_records(arg or None):
            print(f"  {r.id}  {r.text(tz)}")
    elif cmd == "search":
        for r in ash.memory.search(arg):
            print(f"  {r.id}  {r.text(tz)}")
    elif cmd == "pending":
        for a in ash.actions.pending():
            _print_action(a)
    elif cmd == "confirm":
        a = await ash.actions.confirm(arg)
        print(f"  {a['kind']}: {a['status']} {a.get('result') or ''}")
        if a["kind"] == "send_sms" and a["status"] == "confirmed":
            print("  (SMS is sent by the phone app; in the terminal it stops here)")
    elif cmd == "cancel":
        print(ash.actions.cancel(arg)["status"])
    elif cmd == "forget":
        print(ash.memory.forget(arg))
    elif cmd == "audit":
        for e in ash.audit.recent(20):
            print(f"  {e['kind']}: {e['detail']}")
    else:
        print("unknown command; /help")
    return False


def cmd_chat(args: argparse.Namespace) -> None:
    asyncio.run(_chat(args))


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    from .api.server import create_app
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")


def cmd_ingest(args: argparse.Namespace) -> None:
    """Load a typed transcript: one line per utterance, optional 'Name: ' prefix."""

    async def run():
        ash = _ash()
        n = 0
        for raw in Path(args.file).read_text().splitlines():
            raw = raw.strip()
            if not raw or raw.startswith("#"):
                continue
            ash.memory.append(raw, args.session, "passive", "heard")
            n += 1
        print(f"ingested {n} lines")
        if args.extract:
            res = await ash.extractor.run(batch=max(n, 1))
            print(res.__dict__)
        await ash.aclose()

    asyncio.run(run())


def cmd_extract(args: argparse.Namespace) -> None:
    async def run():
        ash = _ash()
        print((await ash.extractor.run()).__dict__)
        await ash.aclose()
    asyncio.run(run())


def cmd_tick(args: argparse.Namespace) -> None:
    async def run():
        ash = _ash()
        ash.notifier.console = True
        print(await ash.scheduler.tick())
        await ash.aclose()
    asyncio.run(run())


def cmd_backup(args: argparse.Namespace) -> None:
    async def run():
        ash = _ash()
        print(f"backup written: {ash.scheduler.backup()}")
        await ash.aclose()
    asyncio.run(run())


def cmd_status(args: argparse.Namespace) -> None:
    async def run():
        ash = _ash()
        print(json.dumps(ash.status(), indent=2, default=str))
        await ash.aclose()
    asyncio.run(run())


def main(argv: list[str] | None = None) -> None:
    import logging
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="ash", description="ASH brain")
    sub = p.add_subparsers(dest="cmd", required=True)

    k = sub.add_parser("keygen", help="generate the master key, API token and vault secret")
    k.add_argument("--write", metavar="ENV_FILE", help="append to this .env file")
    k.set_defaults(fn=cmd_keygen)

    c = sub.add_parser("chat", help="terminal chat (milestone 1)")
    c.add_argument("--passive", action="store_true", help="treat input as overheard speech")
    c.add_argument("--scheduler", action="store_true", help="run reminders in the background")
    c.add_argument("-v", "--verbose", action="store_true", help="show which backend answered")
    c.set_defaults(fn=cmd_chat)

    s = sub.add_parser("serve", help="run the API for the phone app and PWA")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8787)
    s.set_defaults(fn=cmd_serve)

    i = sub.add_parser("ingest", help="load a typed transcript file into the buffer")
    i.add_argument("file")
    i.add_argument("--session", default="ingest")
    i.add_argument("--extract", action="store_true", help="run the extractor afterwards")
    i.set_defaults(fn=cmd_ingest)

    sub.add_parser("extract", help="run the memory extractor once").set_defaults(fn=cmd_extract)
    sub.add_parser("tick", help="run the scheduler once").set_defaults(fn=cmd_tick)
    sub.add_parser("backup", help="copy the database to data/backups (keeps 7)").set_defaults(fn=cmd_backup)
    sub.add_parser("status", help="show configuration and memory stats").set_defaults(fn=cmd_status)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
