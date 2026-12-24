"""Run browser verification against an ephemeral loopback workspace."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread

from codemedic.server import create_server


def main():
    with TemporaryDirectory(prefix="codemedic-browser-server-") as directory:
        with create_server(0, Path(directory, "browser.sqlite3")) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                environment = dict(os.environ, CODEMEDIC_URL=f"http://127.0.0.1:{server.server_port}")
                subprocess.run(["node", "tests/browser.cjs"], env=environment, check=True, timeout=60)
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    main()
