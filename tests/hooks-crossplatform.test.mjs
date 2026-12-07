import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, sep } from 'node:path';
import test from 'node:test';
import { repositoryRoot } from '../scripts/build-codex.mjs';

const hooksDir = join(repositoryRoot, 'plugins/anton-toolkit/hooks');
const runHookSh = join(hooksDir, 'run-hook.sh');
const hookRunnerPy = join(hooksDir, 'hook-runner.py');

function findPython3() {
  for (const candidate of ['python3', 'python']) {
    const check = spawnSync(candidate, ['-c', 'import sys; assert sys.version_info >= (3, 8)'], { encoding: 'utf8' });
    if (check.status === 0) return candidate;
  }
  const uv = spawnSync('uv', ['python', 'find'], { encoding: 'utf8' });
  if (uv.status === 0) {
    const found = uv.stdout.trim().split(/\r?\n/)[0];
    if (found && existsSync(found)) return found;
  }
  return null;
}

function findShell() {
  if (process.platform !== 'win32') return '/bin/sh';
  for (const candidate of [
    'C:\\Program Files\\Git\\bin\\sh.exe',
    'C:\\Program Files\\Git\\usr\\bin\\sh.exe',
    'C:\\Program Files (x86)\\Git\\bin\\sh.exe'
  ]) {
    if (existsSync(candidate)) return candidate;
  }
  return null;
}

function findPowerShell() {
  const candidate = process.platform === 'win32' ? 'powershell.exe' : 'pwsh';
  const check = spawnSync(candidate, ['-NoProfile', '-Command', '$PSVersionTable.PSVersion.Major'], { encoding: 'utf8' });
  return check.status === 0 ? candidate : null;
}

function git(cwd, args) {
  const res = spawnSync('git', ['-C', cwd, ...args], { encoding: 'utf8' });
  assert.equal(res.status, 0, `git ${args.join(' ')} failed: ${res.stderr}`);
  return res.stdout;
}

function initGatedRepo(prefix) {
  const root = mkdtempSync(join(tmpdir(), prefix));
  git(root, ['init', '-q']);
  git(root, ['config', 'user.email', 'test@example.com']);
  git(root, ['config', 'user.name', 'Test User']);
  mkdirSync(join(root, '.claude'), { recursive: true });
  writeFileSync(join(root, '.claude/review-gate'), 'opt-in\n');
  return root;
}

function parseMarkLines(markPath) {
  const lines = readFileSync(markPath, 'utf8').trim().split(/\r?\n/);
  let fingerprint = '';
  const files = [];
  for (const line of lines) {
    if (line.startsWith('fingerprint=')) fingerprint = line.slice('fingerprint='.length);
    else if (line.startsWith('file=')) files.push(line);
  }
  return { fingerprint, files };
}

test('hooks.json uses run-hook.sh for cross-platform hooks and keeps PowerShell matcher intact', () => {
  const hooksJson = JSON.parse(readFileSync(join(hooksDir, 'hooks.json'), 'utf8'));
  assert.match(hooksJson.hooks.PostToolUse[0].hooks[0].command, /^sh ".*\/hooks\/run-hook\.sh" post-edit-format$/);
  assert.match(hooksJson.hooks.Stop[0].hooks[0].command, /^sh ".*\/hooks\/run-hook\.sh" stop-gate$/);
  assert.match(hooksJson.hooks.SubagentStop[0].hooks[0].command, /^sh ".*\/hooks\/run-hook\.sh" review-mark$/);

  const bashGroup = hooksJson.hooks.PreToolUse.find(entry => entry.matcher === 'Bash');
  assert.ok(bashGroup);
  for (const hook of bashGroup.hooks) {
    assert.match(hook.command, /^sh ".*\/hooks\/run-hook\.sh" review-gate$/);
    assert.doesNotMatch(hook.command, /powershell/i);
  }

  const psGroup = hooksJson.hooks.PreToolUse.find(entry => entry.matcher === 'PowerShell');
  assert.ok(psGroup);
  for (const hook of psGroup.hooks) {
    assert.match(hook.command, /^powershell -NoProfile -ExecutionPolicy Bypass -File ".*\/hooks\/review-gate\.ps1"$/);
  }

  assert.equal(readFileSync(runHookSh, 'utf8').includes('\r'), false, 'run-hook.sh must use LF line endings');
  assert.equal(readFileSync(hookRunnerPy, 'utf8').includes('\r'), false, 'hook-runner.py must use LF line endings');
});

