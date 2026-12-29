from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import Popen
import time, secrets, socket

from playwright.sync_api import sync_playwright

from contextlib import contextmanager


@contextmanager
def session():
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", 8000))
    with TemporaryDirectory() as td, sync_playwright() as p:
        root = Path(td)
        (root / ".env").write_text(
            "LOCAL_ACCESS_PIN=123456\nJWT_SECRET=" + secrets.token_hex(32)
        )
        (root / "frontend").symlink_to(Path.cwd() / "frontend")
        proc = Popen(
            [
                ".venv/bin/python",
                "-c",
                f'from backend.app.main import create_app;from pathlib import Path; import uvicorn;uvicorn.run(create_app(Path("{td}")),host="127.0.0.1",port=8000,log_level="error")',
            ]
        )
        page = None
        try:
            b = p.chromium.launch(
                executable_path="/usr/bin/chromium", args=["--no-sandbox"]
            )
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("test server exited")
                try:
                    with socket.create_connection(("127.0.0.1", 8000), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.1)
            page = b.new_page(
                base_url="http://127.0.0.1:8000", viewport={"width": 375, "height": 812}
            )
            page.set_default_timeout(7000)
            page.on("pageerror", lambda e: print(e))
            yield page
        except Exception:
            if page:
                print(page.locator("body").inner_text()[:500])
            raise
        finally:
            proc.terminate()
            proc.wait()
