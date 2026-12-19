#!/usr/bin/env python3
import re
import shutil
import subprocess
import sys
from pathlib import Path

import os
ROOT = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve()
os.chdir(ROOT)

def run(cmd):
    return subprocess.run(cmd, text=True, capture_output=True)

def git(*args):
    r = run(["git", *args])
    if r.returncode != 0:
        print("git command failed:", args, file=sys.stderr)
        print(r.stderr[-4000:], file=sys.stderr)
        sys.exit(2)
    return r.stdout

for ref in ("origin/main", "origin/dev"):
    if run(["git", "rev-parse", "--verify", ref]).returncode != 0:
        remote, branch = ref.split("/", 1)
        r = run(["git", "fetch", remote, branch, "--depth=500"])
        print("fetch", ref, "rc", r.returncode, r.stderr[-500:])

main_ref = "origin/main" if run(["git", "rev-parse", "--verify", "origin/main"]).returncode == 0 else None
dev_ref = "origin/dev" if run(["git", "rev-parse", "--verify", "origin/dev"]).returncode == 0 else "HEAD"

if main_ref:
    changed = git("diff", "--name-only", "--diff-filter=ACMR", "--no-renames", f"{main_ref}...{dev_ref}").splitlines()
else:
    changed = git("diff", "--name-only", "--diff-filter=ACMR", "--no-renames", "HEAD~1...HEAD").splitlines()
changed_py = [p for p in changed if p.endswith(".py") and not p.startswith(".github/")]
print("changed python files:", changed_py)

EXPECTED = {
    "luffy/deepscaler/utils.py": [
        (45, "Add logging for API calls and errors"),
        (46, "Support batch processing for multiple prompts"),
        (47, "Add timeout configuration for API calls"),
        (107, "Implement Vertex AI initialization and authentication"),
        (108, "Configure safety settings for content generation"),
        (109, "Set up GenerativeModel with proper system instructions"),
        (110, "Implement retry logic with exponential backoff"),
        (111, "Add comprehensive error handling for API access issues"),
        (112, "Handle rate limiting and quota management"),
        (113, "Implement response validation and text extraction"),
        (114, "Add support for different generation configurations"),
    ],
    "luffy/verl/verl/protocol.py": [
        (114, "Optimize memory usage during tensor reshaping"),
        (115, "Add support for different tensor types and shapes"),
        (136, "Optimize tensor view operations for performance"),
        (137, "Add error handling for invalid batch dimensions"),
        (169, "(zhangchi.usc1992) add consistency check"),
        (265, "we can actually lift this restriction if needed"),
        (351, "(zhangchi.usc1992) whether to copy"),
    ],
}

if set(changed_py) != set(EXPECTED):
    print("ERROR: main-to-dev Python diff does not match the reviewed two-file change.", file=sys.stderr)
    print("unexpected:", sorted(set(changed_py) ^ set(EXPECTED)), file=sys.stderr)
    sys.exit(3)

readme_path = ROOT / "README.md"
text = readme_path.read_text(encoding="utf-8")
lines = text.splitlines(keepends=True)
heading = "### 📝 Complete TODO List"
h = next((i for i, line in enumerate(lines) if line.rstrip("\r\n") == heading), None)
if h is None:
    raise SystemExit("Complete TODO List heading not found")
n = next((i for i in range(h + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
entry_re = re.compile(r"^- \[ \] \*\*(?P<path>.+?):(?P<line>\d+)\*\* - (?P<desc>.*?)\s*$")
entries = []
for i in range(h + 1, n):
    m = entry_re.match(lines[i].rstrip("\r\n"))
    if m:
        entries.append({
            "path": m.group("path"),
            "line": int(m.group("line")),
            "desc": m.group("desc").strip(),
        })

before_count = len(entries)
kept = [e for e in entries if e["path"] not in EXPECTED]
expected_entries = []
for path, items in EXPECTED.items():
    for line, desc in items:
        expected_entries.append({"path": path, "line": line, "desc": desc})
new_entries = kept + expected_entries
new_entries.sort(key=lambda e: (e["path"], e["line"]))

last_line_by_path = {}
for e in new_entries:
    previous = last_line_by_path.get(e["path"])
    if previous is not None and e["line"] <= previous:
        raise SystemExit(f"Sorting violation for {e['path']}: {previous} then {e['line']}")
    last_line_by_path[e["path"]] = e["line"]

middle = heading + "\n\n"
for e in new_entries:
    middle += f"- [ ] **{e['path']}:{e['line']}** - {e['desc']}\n"
middle += "\n"
new_text = "".join(lines[:h]) + middle + ("".join(lines[n:]) if n < len(lines) else "")

if new_text.count(heading) != 1:
    raise SystemExit("Heading count changed")
parsed_back = []
for line in new_text.splitlines():
    m = entry_re.match(line)
    if m:
        parsed_back.append((m.group("path"), int(m.group("line"])), m.group("desc").strip()))
if len(parsed_back) != len(new_entries):
    raise SystemExit(f"Entry count mismatch: {len(parsed_back)} vs {len(new_entries)}")
if parsed_back != [(e["path"], e["line"], e["desc"]) for e in new_entries]:
    raise SystemExit("Parsed README entries do not match rebuilt list")

# Scan every Python file in the checkout and verify the changed-file line numbers.
todo_re = re.compile(r"#\s*TODO\b")
markers_by_path = {}
py_file_count = 0
for p in ROOT.rglob("*.py"):
    rel = p.relative_to(ROOT).as_posix()
    if rel.startswith(".git/"):
        continue
    py_file_count += 1
    try:
        file_lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as exc:
        print("Warning: could not read", rel, exc, file=sys.stderr)
        continue
    marker_lines = [i for i, line in enumerate(file_lines, 1) if todo_re.search(line)]
    if marker_lines:
        markers_by_path[rel] = marker_lines

for path, items in EXPECTED.items():
    actual = set(markers_by_path.get(path, []))
    expected_lines = {line for line, _ in items}
    missing = sorted(expected_lines - actual)
    extra = sorted(actual - expected_lines)
    if missing or extra:
        raise SystemExit(f"TODO marker verification failed for {path}: missing={missing}, extra={extra}")

readme_path.write_text(new_text, encoding="utf-8")
print(f"Scanned {py_file_count} Python files; files with TODOs: {len(markers_by_path)}")
print(f"README TODO entries: {before_count} -> {len(new_entries)}")
print("Updated files:")
for path, items in EXPECTED.items():
    print(" ", path, [line for line, _ in items])

# The automation files are temporary. Remove them so the final commit changes only README.md.
for temporary in (ROOT / ".github/workflows/sync_readme_todos.py", ROOT / ".github/workflows/todo-readme-sync.yml"):
    try:
        temporary.unlink()
    except FileNotFoundError:
        pass
for directory in (ROOT / ".github/workflows", ROOT / ".github"):
    try:
        directory.rmdir()
    except OSError:
        pass
print("Temporary automation files removed.")
