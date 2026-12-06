import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { stringify } from 'yaml';
import { frontmatter, repositoryRoot } from './build-codex.mjs';

const textExtensions = new Set(['.md', '.json', '.js', '.mjs', '.py', '.ps1', '.sh', '.txt', '.yaml', '.yml']);
const readText = path => readFileSync(path, 'utf8').replace(/^\uFEFF/, '').replaceAll('\r\n', '\n');
const json = value => JSON.stringify(value, null, 2) + '\n';

const fullAgentTools = ['read_file', 'edit_file', 'write_file', 'run_command', 'manage_task', 'search_web'];
const maxSkillDescriptionLength = 1024;
const maxRuleBytes = 24000;

// Claude Code tool names -> native Antigravity tool names.
const toolNames = {
  Read: ['read_file'],
  ReadManyFiles: ['read_file'],
  Glob: ['read_file'],
  Grep: ['read_file'],
  Write: ['write_file'],
  Edit: ['edit_file'],
  MultiEdit: ['edit_file'],
  NotebookEdit: [],
  NotebookRead: ['read_file'],
  Bash: ['run_command', 'manage_task'],
  PowerShell: ['run_command', 'manage_task'],
  WebFetch: ['search_web'],
  WebSearch: ['search_web'],
  Task: [],
  Agent: [],
  Workflow: []
};

function files(directory) {
  if (!existsSync(directory)) return [];
  return readdirSync(directory, { withFileTypes: true }).flatMap(entry => {
    if (entry.isSymbolicLink()) throw new Error(`Unexpected symlink: ${join(directory, entry.name)}`);
    const path = join(directory, entry.name);
    return entry.isDirectory() ? files(path) : [path];
  }).sort();
}

const extraAgentTools = {
  'qa-engineer': ['invoke_subagent']
};

const agentRuntimeNotes = {
  'code-reviewer': [
    'Run the `review-mark.ps1` command with `BypassSandbox: true` in `run_command` because `~/.gemini/config/plugins/anton-toolkit/hooks/` is outside the repository workspace.',
    'Antigravity subagents have no built-in agent memory directory and this reviewer has no file-write tools: read `C:/projects/obsidian/.claude-sync/memory/<project>/MEMORY.md` when present, skip writing memory files, and report recurring codebase lessons in your summary.'
  ],
  'mr-spec-reviewer': [
    'Run the `review-mark.ps1` command with `BypassSandbox: true` in `run_command` because `~/.gemini/config/plugins/anton-toolkit/hooks/` is outside the repository workspace.',
    'Antigravity subagents have no built-in agent memory directory and this reviewer has no file-write tools: read `C:/projects/obsidian/.claude-sync/memory/<project>/MEMORY.md` when present, skip writing memory files, and report recurring codebase lessons in your summary.'
  ],
  'qa-engineer': [
    'For UI checks in Antigravity, delegate browser interaction to the built-in `browser` subagent via `invoke_subagent` (`TypeName: "browser"`, `Model: "flash"`).',
    'On Windows Antigravity, a non-Docker server started inside another command\'s sandbox is unreachable from this subagent: if `localhost` refuses connections after deployment, report that the stand must be started with `BypassSandbox: true` or via host Docker/Podman.'
  ],
  'devops': [
    'On Windows Antigravity, a non-Docker server started inside `run_command` sandbox is only reachable from that same command. Start local non-Docker stands with `BypassSandbox: true` (or via host Docker/Podman) so `qa-engineer` and the owner\'s browser can reach `localhost`.'
  ],
  'blender-material-artist': [
    'In Antigravity, NEVER run full/final Cycles baking locally on this PC and NEVER call the `colab` MCP from this subagent — the main session owns Google Colab. `bm_mat.py` blocks non-draft local Cycles bakes (`LOCAL_FINAL_BAKE_BLOCKED = True`): iterate locally only with `draft: True` (`<= 512 px`, `4` samples), then run `BM_BAKE_MODE=prepare` to write `<SCENE>_colab_ready.blend` and `colab_bake_job.json` (or a packed `.blend` + standalone bake script for custom foliage/atlas bakes) and return those paths so the main session bakes on Colab GPU via `$env:USERPROFILE\\.gemini\\config\\plugins\\anton-toolkit\\skills\\colab-render\\SKILL.md`. After the main session downloads baked files back to `<out>`, run `BM_BAKE_MODE=finalize` locally for EEVEE beauty renders and GLB export.'
  ]
};

