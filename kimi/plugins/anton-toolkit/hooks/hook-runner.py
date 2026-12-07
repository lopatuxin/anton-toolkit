#!/usr/bin/env python3
"""Cross-platform Unix runner for anton-toolkit hooks (Linux / macOS).

Implements the same review-gate, stop-gate, review-mark, and post-edit-format
contracts as the Windows PowerShell scripts in this directory, using only the
Python 3 standard library. Every hook fails open (exit 0) on missing tools,
invalid stdin, or internal errors; only review-gate and stop-gate exit 2 when
blocking unreviewed code.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import queue
import re
import select
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]

CODE_EXTENSIONS = frozenset(
    {
        "kt",
        "kts",
        "java",
        "go",
        "py",
        "pyi",
        "ts",
        "tsx",
        "js",
        "jsx",
        "mjs",
        "cjs",
        "css",
        "scss",
        "sql",
        "xml",
        "yml",
        "yaml",
        "html",
        "vue",
        "rs",
        "cs",
        "swift",
        "sh",
        "ps1",
        "gradle",
        "properties",
        "toml",
    }
)

MARK_FILE_NAME = "anton-toolkit-review-mark"
TOUCHED_FILE_NAME = "anton-toolkit-touched"
TOUCHED_RETENTION_DAYS = 30
GATE_FILES_RELATIVE = (".claude/review-gate", ".codex/review-gate")
UNTRACKED_EXCLUDE_PREFIXES = (".claude/agent-memory/", ".claude/agent-memory-local/")
UNTRACKED_EXCLUDE_EXACT = frozenset({".claude/review-gate", ".codex/review-gate"})

_GIT_PATH: str | None = None
_GIT_CHECKED = False


def read_hook_input(first_wait_ms: int = 1000, idle_wait_ms: int = 300) -> dict[str, Any] | None:
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return None
        chunks: list[bytes] = []
        if os.name == "posix":
            fd = sys.stdin.fileno()
            wait_s = first_wait_ms / 1000.0
            while True:
                ready, _, _ = select.select([fd], [], [], wait_s)
                if not ready:
                    break
                data = os.read(fd, 65536)
                if not data:
                    break
                chunks.append(data)
                wait_s = idle_wait_ms / 1000.0
        else:
            q: queue.Queue[bytes | None] = queue.Queue()
            stream = sys.stdin.buffer

            def _reader() -> None:
                try:
                    while True:
                        buf = stream.read(65536)
                        if not buf:
                            q.put(None)
                            return
                        q.put(buf)
                except Exception:
                    q.put(None)

            thread = threading.Thread(target=_reader, daemon=True)
            thread.start()
            wait_s = first_wait_ms / 1000.0
            while True:
                try:
                    item = q.get(timeout=wait_s)
                except queue.Empty:
                    break
                if item is None:
                    break
                chunks.append(item)
                wait_s = idle_wait_ms / 1000.0

        text = b"".join(chunks).decode("utf-8", errors="replace").lstrip("\ufeff")
        if not text.strip():
            return None
        if not text.lstrip().startswith("{"):
            return None
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def get_prop(obj: Any, name: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(name)
    return None


def get_git_path() -> str | None:
    global _GIT_PATH, _GIT_CHECKED
    if not _GIT_CHECKED:
        _GIT_PATH = shutil.which("git")
        _GIT_CHECKED = True
    return _GIT_PATH


def run_process(
    args: list[str], cwd: str | None = None, timeout_s: float = 15.0
) -> tuple[int, str, str]:
    try:
        env = os.environ.copy()
        env["GIT_OPTIONAL_LOCKS"] = "0"
        proc = subprocess.run(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_s,
            check=False,
        )
        return (
            proc.returncode,
            proc.stdout.decode("utf-8", errors="replace"),
            proc.stderr.decode("utf-8", errors="replace"),
        )
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except Exception:
        return -1, "", ""


def run_git(work_dir: str, git_args: list[str]) -> tuple[int, str]:
    git = get_git_path()
    if not git:
        return -1, ""
    code, stdout, _ = run_process([git, "--no-pager", "-C", work_dir, *git_args], cwd=work_dir)
    return code, stdout


def get_repo_info(start_dir: str) -> dict[str, str] | None:
    try:
        if not start_dir or not os.path.isdir(start_dir):
            return None
        code, output = run_git(start_dir, ["rev-parse", "--show-toplevel", "--git-dir"])
        if code != 0:
            return None
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        if len(lines) < 2:
            return None
        top = lines[0]
        git_dir = lines[1]
        if not os.path.isabs(git_dir):
            git_dir = os.path.abspath(os.path.join(start_dir, git_dir))
        return {"top": top, "git_dir": git_dir}
    except Exception:
        return None


def is_code_file(rel_path: str) -> bool:
    if not rel_path:
        return False
    slash = max(rel_path.rfind("/"), rel_path.rfind("\\"))
    name = rel_path[slash + 1 :] if slash >= 0 else rel_path
    lower = name.lower()
    if lower.startswith("dockerfile") or lower.startswith("docker-compose"):
        return True
    dot = lower.rfind(".")
    if dot < 0 or dot == len(lower) - 1:
        return False
    return lower[dot + 1 :] in CODE_EXTENSIONS


def is_excluded_untracked(rel_path: str) -> bool:
    normalized = rel_path.replace("\\", "/").lower()
    if normalized in UNTRACKED_EXCLUDE_EXACT:
        return True
    return any(normalized.startswith(prefix) for prefix in UNTRACKED_EXCLUDE_PREFIXES)


def split_null_separated(text: str) -> list[str]:
    if not text:
        return []
    return [entry for entry in text.split("\0") if entry and entry.strip()]


def sorted_unique(items: list[str]) -> list[str]:
    return sorted({item for item in items if item})


def get_changed_code_files(repo: dict[str, str]) -> list[str]:
    top = repo["top"]
    head_code, _ = run_git(top, ["rev-parse", "--verify", "-q", "HEAD"])
    tracked: list[str] = []
    if head_code == 0:
        _, out = run_git(top, ["diff", "HEAD", "--name-only", "--no-renames", "-z"])
        tracked.extend(split_null_separated(out))
    else:
        _, out_cached = run_git(top, ["diff", "--cached", "--name-only", "--no-renames", "-z"])
        _, out_work = run_git(top, ["diff", "--name-only", "--no-renames", "-z"])
        tracked.extend(split_null_separated(out_cached))
        tracked.extend(split_null_separated(out_work))
    _, out_untracked = run_git(top, ["ls-files", "--others", "--exclude-standard", "-z"])
    untracked = split_null_separated(out_untracked)
    code = [p for p in tracked if is_code_file(p)]
    code.extend(p for p in untracked if not is_excluded_untracked(p) and is_code_file(p))
    return sorted_unique(code)


def get_file_sha256_hex(full_path: str) -> str:
    try:
        sha = hashlib.sha256()
        with open(full_path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                sha.update(chunk)
        return sha.hexdigest()
    except Exception:
        return "unreadable"


def get_work_tree_file_hash(repo: dict[str, str], rel_path: str) -> str:
    full = os.path.join(repo["top"], rel_path)
    if os.path.isfile(full):
        return get_file_sha256_hex(full)
    return "deleted"


def get_tree_fingerprint(repo: dict[str, str]) -> dict[str, Any]:
    files = get_changed_code_files(repo)
    hashes: dict[str, str] = {}
    if not files:
        return {"fingerprint": "", "files": [], "hashes": hashes}
    agg = hashlib.sha256()
    for rel in files:
        file_hash = get_work_tree_file_hash(repo, rel)
        hashes[rel] = file_hash
        agg.update(f"{rel}\0{file_hash}\n".encode("utf-8"))
    return {"fingerprint": agg.hexdigest(), "files": files, "hashes": hashes}


def get_mark_path(repo: dict[str, str]) -> str:
    return os.path.join(repo["git_dir"], MARK_FILE_NAME)


def read_review_mark(repo: dict[str, str]) -> dict[str, Any] | None:
    try:
        path = get_mark_path(repo)
        if not os.path.isfile(path):
            return None
        files: dict[str, str] = {}
        files_lower: dict[str, str] = {}
        mark: dict[str, Any] = {
            "fingerprint": "",
            "timestamp": "",
            "files": files,
            "files_lower": files_lower,
        }
        with open(path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.rstrip("\r\n")
                eq = line.find("=")
                if eq < 1:
                    continue
                key = line[:eq].strip()
                value = line[eq + 1 :].strip()
                if key == "fingerprint":
                    mark["fingerprint"] = value
                elif key == "timestamp":
                    mark["timestamp"] = value
                elif key == "file":
                    tab = value.rfind("\t")
                    if tab > 0:
                        rel = value[:tab]
                        h = value[tab + 1 :].strip()
                        files[rel] = h
                        files_lower[rel.lower()] = h
        return mark
    except Exception:
        return None


def write_review_mark(
    repo: dict[str, str], fingerprint: str, hashes: dict[str, str], source: str
) -> None:
    now_iso = datetime.datetime.now().astimezone().isoformat()
    lines = [
        f"fingerprint={fingerprint}",
        f"timestamp={now_iso}",
        f"source={source}",
        f"files={len(hashes)}",
    ]
    for rel, file_hash in hashes.items():
        lines.append(f"file={rel}\t{file_hash}")
    content = "\n".join(lines) + "\n"
    with open(get_mark_path(repo), "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def get_touched_path(repo: dict[str, str]) -> str:
    return os.path.join(repo["git_dir"], TOUCHED_FILE_NAME)


def parse_iso_timestamp(value: str) -> datetime.datetime | None:
    try:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        dt = datetime.datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except Exception:
        return None


def add_touched_entry(git_dir: str, session_id: str, rel_path: str) -> bool:
    path = os.path.join(git_dir, TOUCHED_FILE_NAME)
    now = datetime.datetime.now().astimezone()
    cutoff = now - datetime.timedelta(days=TOUCHED_RETENTION_DAYS)
    new_line = f"{session_id}\t{now.isoformat()}\t{rel_path}"

    for _ in range(10):
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o666)
            with os.fdopen(fd, "r+", encoding="utf-8", newline="\n") as f:
                if fcntl is not None:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    f.seek(0)
                    existing = f.read()
                    kept: list[str] = []
                    for line in existing.splitlines():
                        if not line:
                            continue
                        parts = line.split("\t")
                        if len(parts) < 3:
                            continue
                        if parts[0] == session_id and parts[2] == rel_path:
                            continue
                        stamp = parse_iso_timestamp(parts[1])
                        if stamp is None or stamp < cutoff:
                            continue
                        kept.append(line)
                    kept.append(new_line)
                    f.seek(0)
                    f.truncate(0)
                    f.write("\n".join(kept) + "\n")
                    f.flush()
                    return True
                finally:
                    if fcntl is not None:
                        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except Exception:
            time.sleep(0.03)
    return False


def get_touched_paths(repo: dict[str, str], session_id: str) -> list[str]:
    path = get_touched_path(repo)
    if not os.path.isfile(path):
        return []
    found: list[str] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.rstrip("\r\n")
                if not line:
                    continue
                parts = line.split("\t")
                if len(parts) < 3 or parts[0] != session_id:
                    continue
                rel = parts[2].strip()
                if rel:
                    found.append(rel)
    except Exception:
        return []
    return sorted_unique(found)


def has_gate_file(directory: str) -> bool:
    return any(os.path.isfile(os.path.join(directory, rel)) for rel in GATE_FILES_RELATIVE)


def find_gate_root(start_dir: str) -> str | None:
    try:
        directory = os.path.abspath(start_dir)
        while directory:
            if has_gate_file(directory):
                return directory
            parent = os.path.dirname(directory)
            if not parent or parent == directory:
                break
            directory = parent
    except Exception:
        pass
    return None


def same_path(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
    except Exception:
        return False


def format_file_list(files: list[str], max_items: int = 20) -> str:
    if not files:
        return "(none)"
    shown = files[:max_items]
    text = ", ".join(shown)
    if len(files) > max_items:
        text += f", ... (+{len(files) - max_items} more)"
    return text


def resolve_command_dir(command: str, cwd: str) -> str:
    directory = cwd
    try:
        quoted = r'(?:"([^"]+)"|\'([^\']+)\'|([^\s;&|]+))'
        cd_re = re.compile(rf"(?:^|[;&|]\s*|\n\s*)(?:cd|Set-Location|pushd)\s+{quoted}", re.IGNORECASE)
        for match in cd_re.finditer(command):
            target = os.path.expanduser(match.group(1) or match.group(2) or match.group(3) or "")
            directory = os.path.abspath(os.path.join(directory, target))
        git_c_re = re.compile(rf"\bgit\s+(?:-c\s+\S+\s+)*-C\s+{quoted}")
        c_match = git_c_re.search(command)
        if c_match:
            target = os.path.expanduser(c_match.group(1) or c_match.group(2) or c_match.group(3) or "")
            directory = os.path.abspath(os.path.join(directory, target))
        if os.path.isdir(directory):
            return directory
    except Exception:
        pass
    return cwd


def has_commit_all_flag(command: str) -> bool:
    for token in command.split():
        if token == "--all":
            return True
        if re.match(r"^-[A-Za-z]*a[A-Za-z]*$", token):
            return True
    return False


def write_deny(reason: str) -> None:
    try:
        payload = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
        sys.stdout.write(json.dumps(payload, separators=(",", ":"), ensure_ascii=False))
        sys.stdout.flush()
    except Exception:
        pass
    try:
        sys.stderr.write(reason)
        sys.stderr.flush()
    except Exception:
        pass


def write_stop_block(reason: str) -> None:
    try:
        payload = {"decision": "block", "reason": reason}
        sys.stdout.write(json.dumps(payload, separators=(",", ":"), ensure_ascii=False))
        sys.stdout.flush()
    except Exception:
        pass
    try:
        sys.stderr.write(reason)
        sys.stderr.flush()
    except Exception:
        pass


def run_post_edit_format() -> int:
    hook_event = read_hook_input()
    if not hook_event:
        return 0
    file_path = get_prop(get_prop(hook_event, "tool_input"), "file_path")
    if not isinstance(file_path, str) or not file_path:
        return 0
    try:
        full_path = os.path.abspath(file_path)
    except Exception:
        return 0

    session_id = get_prop(hook_event, "session_id")
    if isinstance(session_id, str) and session_id and get_git_path():
        try:
            parent = os.path.dirname(full_path)
            if parent and os.path.isdir(parent):
                code, output = run_git(
                    parent, ["rev-parse", "--show-toplevel", "--git-dir", "--show-prefix"]
                )
                if code == 0:
                    lines = output.splitlines()
                    if len(lines) >= 2 and lines[1].strip():
                        git_dir = lines[1].strip()
                        if not os.path.isabs(git_dir):
                            git_dir = os.path.abspath(os.path.join(parent, git_dir))
                        prefix = lines[2].strip() if len(lines) >= 3 else ""
                        rel = (prefix + os.path.basename(full_path)).replace("\\", "/")
                        add_touched_entry(git_dir, session_id, rel)
        except Exception:
            pass

    if full_path.lower().endswith(".go") and os.path.isfile(full_path):
        try:
            gofmt = shutil.which("gofmt")
            if gofmt:
                work_dir = os.path.dirname(full_path)
                code, out, err = run_process([gofmt, "-l", full_path], cwd=work_dir)
                if code != 0:
                    message = f"{err}\n{out}".strip()
                    if len(message) > 800:
                        message = message[:800] + " ..."
                    if message:
                        payload = {
                            "hookSpecificOutput": {
                                "hookEventName": "PostToolUse",
                                "additionalContext": (
                                    f"gofmt could not format {full_path} (the file does not parse):\n{message}"
                                ),
                            }
                        }
                        sys.stdout.write(json.dumps(payload, separators=(",", ":"), ensure_ascii=False))
                        sys.stdout.flush()
                elif out.strip():
                    run_process([gofmt, "-w", full_path], cwd=work_dir)
        except Exception:
            pass
    return 0


def run_review_gate() -> int:
    hook_event = read_hook_input()
    if not hook_event:
        return 0
    tool_input = get_prop(hook_event, "tool_input")
    command = get_prop(tool_input, "command") or get_prop(tool_input, "cmd")
    if not isinstance(command, str) or not command:
        return 0
    if not re.search(r"\bgit\b[^|;&]*\bcommit\b", command, re.IGNORECASE):
        return 0
    if re.search(r"ANTON_SKIP_REVIEW\s*=\s*['\"]?1", command):
        return 0
    if not get_git_path():
        return 0

    cwd = get_prop(tool_input, "workdir") or get_prop(hook_event, "cwd") or os.getcwd()
    if not isinstance(cwd, str) or not cwd:
        cwd = os.getcwd()
    repo = get_repo_info(resolve_command_dir(command, cwd))
    if not repo or not has_gate_file(repo["top"]):
        return 0

    all_mode = has_commit_all_flag(command)
    _, staged_out = run_git(repo["top"], ["diff", "--cached", "--name-only", "--no-renames", "-z"])
    _, unstaged_out = run_git(repo["top"], ["diff", "--name-only", "--no-renames", "-z"])
    staged = split_null_separated(staged_out)
    unstaged = split_null_separated(unstaged_out)
    candidates = list(staged)
    if all_mode:
        candidates.extend(unstaged)
    pending = sorted_unique([p for p in candidates if is_code_file(p)])
    if not pending:
        return 0

    if not all_mode:
        unstaged_set = set(unstaged)
        partial = [p for p in pending if p in unstaged_set]
        if partial:
            write_deny(
                "Review gate: the staged content differs from the working tree for: "
                + format_file_list(partial)
                + ". The code review covers the working tree, so what you are about to commit was not reviewed. "
                + "Stage the current version of these files (git add <paths>) and commit again. "
                + "To bypass deliberately prefix the command with ANTON_SKIP_REVIEW=1."
            )
            return 2

    tree = get_tree_fingerprint(repo)
    if not tree["fingerprint"]:
        return 0
    mark = read_review_mark(repo)
    if mark and mark["fingerprint"] == tree["fingerprint"]:
        return 0

    why = "no code review has been recorded for this repository"
    if mark:
        why = "the working tree changed since the last code review"
        if mark["timestamp"]:
            why += f" (recorded {mark['timestamp']})"
    write_deny(
        f"Review gate: {why}. Run the anton-toolkit:code-reviewer agent on the current changes (files: "
        + format_file_list(tree["files"])
        + "), fix the blockers, then commit again. The reviewer records the mark itself. "
        + "To bypass deliberately prefix the command with ANTON_SKIP_REVIEW=1."
    )
    return 2


def run_stop_gate() -> int:
    hook_event = read_hook_input()
    if not hook_event:
        return 0
    session_id = get_prop(hook_event, "session_id")
    if not isinstance(session_id, str) or not session_id:
        return 0
    cwd = get_prop(hook_event, "cwd") or os.getcwd()
    if not isinstance(cwd, str) or not cwd:
        cwd = os.getcwd()

    gate_root = find_gate_root(cwd)
    if not gate_root or not get_git_path():
        return 0
    repo = get_repo_info(gate_root)
    if not repo or not same_path(repo["top"], gate_root):
        return 0

    touched = [p for p in get_touched_paths(repo, session_id) if is_code_file(p)]
    if not touched:
        return 0

    changed_list = get_changed_code_files(repo)
    changed_exact = {rel: rel for rel in changed_list}
    changed_lower = {rel.lower(): rel for rel in changed_list}
    pending: list[str] = []
    for rel in touched:
        match = changed_exact.get(rel) or changed_lower.get(rel.lower())
        if match:
            pending.append(match)
    if not pending:
        return 0

    mark = read_review_mark(repo)
    unreviewed: list[str] = []
    for rel in pending:
        current = get_work_tree_file_hash(repo, rel)
        known = None
        if mark:
            known = mark["files"].get(rel) or mark["files_lower"].get(rel.lower())
        if not known or known != current:
            unreviewed.append(rel)
    if not unreviewed:
        return 0

    write_stop_block(
        "Review gate: code files you edited this session have not been reviewed in their current state: "
        + format_file_list(unreviewed)
        + ". Run the anton-toolkit:code-reviewer agent on these files now. "
        + "Fix the blockers it reports (bugs, security issues, violations of documented contracts), re-run the review "
        + "if you changed code, and only then finish. Do not auto-fix the remaining findings \u2014 "
        + "list them for the user in your final message."
    )
    return 2


def parse_review_mark_path(args: list[str]) -> str | None:
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.lower() in ("-path", "--path"):
            if i + 1 < len(args):
                return args[i + 1]
            return None
        if arg.lower().startswith("--path="):
            return arg.split("=", 1)[1]
        if arg.lower().startswith("-path="):
            return arg.split("=", 1)[1]
        if not arg.startswith("-"):
            return arg
        i += 1
    return None


def run_review_mark(args: list[str]) -> int:
    explicit_path = parse_review_mark_path(args)
    hook_event = read_hook_input(first_wait_ms=100 if explicit_path else 1000)
    start_dir = explicit_path
    if not start_dir:
        cwd = get_prop(hook_event, "cwd")
        start_dir = cwd if isinstance(cwd, str) and cwd else os.getcwd()

    if not get_git_path():
        sys.stdout.write("git is not on PATH; no mark written\n")
        return 0
    repo = get_repo_info(start_dir)
    if not repo:
        sys.stdout.write(f"not inside a git work tree ({start_dir}); no mark written\n")
        return 0

    result = get_tree_fingerprint(repo)
    source = "manual"
    agent_type = get_prop(hook_event, "agent_type")
    if isinstance(agent_type, str) and agent_type:
        source = f"agent:{agent_type}"
    elif hook_event:
        event_name = get_prop(hook_event, "hook_event_name") or ""
        source = f"hook:{event_name}"

    write_review_mark(repo, result["fingerprint"], result["hashes"], source)

    mark_path = get_mark_path(repo)
    if not result["files"]:
        sys.stdout.write(f"review mark written: {mark_path} (no code changes in the working tree)\n")
        return 0
    short = result["fingerprint"][:12]
    sys.stdout.write(
        f"review mark written: {mark_path} ({len(result['files'])} code file(s), fingerprint {short})\n"
    )
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        return 0
    hook = argv[1]
    extra = argv[2:]
    try:
        if hook == "post-edit-format":
            return run_post_edit_format()
        if hook == "review-gate":
            code = run_review_gate()
            return 2 if code == 2 else 0
        if hook == "stop-gate":
            code = run_stop_gate()
            return 2 if code == 2 else 0
        if hook == "review-mark":
            return run_review_mark(extra)
    except Exception as exc:
        if hook == "review-mark":
            try:
                sys.stdout.write(f"review-mark: internal error ignored: {exc}\n")
            except Exception:
                pass
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
