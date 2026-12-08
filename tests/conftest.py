import os
import tempfile
from pathlib import Path

# Modules read LOCAL_LIBRARY_* settings at import time: keep the test run away from the real library and data.
os.environ["LOCAL_LIBRARY_ZIM_DIR"] = ""
os.environ["LOCAL_LIBRARY_DIR"] = str(Path(tempfile.mkdtemp(prefix="local-library-tests-")) / "library")
