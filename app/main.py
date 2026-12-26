import asyncio
import base64
import contextlib
import ipaddress
import json
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from .auth import CloudflareAuth
from .config import Settings
from .state import Attempt, Limiter, Room, Session, decode_frame, uid

STATIC = Path(__file__).resolve().parent.parent / "frontend" / "static"
COOKIE = "__Host-wc_session"


def opaque_message(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_+/=-]{1,4096}", value):
        raise HTTPException(400, "Invalid pairing message")
    return value


def nonce_valid(value):
    try:
        return isinstance(value, str) and len(base64.b64decode(value, validate=True)) == 12
    except (ValueError, TypeError):
        return False


def wrapped_valid(value):
    try:
        return (
            isinstance(value, dict)
            and set(value) == {"nonce", "data", "epoch"}
            and nonce_valid(value["nonce"])
            and isinstance(value["data"], str)
            and len(value["data"]) == 64
            and len(base64.b64decode(value["data"], validate=True)) == 48
            and type(value["epoch"]) is int
        )
    except (ValueError, TypeError):
        return False


async def body(request):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 16384:
            raise HTTPException(413, "Request too large")
    try:
        value = json.loads(data)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Invalid JSON request") from None


class Service:
    def __init__(self, settings, auth):
        self.settings = settings
        self.auth = auth
        self.rooms = {}
        self.sessions = {}
        self.attempts = {}
        self.limiter = Limiter()
        self.proxies = [ipaddress.ip_network(x) for x in settings.trusted_proxies]
        self.owner_lock = asyncio.Lock()

    def ip(self, request):
        peer = request.client.host if request.client else ""
        try:
            if any(ipaddress.ip_address(peer) in network for network in self.proxies):
                claimed = request.headers.get("cf-connecting-ip", peer)
                return str(ipaddress.ip_address(claimed))
        except ValueError:
            pass
        return peer

    def origin(self, request):
        host = request.headers.get("host", "")
        if host not in (self.settings.owner_hostname, self.settings.guest_hostname):
            raise HTTPException(400, "Unexpected hostname")
        if request.headers.get("origin") != f"https://{host}":
            raise HTTPException(403, "Unexpected origin")

    def session(self, request, role=None):
        token = request.cookies.get(COOKIE, "")
        session = self.sessions.get(token)
        if not session or session.expires <= time.time() or session.host != request.headers.get("host"):
            raise HTTPException(401, "Session expired or revoked; pair again")
        if role and session.role != role:
            raise HTTPException(403, "Owner session required")
        if session.role == "owner":
            identity = getattr(request.state, "identity", None)
            if not identity or identity.subject != session.subject:
                raise HTTPException(401, "Owner authentication required")
        return session

    def members(self, room):
        return [s for s in self.sessions.values() if s.room_id == room.id and s.expires > time.time()]

    async def broadcast(self, room, value):
        await asyncio.gather(*(s.send(value) for s in self.members(room)))

    async def notify_owner(self, room, value):
        for s in self.members(room):
            if s.id == room.owner_id:
                await s.send(value)
                return

    def devices(self, room):
        return [
            {"id": s.id, "expires": s.expires, "connected": s.socket is not None}
            for s in self.members(room)
            if s.role == "guest"
        ]

    async def rotation_notice(self, room):
        await self.broadcast(room, {"type": "rotation_pending", "rotation": room.rotation})
        await self.notify_owner(
            room,
            {
                "type": "rotate",
                "rotation": room.rotation,
                "epoch": room.epoch + 1,
                "devices": self.devices(room),
                "revision": room.revision,
            },
        )

    async def revoke(self, session, rotate=True):
        self.sessions.pop(session.token, None)
        if session.socket:
            with contextlib.suppress(TimeoutError, RuntimeError, OSError, WebSocketDisconnect):
                await asyncio.wait_for(session.socket.close(code=4401), 5)
        room = self.rooms.get(session.room_id)
        if room and session.role == "guest" and rotate:
            room.rotation = uid()
            self.invalidate_pairing(room)
            await self.rotation_notice(room)
        if room and session.role == "owner":
            self.invalidate_pairing(room)

    def invalidate_pairing(self, room):
        room.generation = None
        room.pairing_expires = 0
        for key, attempt in list(self.attempts.items()):
            if attempt.room_id == room.id and attempt.status != "approved":
                del self.attempts[key]

    async def sweep(self):
        now = time.time()
        for room in list(self.rooms.values()):
            async with room.lock:
                if room.expires and room.expires <= now:
                    room.ciphertext = room.nonce = room.expires = None
                    room.revision += 1
                    await self.broadcast(room, room.frame())
                if room.generation and room.pairing_expires <= now:
                    self.invalidate_pairing(room)
                    await self.notify_owner(room, {"type": "pairing_expired"})
                for session in list(self.sessions.values()):
                    if session.room_id == room.id and session.expires <= now:
                        await self.revoke(session)
                if not any(s.room_id == room.id for s in self.sessions.values()):
                    self.rooms.pop(room.id, None)
        for key, attempt in list(self.attempts.items()):
            if attempt.expires <= now:
                del self.attempts[key]