const skillRuntimeNotes = {
  'blender-modeling': [
    'In Antigravity, keep 3D modeling, blockout, edits, and live scene assembly local through the `blender` MCP. Never bake final Cycles textures locally (`bm_mat.py` blocks non-draft local bakes): have `blender-material-artist` run local `draft: True` (`<= 512 px`) and `BM_BAKE_MODE=prepare`, offload final Cycles baking from the main session to Google Colab GPU via the `colab` MCP (`$env:USERPROFILE\\.gemini\\config\\plugins\\anton-toolkit\\skills\\colab-render\\SKILL.md` + `scripts/colab_bake.py`), then run `BM_BAKE_MODE=finalize` locally.'
  ],
  'blender-materials': [
    'In Antigravity, the main session owns Google Colab (`colab` MCP + `$env:USERPROFILE\\.gemini\\config\\plugins\\anton-toolkit\\skills\\colab-render\\SKILL.md`), and `bm_mat.py` hard-blocks non-draft local Cycles bakes (`LOCAL_FINAL_BAKE_BLOCKED = True`). Dispatch `blender-material-artist` only for local `draft: True` (`<= 512 px`, `4` samples) tuning and `BM_BAKE_MODE=prepare` (`<SCENE>_colab_ready.blend` + `colab_bake_job.json`), run `scripts/colab_bake.py` on Colab GPU from the main session, download `<SCENE>_baked.blend` + PNG maps, then run `BM_BAKE_MODE=finalize` locally for EEVEE beauty checks, GLB export, and `show_baked`.'
  ],
  'yt-montage': [
    'In Antigravity, when assembly includes heavy Blender 3D animation renders, neural processing, or script-driven `FFmpeg` rendering with compact sources (not tens of GB of raw camera footage), offload rendering to Google Colab via the `colab` MCP following `$env:USERPROFILE\\.gemini\\config\\plugins\\anton-toolkit\\skills\\colab-render\\SKILL.md` (A100/H100 for Cycles/AI, NVIDIA L4 with `NVENC` for MP4 encoding).'
  ],
  'yt-motion': [
    'In Antigravity, when motion scenes include heavy Blender 3D renders or script-driven `FFmpeg` encoding with compact assets, offload the heavy render/encode step to Google Colab via the `colab` MCP following `$env:USERPROFILE\\.gemini\\config\\plugins\\anton-toolkit\\skills\\colab-render\\SKILL.md` (A100/H100 for Cycles, NVIDIA L4 with `NVENC` for MP4).'
  ]
};

function portableText(text, pluginNames = []) {
  let result = text.replaceAll('${CLAUDE_PLUGIN_ROOT}', 'PLUGIN_ROOT')
    .replaceAll('${CLAUDE_SKILL_DIR}', 'SKILL_DIR');
  if (pluginNames.length) {
    const prefixPattern = new RegExp(`(?<![a-zA-Z0-9_-])(?:${pluginNames.join('|')}):([a-z0-9-]+)\\b`, 'g');
    result = result.replace(prefixPattern, '$1');
  }
  return result;
}

function parseList(value) {
  return (Array.isArray(value) ? value : String(value).split(',')).map(item => item.trim()).filter(Boolean);
}

function mapTools(value, sourcePath) {
  const mapped = [];
  for (const name of parseList(value)) {
    const nativeNames = toolNames[name];
    if (!nativeNames) throw new Error(`Unknown Claude tool "${name}" in ${sourcePath}; extend the Antigravity tool map`);
    for (const nativeName of nativeNames) {
      if (!mapped.includes(nativeName)) mapped.push(nativeName);
    }
  }
  return mapped;
}

