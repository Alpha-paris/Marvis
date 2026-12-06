#!/usr/bin/env python3
"""Start the AI Glasses companion: http://127.0.0.1:8765"""
import atexit
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from companion import store, stt  # noqa: E402
from companion.server import serve  # noqa: E402


def main() -> None:
    host = os.environ.get("AI_GLASSES_HOST", "0.0.0.0")
    port = int(os.environ.get("AI_GLASSES_PORT", "8765"))
    atexit.register(stt.close)
    atexit.register(store.flush)
    httpd = serve(host, port, warm=os.environ.get("AI_GLASSES_NO_WARM") != "1")
    print("AI Glasses companion 2.0")
    print(f"  Open  http://127.0.0.1:{port}")
    print("  Models are loading in the background; the status light turns green when ready.")
    print("  Trusted Wi-Fi only: there is no password on this server.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping…")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
