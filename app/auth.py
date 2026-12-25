import asyncio
import time
from dataclasses import dataclass
from typing import Protocol

import jwt
from fastapi import HTTPException

from .config import Settings


@dataclass(frozen=True)
class Identity:
    subject: str
    email: str
    expires: float


class AuthProvider(Protocol):
    async def verify(self, token: str) -> Identity: ...


class CloudflareAuth:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.issuer = f"https://{settings.team_domain}"
        self.jwks = jwt.PyJWKClient(f"{self.issuer}/cdn-cgi/access/certs", lifespan=300, timeout=5)

    async def verify(self, token: str) -> Identity:
        if not token or len(token) > 16384:
            raise HTTPException(401, "Owner authentication required")
        try:
            key = await asyncio.to_thread(self.jwks.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=self.settings.audience,
                issuer=self.issuer,
                options={"require": ["exp", "iat", "iss", "aud", "sub", "email"]},
            )
            email = claims["email"].lower()
            if email not in self.settings.identities or not claims["sub"] or claims["exp"] <= time.time():
                raise ValueError("Unauthorized identity")
            return Identity(claims["sub"], email, float(claims["exp"]))
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError):
            raise HTTPException(401, "Invalid owner authentication") from None