function resolveAgentTools(data, sourcePath) {
  let allowed = data.tools ? mapTools(data.tools, sourcePath) : [...fullAgentTools];
  if (data.disallowedTools) {
    const denied = new Set(mapTools(data.disallowedTools, sourcePath));
    allowed = allowed.filter(tool => !denied.has(tool));
  }
  for (const extra of extraAgentTools[data.name] || []) {
    if (!allowed.includes(extra)) allowed.push(extra);
  }
  return allowed;
}

function normalizeDescription(description, whenToUse, sourcePath) {
  let text = description.trim().replace(/\s+/g, ' ');
  if (whenToUse) {
    const suffix = ` Use when: ${String(whenToUse).trim().replace(/\s+/g, ' ')}`;
    if (text.length + suffix.length <= maxSkillDescriptionLength) text += suffix;
  }
  if (text.length > maxSkillDescriptionLength) {
    throw new Error(`Description exceeds ${maxSkillDescriptionLength} chars in ${sourcePath}: ${text.length}`);
  }
  return text;
}

export function convertDocument(text, sourcePath, isAgent, pluginNames = []) {
  const { data, body } = frontmatter(text, sourcePath);
  const header = { name: data.name, description: normalizeDescription(data.description, isAgent ? null : data.when_to_use, sourcePath) };
  const launchLines = [];
  let globRule = null;
  let renderedBody = portableText(body, pluginNames).trimEnd();

  if (isAgent) {
    header.subagent = true;
    header.mainAgent = false;
    header.model = 'inherit';
    header.tools = resolveAgentTools(data, sourcePath);
    header.inheritMcp = true;
    if (data.skills?.length) {
      header.skills = data.skills.map(skill => `skills/${skill}`);
      launchLines.push(`Before working, read these skills explicitly: ${data.skills.map(skill => `PLUGIN_ROOT/skills/${skill}/SKILL.md`).join(', ')}.`);
    }
    for (const note of agentRuntimeNotes[data.name] || []) {
      launchLines.push(note);
    }
    if (data.name === 'code-reviewer' || data.name === 'mr-spec-reviewer') {
      renderedBody = renderedBody.replaceAll(
        'PLUGIN_ROOT/hooks/review-mark.ps1',
        '$env:USERPROFILE\\.gemini\\config\\plugins\\anton-toolkit\\hooks\\review-mark.ps1'
      );
    }
    launchLines.push('Return one complete, self-contained result to the caller.');
  } else {
    if (data.name === 'task-build') {
      renderedBody = renderedBody.replace(
        /```\nWorkflow\(\{[\s\S]*?\}\)\n```/,
        [
          '```',
          'run_workflow(',
          '  ScriptPath="<USERPROFILE>/.gemini/config/plugins/anton-toolkit/workflows/task-build-pipeline.py",',
          '  Description="Сборка задачи: <краткое название>",',
          '  Args={',
          '    "repo": "<repo root>",',
          '    "task": "<задача одним абзацем>",',
          '    "planFile": "<абсолютный путь к плану, или пустая строка>",',
          '    "scopeOut": "<«вне scope» из плана, дословно>",',
          '    "modules": [',
          '      { "label": "backend", "agentType": "kotlin-dev", "path": "<путь модуля>", "slice": "<что делает именно он>" }',
          '    ],',
          '    "parallelOk": false,',
          '    "reviewTarget": "текущие изменения рабочего дерева",',
          '    "deploy": true,',
          '    "qa": true,',
          '    "newService": false',
          '  }',
          ')',
          '```',
          '',
          'Replace `<USERPROFILE>` with the actual Windows user directory (e.g. `C:/Users/lopat`). The native Python pipeline keeps the `code-reviewer` context across fix rounds, runs adversarial blocker checks on `flash`, and skips the redundant final delta pass when QA changes no code. For a single-module task that needs no local stand/QA, implement it directly in the main session to keep the warm 1M context cache instead of spawning a cold dev subagent.'
        ].join('\n')
      );
    }
    for (const note of skillRuntimeNotes[data.name] || []) {
      launchLines.push(note);
    }
    if (data['disable-model-invocation'] === true) header['disable-model-invocation'] = true;
    if (data['allowed-tools']) throw new Error(`allowed-tools needs an explicit Antigravity adaptation: ${sourcePath}`);
    if (data.paths) {
      const globs = parseList(data.paths).join(', ');
      const ruleText = `---\n${stringify({ trigger: 'glob', globs, description: header.description }, { lineWidth: 0 }).trimEnd()}\n---\n\n` +
        `<!-- Generated from ${sourcePath}; edit that source, then run npm run build. -->\n\n` +
        `${renderedBody}\n`;
      if (Buffer.byteLength(ruleText, 'utf8') > maxRuleBytes) {
        throw new Error(`Generated glob rule exceeds ${maxRuleBytes} bytes: ${sourcePath}`);
      }
      globRule = { path: `rules/${data.name}.md`, content: ruleText };
    }
  }

  const runtimeBlock = launchLines.length ? `## Antigravity runtime\n\n${launchLines.join('\n')}\n\n` : '';
  const content = `---\n${stringify(header, { lineWidth: 0 }).trimEnd()}\n---\n\n` +
    `<!-- Generated from ${sourcePath}; edit that source, then run npm run build. -->\n\n` +
    runtimeBlock + `${renderedBody}\n`;

  return { content, globRule };
}

