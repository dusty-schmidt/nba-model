import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.main import PAGE, app

client = TestClient(app)


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node to read JavaScript")
def test_the_pages_script_parses():
    """One stray quote stops every tab from working, and nothing else here would notice."""
    script = re.search(r"<script>(.*?)</script>", PAGE.read_text(), re.S).group(1)
    found = subprocess.run(["node", "--check", "-"], input=script, capture_output=True, text=True)
    assert found.returncode == 0, found.stderr[-300:]
