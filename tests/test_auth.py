import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from app.auth import CloudflareAuth


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        None,
        {"exp": 1},
        {"aud": "wrong"},
        {"iss": "https://wrong.test"},
        {"email": "intruder@example.test"},
        {"nbf": 9999999999},
        {"sub": ""},
    ],
)
async def test_jwt_validation(settings, signing_key, change):
    auth = CloudflareAuth(settings)
    auth.jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=signing_key.public_key())
    )
    claims = {
        "iss": "https://team.cloudflareaccess.com",
        "aud": "audience",
        "sub": "subject",
        "email": "owner@example.test",
        "iat": int(time.time()),
        "exp": int(time.time()) + 60,
    }
    claims.update(change or {})
    token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "test"})
    if change:
        with pytest.raises(HTTPException):
            await auth.verify(token)
    else:
        result = await auth.verify(token)
        assert result.subject == "subject"


@pytest.mark.asyncio
async def test_wrong_signature_and_missing_claims(settings, signing_key):
    auth = CloudflareAuth(settings)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    auth.jwks = SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=other.public_key()))
    token = jwt.encode({"sub": "test"}, signing_key, algorithm="RS256")
    with pytest.raises(HTTPException):
        await auth.verify(token)
    with pytest.raises(HTTPException):
        await auth.verify("")