def create_app(settings=None, auth=None):
    settings = settings or Settings.from_env()
    service = Service(settings, auth or CloudflareAuth(settings))

    @asynccontextmanager
    async def lifespan(app):
        async def cleanup():
            while True:
                await asyncio.sleep(1)
                await service.sweep()

        task = asyncio.create_task(cleanup())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        service.sessions.clear()
        service.rooms.clear()
        service.attempts.clear()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.service = service

    @app.middleware("http")
    async def protect(request, call_next):
        try:
            host = request.headers.get("host", "")
            if host not in (settings.owner_hostname, settings.guest_hostname):
                raise HTTPException(400, "Unexpected hostname")
            service.limiter.hit("requests:global", 1200)
            service.limiter.hit("requests:" + service.ip(request), 300)
            if request.method not in ("GET", "HEAD"):
                service.origin(request)
            if host == settings.owner_hostname:
                request.state.identity = await service.auth.verify(
                    request.headers.get("cf-access-jwt-assertion", "")
                )
            response = await call_next(request)
        except HTTPException as error:
            response = JSONResponse({"detail": error.detail}, error.status_code)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Permissions-Policy": "clipboard-read=(), clipboard-write=(self), camera=(), microphone=(), geolocation=()",
                "Content-Security-Policy": "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; font-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'",
                "Strict-Transport-Security": "max-age=31536000",
            }
        )
        return response

    def cookie(response, session):
        response.set_cookie(COOKIE, session.token, secure=True, httponly=True, samesite="strict", path="/")

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/static/{name:path}")
    async def static(name: str):
        if (
            name not in {"app.js", "style.css", "eff_large_wordlist.txt", "fonts/Aldrich.ttf"}
            or not (STATIC / name).is_file()
        ):
            raise HTTPException(404)
        return FileResponse(STATIC / name)

    @app.get("/api/config")
    async def config(request: Request):
        return {
            "role": "owner" if request.headers["host"] == settings.owner_hostname else "guest",
            "guestOrigin": f"https://{settings.guest_hostname}",
            "maxBytes": settings.max_bytes,
            "pairingTTL": settings.pairing_ttl,
            "sessionTTL": settings.session_ttl,
            "clipboardTTL": settings.clipboard_ttl,
        }

    @app.post("/api/owner/start")
    async def owner_start(request: Request):
        identity = getattr(request.state, "identity", None)
        if not identity:
            raise HTTPException(401, "Owner authentication required")
        data = await body(request)
        async with service.owner_lock:
            existing = next((r for r in service.rooms.values() if r.subject == identity.subject), None)
            if existing and data.get("reset") is not True:
                raise HTTPException(
                    409,
                    "An owner session already exists. Reset explicitly to clear its clipboard and revoke its devices.",
                )
            if existing:
                async with existing.lock:
                    for s in list(service.sessions.values()):
                        if s.room_id == existing.id:
                            await service.revoke(s, rotate=False)
                    service.invalidate_pairing(existing)
                    service.rooms.pop(existing.id, None)
            if len(service.sessions) >= settings.max_connections:
                raise HTTPException(503, "Session capacity reached")
            room = Room(uid(), identity.subject, uid())
            session = Session(
                room.owner_id,
                uid(),
                room.id,
                "owner",
                identity.expires,
                settings.owner_hostname,
                identity.subject,
            )
            service.rooms[room.id] = room
            service.sessions[session.token] = session
        result = JSONResponse(
            {"room": room.id, "id": session.id, "epoch": room.epoch, "expires": session.expires}
        )
        cookie(result, session)
        return result

    @app.get("/api/session")
    async def session_info(request: Request):
        session = service.session(request)
        room = service.rooms[session.room_id]
        return {
            "id": session.id,
            "room": room.id,
            "role": session.role,
            "expires": session.expires,
            "epoch": room.epoch,
            "rotation": room.rotation,
            "wrappedKey": session.wrapped_key,
        }

    @app.post("/api/guest/cleanup")
    async def guest_cleanup(request: Request):
        if request.headers["host"] != settings.guest_hostname:
            raise HTTPException(403)
        token = request.cookies.get(COOKIE, "")
        session = service.sessions.get(token)
        if session and session.host == settings.guest_hostname and session.role == "guest":
            room = service.rooms.get(session.room_id)
            if room:
                async with room.lock:
                    await service.revoke(session)
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
        return response

    @app.post("/api/disconnect")
    async def disconnect(request: Request):
        session = service.session(request)
        room = service.rooms[session.room_id]
        async with room.lock:
            await service.revoke(session)
        result = JSONResponse({"ok": True})
        result.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
        return result

    @app.get("/api/owner/devices")
    async def devices(request: Request):
        session = service.session(request, "owner")
        return service.devices(service.rooms[session.room_id])

    @app.post("/api/owner/revoke")
    async def revoke(request: Request):
        owner = service.session(request, "owner")
        data = await body(request)
        room = service.rooms[owner.room_id]
        async with room.lock:
            target = next(
                (s for s in service.members(room) if s.id == data.get("id") and s.role == "guest"), None
            )
            if not target:
                raise HTTPException(404, "Device not found")
            await service.revoke(target)
        return {"ok": True}

    @app.post("/api/owner/pairing")
    async def new_pairing(request: Request):
        owner = service.session(request, "owner")
        data = await body(request)
        generation = data.get("generation")
        if not isinstance(generation, str) or not re.fullmatch(r"[a-zA-Z0-9-]{20,64}", generation):
            raise HTTPException(400, "Invalid generation")
        room = service.rooms[owner.room_id]
        async with room.lock:
            if room.rotation or not owner.socket:
                raise HTTPException(409, "Owner must be connected and key rotation complete")
            service.invalidate_pairing(room)
            room.generation = generation
            room.pairing_expires = time.time() + settings.pairing_ttl
        return {"expires": room.pairing_expires}

    @app.post("/api/pairing/start")
    async def pairing_start(request: Request):
        if request.headers["host"] != settings.guest_hostname:
            raise HTTPException(403)
        service.limiter.hit("pair:global", settings.pairing_global)
        service.limiter.hit("pair:" + service.ip(request), settings.pairing_per_ip)
        data = await body(request)
        message = opaque_message(data.get("message"))
        room_id = data.get("room")
        candidates = [r for r in service.rooms.values() if r.generation and r.pairing_expires > time.time()]
        room = (
            service.rooms.get(room_id)
            if isinstance(room_id, str)
            else (candidates[0] if len(candidates) == 1 else None)
        )
        if not room:
            raise HTTPException(404, "No available pairing. Open the link shown on the owner device.")
        async with room.lock:
            owner = next((s for s in service.members(room) if s.id == room.owner_id and s.socket), None)
            if not owner or not room.generation or room.pairing_expires <= time.time() or room.rotation:
                raise HTTPException(409, "Pairing unavailable")
            if (
                len(service.attempts) >= 100
                or sum(a.room_id == room.id for a in service.attempts.values()) >= 5
            ):
                raise HTTPException(429, "Too many pending attempts")
            if (
                len(service.members(room)) >= settings.max_connections_per_user
                or len(service.sessions) >= settings.max_connections
            ):
                raise HTTPException(503, "Device limit reached")
            attempt = Attempt(
                uid(), uid(), room.id, room.generation, min(time.time() + 60, room.pairing_expires), uid()
            )
            service.attempts[attempt.id] = attempt
            await owner.send(
                {
                    "type": "pair_start",
                    "attempt": attempt.id,
                    "guest": attempt.guest_id,
                    "generation": attempt.generation,
                    "message": message,
                }
            )
        return {
            "attempt": attempt.id,
            "token": attempt.token,
            "room": room.id,
            "generation": attempt.generation,
            "guest": attempt.guest_id,
            "expires": attempt.expires,
        }

    def get_attempt(request, attempt_id):
        attempt = service.attempts.get(attempt_id)
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if (
            request.headers["host"] != settings.guest_hostname
            or not attempt
            or attempt.expires <= time.time()
            or not secrets.compare_digest(attempt.token, token)
        ):
            raise HTTPException(401, "Pairing expired or invalid")
        return attempt

    @app.post("/api/pairing/{attempt_id}")
    async def pairing_poll(attempt_id: str, request: Request):
        service.origin(request)
        attempt = get_attempt(request, attempt_id)
        result = JSONResponse(
            {
                "status": attempt.status,
                "message": attempt.response,
                "wrappedKey": attempt.wrapped_key,
                "guest": attempt.guest_id,
            }
        )
        if attempt.status == "approved":
            session = service.sessions.get(attempt.session_token)
            if not session or session.expires <= time.time():
                raise HTTPException(401, "Session revoked")
            cookie(result, session)
        return result

    @app.post("/api/pairing/{attempt_id}/finish")
    async def pairing_finish(attempt_id: str, request: Request):
        attempt = get_attempt(request, attempt_id)
        data = await body(request)
        message = opaque_message(data.get("message"))
        room = service.rooms[attempt.room_id]
        async with room.lock:
            if attempt.status != "challenge" or room.generation != attempt.generation:
                raise HTTPException(409, "Pairing no longer available")
            attempt.status = "verifying"
            await service.notify_owner(
                room,
                {"type": "pair_finish", "attempt": attempt.id, "guest": attempt.guest_id, "message": message},
            )
        return {"ok": True}

    @app.post("/api/owner/pairing/{attempt_id}")
    async def owner_pairing(attempt_id: str, request: Request):
        owner = service.session(request, "owner")
        data = await body(request)
        room = service.rooms[owner.room_id]
        async with room.lock:
            attempt = service.attempts.get(attempt_id)
            if (
                not attempt
                or attempt.room_id != room.id
                or attempt.generation != room.generation
                or attempt.expires <= time.time()
                or room.pairing_expires <= time.time()
                or room.rotation
            ):
                raise HTTPException(409, "Pairing expired or consumed")
            if data.get("action") == "reject":
                attempt.status = "rejected"
            elif data.get("action") == "challenge" and attempt.status == "waiting":
                attempt.response = opaque_message(data.get("message"))
                attempt.status = "challenge"
            elif data.get("action") == "approve" and attempt.status == "verifying":
                wrapped = data.get("wrappedKey")
                if not wrapped_valid(wrapped) or wrapped["epoch"] != room.epoch:
                    raise HTTPException(400, "Invalid wrapped key")
                if (
                    len(service.members(room)) >= settings.max_connections_per_user
                    or len(service.sessions) >= settings.max_connections
                ):
                    raise HTTPException(503, "Device limit reached")
                session = Session(
                    attempt.guest_id,
                    uid(),
                    room.id,
                    "guest",
                    time.time() + settings.session_ttl,
                    settings.guest_hostname,
                    wrapped_key=wrapped,
                )
                service.sessions[session.token] = session
                attempt.status = "approved"
                attempt.wrapped_key = wrapped
                attempt.session_token = session.token
                service.invalidate_pairing(room)
                await service.notify_owner(room, {"type": "paired", "guest": session.id})
            else:
                raise HTTPException(409, "Unexpected pairing step")
        return {"ok": True}

    @app.websocket("/ws")
    async def websocket(ws: WebSocket):
        session = None
        try:
            service.origin(ws)
            service.limiter.hit("ws:global", 120)
            service.limiter.hit("ws:" + service.ip(ws), 30)
            if ws.headers["host"] == settings.owner_hostname:
                ws.state.identity = await service.auth.verify(ws.headers.get("cf-access-jwt-assertion", ""))
            session = service.session(ws)
            if session.socket:
                await session.socket.close(code=1012)
            session.socket = None
            room = service.rooms[session.room_id]
            await ws.accept()
            session.socket = ws
            await session.send(
                {
                    "type": "hello",
                    "id": session.id,
                    "expires": session.expires,
                    "wrappedKey": session.wrapped_key,
                    "epoch": room.epoch,
                }
            )
            async with room.lock:
                await session.send(room.frame())
                if room.rotation and session.role == "owner":
                    await service.rotation_notice(room)
            while True:
                message = await asyncio.wait_for(ws.receive(), max(0.01, session.expires - time.time()))
                if message["type"] == "websocket.disconnect":
                    break
                if session.token not in service.sessions or session.expires <= time.time():
                    break
                service.limiter.hit("messages:" + session.id, 120)
                try:
                    ciphertext = None
                    if message.get("bytes") is not None:
                        data, ciphertext = decode_frame(message["bytes"], settings.max_bytes)
                    else:
                        raw = message.get("text", "")
                        if len(raw) > 16384:
                            raise ValueError("Control message too large")
                        data = json.loads(raw)
                    if not isinstance(data, dict):
                        raise ValueError("Invalid message")
                    async with room.lock:
                        if session.token not in service.sessions or session.expires <= time.time():
                            break
                        await handle_message(service, room, session, data, ciphertext)
                except (ValueError, KeyError, TypeError, UnicodeError):
                    await session.send({"type": "error", "message": "Invalid message or payload size"})
        except HTTPException:
            with contextlib.suppress(RuntimeError, OSError):
                await ws.close(code=4401)
        except (WebSocketDisconnect, TimeoutError, RuntimeError, OSError):
            pass
        finally:
            if session and session.socket is ws:
                session.socket = None
            with contextlib.suppress(RuntimeError, OSError):
                await ws.close()

    return app


