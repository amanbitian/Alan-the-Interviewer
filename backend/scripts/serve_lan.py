"""Run Buddy for the other devices on this Wi-Fi, at https://interviewbuddy.local

    .venv-win\\Scripts\\python.exe backend\\scripts\\serve_lan.py

* Name: this script answers the network's "who is interviewbuddy.local?"
  questions (multicast DNS), so no device and no router needs a setting.
* https: browsers allow the microphone only on a secure page. A certificate for
  this one name is made on the first run, in data/lan. The key that signed it is
  deleted, so nobody can use it to imitate another site.
* Password: Buddy never serves a network with sign-in off. The first run asks
  you to choose one.

It uses the same .env and database as the normal server. Stop that one first.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

BACKEND_ROOT = Path(__file__).resolve().parents[1]
LAN_DIR = BACKEND_ROOT.parent / "data" / "lan"
ADMIN_EMAIL = "admin@alan.local"  # the account the app already uses, so the history stays
CERT_DAYS = 820                   # Apple devices refuse more than 825
OTHER_PORTS = (8000, 8100)        # where the normal server runs

MDNS_GROUP, MDNS_PORT = "224.0.0.251", 5353
TYPE_A, TYPE_AAAA, TYPE_NSEC, TYPE_ANY = 1, 28, 47, 255


def lan_ip() -> Optional[str]:
    """This computer's address on the network. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith("127.") else ip


# ── the name (multicast DNS, RFC 6762) ───────────────────────────────────────
def _pack_name(name: str) -> bytes:
    return b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"


def _read_name(data: bytes, at: int) -> tuple[str, int]:
    parts, end, jumps = [], None, 0
    while (size := data[at]) != 0:
        if size & 0xC0 == 0xC0:
            jumps += 1
            if jumps > 10:
                raise ValueError("name loops")
            end = end if end is not None else at + 2
            at = struct.unpack_from("!H", data, at)[0] & 0x3FFF
            continue
        parts.append(data[at + 1:at + 1 + size].decode("utf-8", "replace"))
        at += 1 + size
    return ".".join(parts), end if end is not None else at + 1


def mdns_reply(data: bytes, name: str, ip: str, *, legacy: bool = False) -> Optional[bytes]:
    """The answer to a packet that asks for `name`, else None. `legacy`: the
    asker is an ordinary DNS client, which wants its own question echoed."""
    try:
        ident, flags, count = struct.unpack_from("!HHH", data)
        if flags & 0x8000:
            return None  # somebody else's answer
        at, wanted = 12, []
        for _ in range(count):
            asked, at = _read_name(data, at)
            kind = struct.unpack_from("!H", data, at)[0]
            at += 4
            if asked.lower() == name.lower() and kind in (TYPE_A, TYPE_AAAA, TYPE_ANY) and kind not in wanted:
                wanted.append(kind)
    except (struct.error, IndexError, ValueError):
        return None
    if not wanted:
        return None
    owner, unique, ttl = _pack_name(name), 1 if legacy else 0x8001, 10 if legacy else 600
    answers = []
    if wanted != [TYPE_AAAA]:
        answers.append(owner + struct.pack("!HHIH", TYPE_A, unique, ttl, 4) + socket.inet_aton(ip))
    if TYPE_AAAA in wanted:
        # "This name has an IPv4 address and nothing else": without it, devices
        # wait seconds for an IPv6 answer that never comes. Sent without the
        # address: Windows waits 7 seconds, or fails, when that comes along.
        only_a = owner + b"\0\x01\x40"
        answers.append(owner + struct.pack("!HHIH", TYPE_NSEC, unique, ttl, len(only_a)) + only_a)
    questions = [owner + struct.pack("!HH", kind, 1) for kind in wanted] if legacy else []
    return (struct.pack("!HHHHHH", ident if legacy else 0, 0x8400, len(questions), len(answers), 0, 0)
            + b"".join(questions + answers))


def _mdns_socket(ip: str) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # browsers listen here too
        s.bind(("", MDNS_PORT))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(MDNS_GROUP) + socket.inet_aton(ip))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        s.settimeout(5)
    except OSError:
        s.close()
        raise
    return s


