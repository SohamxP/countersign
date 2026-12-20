"""Local-only test mailbox: SMTP in, POP3 out. Any login reads the one shared inbox.

Run with an interpreter that has aiosmtpd, for example the bench env:
    env/bin/python apps/dealpilot_bridge/tools/local_mail.py serve
Send a brand email to it:
    python3 apps/dealpilot_bridge/tools/local_mail.py send --subject "Fitness campaign" --body "..."
"""

import argparse
import asyncio
import hashlib
import smtplib
from email.message import EmailMessage

HOST = "127.0.0.1"
INBOX: list[bytes] = []


class Store:
    async def handle_DATA(self, server, session, envelope):
        INBOX.append(
            envelope.original_content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        )
        return "250 OK"


def stuffed(message):
    lines = (
        b"." + line if line.startswith(b".") else line
        for line in message.split(b"\r\n")
    )
    return b"\r\n".join(lines) + b"\r\n.\r\n"


def uid(message):
    return hashlib.sha256(message).hexdigest()[:40]


async def pop3(reader, writer):
    deleted = set()

    def send(text):
        writer.write(text if isinstance(text, bytes) else (text + "\r\n").encode())

    def pick(arg):
        index = int(arg) - 1
        if index < 0 or index >= len(INBOX) or index in deleted:
            raise ValueError
        return index

    send("+OK local mailbox ready")
    while line := (await reader.readline()).decode(errors="replace").strip():
        command, _, arg = line.partition(" ")
        command = command.upper()
        live = [i for i in range(len(INBOX)) if i not in deleted]
        try:
            if command in ("USER", "PASS", "NOOP", "RSET"):
                send("+OK")
            elif command == "CAPA":
                send("+OK\r\nUSER\r\nUIDL\r\nTOP\r\n.")
            elif command == "STAT":
                send(f"+OK {len(live)} {sum(len(INBOX[i]) for i in live)}")
            elif command == "LIST" and arg:
                send(f"+OK {arg} {len(INBOX[pick(arg)])}")
            elif command == "LIST":
                send(
                    "+OK"
                    + "".join(f"\r\n{i + 1} {len(INBOX[i])}" for i in live)
                    + "\r\n."
                )
            elif command == "UIDL" and arg:
                send(f"+OK {arg} {uid(INBOX[pick(arg)])}")
            elif command == "UIDL":
                send(
                    "+OK"
                    + "".join(f"\r\n{i + 1} {uid(INBOX[i])}" for i in live)
                    + "\r\n."
                )
            elif command in ("RETR", "TOP"):
                message = INBOX[pick(arg.split()[0])]
                send(f"+OK {len(message)} octets")
                send(stuffed(message))
            elif command == "DELE":
                deleted.add(pick(arg))
                send("+OK")
            elif command == "QUIT":
                INBOX[:] = [m for i, m in enumerate(INBOX) if i not in deleted]
                send("+OK bye")
                break
            else:
                send("-ERR unsupported")
        except (ValueError, IndexError):
            send("-ERR no such message")
        await writer.drain()
    await writer.drain()
    writer.close()


async def main(smtp_port, pop_port):
    from aiosmtpd.controller import Controller

    controller = Controller(Store(), hostname=HOST, port=smtp_port)
    controller.start()
    server = await asyncio.start_server(pop3, HOST, pop_port)
    print(f"SMTP {HOST}:{smtp_port}  POP3 {HOST}:{pop_port}", flush=True)
    async with server:
        await server.serve_forever()


def send(args):
    message = EmailMessage()
    message["From"] = args.sender
    message["To"] = args.to
    message["Subject"] = args.subject
    message.set_content(args.body)
    with smtplib.SMTP(HOST, args.smtp) as smtp:
        smtp.send_message(message)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["serve", "send"])
    parser.add_argument("--smtp", type=int, default=2525)
    parser.add_argument("--pop", type=int, default=2110)
    parser.add_argument(
        "--sender", default="PulseFit Partnerships <partnerships@example.test>"
    )
    parser.add_argument("--to", default="manager@talent.example.test")
    parser.add_argument("--subject", default="Fitness campaign")
    parser.add_argument(
        "--body",
        default="USD 6000 gross for two Instagram Reels by 2030-06-01 UTC. Net 30. Organic only. No exclusivity.",
    )
    args = parser.parse_args()
    if args.command == "send":
        send(args)
    else:
        asyncio.run(main(args.smtp, args.pop))
