import assert from 'node:assert/strict';
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, sep } from 'node:path';
import test from 'node:test';
import { repositoryRoot } from '../scripts/build-codex.mjs';
import { buildFiles, writeBuild } from '../scripts/build-antigravity.mjs';

const allowedManifestKeys = new Set([
  '$schema', 'name', 'displayName', 'description', 'version', 'disabled',
  'logo', 'suggestedPrompts', 'skills', 'author', 'homepage', 'repository',
  'license', 'keywords', 'extensions'
]);

test('all eight Antigravity plugins contain native skills, agents, glob rules, hooks and manifests', () => {
  const output = buildFiles(repositoryRoot);
  const catalog = JSON.parse(output.get('antigravity/marketplace.json'));
  assert.equal(catalog.version, '1');
  assert.equal(catalog.plugins.length, 8);
  assert.equal([...output.keys()].filter(path => /antigravity\/plugins\/[^/]+\/skills\/[^/]+\/SKILL\.md$/.test(path)).length, 46);
  assert.equal([...output.keys()].filter(path => /antigravity\/plugins\/[^/]+\/agents\/[^/]+\.md$/.test(path)).length, 17);
  assert.equal([...output.keys()].filter(path => /antigravity\/plugins\/[^/]+\/rules\/[^/]+\.md$/.test(path)).length, 6);

  // Verify agent frontmatter mapping
  const reviewer = output.get('antigravity/plugins/anton-toolkit/agents/code-reviewer.md');
  const reviewerFrontmatter = reviewer.split('---')[1];
  assert.match(reviewerFrontmatter, /^name: code-reviewer$/m);
  assert.match(reviewerFrontmatter, /^subagent: true$/m);
  assert.match(reviewerFrontmatter, /^mainAgent: false$/m);
  assert.match(reviewerFrontmatter, /^model: inherit$/m);
  assert.match(reviewerFrontmatter, /- read_file/);
  assert.match(reviewerFrontmatter, /- run_command/);
  assert.match(reviewerFrontmatter, /- manage_task/);
  assert.doesNotMatch(reviewerFrontmatter, /- edit_file|- write_file/);
  assert.doesNotMatch(reviewerFrontmatter, /^effort:|^color:|^memory:|^disallowedTools:/m);
  assert.match(reviewer, /skills\/karpathy-principles\/SKILL\.md/);
  assert.match(reviewer, /BypassSandbox: true/);
  assert.match(reviewer, /\$env:USERPROFILE\\\.gemini\\config\\plugins\\anton-toolkit\\hooks\\review-mark\.ps1/);
  assert.doesNotMatch(reviewer, /Read PLUGIN_ROOT\/antigravity-runtime\.md/);
  assert.doesNotMatch(reviewer, /anton-toolkit:code-reviewer/);

  const qa = output.get('antigravity/plugins/anton-toolkit/agents/qa-engineer.md');
  const qaFrontmatter = qa.split('---')[1];
  assert.match(qaFrontmatter, /- read_file/);
  assert.match(qaFrontmatter, /- run_command/);
  assert.match(qaFrontmatter, /- invoke_subagent/);
  assert.doesNotMatch(qaFrontmatter, /- edit_file|- write_file/);
  assert.match(qa, /TypeName: "browser"/);

  const devops = output.get('antigravity/plugins/anton-toolkit/agents/devops.md');
  assert.match(devops, /BypassSandbox: true/);

  const colabRender = output.get('antigravity/plugins/anton-toolkit/skills/colab-render/SKILL.md');
  assert.ok(colabRender);
  assert.match(colabRender, /open_colab_browser_connection/);
  assert.match(colabRender, /OPTIX/);
  assert.match(colabRender, /h264_nvenc/);

  const materialArtist = output.get('antigravity/plugins/blender-modeling/agents/blender-material-artist.md');
  assert.match(materialArtist, /colab-render/);
  assert.match(materialArtist, /BM_BAKE_MODE=prepare/);
  assert.match(materialArtist, /BM_BAKE_MODE=finalize/);
  const antigravityBmMat = output.get('antigravity/plugins/blender-modeling/scripts/bm_mat.py');
  assert.match(antigravityBmMat, /LOCAL_FINAL_BAKE_BLOCKED = True/);
  assert.ok(output.get('antigravity/plugins/blender-modeling/scripts/colab_bake.py'));
  for (const path of [
    'antigravity/plugins/blender-modeling/skills/blender-modeling/SKILL.md',
    'antigravity/plugins/blender-modeling/skills/blender-materials/SKILL.md',
    'antigravity/plugins/youtube-toolkit/skills/yt-montage/SKILL.md',
    'antigravity/plugins/youtube-toolkit/skills/yt-motion/SKILL.md'
  ]) {
    assert.match(output.get(path), /colab-render/, `Missing colab-render note in ${path}`);
  }

  const taskBuild = output.get('antigravity/plugins/anton-toolkit/skills/task-build/SKILL.md');
  assert.doesNotMatch(taskBuild, /Read PLUGIN_ROOT\/antigravity-runtime\.md/);
  assert.doesNotMatch(taskBuild, /anton-toolkit:(?:java-dev|kotlin-dev|code-reviewer|feature-planner)/);
  assert.match(taskBuild, /run_workflow\(/);
  assert.match(taskBuild, /workflows\/task-build-pipeline\.py/);
  assert.doesNotMatch(taskBuild, /Workflow\(\{/);

  assert.equal(output.has('antigravity/plugins/anton-toolkit/workflows/task-build-pipeline.js'), false);
  const taskBuildPy = output.get('antigravity/plugins/anton-toolkit/workflows/task-build-pipeline.py');
  assert.ok(taskBuildPy);
  assert.match(taskBuildPy, /reviewer = agent\(/);
  assert.match(taskBuildPy, /model="flash"/);
  assert.match(taskBuildPy, /if code_changed_after_review:/);

  const javaDev = output.get('antigravity/plugins/anton-toolkit/agents/java-dev.md');
  const javaDevFrontmatter = javaDev.split('---')[1];
  assert.match(javaDevFrontmatter, /- edit_file/);
  assert.match(javaDevFrontmatter, /- write_file/);
  assert.match(javaDevFrontmatter, /- skills\/java-conventions/);

  // Verify skill frontmatter and generated glob rules
  const commit = output.get('antigravity/plugins/anton-toolkit/skills/commit/SKILL.md');
  assert.match(commit, /^description: .*Use when:/m);
  assert.doesNotMatch(commit, /^when_to_use:/m);
  const javaSkill = output.get('antigravity/plugins/anton-toolkit/skills/java-conventions/SKILL.md');
  assert.doesNotMatch(javaSkill.split('---')[1], /^paths:|^user-invocable:/m);
  const javaRule = output.get('antigravity/plugins/anton-toolkit/rules/java-conventions.md');
  assert.match(javaRule.split('---')[1], /^trigger: glob$/m);
  assert.match(javaRule.split('---')[1], /^globs: .*\*\.java/m);
  assert.ok(Buffer.byteLength(javaRule, 'utf8') <= 24000);
  assert.match(output.get('antigravity/plugins/lichnost/skills/film/SKILL.md'), /disable-model-invocation: true/);

  // Verify MCP config drops redundant pass-through env var and wraps npx for Windows
  const youtubeMcp = JSON.parse(output.get('antigravity/plugins/youtube-toolkit/mcp_config.json')).mcpServers.youtube;
  assert.equal(youtubeMcp.command, 'cmd.exe');
  assert.deepEqual(youtubeMcp.args, ['/d', '/s', '/c', 'npx', '-y', 'youtube-data-mcp-server']);
  assert.equal(youtubeMcp.env.YOUTUBE_API_KEY, undefined);
  assert.equal(youtubeMcp.env.YOUTUBE_TRANSCRIPT_LANG, 'ru');

  // Verify root hooks.json schema and absence of Claude hooks/hooks.json
  assert.equal(output.has('antigravity/plugins/anton-toolkit/hooks/hooks.json'), false);
  const hooksFile = JSON.parse(output.get('antigravity/plugins/anton-toolkit/hooks.json'));
  const gate = hooksFile['anton-toolkit-review-gate'];
  assert.ok(gate);
  assert.equal(gate.PreToolUse[0].matcher, 'run_command');
  assert.match(gate.PostToolUse[0].matcher, /edit_file\|write_file/);
  assert.ok(Array.isArray(gate.Stop));
  assert.equal(gate.Stop[0].type, 'command');
  assert.equal(gate.Stop[0].matcher, undefined);
  assert.equal(output.has('antigravity/plugins/lichnost/hooks.json'), false);

  // Verify all plugin.json manifests obey strict schema and all markdown has no Claude placeholders
  for (const [path, content] of output) {
    if (path.endsWith('.json')) {
      const parsed = JSON.parse(content);
      if (path.endsWith('/plugin.json')) {
        for (const key of Object.keys(parsed)) {
          assert.ok(allowedManifestKeys.has(key), `Unexpected plugin.json key "${key}" in ${path}`);
        }
        assert.match(parsed.name, /^[a-z0-9]+(-[a-z0-9]+)*$/);
      }
    }
    if (path.endsWith('SKILL.md') || path.includes('/agents/') || path.includes('/rules/')) {
      assert.ok(content.length > 100);
      assert.doesNotMatch(content, /\$\{CLAUDE_(?:PLUGIN_ROOT|SKILL_DIR)\}/);
    }
  }
});

test('a source-only edit changes the Antigravity package version; removed resources disappear; rebuild is idempotent', () => {
  const fixture = mkdtempSync(join(tmpdir(), 'anton-toolkit-antigravity-build-'));
  try {
    for (const directory of ['plugins', 'adapters', '.claude-plugin']) {
      cpSync(join(repositoryRoot, directory), join(fixture, directory), { recursive: true });
    }
    const first = writeBuild(fixture);
    assert.ok(first.changed > 0);
    assert.deepEqual(writeBuild(fixture), { files: first.files, changed: 0, removed: 0 });
    const manifest = join(fixture, 'antigravity/plugins/anton-toolkit/plugin.json');
    const before = JSON.parse(readFileSync(manifest, 'utf8')).version;
    const source = join(fixture, 'plugins/anton-toolkit/skills/task-build/SKILL.md');
    writeFileSync(source, readFileSync(source, 'utf8') + '\nA new source requirement.\n');
    assert.throws(() => writeBuild(fixture, true), /need rebuilding/);
    writeBuild(fixture);
    assert.notEqual(JSON.parse(readFileSync(manifest, 'utf8')).version, before);
    const resource = join(fixture, 'plugins/anton-toolkit/references/compose.md');
    rmSync(resource);
    writeBuild(fixture);
    assert.equal(existsSync(join(fixture, 'antigravity/plugins/anton-toolkit/references/compose.md')), false);
    assert.doesNotThrow(() => writeBuild(fixture, true));
  } finally {
    assert.ok(resolve(fixture).startsWith(resolve(tmpdir()) + sep));
    rmSync(fixture, { recursive: true, force: true });
  }
});
