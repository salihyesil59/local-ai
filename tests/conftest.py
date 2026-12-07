import os
import tempfile
from pathlib import Path

# Modules read LOCAL_AI_* settings at import time: keep the test run away from the real workspace and data.
os.environ["LOCAL_AI_WORKSPACE"] = tempfile.mkdtemp(prefix="local-ai-tests-")
os.environ["LOCAL_AI_ZIM_DIR"] = ""
os.environ["LOCAL_AI_LIBRARY"] = str(Path(os.environ["LOCAL_AI_WORKSPACE"]) / "library")
