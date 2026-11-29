"""Exercise static import guards using isolated source files."""

from pathlib import Path
from tempfile import mkdtemp

from check_backend_architecture import check_backend_imports


scratch = Path(__file__).resolve().parent.parent / "tmp"
scratch.mkdir(exist_ok=True)
workspace = Path(mkdtemp(prefix="backend-imports-", dir=scratch))

(workspace / "project_copy.py").write_text("import support\n", encoding="utf-8")
(workspace / "support.py").write_text("def load():\n    import fastapi\n", encoding="utf-8")
try:
    check_backend_imports(workspace)
except AssertionError as error:
    assert "project_copy -> support -> fastapi" in str(error)
else:
    raise AssertionError("Expected the indirect HTTP dependency to be rejected")

(workspace / "support.py").write_text("from core_bridge import store\n", encoding="utf-8")
(workspace / "core_bridge.py").write_text("store = None\n", encoding="utf-8")
try:
    check_backend_imports(workspace)
except AssertionError as error:
    assert "project_copy -> support -> core_bridge" in str(error)
else:
    raise AssertionError("Expected the helper's indirect runtime bridge dependency to be rejected")

(workspace / "support.py").write_text("def load():\n    return None\n", encoding="utf-8")
(workspace / "core_bridge.py").write_text("import starlette\n", encoding="utf-8")
try:
    check_backend_imports(workspace)
except AssertionError as error:
    assert "core_bridge -> starlette" in str(error)
else:
    raise AssertionError("Expected the runtime bridge's HTTP dependency to be rejected")

(workspace / "core_bridge.py").write_text("import project_copy\n", encoding="utf-8")
(workspace / "server.py").write_text("from core_bridge import store\nstore.connect()\n", encoding="utf-8")
try:
    check_backend_imports(workspace)
except AssertionError as error:
    assert "server:2 accesses store.connect directly" in str(error)
else:
    raise AssertionError("Expected direct database access in server to be rejected")

(workspace / "server.py").write_text("import fastapi\nimport core_bridge\nimport project_copy\n", encoding="utf-8")
check_backend_imports(workspace)
print("PASS: helpers cannot reach the runtime bridge or HTTP, while entry points may use both")
