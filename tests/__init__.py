"""Keep `python -m unittest` off the developer config.

Pytest already redirects config I/O in conftest.py. Unittest does not load
conftest, so a test that stubs os.path.exists used to make load_config treat
the real config.json as missing and overwrite it with defaults.
"""

import os
import tempfile
from pathlib import Path

os.environ.setdefault("VIDEOSEEK_TEST_MODE", "1")
if not os.environ.get("VIDEOSEEK_CONFIG_PATH", "").strip():
    _unittest_config_dir = Path(tempfile.mkdtemp(prefix="videoseek-unittest-config-"))
    os.environ["VIDEOSEEK_CONFIG_PATH"] = str(_unittest_config_dir / "config.json")