def answer_for_name(name: str) -> None:
    """Answers for ever, and follows this computer to a new address."""
    while True:
        ip = lan_ip()
        try:
            if ip is None:
                raise OSError("no network")
            with _mdns_socket(ip) as s:
                checked = time.monotonic()
                while time.monotonic() - checked < 30 or lan_ip() == ip:
                    if time.monotonic() - checked >= 30:
                        checked = time.monotonic()
                    try:
                        data, sender = s.recvfrom(9000)
                    except socket.timeout:
                        continue
                    except ConnectionResetError:  # Windows: an earlier reply was not accepted
                        continue
                    legacy = sender[1] != MDNS_PORT
                    if reply := mdns_reply(data, name, ip, legacy=legacy):
                        s.sendto(reply, sender if legacy else (MDNS_GROUP, MDNS_PORT))
        except OSError:
            time.sleep(5)


# ── the certificate ──────────────────────────────────────────────────────────
def _openssl() -> str:
    git = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "mingw64" / "bin" / "openssl.exe"
    found = shutil.which("openssl") or (str(git) if git.exists() else None)
    if not found:
        raise SystemExit("openssl was not found. It comes with Git for Windows: install that, then try again.")
    return found


def ensure_certificate(name: str, folder: Path = LAN_DIR) -> tuple[Path, Path, Path]:
    """(certificate, key, authority). The authority is the file a device can
    install to stop the browser's warning; it is valid for `name` only."""
    openssl = _openssl()
    cert, key, authority = folder / f"{name}.crt", folder / f"{name}.key", folder / f"{name}-authority.crt"

    def run(*args: object) -> None:
        done = subprocess.run([openssl, *map(str, args)], capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(f"openssl could not make the certificate:\n{done.stderr.strip()}")

    if cert.exists() and key.exists() and authority.exists():
        month = subprocess.run([openssl, "x509", "-checkend", str(30 * 86400), "-noout", "-in", str(cert)],
                               capture_output=True)
        if month.returncode == 0:
            return cert, key, authority
    folder.mkdir(parents=True, exist_ok=True)
    config, authority_key, request = folder / "openssl.cnf", folder / "authority.key", folder / "request.csr"
    config.write_text(f"""[req]
distinguished_name = dn
prompt = no
[dn]
CN = {name}
[authority]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign
subjectKeyIdentifier = hash
nameConstraints = critical, permitted;DNS:{name}
[site]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = DNS:{name}
""", encoding="ascii")
    curve = ("-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes")
    try:
        run("req", "-x509", *curve, "-keyout", authority_key, "-out", authority, "-days", CERT_DAYS, "-sha256",
            "-config", config, "-extensions", "authority", "-subj", f"/CN=Interview Buddy ({name})")
        run("req", "-new", *curve, "-keyout", key, "-out", request, "-config", config)
        run("x509", "-req", "-in", request, "-CA", authority, "-CAkey", authority_key, "-days", CERT_DAYS, "-sha256",
            "-set_serial", secrets.randbits(120), "-extfile", config, "-extensions", "site", "-out", cert)
    finally:
        for temporary in (config, authority_key, request):
            temporary.unlink(missing_ok=True)
    return cert, key, authority


# ── plain http → https ───────────────────────────────────────────────────────
def redirect_target(host: Optional[str], path: str, name: str, ip: Optional[str], port: int) -> str:
    asked = (host or "").split(":")[0]
    where = asked if ip and asked == ip else name
    return f"https://{where}{'' if port == 443 else f':{port}'}{path if path.startswith('/') else '/'}"


def start_redirect(name: str, port: int, http_port: int, host: str) -> None:
    class Redirect(BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self) -> None:  # noqa: N802
            self.send_response(307)
            self.send_header("Location", redirect_target(self.headers.get("Host"), self.path, name, lan_ip(), port))
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_HEAD = do_GET

        def log_message(self, *_: object) -> None:
            pass

    try:
        server = ThreadingHTTPServer((host, http_port), Redirect)
    except OSError:
        print(f"Port {http_port} is in use, so type the https:// part of the address too.")
        return
    threading.Thread(target=server.serve_forever, name="lan-redirect", daemon=True).start()


# ── start ────────────────────────────────────────────────────────────────────
def other_buddy() -> Optional[int]:
    """The port of a normal Buddy server that is still running. Two servers on
    one database would do the same background work twice."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port in OTHER_PORTS:
        try:
            with opener.open(f"http://127.0.0.1:{port}/api/local/_pid", timeout=2) as r:
                if "pid" in json.dumps(json.loads(r.read().decode())):
                    return port
        except Exception:  # noqa: BLE001 - nothing there, or not Buddy
            continue
    return None


def _token_secret(folder: Path = LAN_DIR) -> str:
    file = folder / "token-secret.txt"
    if not file.exists():
        folder.mkdir(parents=True, exist_ok=True)
        file.write_text(secrets.token_hex(32), encoding="ascii")
    return file.read_text(encoding="ascii").strip()


def read_password(prompt: str) -> str:
    """Shows a * for each letter, so it is clear that typing works."""
    if os.name != "nt" or not sys.stdin.isatty():
        return getpass.getpass(prompt)
    import msvcrt

    print(prompt, end="", flush=True)
    typed = ""
    while (key := msvcrt.getwch()) not in "\r\n":
        if key == "\x03":  # Ctrl+C
            raise KeyboardInterrupt
        if key in "\0\xe0":  # an arrow or function key: its second half follows
            msvcrt.getwch()
        elif key == "\b":
            if typed:
                typed = typed[:-1]
                print("\b \b", end="", flush=True)
        elif key.isprintable():
            typed += key
            print("*", end="", flush=True)
    print()
    return typed


def ensure_password() -> None:
    from sqlalchemy import select

    from buddy.db import db_session, init_db
    from buddy.models.buddy import BuddyLocalCredential
    from scripts.create_admin import MIN_PASSWORD_LENGTH, create_login

    init_db()
    with db_session() as s:
        if s.scalars(select(BuddyLocalCredential).where(BuddyLocalCredential.is_admin == 1).limit(1)).first():
            return
    print(f"Choose a password for Buddy ({MIN_PASSWORD_LENGTH} characters or more).")
    print("Click here, type it and press Enter. Each letter shows as a star.")
    while True:
        first = read_password("Password: ")
        if len(first) < MIN_PASSWORD_LENGTH:
            print(f"That is shorter than {MIN_PASSWORD_LENGTH} characters. Try again.")
        elif first != read_password("The same password again: "):
            print("The two are different. Try again.")
        else:
            create_login(ADMIN_EMAIL, first)
            print("Password saved. Starting Buddy ...")
            return


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Run Buddy for the other devices on this Wi-Fi.")
    p.add_argument("--name", default="interviewbuddy", help="the address becomes https://NAME.local")
    p.add_argument("--port", type=int, default=443)
    p.add_argument("--http-port", type=int, default=80, help="forwards http:// to https://")
    p.add_argument("--host", default="0.0.0.0", help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    label = a.name.lower().removesuffix(".local")
    if not (label.isascii() and label.replace("-", "").isalnum() and len(label) <= 63):
        p.error("the name can have only letters, digits and hyphens")
    name = f"{label}.local"

    if port := other_buddy():
        print(f"Buddy is already running on port {port}. Stop it first (Ctrl+C in its window), then run this again.")
        return 1
    with socket.socket() as s:
        try:
            s.bind((a.host, a.port))
        except OSError:
            print(f"Port {a.port} is used by another program. Stop that one, or add --port 8443.")
            return 1

    # Set before Buddy reads its settings; these win over .env.
    os.environ.update(BUDDY_AUTH_DISABLED="false", BUDDY_ALLOW_REMOTE="true", BUDDY_BIND_HOST=a.host,
                      JWT_SECRET=_token_secret())
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    cert, key, authority = ensure_certificate(name)
    ensure_password()
    start_redirect(name, a.port, a.http_port, a.host)
    threading.Thread(target=answer_for_name, args=(name,), name="lan-name", daemon=True).start()

    end = "" if a.port == 443 else f":{a.port}"
    print(f"""
Buddy for this Wi-Fi:  https://{name}{end}
If the name fails:     https://{lan_ip() or 'this-computer'}{end}
Sign in with:          {ADMIN_EMAIL} and your password
The browser warns once per device, because the certificate was made on this computer.
To stop the warning, install this file on the device: {authority}
Press Ctrl+C to stop.
""", flush=True)
    import uvicorn

    # No access log: some links carry a sign-in token.
    uvicorn.run("buddy.main:app", host=a.host, port=a.port, ssl_certfile=str(cert), ssl_keyfile=str(key),
                access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