function adaptMcpServers(rawServers) {
  const adapted = {};
  for (const [name, server] of Object.entries(rawServers || {})) {
    const copy = { ...server };
    if (copy.command === 'npx') {
      copy.command = 'cmd.exe';
      copy.args = ['/d', '/s', '/c', 'npx', ...(copy.args || [])];
    }
    if (copy.env) {
      const nextEnv = {};
      for (const [key, value] of Object.entries(copy.env)) {
        // Antigravity plugin MCP configs do not expand OS env vars unless declared in `variables`;
        // dropping redundant pass-through entries lets the child process inherit them directly.
        if (value === `\${${key}}` || value === `$${key}`) continue;
        nextEnv[key] = value;
      }
      if (Object.keys(nextEnv).length) copy.env = nextEnv;
      else delete copy.env;
    }
    adapted[name] = copy;
  }
  return adapted;
}

export function buildFiles(root) {
  const catalog = JSON.parse(readText(join(root, '.claude-plugin/marketplace.json')));
  const template = readText(join(root, 'adapters/antigravity/runtime.md'));
  const names = catalog.plugins.map(plugin => plugin.name);
  if (new Set(names).size !== names.length) throw new Error('Duplicate plugin names');
  const output = new Map();
  const generatedCatalog = { version: '1', plugins: [] };

  for (const plugin of catalog.plugins) {
    if (!/^[a-z0-9-]+$/.test(plugin.name) || plugin.source !== `./plugins/${plugin.name}`) {
      throw new Error(`Expected repository-local plugin: ${plugin.name}`);
    }
    const sourceRoot = join(root, 'plugins', plugin.name);
    const manifest = JSON.parse(readText(join(sourceRoot, '.claude-plugin/plugin.json')));
    const packageFiles = new Map([['antigravity-runtime.md', template]]);

    for (const sourceFile of files(sourceRoot)) {
      const path = relative(sourceRoot, sourceFile).split(sep).join('/');
      // Antigravity uses root plugin.json, mcp_config.json, and hooks.json; skip Claude-specific manifests.
      if (path.startsWith('.claude-plugin/') || path === '.mcp.json' || path === 'hooks/hooks.json') continue;
      // Skip Claude JS workflow when Antigravity ships a native Python workflow replacement in adapters/antigravity.
      if (path.startsWith('workflows/') && path.endsWith('.js') &&
        existsSync(join(root, 'adapters/antigravity/plugins', plugin.name, path.replace(/\.js$/, '.py')))) {
        continue;
      }
      const isAgent = /^agents\/[^/]+\.md$/.test(path);
      const isSkill = /^skills\/[^/]+\/SKILL\.md$/.test(path);
      if (path.startsWith('agents/') && !isAgent) throw new Error(`Unexpected agent resource: ${path}`);
      if (isAgent || isSkill) {
        const { content, globRule } = convertDocument(readText(sourceFile), `plugins/${plugin.name}/${path}`, isAgent, names);
        packageFiles.set(path, content);
        if (globRule) packageFiles.set(globRule.path, globRule.content);
      } else {
        const extension = /\.[^.]+$/.exec(path)?.[0];
        let body = textExtensions.has(extension) ? portableText(readText(sourceFile), names) : readFileSync(sourceFile);
        if (plugin.name === 'blender-modeling' && path === 'scripts/bm_mat.py') {
          body = body.replace('LOCAL_FINAL_BAKE_BLOCKED = False', 'LOCAL_FINAL_BAKE_BLOCKED = True');
        }
        packageFiles.set(path, body);
      }
    }

    const overlayRoot = join(root, 'adapters/antigravity/plugins', plugin.name);
    for (const path of files(overlayRoot)) {
      const target = relative(overlayRoot, path).split(sep).join('/');
      packageFiles.set(target, readText(path));
    }

    const mcpPath = join(sourceRoot, '.mcp.json');
    if (existsSync(mcpPath)) {
      const mcpServers = adaptMcpServers(JSON.parse(readText(mcpPath)).mcpServers);
      packageFiles.set('mcp_config.json', json({ mcpServers }));
    }

    const digest = createHash('sha256');
    for (const [path, content] of [...packageFiles].sort(([a], [b]) => a.localeCompare(b, 'en'))) {
      digest.update(path).update('\0').update(content).update('\0');
    }

    const generatedManifest = {
      $schema: 'https://antigravity.google/schemas/v1/plugin.json',
      name: manifest.name,
      version: `${manifest.version}-antigravity.h${digest.digest('hex').slice(0, 12)}`,
      description: manifest.description,
      ...(manifest.author ? { author: manifest.author } : {})
    };
    packageFiles.set('plugin.json', json(generatedManifest));

    for (const [path, content] of packageFiles) output.set(`antigravity/plugins/${plugin.name}/${path}`, content);
    generatedCatalog.plugins.push({ id: plugin.name, displayName: manifest.description, source: `./plugins/${plugin.name}` });
  }

  output.set('antigravity/marketplace.json', json(generatedCatalog));
  return output;
}

export function writeBuild(root, check = false) {
  const output = buildFiles(root);
  const generatedRoot = resolve(root, 'antigravity/plugins');
  const stale = files(generatedRoot).map(path => relative(root, path).split(sep).join('/')).filter(path => !output.has(path));
  const changed = [...output].filter(([path, content]) => !existsSync(join(root, path)) ||
    !readFileSync(join(root, path)).equals(Buffer.from(content))).map(([path]) => path);
  if (check && (changed.length || stale.length)) throw new Error(`Generated files need rebuilding:\n${[...changed, ...stale].join('\n')}`);
  if (!check) {
    for (const path of stale) {
      const target = resolve(root, path);
      if (!target.startsWith(generatedRoot + sep)) throw new Error(`Unsafe generated path: ${path}`);
      rmSync(target);
    }
    for (const path of changed) {
      const target = join(root, path);
      mkdirSync(dirname(target), { recursive: true });
      writeFileSync(target, output.get(path));
    }
  }
  return { files: output.size, changed: changed.length, removed: stale.length };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { console.log(JSON.stringify(writeBuild(repositoryRoot, process.argv.includes('--check')))); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
