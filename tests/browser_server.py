"""Loopback-only HTTPS integration fixture; never included in the Docker image."""

import datetime
import ipaddress
import json
import time
from pathlib import Path
from types import SimpleNamespace

import jwt
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.auth import CloudflareAuth
from app.config import Settings
from app.main import create_app


def main():
    runtime = Path(".test-runtime")
    runtime.mkdir(exist_ok=True, mode=0o700)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    (runtime / "key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    (runtime / "key.pem").chmod(0o600)
    (runtime / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    settings = Settings(
        "localhost:9443",
        "127.0.0.1:9443",
        "test.cloudflareaccess.com",
        "test-audience",
        frozenset({"owner@example.test"}),
        frozenset({"https://localhost:9443", "https://127.0.0.1:9443"}),
        clipboard_ttl=30,
        pairing_per_ip=100,
        pairing_global=100,
    )
    auth = CloudflareAuth(settings)
    auth.jwks = SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key()))
    claims = {
        "iss": "https://test.cloudflareaccess.com",
        "aud": "test-audience",
        "sub": "browser-owner",
        "email": "owner@example.test",
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,
    }
    token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "browser-test"})
    (runtime / "auth.json").write_text(json.dumps({"token": token}), encoding="utf-8")
    (runtime / "auth.json").chmod(0o600)
    uvicorn.run(
        create_app(settings, auth),
        host="127.0.0.1",
        port=9443,
        ssl_keyfile=str(runtime / "key.pem"),
        ssl_certfile=str(runtime / "cert.pem"),
        ws_max_size=settings.max_bytes + 4116,
        ws_max_queue=1,
        proxy_headers=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
