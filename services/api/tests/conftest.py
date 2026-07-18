import atexit
import os
import shutil
import tempfile
from pathlib import Path

database_handle, database_path = tempfile.mkstemp(prefix="creator-lens-test-", suffix=".db")
os.close(database_handle)
atexit.register(Path(database_path).unlink, missing_ok=True)
data_dir = tempfile.mkdtemp(prefix="creator-lens-test-data-")
atexit.register(shutil.rmtree, data_dir, ignore_errors=True)

os.environ["CREATOR_LENS_DATABASE_URL"] = (
    f"sqlite+aiosqlite:///{Path(database_path).as_posix()}"
)
os.environ["CREATOR_LENS_LLM_API_KEY"] = ""
os.environ["CREATOR_LENS_DATA_DIR"] = data_dir
