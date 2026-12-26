import base64
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import COOKIE
from app.state import Session, decode_frame, encode_frame, uid

NONCE = base64.b64encode(b"0" * 12).decode()


def start(client):
    response = client.post("/api/owner/start", json={})
    assert response.status_code == 200
    return response.json()


def frame(session, revision=0, size=20, **extra):
    return encode_frame(
        {
            "type": "update",
            "v": 1,
            "room": session["room"],
            "epoch": 1,
            "revision": revision,
            "nonce": NONCE,
            "request": "one",
            **extra,
        },
        b"x" * size,
    )


def guest(app, session):
    service = app.state.service
    value = Session(uid(), uid(), session["room"], "guest", time.time() + 3600, "guest.test")
    service.sessions[value.token] = value
    client = TestClient(app, base_url="https://guest.test", headers={"origin": "https://guest.test"})
    client.cookies.set(COOKIE, value.token, domain="guest.test", path="/")
    return client, value


def test_configuration_fails_closed(monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("OWNER_HOSTNAME", raising=False)
    with pytest.raises(KeyError):
        Settings.from_env()


def test_host_origin_and_authentication(app, client):
    assert client.get("/", headers={"host": "evil.test"}).status_code == 400
    assert client.get("/", headers={"cf-access-jwt-assertion": "invalid"}).status_code == 401
    assert (
        client.post("/api/owner/start", json={}, headers={"origin": "https://guest.test"}).status_code == 403
    )
    with TestClient(app, base_url="https://guest.test") as public:
        assert public.get("/").status_code == 200
        assert public.get("/api/session").status_code == 401
        assert public.get("/api/owner/devices").status_code == 401
        assert (
            public.post("/api/owner/start", json={}, headers={"origin": "https://guest.test"}).status_code
            == 401
        )
    response = client.get("/")
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_websocket_requires_session_and_exact_origin(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("wss://owner.test/ws"):
            pass
    start(client)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("wss://owner.test/ws", headers={"origin": "https://guest.test"}):
            pass


def test_revisions_clear_and_binary_limits(client, settings):
    session = start(client)
    with client.websocket_connect("wss://owner.test/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        assert ws.receive_json()["revision"] == 0
        ws.send_bytes(frame(session))
        assert ws.receive_json()["type"] == "ack"
        metadata, ciphertext = decode_frame(ws.receive_bytes(), settings.max_bytes)
        assert metadata["revision"] == 1 and ciphertext == b"x" * 20
        ws.send_bytes(frame(session))
        assert ws.receive_json()["type"] == "conflict"
        ws.receive_bytes()
        ws.send_bytes(frame(session, revision=1, size=settings.max_bytes + 17))
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "clear", "v": 1, "room": session["room"], "epoch": 1, "revision": 1})
        assert ws.receive_json()["type"] == "ack"
        assert ws.receive_json()["hasContent"] is False


def test_maximum_payload(client, settings):
    session = start(client)
    with client.websocket_connect("wss://owner.test/ws") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_bytes(frame(session, size=settings.max_bytes + 16))
        assert ws.receive_json()["type"] == "ack"
        _, ciphertext = decode_frame(ws.receive_bytes(), settings.max_bytes)
        assert len(ciphertext) == settings.max_bytes + 16


def test_individual_revocation_freezes_until_rotation(app, client):
    session = start(client)
    other, device = guest(app, session)
    remaining, survivor = guest(app, session)
    with client.websocket_connect("wss://owner.test/ws") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_bytes(frame(session))
        ws.receive_json()
        ws.receive_bytes()
        before = app.state.service.rooms[session["room"]].expires
        assert client.post("/api/owner/revoke", json={"id": device.id}).status_code == 200
        assert other.get("/api/session").status_code == 401
        assert remaining.get("/api/session").status_code == 200
        assert ws.receive_json()["type"] == "rotation_pending"
        rotation = ws.receive_json()
        ws.send_bytes(frame(session, revision=1))
        assert ws.receive_json()["type"] == "error"
        wrap = {"nonce": NONCE, "data": "A" * 64, "epoch": 2}
        ws.send_bytes(
            frame(
                session,
                revision=1,
                type="rotate",
                epoch=2,
                rotation=rotation["rotation"],
                keys={survivor.id: wrap},
            )
        )
        assert ws.receive_json()["type"] == "rotated"
        metadata, _ = decode_frame(ws.receive_bytes(), 10485760)
        assert metadata["epoch"] == 2
        assert metadata["expires"] == before
        assert remaining.get("/api/session").json()["wrappedKey"] == wrap


def test_guest_disconnect_revokes_session_and_preserves_ciphertext(app, client):
    session = start(client)
    public, device = guest(app, session)
    room = app.state.service.rooms[session["room"]]
    room.ciphertext = b"encrypted"
    assert public.post("/api/disconnect", json={}).status_code == 200
    assert device.token not in app.state.service.sessions
    assert room.ciphertext == b"encrypted"
    assert room.rotation


def test_owner_disconnect_preserves_guests(app, client):
    session = start(client)
    public, _ = guest(app, session)
    assert client.post("/api/disconnect", json={}).status_code == 200
    assert public.get("/api/session").status_code == 200
    assert client.get("/api/session").status_code == 401


def test_reset_requires_explicit_request(app, client):
    session = start(client)
    public, _ = guest(app, session)
    assert client.post("/api/owner/start", json={}).status_code == 409
    assert client.post("/api/owner/start", json={"reset": True}).status_code == 200
    assert public.get("/api/session").status_code == 401


def test_clipboard_isolation(app, client):
    session = start(client)
    with TestClient(
        app,
        base_url="https://owner.test",
        headers={"origin": "https://owner.test", "cf-access-jwt-assertion": "other"},
    ) as other:
        second = start(other)
        assert session["room"] != second["room"]
        with other.websocket_connect("wss://owner.test/ws") as ws:
            ws.receive_json()
            ws.receive_json()
            ws.send_bytes(frame(session))
            assert ws.receive_json()["type"] == "error"


def test_single_use_pairing_and_claim_binding(app, client):
    session = start(client)
    public = TestClient(app, base_url="https://guest.test", headers={"origin": "https://guest.test"})
    with client.websocket_connect("wss://owner.test/ws") as ws:
        ws.receive_json()
        ws.receive_json()
        assert client.post("/api/owner/pairing", json={"generation": "a" * 32}).status_code == 200
        attempt = public.post("/api/pairing/start", json={"message": "AAAA", "room": session["room"]}).json()
        assert ws.receive_json()["type"] == "pair_start"
        path = "/api/pairing/" + attempt["attempt"]
        assert public.post(path, json={}).status_code == 401
        headers = {"authorization": "Bearer " + attempt["token"]}
        assert (
            client.post(
                "/api/owner/pairing/" + attempt["attempt"], json={"action": "challenge", "message": "BBBB"}
            ).status_code
            == 200
        )
        assert public.post(path, json={}, headers=headers).json()["status"] == "challenge"
        assert public.post(path + "/finish", json={"message": "CCCC"}, headers=headers).status_code == 200
        assert ws.receive_json()["type"] == "pair_finish"
        wrapped = {"nonce": NONCE, "data": "A" * 64, "epoch": 1}
        assert (
            client.post(
                "/api/owner/pairing/" + attempt["attempt"], json={"action": "approve", "wrappedKey": wrapped}
            ).status_code
            == 200
        )
        assert ws.receive_json()["type"] == "paired"
        response = public.post(path, json={}, headers=headers)
        assert response.json()["status"] == "approved"
        cookie = response.headers["set-cookie"]
        assert (
            "HttpOnly" in cookie
            and "Secure" in cookie
            and "SameSite=strict" in cookie
            and "Domain=" not in cookie
        )
        assert public.get("/api/session").status_code == 200
        assert (
            public.post("/api/pairing/start", json={"message": "AAAA", "room": session["room"]}).status_code
            == 409
        )
        assert (
            client.post(
                "/api/owner/pairing/" + attempt["attempt"], json={"action": "approve", "wrappedKey": wrapped}
            ).status_code
            == 409
        )


@pytest.mark.asyncio
async def test_retention_and_session_deadlines(app):
    from app.state import Room

    service = app.state.service
    owner = Session(uid(), uid(), "room", "owner", time.time() + 100, "owner.test")
    room = Room("room", "owner", owner.id, ciphertext=b"encrypted", expires=time.time() - 1)
    service.rooms["room"] = room
    service.sessions[owner.token] = owner
    device = Session(uid(), uid(), "room", "guest", time.time() - 1, "guest.test")
    service.sessions[device.token] = device
    await service.sweep()
    assert room.ciphertext is None and room.expires is None
    assert device.token not in service.sessions
    assert room.rotation


def test_rate_limits(app):
    client = TestClient(app, base_url="https://guest.test", headers={"origin": "https://guest.test"})
    for _ in range(5):
        assert client.post("/api/pairing/start", json={"message": "AAAA"}).status_code == 404
    assert client.post("/api/pairing/start", json={"message": "AAAA"}).status_code == 429


def test_large_http_body_rejected(client):
    assert client.post("/api/owner/start", content=b"x" * 20000).status_code == 413


def test_no_payload_logging(client, caplog):
    session = start(client)
    with client.websocket_connect("wss://owner.test/ws") as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_bytes(frame(session))
        ws.receive_json()
        ws.receive_bytes()
    assert "xxxxxxxxxxxxxxxxxxxx" not in caplog.text


def test_guest_expiry_is_absolute_and_reconnect_does_not_extend(app, client):
    session = start(client)
    public, device = guest(app, session)
    expiry = device.expires
    for _ in range(3):
        assert public.get("/api/session").json()["expires"] == expiry
    device.expires = time.time() - 1
    assert public.get("/api/session").status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with public.websocket_connect("wss://guest.test/ws"):
            pass


def test_pairing_deadline_enforced_before_sweep(app, client):
    session = start(client)
    public = TestClient(app, base_url="https://guest.test", headers={"origin": "https://guest.test"})
    with client.websocket_connect("wss://owner.test/ws") as ws:
        ws.receive_json()
        ws.receive_json()
        client.post("/api/owner/pairing", json={"generation": "b" * 32})
        app.state.service.rooms[session["room"]].pairing_expires = time.time() - 1
        assert (
            public.post("/api/pairing/start", json={"message": "AAAA", "room": session["room"]}).status_code
            == 409
        )


def test_global_pairing_limit_across_ips(app):
    service = app.state.service
    service.proxies = [__import__("ipaddress").ip_network("127.0.0.0/8")]
    public = TestClient(
        app,
        base_url="https://guest.test",
        client=("127.0.0.1", 1234),
        headers={"origin": "https://guest.test"},
    )
    for number in range(service.settings.pairing_global):
        assert (
            public.post(
                "/api/pairing/start",
                json={"message": "AAAA"},
                headers={"cf-connecting-ip": f"192.0.2.{number + 1}"},
            ).status_code
            == 404
        )
    assert (
        public.post(
            "/api/pairing/start", json={"message": "AAAA"}, headers={"cf-connecting-ip": "192.0.2.254"}
        ).status_code
        == 429
    )


def test_untrusted_ip_header_does_not_bypass_limit(app):
    public = TestClient(
        app,
        base_url="https://guest.test",
        client=("198.51.100.1", 1234),
        headers={"origin": "https://guest.test"},
    )
    for number in range(5):
        assert (
            public.post(
                "/api/pairing/start",
                json={"message": "AAAA"},
                headers={"cf-connecting-ip": f"192.0.2.{number + 1}"},
            ).status_code
            == 404
        )
    assert (
        public.post(
            "/api/pairing/start", json={"message": "AAAA"}, headers={"cf-connecting-ip": "192.0.2.100"}
        ).status_code
        == 429
    )


def test_restart_drops_all_state(settings):
    from app.main import create_app
    from tests.conftest import TestAuth

    first = create_app(settings, TestAuth())
    with TestClient(
        first,
        base_url="https://owner.test",
        headers={"origin": "https://owner.test", "cf-access-jwt-assertion": "owner"},
    ) as client:
        session = start(client)
        public, device = guest(first, session)
    second = create_app(settings, TestAuth())
    with TestClient(second, base_url="https://guest.test") as restarted:
        restarted.cookies.set(COOKIE, device.token, domain="guest.test", path="/")
        assert restarted.get("/api/session").status_code == 401
        assert not second.state.service.rooms


@pytest.mark.asyncio
async def test_disconnected_peer_does_not_break_broadcast_or_cleanup(app):
    from app.state import Room

    class ClosedSocket:
        async def send_json(self, value):
            raise WebSocketDisconnect(1006)

        async def close(self, code):
            raise WebSocketDisconnect(1006)

    service = app.state.service
    session = Session(uid(), uid(), "room", "owner", time.time() + 100, "owner.test", socket=ClosedSocket())
    room = Room("room", "owner", session.id, ciphertext=b"encrypted", expires=time.time() - 1)
    service.rooms["room"] = room
    service.sessions[session.token] = session
    await service.broadcast(room, {"type": "state"})
    await service.sweep()
    assert room.ciphertext is None


def test_guest_cleanup_is_idempotent_and_revokes_old_session(app):
    public = TestClient(app, base_url="https://guest.test", headers={"origin": "https://guest.test"})
    assert public.post("/api/guest/cleanup", json={}).status_code == 200
    assert public.post("/api/guest/cleanup", json={}).status_code == 200
    owner_client = TestClient(
        app,
        base_url="https://owner.test",
        headers={"origin": "https://owner.test", "cf-access-jwt-assertion": "owner"},
    )
    owner = start(owner_client)
    guest_client, device = guest(app, owner)
    assert guest_client.post("/api/guest/cleanup", json={}).status_code == 200
    assert device.token not in app.state.service.sessions


def test_static_nested_font_path_is_served(client):
    font = client.get("/static/fonts/Aldrich.ttf")
    wordlist = client.get("/static/eff_large_wordlist.txt")
    assert font.status_code == 200
    assert font.headers["content-type"] == "font/ttf"
    assert len(font.content) > 10000
    assert wordlist.status_code == 200
    assert client.get("/static/../app/main.py").status_code == 404
