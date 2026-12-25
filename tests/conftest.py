import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.auth import Identity
from app.config import Settings
from app.main import create_app


class TestAuth:
    async def verify(self, token):
        if token not in ("owner", "other"):
            raise HTTPException(401, "Invalid authentication")
        return Identity(token, token + "@example.test", time.time() + 3600)


@pytest.fixture
def settings():
    return Settings(
        "owner.test",
        "guest.test",
        "team.cloudflareaccess.com",
        "audience",
        frozenset({"owner@example.test"}),
        frozenset({"https://owner.test", "https://guest.test"}),
    )


@pytest.fixture
def app(settings):
    return create_app(settings, TestAuth())


@pytest.fixture
def client(app):
    with TestClient(
        app,
        base_url="https://owner.test",
        headers={"origin": "https://owner.test", "cf-access-jwt-assertion": "owner"},
    ) as client:
        yield client
