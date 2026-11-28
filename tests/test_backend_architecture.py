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

(workspace / "support.py").write_text("def load():\n    return None\n", encoding="utf-8")
(workspace / "server.py").write_text("import fastapi\nimport project_copy\n", encoding="utf-8")
check_backend_imports(workspace)
print("PASS: indirect HTTP dependencies fail while the entry point may use HTTP")
