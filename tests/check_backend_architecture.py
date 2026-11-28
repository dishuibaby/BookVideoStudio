"""Check static import boundaries in the Studio backend without importing the app."""

import ast
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path
from tokenize import open as open_source

backend = Path(__file__).resolve().parent.parent / "backend"
domain_helpers = {"project_copy", "project_validation", "studio_cover", "whisper_chunked"}
entry_modules = {"server", "start_backend"}


def module_for(path):
    parts = path.relative_to(backend).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imported_modules(tree, package):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (item.name for item in node.names)
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if node.level:
                name = resolve_name("." * node.level + name, package)
            yield name
            yield from (f"{name}.{item.name}" for item in node.names if item.name != "*")


def local_modules(import_name, modules):
    parts = import_name.removeprefix("backend.").split(".")
    for length in range(1, len(parts) + 1):
        prefix = ".".join(parts[:length])
        if prefix in modules:
            yield prefix


def check_backend_imports():
    paths = {module_for(path): path for path in backend.rglob("*.py")}
    graph = {}
    for module, path in sorted(paths.items()):
        package = module if path.name == "__init__.py" else module.rpartition(".")[0]
        with open_source(path) as source:
            tree = ast.parse(source.read(), filename=str(path))
        imports = set(imported_modules(tree, package))
        dependencies = {name for item in imports for name in local_modules(item, paths)}
        graph[module] = dependencies - {module}

        if module not in entry_modules and dependencies & entry_modules:
            raise AssertionError(f"{module} imports an entry point: {sorted(dependencies & entry_modules)}")
        if module in domain_helpers:
            forbidden = {name for name in imports if name.partition(".")[0] in {"fastapi", "starlette"}}
            if forbidden:
                raise AssertionError(f"{module} imports HTTP infrastructure: {sorted(forbidden)}")

    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as error:
        raise AssertionError(f"Backend import cycle: {' -> '.join(error.args[1])}") from error
    print(f"PASS: backend import directions and cycle check ({len(graph)} modules)")


if __name__ == "__main__":
    check_backend_imports()
