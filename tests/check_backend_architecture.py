"""Check static import boundaries in the Studio backend without importing the app."""

import ast
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path
from tokenize import open as open_source

backend = Path(__file__).resolve().parent.parent / "backend"
domain_helpers = {"project_copy", "project_validation", "studio_cover", "whisper_chunked"}
entry_modules = {"server", "start_backend"}
http_infrastructure = {"fastapi", "starlette"}
runtime_bridge = "core_bridge"


def module_for(path, root):
    parts = path.relative_to(root).with_suffix("").parts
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


def dependency_path(graph, source, forbidden):
    seen = {source}
    paths = [(source,)]
    for path in paths:
        for target in sorted(graph.get(path[-1], ())):
            if target in seen:
                continue
            next_path = (*path, target)
            if target in forbidden:
                return next_path
            seen.add(target)
            paths.append(next_path)
    return None


def check_backend_imports(root=backend):
    paths = {module_for(path, root): path for path in root.rglob("*.py")}
    graph = {}
    for module, path in sorted(paths.items()):
        package = module if path.name == "__init__.py" else module.rpartition(".")[0]
        with open_source(path) as source:
            tree = ast.parse(source.read(), filename=str(path))
        if module == "server":
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Attribute) and node.attr == "connect"
                    and isinstance(node.value, ast.Name) and node.value.id == "store"
                ):
                    raise AssertionError(f"{module}:{node.lineno} accesses store.connect directly")
        imports = set(imported_modules(tree, package))
        dependencies = {name for item in imports for name in local_modules(item, paths)}
        http_imports = {item.partition(".")[0] for item in imports} & http_infrastructure
        graph[module] = (dependencies - {module}) | http_imports

        if module not in entry_modules and dependencies & entry_modules:
            raise AssertionError(f"{module} imports an entry point: {sorted(dependencies & entry_modules)}")

    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as error:
        raise AssertionError(f"Backend import cycle: {' -> '.join(error.args[1])}") from error
    for source in sorted((domain_helpers | {runtime_bridge}) & graph.keys()):
        forbidden = http_infrastructure if source == runtime_bridge else http_infrastructure | {runtime_bridge}
        path = dependency_path(graph, source, forbidden)
        if path:
            boundary = "HTTP infrastructure" if path[-1] in http_infrastructure else "runtime bridge"
            raise AssertionError(f"{source} imports {boundary}: {' -> '.join(path)}")
    print(f"PASS: backend import directions and cycle check ({len(graph)} modules)")


if __name__ == "__main__":
    check_backend_imports()
