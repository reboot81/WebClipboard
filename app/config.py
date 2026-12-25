import os
import re
from dataclasses import dataclass


def positive(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


@dataclass(frozen=True)
class Settings:
    owner_hostname: str
    guest_hostname: str
    team_domain: str
    audience: str
    identities: frozenset[str]
    origins: frozenset[str]
    pairing_ttl: int = 300
    session_ttl: int = 3600
    clipboard_ttl: int = 3600
    max_bytes: int = 10485760
    max_connections_per_user: int = 5
    max_connections: int = 20
    max_memory: int = 104857600
    trusted_proxies: tuple[str, ...] = ("127.0.0.1/32", "::1/128")
    pairing_per_ip: int = 5
    pairing_global: int = 20

    @classmethod
    def from_env(cls):
        if os.getenv("AUTH_PROVIDER", "cloudflare") != "cloudflare":
            raise ValueError("Only AUTH_PROVIDER=cloudflare is supported")
        if positive("PAIRING_WORD_COUNT", 4) != 4:
            raise ValueError("PAIRING_WORD_COUNT must be 4")
        owner = os.environ["OWNER_HOSTNAME"].lower()
        guest = os.environ["GUEST_HOSTNAME"].lower()
        team = os.environ["CF_ACCESS_TEAM_DOMAIN"].lower()
        audience = os.environ["CF_ACCESS_AUD"].strip()
        identities = frozenset(
            x.strip().lower() for x in os.environ["ALLOWED_IDENTITIES"].split(",") if x.strip()
        )
        origins = frozenset(x.strip() for x in os.environ["ALLOWED_ORIGINS"].split(",") if x.strip())
        hostname = r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?"
        if not all(re.fullmatch(hostname, x) for x in (owner, guest, team)) or owner == guest:
            raise ValueError("Invalid or overlapping hostnames")
        if not team.endswith(".cloudflareaccess.com") or not audience or not identities:
            raise ValueError("Cloudflare audience, team domain and identity allowlist are required")
        if origins != frozenset((f"https://{owner}", f"https://{guest}")):
            raise ValueError("ALLOWED_ORIGINS must contain exactly the two HTTPS origins")
        return cls(
            owner,
            guest,
            team,
            audience,
            identities,
            origins,
            pairing_ttl=positive("PAIRING_TTL_SECONDS", 300),
            session_ttl=positive("GUEST_SESSION_TTL_SECONDS", 3600),
            clipboard_ttl=positive("CLIPBOARD_TTL_SECONDS", 3600),
            max_bytes=positive("MAX_CLIPBOARD_BYTES", 10485760),
            max_connections_per_user=positive("MAX_CONNECTIONS_PER_USER", 5),
            max_connections=positive("MAX_TOTAL_CONNECTIONS", 20),
            max_memory=positive("MAX_TOTAL_MEMORY_BYTES", 104857600),
            trusted_proxies=tuple(
                x.strip() for x in os.getenv("TRUSTED_PROXY_CIDRS", "127.0.0.1/32,::1/128").split(",")
            ),
            pairing_per_ip=positive("PAIRING_ATTEMPTS_PER_IP_PER_MINUTE", 5),
            pairing_global=positive("PAIRING_ATTEMPTS_GLOBAL_PER_MINUTE", 20),
        )
