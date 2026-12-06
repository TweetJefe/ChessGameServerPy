import uvicorn

from .app import create_app
from .settings import Settings


def main() -> None:
    settings = Settings()
    if not settings.local_mode:
        raise SystemExit(
            "No production TicketVerifier configured. Use MOBACHESS_LOCAL_MODE=true locally."
        )
    if not settings.tls_certificate or not settings.tls_key:
        raise SystemExit("Set MOBACHESS_TLS_CERTIFICATE and MOBACHESS_TLS_KEY for WSS.")
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        ssl_certfile=str(settings.tls_certificate),
        ssl_keyfile=str(settings.tls_key),
        ws_max_size=settings.max_message_bytes,
        workers=1,
    )


if __name__ == "__main__":
    main()
