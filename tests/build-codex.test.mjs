import assert from 'node:assert/strict';
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, sep } from 'node:path';
import test from 'node:test';
import { buildFiles, repositoryRoot, writeBuild } from '../scripts/build-codex.mjs';

test('all eight plugins and source agents are packaged with preserved launch requirements', () => {
  const output = buildFiles(repositoryRoot);
  const catalog = JSON.parse(output.get('.agents/plugins/marketplace.json'));
  assert.equal(catalog.plugins.length, 8);
  const kotlin = output.get('codex/plugins/anton-toolkit/skills/kotlin-dev/SKILL.md');
  assert.match(kotlin, /model="gpt-6\.3-astra", reasoning_effort="high", fork_turns="none"/);
  assert.match(kotlin, /skills\/kotlin-conventions\/SKILL\.md/);
  assert.match(kotlin, /skills\/karpathy-principles\/SKILL\.md/);
  assert.match(kotlin, /prohibited tools\/capabilities: \["Agent","Workflow"\]/);
  const reviewer = output.get('codex/plugins/anton-toolkit/skills/code-reviewer/SKILL.md');
  assert.match(reviewer, /model="gpt-6\.3-astra", reasoning_effort="medium"/);
  assert.match(reviewer, /Source role tool allowlist/);
  assert.doesNotMatch(reviewer.split('Source role tool allowlist')[1].split('\n')[0], /"Write"|"Edit"/);
  const mr = output.get('codex/plugins/anton-toolkit/skills/mr-spec-reviewer/SKILL.md');
  assert.match(mr, /reasoning_effort="xhigh"/);
  assert.match(output.get('codex/plugins/anton-toolkit/skills/task-build/SKILL.md'), /the plan also pins the design/);
  const gameBuild = output.get('codex/plugins/anton-toolkit/skills/game-build/SKILL.md');
  assert.match(gameBuild, /fork_turns="none"/);
  assert.match(gameBuild, /SKILL_DIR\/references\/tools-and-handoffs\.md/);
  assert.ok(output.has('codex/plugins/anton-toolkit/skills/game-build/references/tools-and-handoffs.md'));
  const film = output.get('codex/plugins/lichnost/skills/film/SKILL.md');
  assert.match(film, /disable-model-invocation: true/);
  for (const [path, content] of output) {
    if (path.endsWith('.json')) JSON.parse(content);
    if (path.endsWith('SKILL.md')) {
      assert.ok(content.length > 100);
      assert.doesNotMatch(content, /C:\/projects\/obsidian\/\.codex-sync\/marketplace/);
    }
  }
});

test('all configured Codex roles dispatch GPT-6.3 Astra at their assigned effort', () => {
  const output = buildFiles(repositoryRoot);
  const models = JSON.parse(output.get('codex/plugins/anton-toolkit/codex-models.json'));
  const roles = Object.entries(models);
  assert.equal(roles.length, 11);
  for (const [role, settings] of roles) {
    assert.equal(settings.model, 'gpt-6.3-astra', role);
    const [plugin, name] = role.split(':');
    const skill = output.get(`codex/plugins/${plugin}/skills/${name}/SKILL.md`);
    assert.ok(skill.includes(`model="${settings.model}", reasoning_effort="${settings.reasoning_effort}", fork_turns="none"`), role);
  }
  for (const [path, content] of output) {
    if (path.endsWith('/codex-models.json')) assert.deepEqual(JSON.parse(content), models, path);
    if (path.endsWith('/codex-runtime.md')) {
      for (const [role, settings] of roles) {
        assert.ok(content.includes(`| ${role} | ${settings.model} | ${settings.reasoning_effort} |`), path);
      }
    }
  }
});

test('task-build uses the selected chat model', () => {
  const skillPath = 'codex/plugins/anton-toolkit/skills/task-build/';
  const output = buildFiles(repositoryRoot);
  assert.doesNotMatch(output.get(skillPath + 'SKILL.md'), /Required chat model|Astra/i);
  assert.equal(output.has(skillPath + 'scripts/check-astra.ps1'), false);
});

test('Codex hooks retain review trust boundaries and native edit/commit matching', () => {
  const output = buildFiles(repositoryRoot);
  const hooks = JSON.parse(output.get('codex/plugins/anton-toolkit/hooks/hooks.json')).hooks;
  assert.equal(hooks.SubagentStop, undefined);
  assert.ok(hooks.PostToolUse.some(hook => new RegExp(hook.matcher).test('apply_patch')));
  assert.ok(hooks.PreToolUse.some(hook => new RegExp(hook.matcher).test('exec_command')));
  assert.match(output.get('codex/plugins/anton-toolkit/hooks/common.ps1'), /\.codex\/review-gate/);
  assert.match(output.get('codex/plugins/anton-toolkit/codex-runtime.md'), /Never programmatically approve hook trust/);
});

test('a source-only edit changes the Codex package version; removed resources disappear; rebuild is idempotent', () => {
  const fixture = mkdtempSync(join(tmpdir(), 'anton-toolkit-build-'));
  try {
    for (const directory of ['plugins', 'adapters', '.claude-plugin']) {
      cpSync(join(repositoryRoot, directory), join(fixture, directory), { recursive: true });
    }
    const first = writeBuild(fixture);
    assert.ok(first.changed > 0);
    assert.deepEqual(writeBuild(fixture), { files: first.files, changed: 0, removed: 0 });
    const manifest = join(fixture, 'codex/plugins/anton-toolkit/.codex-plugin/plugin.json');
    const before = JSON.parse(readFileSync(manifest, 'utf8')).version;
    const source = join(fixture, 'plugins/anton-toolkit/skills/task-build/SKILL.md');
    writeFileSync(source, readFileSync(source, 'utf8') + '\nA new source requirement.\n');
    assert.throws(() => writeBuild(fixture, true), /need rebuilding/);
    writeBuild(fixture);
    assert.notEqual(JSON.parse(readFileSync(manifest, 'utf8')).version, before);
    const resource = join(fixture, 'plugins/anton-toolkit/references/compose.md');
    rmSync(resource);
    writeBuild(fixture);
    assert.equal(existsSync(join(fixture, 'codex/plugins/anton-toolkit/references/compose.md')), false);
    assert.doesNotThrow(() => writeBuild(fixture, true));
    const modelsPath = join(fixture, 'adapters/codex/models.json');
    const models = JSON.parse(readFileSync(modelsPath, 'utf8'));
    models['anton-toolkit:missing-role'] = models['anton-toolkit:kotlin-dev'];
    writeFileSync(modelsPath, JSON.stringify(models));
    assert.throws(() => buildFiles(fixture), /missing agent/);
  } finally {
    assert.ok(resolve(fixture).startsWith(resolve(tmpdir()) + sep));
    rmSync(fixture, { recursive: true, force: true });
  }
});
