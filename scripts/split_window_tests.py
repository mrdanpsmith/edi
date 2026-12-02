"""Split backend/tests/window/test_window.py into three files by what they test.

A tool for the source restructure (docs/plans/restructure.md), deleted when it
is done.

    .venv/bin/python scripts/split_window_tests.py                   report only
    .venv/bin/python scripts/split_window_tests.py --apply           write the files
    .venv/bin/python scripts/split_window_tests.py --fix-mentions    then fix
        each `test_window.py::test_name` in docs and comments to name the
        test's new file

Every top-level definition moves whole, with the comments above it, and no
line inside one changes. Tests go by what they exercise:

- ``test_shell.py``: the native shell. A test that drives the menus, the
  dialogs or the app actions, or Qt's own dialog classes, or one listed in
  ``SHELL_TESTS``.
- ``test_mermaid.py``: diagrams and kanban boards, by the test's name.
- ``test_editing.py``: everything else, which is the page in the real engine.

A helper, constant or fixture used by one file's tests moves into that file.
One used by several goes into ``helpers.py`` (a fixture into ``conftest.py``),
and the files import it from there. Each file imports only the names it uses.

It refuses to write anything unless the three files hold exactly the original
tests, and every original block appears in exactly one output.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOW = ROOT / "backend" / "tests" / "window"
SOURCE = WINDOW / "test_window.py"
MODULE = "backend.tests.window"

GROUPS = {
    "shell": "The native shell in the real engine: menus, dialogs, Settings, recents, About, and what the page may load and run.",
    "editing": "The page in the real engine: blocks, tables, code, keys, selection, clipboard and links.",
    "mermaid": "Mermaid diagrams and kanban boards in the real engine: rendering, editing and dragging.",
}

# A test is the shell's if its body reaches the shell's own objects.
SHELL_MARKERS = re.compile(
    r"\.(menus|dialogs|app)\.|update_menu_state|menuBar\(|_app_actions|_menu_action|"
    r"\bQFileDialog\b|\bQInputDialog\b|\bQMessageBox\b|\bQPrintDialog\b|\bAboutDialog\b|"
    r"about_module|recent_label|_load_qwebchannel_js|_app_url|_is_main_index_file|\bMainWindow\("
)
# The shell's tests whose bodies reach none of those: the window's own state,
# what the page may load and run, what the shell persists, the run prompt.
SHELL_TESTS = {
    "test_window_minimum_size",
    "test_open_files_from_the_shell_opens_a_tab",
    "test_trash_prompt_warns_about_unsaved_changes_and_moves_on_yes",
    "test_close_clean_exits_without_prompt",
    "test_bridge_ping_round_trip",
    "test_a_settings_checkbox_stores_the_answer_and_tells_the_page",
    "test_settings_forget_prompts_stack_on_settings",
    "test_page_allows_non_main_frame_navigation",
    "test_main_frame_index_navigation_is_accepted",
    "test_page_refuses_injected_script",
    "test_remote_images_load_only_from_a_site_the_reader_allows",
    "test_open_external_url_falls_back_to_desktop_service",
    "test_is_dirty_reflects_set_dirty",
    "test_set_title_updates_window_title",
    "test_recent_files_reads_the_old_single_entry_list",
    "test_right_click_context_menu_is_suppressed",
    "test_recent_files_rank_repeat_opens_and_skip_missing_files",
    "test_move_recent_file",
    "test_preferences_reach_the_page_before_its_own_bundle_runs",
    "test_a_written_preference_is_what_the_next_window_would_inject",
    "test_an_unknown_preference_is_not_written",
    "test_a_code_block_runs_only_after_the_reader_agrees",
    "test_a_move_rebases_only_references_that_name_something",
}
# A Mermaid test says so in its name. Many editing tests draw a diagram in
# their document without being about it, so the body is not the test.
# Whole words of the name, so "discards" is not a card and "clipboard" not a board.
MERMAID_NAME = re.compile(r"(?:^|_)(mermaid|kanban|diagram|board|sequence|label|chrome|composer|card|column)s?(?:_|$)")


def names_used(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def names_defined(node: ast.stmt) -> set[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
    return set()


def is_fixture(node: ast.stmt) -> bool:
    decorators = getattr(node, "decorator_list", [])
    return any("fixture" in ast.unparse(d) for d in decorators)


def classify(node: ast.stmt, text: str) -> str:
    name = getattr(node, "name", "")
    if name in SHELL_TESTS or SHELL_MARKERS.search(text):
        return "shell"
    if MERMAID_NAME.search(name):
        return "mermaid"
    return "editing"


def fix_mentions() -> int:
    """After --apply: point each `test_window.py::test_name` at the file the test is now in."""
    home = {}
    for key in GROUPS:
        for node in ast.parse((WINDOW / f"test_{key}.py").read_text(encoding="utf-8")).body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                home[node.name] = f"test_{key}.py"
    pattern = re.compile(r"((?:backend/tests/window/|tests/window/|tests/)?)test_window\.py::(test_\w+)")
    skip = {"docs/plans/restructure.md", "scripts/split_window_tests.py", "scripts/move-modules.mjs"}
    changed = 0
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT).as_posix()
        if (not path.is_file() or rel in skip or rel.startswith(("node_modules/", ".git/", "dist", "build/", "coverage"))
                or path.suffix not in (".md", ".py", ".ts", ".css", ".sh", ".yml")):
            continue
        text = path.read_text(encoding="utf-8")

        def replace(match: re.Match) -> str:
            name = match.group(2)
            if name not in home:
                raise SystemExit(f"{rel}: {name} is in none of the split files")
            return f"backend/tests/window/{home[name]}::{name}"

        new = pattern.sub(replace, text)
        if new != text:
            path.write_text(new, encoding="utf-8")
            changed += len(pattern.findall(text))
            print(f"  {rel}")
    print(f"{changed} mentions of a test in test_window.py now name its file.")
    return 0


def main() -> int:
    if sys.argv[1:] == ["--fix-mentions"]:
        return fix_mentions()
    apply = sys.argv[1:] == ["--apply"]
    source = SOURCE.read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    tree = ast.parse(source)

    # The header: docstring, imports and `pytestmark`, everything before the
    # first definition. Blocks: each definition with the text above it.
    body = tree.body
    first = next(
        k for k, node in enumerate(body)
        if not isinstance(node, (ast.Import, ast.ImportFrom, ast.Expr))
        and not (isinstance(node, ast.Assign) and names_defined(node) == {"pytestmark"})
    )
    header_nodes = body[:first]
    imports = [n for n in header_nodes if isinstance(n, (ast.Import, ast.ImportFrom))]
    blocks = []
    start = header_nodes[-1].end_lineno  # 0-based index of the line after the header
    for node in body[first:]:
        end = node.end_lineno
        blocks.append({"node": node, "text": "".join(lines[start:end]), "defines": names_defined(node)})
        start = end
    tail = "".join(lines[start:])
    if tail.strip():
        raise SystemExit(f"unexpected text after the last definition: {tail[:80]!r}")

    by_name = {name: k for k, block in enumerate(blocks) for name in block["defines"]}
    for block in blocks:
        block["uses"] = {by_name[n] for n in names_used(block["node"]) if n in by_name} - {blocks.index(block)}
        block["groups"] = set()

    tests = [b for b in blocks if getattr(b["node"], "name", "").startswith("test_")]
    for block in tests:
        block["groups"] = {classify(block["node"], block["text"])}
    # A fixture is used by name in a test's arguments, not as a Name node.
    fixtures = {b["node"].name: k for k, b in enumerate(blocks) if is_fixture(b["node"])}
    for block in blocks:
        if isinstance(block["node"], (ast.FunctionDef, ast.AsyncFunctionDef)):
            for arg in block["node"].args.args:
                if arg.arg in fixtures:
                    block["uses"].add(fixtures[arg.arg])

    # Each block belongs to every group whose tests reach it, directly or not.
    changed = True
    while changed:
        changed = False
        for block in blocks:
            for k in block["uses"]:
                missing = block["groups"] - blocks[k]["groups"]
                if missing:
                    blocks[k]["groups"] |= missing
                    changed = True

    unused = [b for b in blocks if not b["groups"]]
    for block in unused:  # Nothing reaches it: keep it with the shared helpers.
        block["groups"] = set(GROUPS)

    outputs: dict[str, list[dict]] = {g: [] for g in GROUPS}
    outputs["helpers"] = []
    outputs["conftest"] = []
    for block in blocks:
        if len(block["groups"]) == 1:
            outputs[next(iter(block["groups"]))].append(block)
        elif is_fixture(block["node"]):
            outputs["conftest"].append(block)
        else:
            outputs["helpers"].append(block)

    shared = {name for b in outputs["helpers"] for name in b["defines"]}
    rendered: dict[str, str] = {}
    for key, members in outputs.items():
        if key == "conftest" or not members:
            continue
        rendered[key] = render(key, members, imports, source, shared if key != "helpers" else set())
    conftest_addition = "".join(b["text"] for b in outputs["conftest"])

    # The checks: every original test, exactly once; every block, exactly once.
    original_tests = sorted(b["node"].name for b in tests)
    written_tests = sorted(
        n.name for key, text in rendered.items() for n in ast.parse(text).body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
    )
    if written_tests != original_tests:
        raise SystemExit("the split does not hold exactly the original tests")
    placed = sum(len(m) for m in outputs.values())
    if placed != len(blocks):
        raise SystemExit("a block was placed twice or not at all")
    for block in blocks:
        homes = [k for k, m in outputs.items() if block in m]
        target = rendered.get(homes[0], "") if homes[0] != "conftest" else conftest_addition
        if block["text"].strip() not in target:
            raise SystemExit(f"block {sorted(block['defines'])} is not intact in {homes[0]}")

    for key in GROUPS:
        names = [b["node"].name for b in outputs[key] if b in tests]
        print(f"test_{key}.py: {len(names)} tests, {len([b for b in outputs[key] if b not in tests])} helpers")
    print(f"helpers.py: {len(outputs['helpers'])} shared definitions")
    print(f"conftest.py: {len(outputs['conftest'])} shared fixtures")
    print(f"unused by any test (kept in helpers.py): {sorted(n for b in unused for n in b['defines'])}")
    for key in GROUPS:
        print(f"\n{key}:")
        for block in outputs[key]:
            if block in tests:
                print(f"  {block['node'].name}")

    if not apply:
        print("\nReport only: run again with --apply to write the files.")
        return 0
    for key, text in rendered.items():
        path = WINDOW / ("helpers.py" if key == "helpers" else f"test_{key}.py")
        path.write_text(text, encoding="utf-8")
    if conftest_addition:
        conftest = WINDOW / "conftest.py"
        conftest.write_text(conftest.read_text(encoding="utf-8").rstrip("\n") + "\n" + conftest_addition, encoding="utf-8")
    SOURCE.unlink()
    print("\nWritten; test_window.py removed.")
    return 0


def render(key: str, members: list[dict], imports: list[ast.stmt], source: str, shared: set[str]) -> str:
    """One output file: docstring, the imports its blocks use, then the blocks in their original order."""
    used = set().union(*(names_used(b["node"]) for b in members))
    for block in members:  # Fixture arguments, and decorators' names.
        node = block["node"]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            used |= {a.arg for a in node.args.args}
    out = []
    if key == "helpers":
        out.append('"""Helpers and constants that more than one of the window test files uses."""\n\n')
    else:
        out.append(f'"""{GROUPS[key]}\n\nOne session-scoped window serves every window test, so QtWebEngine boots once.\n"""\n\n')
    out.append("from __future__ import annotations\n\n")
    if key != "helpers":
        used.add("pytest")  # `pytestmark`
    # Standard library, then third-party, then the project's own, each once.
    groups: dict[str, list[str]] = {"stdlib": [], "third": [], "local": []}
    for node in imports:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        kept = [a for a in node.names if (a.asname or a.name).split(".")[0] in used]
        if not kept:
            continue
        root = (node.module or "").split(".")[0] if isinstance(node, ast.ImportFrom) else kept[0].name.split(".")[0]
        group = "local" if root == "backend" else "third" if root in ("PySide6", "pytest") else "stdlib"
        names = ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in kept)
        if isinstance(node, ast.Import):
            line = f"import {names}\n"
        elif len(kept) > 3:
            line = f"from {node.module} import (\n" + "".join(
                f"    {a.name}{f' as {a.asname}' if a.asname else ''},\n" for a in kept
            ) + ")\n"
        else:
            line = f"from {node.module} import {names}\n"
        if line not in groups[group]:
            groups[group].append(line)
    from_shared = sorted(shared & used)
    if from_shared:
        groups["local"].append(
            f"from {MODULE}.helpers import (\n" + "".join(f"    {name},\n" for name in from_shared) + ")\n"
        )
    out.append("\n".join("".join(lines) for lines in groups.values() if lines))
    if key != "helpers":
        out.append("\npytestmark = [pytest.mark.window, pytest.mark.slow]\n")
    out.append("\n\n")
    out.append("".join(b["text"] for b in members).lstrip("\n"))
    return "".join(out)


if __name__ == "__main__":
    raise SystemExit(main())
