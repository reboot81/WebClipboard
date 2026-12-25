import asyncio
import json
import secrets
import struct
import time
from collections import deque
from dataclasses import dataclass, field

from fastapi import HTTPException, WebSocket, WebSocketDisconnect


def uid():
    return secrets.token_urlsafe(24)


class Limiter:
    def __init__(self):
        self.buckets = {}

    def hit(self, key: str, limit: int, period: float = 60):
        now = time.monotonic()
        bucket = self.buckets.setdefault(key, deque())
        while bucket and bucket[0] <= now - period:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(429, "Rate limit exceeded; try again later")
        bucket.append(now)
        if len(self.buckets) > 10000:
            self.buckets = {k: v for k, v in self.buckets.items() if v and v[-1] > now - 60}
            if len(self.buckets) > 10000:
                raise HTTPException(429, "Rate limit capacity reached")


@dataclass
class Session:
    id: str
    token: str
    room_id: str
    role: str
    expires: float
    host: str
    subject: str = ""
    wrapped_key: dict | None = None
    socket: WebSocket | None = None
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, value):
        if not self.socket:
            return
        async with self.send_lock:
            try:
                if isinstance(value, bytes):
                    await asyncio.wait_for(self.socket.send_bytes(value), 5)
                else:
                    await asyncio.wait_for(self.socket.send_json(value), 5)
            except (TimeoutError, RuntimeError, OSError, WebSocketDisconnect):
                try:
                    await asyncio.wait_for(self.socket.close(code=1013), 5)
                except (TimeoutError, RuntimeError, OSError, WebSocketDisconnect):
                    pass


@dataclass
class Attempt:
    id: str
    token: str
    room_id: str
    generation: str
    expires: float
    guest_id: str
    status: str = "waiting"
    response: str | None = None
    wrapped_key: dict | None = None
    session_token: str | None = None


@dataclass
class Room:
    id: str
    subject: str
    owner_id: str
    revision: int = 0
    epoch: int = 1
    ciphertext: bytes | None = None
    nonce: str | None = None
    expires: float | None = None
    generation: str | None = None
    pairing_expires: float = 0
    rotation: str | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def metadata(self):
        return {
            "type": "state",
            "v": 1,
            "room": self.id,
            "revision": self.revision,
            "epoch": self.epoch,
            "nonce": self.nonce,
            "expires": self.expires,
            "rotation": self.rotation,
            "hasContent": self.ciphertext is not None,
        }

    def frame(self):
        meta = self.metadata()
        if self.ciphertext is None:
            return meta
        return encode_frame(meta, self.ciphertext)


def encode_frame(metadata: dict, body: bytes) -> bytes:
    header = json.dumps(metadata, separators=(",", ":")).encode()
    return struct.pack("!I", len(header)) + header + body


def decode_frame(data: bytes, max_bytes: int):
    if not 4 <= len(data) <= max_bytes + 16 + 4100:
        raise ValueError("Payload size violation")
    size = struct.unpack("!I", data[:4])[0]
    if not 1 <= size <= 4096 or 4 + size > len(data):
        raise ValueError("Invalid envelope")
    header = json.loads(data[4 : 4 + size])
    body = data[4 + size :]
    if not isinstance(header, dict) or not 16 <= len(body) <= max_bytes + 16:
        raise ValueError("Invalid ciphertext size")
    return header, body
