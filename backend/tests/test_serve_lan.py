"""Buddy on the home network: the name, the certificate, the redirect, sign-in."""
from __future__ import annotations

import socket
import ssl
import struct
import threading

import pytest

from scripts import serve_lan as lan

NAME, IP = "interviewbuddy.local", "192.168.1.5"


def ask(name=NAME, kind=lan.TYPE_A, ident=7):
    return struct.pack("!HHHHHH", ident, 0, 1, 0, 0, 0) + lan._pack_name(name) + struct.pack("!HH", kind, 1)


def test_the_name_is_answered_with_this_computers_address():
    reply = lan.mdns_reply(ask("InterviewBuddy.local"), NAME, IP)
    assert struct.unpack_from("!HHHHHH", reply) == (0, 0x8400, 0, 1, 0, 0)
    owner, at = lan._read_name(reply, 12)
    assert owner == NAME
    assert struct.unpack_from("!HHIH", reply, at) == (lan.TYPE_A, 0x8001, 600, 4)
    assert socket.inet_ntoa(reply[at + 10:at + 14]) == IP


def test_an_ipv6_question_is_told_there_is_none_so_phones_do_not_wait():
    reply = lan.mdns_reply(ask(kind=lan.TYPE_AAAA), NAME, IP)
    _, at = lan._read_name(reply, 12)
    assert struct.unpack_from("!H", reply, at)[0] == lan.TYPE_NSEC
    assert socket.inet_aton(IP) not in reply  # Windows stalls for 7 seconds when the address comes along


def test_both_questions_in_one_packet_get_both_answers():
    both = struct.pack("!HHHHHH", 0, 0, 2, 0, 0, 0) + ask()[12:] + ask(kind=lan.TYPE_AAAA)[12:]
    reply = lan.mdns_reply(both, NAME, IP)
    assert struct.unpack_from("!HHHHHH", reply) == (0, 0x8400, 0, 2, 0, 0) and socket.inet_aton(IP) in reply


def test_an_ordinary_dns_client_gets_its_question_and_id_back():
    reply = lan.mdns_reply(ask(), NAME, IP, legacy=True)
    assert struct.unpack_from("!HHHHHH", reply) == (7, 0x8400, 1, 1, 0, 0)
    assert reply[12:].startswith(ask()[12:])


@pytest.mark.parametrize("packet", [
    ask("printer.local"), ask(kind=16), b"", b"\0" * 5, ask()[:-6],
    struct.pack("!HHHHHH", 0, 0x8400, 1, 0, 0, 0) + ask()[12:],            # an answer, not a question
    struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0) + b"\xc0\x0c\0\x01\0\x01",    # a name that points at itself
])
def test_other_and_broken_packets_are_ignored(packet):
    assert lan.mdns_reply(packet, NAME, IP) is None


def test_redirect_keeps_the_page_and_never_leaves_this_computer():
    go = lambda host, path="/design-practice?x=1", port=443: lan.redirect_target(host, path, NAME, IP, port)
    assert go(NAME) == f"https://{NAME}/design-practice?x=1"
    assert go(f"{IP}:80") == f"https://{IP}/design-practice?x=1"
    assert go("evil.example") == f"https://{NAME}/design-practice?x=1"
    assert go(NAME, "//evil.example") == f"https://{NAME}//evil.example"
    assert go(NAME, "/", 8443) == f"https://{NAME}:8443/"


def test_the_certificate_is_trusted_for_this_name_only(tmp_path):
    try:
        lan._openssl()
    except SystemExit:
        pytest.skip("openssl is not installed")
    cert, key, authority = lan.ensure_certificate(NAME, tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(p.name for p in (cert, key, authority))
    before = cert.read_bytes()
    assert lan.ensure_certificate(NAME, tmp_path)[0].read_bytes() == before  # kept, not made again

    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    client = ssl.create_default_context(cafile=str(authority))

    def connect(host):
        a, b = socket.socketpair()

        def serve():
            try:
                server.wrap_socket(a, server_side=True).close()
            except OSError:
                a.close()

        t = threading.Thread(target=serve)
        t.start()
        try:
            client.wrap_socket(b, server_hostname=host).close()
        finally:
            b.close()
            t.join(5)

    connect(NAME)
    with pytest.raises(ssl.SSLCertVerificationError):
        connect("bank.example")


def test_password_guessing_is_slowed_down(monkeypatch):
    from fastapi.testclient import TestClient

    from buddy import config
    from buddy.api import local
    from buddy.api.common import RateLimiterMemory
    from buddy.db import init_db
    from buddy.main import app

    init_db()
    monkeypatch.setenv("BUDDY_AUTH_DISABLED", "false")
    monkeypatch.setenv("JWT_SECRET", "s" * 48)
    monkeypatch.setattr(local, "_login_limiter", RateLimiterMemory(points=3, duration_seconds=60))
    config.get_properties.cache_clear()
    try:
        c = TestClient(app)
        codes = [c.post("/api/local/login", json={"email": "nobody@x.test", "password": "wrong-one"}).status_code
                 for _ in range(4)]
        assert codes == [401, 401, 401, 429]
    finally:
        config.get_properties.cache_clear()


@pytest.mark.skipif(lan.os.name != "nt", reason="Windows terminal keys")
def test_password_shows_stars_and_handles_backspace_and_arrows(monkeypatch, capsys):
    import msvcrt

    keys = iter("ab\bcd" + "\xe0K" + "\r")
    monkeypatch.setattr(msvcrt, "getwch", lambda: next(keys))
    monkeypatch.setattr(lan.sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
    assert lan.read_password("Password: ") == "acd"
    assert capsys.readouterr().out == "Password: **\b \b**\n"
