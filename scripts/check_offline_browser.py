"""Optional real-browser smoke test. Run with python manage.py shell < scripts/check_offline_browser.py."""
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from time import sleep
from urllib.request import urlopen
from socket import socket


def run_browser_check():
    with tempfile.TemporaryDirectory() as folder, socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = "127.0.0.1:" + str(sock.getsockname()[1])
        sock.close()
        env = dict(os.environ, DEBUG="False", USE_POSTGRES="False", ALLOWED_HOSTS="127.0.0.1",
                   HTTPS_ONLY="False", DATABASE_URL="sqlite:///" + str(Path(folder) / "demo.db"),
                   DEMO_PASSWORD=secrets.token_hex(16), TEST_URL="http://" + address, TEST_FOLDER=folder)
        manage = [sys.executable, "manage.py"]
        subprocess.run([*manage, "migrate", "--noinput", "--verbosity=0"], env=env, check=True)
        subprocess.run([*manage, "seed_demo"], env=env, check=True)
        server = subprocess.Popen([*manage, "runserver", address, "--noreload"], env=env)
        try:
            for _ in range(100):
                try:
                    with urlopen(env["TEST_URL"] + "/health/", timeout=1):
                        break
                except OSError:
                    sleep(0.1)
            else:
                raise RuntimeError("Test server unavailable")
            subprocess.run([env.get("PLAYWRIGHT_PYTHON", sys.executable), "scripts/offline_browser.py"],
                           env=env, check=True)
        finally:
            server.terminate()
            server.wait(timeout=10)


run_browser_check()
