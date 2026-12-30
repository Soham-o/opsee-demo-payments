"""Start the server: `python -m payments`."""

import os

import uvicorn

from payments.app import create_app


def main() -> None:
    # Containers must listen on every interface; what can reach them is decided by the platform.
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(create_app(), host=host, port=port, access_log=False, server_header=False)


if __name__ == "__main__":
    main()
