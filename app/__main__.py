import os

import uvicorn

from .config import Settings

settings = Settings.from_env()
uvicorn.run(
    "app.main:create_app",
    factory=True,
    host=os.getenv("HOST", "0.0.0.0"),
    port=int(os.getenv("PORT", "8080")),
    workers=1,
    proxy_headers=False,
    ws="websockets",
    ws_max_size=settings.max_bytes + 4116,
    ws_max_queue=1,
    access_log=False,
    log_level=os.getenv("LOG_LEVEL", "info").lower(),
)