test('hook-runner.py enforces review-gate, stop-gate, partial staging, bypass, and review-mark end-to-end', t => {
  const python = findPython3();
  if (!python) {
    t.skip('No Python 3 interpreter available in this environment');
    return;
  }

  const runPy = (hook, payload, extraArgs = []) => spawnSync(
    python,
    [hookRunnerPy, hook, ...extraArgs],
    { input: payload === null ? undefined : JSON.stringify(payload), encoding: 'utf8' }
  );

  const root = initGatedRepo('anton-unix-hooks-');
  const ungated = mkdtempSync(join(tmpdir(), 'anton-unix-ungated-'));
  try {
    writeFileSync(join(root, 'Sample.kt'), 'fun main() { println(1) }\n');
    git(root, ['add', 'Sample.kt']);

    const cwd = root.replaceAll('\\', '/');
    const commitPayload = {
      session_id: 'unix-session',
      cwd,
      tool_name: 'Bash',
      tool_input: { command: 'git commit -m "test"' }
    };

    // Unreviewed commit is denied with exit 2 + JSON deny + stderr
    const denied = runPy('review-gate', commitPayload);
    assert.equal(denied.status, 2);
    const deniedJson = JSON.parse(denied.stdout);
    assert.equal(deniedJson.hookSpecificOutput.permissionDecision, 'deny');
    assert.match(denied.stderr, /Review gate:/);

    // Non-commit command passes
    assert.equal(runPy('review-gate', { ...commitPayload, tool_input: { command: 'git status' } }).status, 0);

    // Explicit bypass passes
    assert.equal(
      runPy('review-gate', { ...commitPayload, tool_input: { command: 'ANTON_SKIP_REVIEW=1 git commit -m "skip"' } }).status,
      0
    );

    // Partial staging (staged differs from working tree) is denied with specific message
    writeFileSync(join(root, 'Sample.kt'), 'fun main() { println(2) }\n');
    const partial = runPy('review-gate', commitPayload);
    assert.equal(partial.status, 2);
    assert.match(partial.stderr, /staged content differs from the working tree/);

    // Stage updated content; record edit in ledger; stop-gate blocks
    git(root, ['add', 'Sample.kt']);
    const editRes = runPy('post-edit-format', {
      session_id: 'unix-session',
      cwd,
      tool_name: 'Edit',
      tool_input: { file_path: join(root, 'Sample.kt') }
    });
    assert.equal(editRes.status, 0);
    assert.equal(existsSync(join(root, '.git/anton-toolkit-touched')), true);

    const stopPayload = { session_id: 'unix-session', cwd, hook_event_name: 'Stop' };
    const blocked = runPy('stop-gate', stopPayload);
    assert.equal(blocked.status, 2);
    assert.equal(JSON.parse(blocked.stdout).decision, 'block');
    assert.match(blocked.stderr, /Sample\.kt/);

    // SubagentStop review-mark records the mark and unblocks both commit and stop
    const markRes = runPy('review-mark', {
      session_id: 'unix-session',
      cwd,
      hook_event_name: 'SubagentStop',
      agent_type: 'anton-toolkit:code-reviewer'
    });
    assert.equal(markRes.status, 0);
    assert.match(markRes.stdout, /review mark written:/);
    assert.equal(runPy('review-gate', commitPayload).status, 0);
    assert.equal(runPy('stop-gate', stopPayload).status, 0);

    // Editing again invalidates the mark; manual -Path re-marks
    writeFileSync(join(root, 'Sample.kt'), 'fun main() { println(3) }\n');
    git(root, ['add', 'Sample.kt']);
    assert.equal(runPy('review-gate', commitPayload).status, 2);
    assert.equal(runPy('stop-gate', stopPayload).status, 2);

    const manualMark = runPy('review-mark', null, ['-Path', root]);
    assert.equal(manualMark.status, 0);
    assert.match(manualMark.stdout, /review mark written:/);
    assert.equal(runPy('review-gate', commitPayload).status, 0);
    assert.equal(runPy('stop-gate', stopPayload).status, 0);

    // cd / git -C targeting the gated repo from another cwd is still gated
    writeFileSync(join(root, 'Sample.kt'), 'fun main() { println(4) }\n');
    const gitCBlocked = runPy('review-gate', {
      session_id: 'unix-session',
      cwd: ungated,
      tool_name: 'Bash',
      tool_input: { command: `git -C "${cwd}" commit -am "from outside"` }
    });
    assert.equal(gitCBlocked.status, 2);

    // Non-gated repo always allows
    git(ungated, ['init', '-q']);
    writeFileSync(join(ungated, 'App.py'), 'print(1)\n');
    git(ungated, ['add', 'App.py']);
    assert.equal(
      runPy('review-gate', {
        session_id: 'unix-session',
        cwd: ungated,
        tool_name: 'Bash',
        tool_input: { command: 'git commit -m "ungated"' }
      }).status,
      0
    );

    // Malformed / empty stdin fails open (exit 0)
    const badStdin = spawnSync(python, [hookRunnerPy, 'review-gate'], { input: 'not-json', encoding: 'utf8' });
    assert.equal(badStdin.status, 0);
  } finally {
    assert.ok(resolve(root).startsWith(resolve(tmpdir()) + sep));
    assert.ok(resolve(ungated).startsWith(resolve(tmpdir()) + sep));
    rmSync(root, { recursive: true, force: true });
    rmSync(ungated, { recursive: true, force: true });
  }
});