async def handle_message(service, room, session, data, ciphertext):
    kind = data.get("type")
    if kind == "get":
        await session.send(room.frame())
        return
    if kind == "ping":
        await session.send({"type": "pong"})
        return
    if kind not in ("update", "clear", "rotate"):
        raise ValueError()
    if data.get("v") != 1 or data.get("room") != room.id:
        raise ValueError()
    if type(data.get("revision")) is not int or data["revision"] != room.revision:
        await session.send({"type": "conflict", "revision": room.revision})
        await session.send(room.frame())
        return
    if kind == "rotate":
        if session.role != "owner" or not room.rotation or data.get("rotation") != room.rotation:
            raise ValueError()
        if data.get("epoch") != room.epoch + 1:
            raise ValueError()
        keys = data.get("keys")
        guests = [s for s in service.members(room) if s.role == "guest"]
        if not isinstance(keys, dict) or set(keys) != {s.id for s in guests}:
            raise ValueError()
        if any(not wrapped_valid(k) or k["epoch"] != room.epoch + 1 for k in keys.values()):
            raise ValueError()
        if (room.ciphertext is None) != (ciphertext is None):
            raise ValueError()
        if ciphertext is not None and not nonce_valid(data.get("nonce")):
            raise ValueError()
        room.epoch += 1
        room.rotation = None
        room.ciphertext = ciphertext
        room.nonce = data.get("nonce") if ciphertext is not None else None
        room.revision += 1
        for guest in guests:
            guest.wrapped_key = keys[guest.id]
            await guest.send({"type": "key", "epoch": room.epoch, "wrappedKey": guest.wrapped_key})
        await session.send({"type": "rotated", "epoch": room.epoch, "revision": room.revision})
        await service.broadcast(room, room.frame())
        return
    if room.rotation:
        await session.send({"type": "error", "message": "Waiting for owner key rotation"})
        return
    if data.get("epoch") != room.epoch:
        await session.send({"type": "conflict", "revision": room.revision})
        await session.send(room.frame())
        return
    if kind == "update":
        if ciphertext is None or not nonce_valid(data.get("nonce")):
            raise ValueError()
        used = sum(len(r.ciphertext or b"") for r in service.rooms.values())
        if used + len(ciphertext) * 2 > service.settings.max_memory:
            await session.send({"type": "error", "message": "Server memory budget exceeded"})
            return
        room.ciphertext = ciphertext
        room.nonce = data["nonce"]
        room.expires = time.time() + service.settings.clipboard_ttl
    else:
        room.ciphertext = room.nonce = room.expires = None
    room.revision += 1
    await session.send({"type": "ack", "revision": room.revision, "request": data.get("request")})
    await service.broadcast(room, room.frame())