test('hook-runner.py and review-mark.ps1 produce byte-for-byte identical tree fingerprints', t => {
  const python = findPython3();
  const ps = findPowerShell();
  if (!python || !ps) {
    t.skip('Both Python 3 and PowerShell are needed for fingerprint parity test');
    return;
  }

  const root = initGatedRepo('anton-parity-');
  try {
    mkdirSync(join(root, 'src'), { recursive: true });
    mkdirSync(join(root, '.claude/agent-memory'), { recursive: true });
    writeFileSync(join(root, 'src/App.kt'), 'fun main() = println("v1")\n');
    writeFileSync(join(root, 'src/Old.java'), 'class Old {}\n');
    git(root, ['add', 'src/App.kt', 'src/Old.java']);
    git(root, ['commit', '-q', '-m', 'init']);

    // Modify one tracked file, delete another, add untracked code + doc + excluded memory file
    writeFileSync(join(root, 'src/App.kt'), 'fun main() = println("v2")\n');
    rmSync(join(root, 'src/Old.java'));
    writeFileSync(join(root, 'src/New.py'), 'print("hello")\n');
    writeFileSync(join(root, 'README.md'), '# docs only\n');
    writeFileSync(join(root, '.claude/agent-memory/note.py'), '# ignored\n');

    const markPath = join(root, '.git/anton-toolkit-review-mark');
    const psArgs = process.platform === 'win32'
      ? ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', join(hooksDir, 'review-mark.ps1'), '-Path', root]
      : ['-NoProfile', '-File', join(hooksDir, 'review-mark.ps1'), '-Path', root];
    const psRes = spawnSync(ps, psArgs, { encoding: 'utf8' });
    assert.equal(psRes.status, 0, psRes.stderr);
    const psMark = parseMarkLines(markPath);

    const pyRes = spawnSync(python, [hookRunnerPy, 'review-mark', '-Path', root], { encoding: 'utf8' });
    assert.equal(pyRes.status, 0, pyRes.stderr);
    const pyMark = parseMarkLines(markPath);

    assert.ok(psMark.fingerprint.length === 64);
    assert.equal(pyMark.fingerprint, psMark.fingerprint);
    assert.deepEqual(pyMark.files, psMark.files);
    assert.equal(pyMark.files.length, 3);
  } finally {
    assert.ok(resolve(root).startsWith(resolve(tmpdir()) + sep));
    rmSync(root, { recursive: true, force: true });
  }
});

test('run-hook.sh dispatches end-to-end on the current platform via sh', t => {
  const sh = findShell();
  if (!sh) {
    t.skip('No sh executable available on this machine');
    return;
  }

  const runSh = (hook, payload, extraArgs = []) => spawnSync(
    sh,
    [runHookSh, hook, ...extraArgs],
    { input: payload === null ? undefined : JSON.stringify(payload), encoding: 'utf8' }
  );

  const root = initGatedRepo('anton-sh-dispatch-');
  try {
    writeFileSync(join(root, 'Main.go'), 'package main\n\nfunc main() {}\n');
    git(root, ['add', 'Main.go']);
    const cwd = root.replaceAll('\\', '/');

    const commit = { session_id: 'sh-test', cwd, tool_name: 'Bash', tool_input: { command: 'git commit -m test' } };
    const edit = { session_id: 'sh-test', cwd, tool_name: 'Edit', tool_input: { file_path: join(root, 'Main.go') } };
    const stop = { session_id: 'sh-test', cwd, hook_event_name: 'Stop' };

    assert.equal(runSh('review-gate', commit).status, 2);
    assert.equal(runSh('post-edit-format', edit).status, 0);
    assert.equal(runSh('stop-gate', stop).status, 2);

    const marked = runSh('review-mark', null, ['-Path', root]);
    assert.equal(marked.status, 0, marked.stderr);
    assert.match(marked.stdout, /review mark written:/);

    const allowedCommit = runSh('review-gate', commit);
    assert.equal(allowedCommit.status, 0, allowedCommit.stderr);
    const allowedStop = runSh('stop-gate', stop);
    assert.equal(allowedStop.status, 0, allowedStop.stderr);
    assert.equal(runSh('unknown-hook', {}).status, 0);
  } finally {
    assert.ok(resolve(root).startsWith(resolve(tmpdir()) + sep));
    rmSync(root, { recursive: true, force: true });
  }
});
