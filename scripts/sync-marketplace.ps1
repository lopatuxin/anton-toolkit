param(
    [ValidateSet('All', 'Claude', 'Codex', 'Kimi', 'Qwen', 'Antigravity')][string]$Client = 'All',
    [string]$ClaudeCommand,
    [string]$CodexCommand = 'codex',
    [string]$QwenCommand,
    [string]$RepositoryRoot = (Join-Path $PSScriptRoot '..'),
    [string[]]$KimiHomes = @(),
    [string]$AntigravityHome = (Join-Path $env:USERPROFILE '.gemini\config'),
    [string]$BackupRoot,
    [string[]]$PluginNames = @(),
    [string]$GitCommand = 'git',
    [string]$NpmCommand = 'npm',
    [switch]$InstallDefaults,
    [switch]$SkipRepositoryUpdate,
    [switch]$LocalCodexBuild
)
$ErrorActionPreference = 'Stop'
$marketplaceName = 'anton-toolkit-marketplace'
$repositoryUrl = 'https://github.com/lopatuxin/anton-toolkit.git'
$defaults = @('anton-toolkit', 'blender-modeling', 'lichnost', 'plugin-builder', 'system-designer', 'youtube-toolkit')
$Utf8 = New-Object System.Text.UTF8Encoding($false)

function Invoke-Client([string]$Command, [string[]]$Arguments) {
    $result = & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command $($Arguments -join ' ') failed with exit code $LASTEXITCODE" }
    return $result
}

function Write-Text([string]$Path, [string]$Text) {
    $parent = Split-Path $Path
    if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    [IO.File]::WriteAllText($Path, $Text, $Utf8)
}

function Set-JsonProperty([psobject]$Object, [string]$Name, $Value) {
    if ($Object.PSObject.Properties.Name -contains $Name) { $Object.$Name = $Value }
    else { $Object | Add-Member -NotePropertyName $Name -NotePropertyValue $Value }
}

$script:RepositoryUpdated = $false
function Update-MarketplaceRepository {
    $script:RepositoryRoot = (Resolve-Path -LiteralPath $RepositoryRoot).Path
    if ($script:RepositoryUpdated -or $SkipRepositoryUpdate) { return }
    $pending = (Invoke-Client $GitCommand @('-C', $RepositoryRoot, 'status', '--porcelain') | Out-String).Trim()
    if ($pending) { throw "Marketplace repository has uncommitted changes. Commit or reconcile them before Git synchronization: $RepositoryRoot" }
    Invoke-Client $GitCommand @('-C', $RepositoryRoot, 'pull', '--ff-only', 'origin', 'main') | Write-Output
    $pathBeforeBuild = $env:PATH
    try {
        $npm = $NpmCommand
        if ($NpmCommand -eq 'npm') {
            $programFiles = [Environment]::GetFolderPath([Environment+SpecialFolder]::ProgramFiles)
            if ($programFiles) {
                $nodeHome = Join-Path $programFiles 'nodejs'
                $systemNpm = Join-Path $nodeHome 'npm.cmd'
                if (Test-Path -LiteralPath $systemNpm) {
                    $env:PATH = $nodeHome + [IO.Path]::PathSeparator + $env:PATH
                    $npm = $systemNpm
                }
            }
        }
        Invoke-Client $npm @('run', 'build', '--prefix', $RepositoryRoot) | Write-Output
    } finally {
        $env:PATH = $pathBeforeBuild
    }
    $script:RepositoryUpdated = $true
}

function Find-QwenCommand {
    if ($QwenCommand) { return $QwenCommand }
    $command = Get-Command qwen -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $desktopCli = Join-Path $env:LOCALAPPDATA 'Qwen Code Desktop\runtime\qwen-code\bin\qwen.cmd'
    if (Test-Path -LiteralPath $desktopCli) { return $desktopCli }
    throw 'Qwen Code CLI was not found. Pass -QwenCommand with the path to qwen.cmd.'
}

function Install-KimiPackage([string]$Name, [string]$Source, [string]$KimiHome, [string]$Backup, [psobject]$Installed, [psobject]$Existing) {
    $pluginsRoot = Join-Path $KimiHome 'plugins'
    $managed = Join-Path $pluginsRoot "managed\$Name"
    $staging = Join-Path $pluginsRoot ('.staging\' + $Name + '-' + [guid]::NewGuid().ToString('N'))
    try {
        New-Item -ItemType Directory -Force -Path (Split-Path $staging) | Out-Null
        Copy-Item -LiteralPath $Source -Destination $staging -Recurse
        if (Test-Path -LiteralPath $managed) {
            $backupManaged = Join-Path $Backup "managed\$Name"
            New-Item -ItemType Directory -Force -Path (Split-Path $backupManaged) | Out-Null
            Copy-Item -LiteralPath $managed -Destination $backupManaged -Recurse
            Remove-Item -LiteralPath $managed -Recurse -Force
        }
        New-Item -ItemType Directory -Force -Path (Split-Path $managed) | Out-Null
        Move-Item -LiteralPath $staging -Destination $managed
    } finally {
        if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
    }

    $now = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
    $record = if ($Existing) { $Existing } else {
        $new = [pscustomobject]@{ id = $Name; enabled = $true; installedAt = $now }
        $Installed.plugins += $new
        $new
    }
    Set-JsonProperty $record 'root' $managed
    Set-JsonProperty $record 'source' 'local-path'
    Set-JsonProperty $record 'originalSource' $Source
    Set-JsonProperty $record 'updatedAt' $now
    Write-Text (Join-Path $pluginsRoot 'installed.json') ($Installed | ConvertTo-Json -Depth 20)
    Write-Output "Kimi ${Name}: installed from $Source"
}

function Sync-DirectoryInPlace([string]$SourceDir, [string]$TargetDir) {
    $sourceFull = (Resolve-Path -LiteralPath $SourceDir).Path.TrimEnd('\', '/')
    $targetFull = (Resolve-Path -LiteralPath $TargetDir).Path.TrimEnd('\', '/')
    $expectedFiles = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    $expectedDirs = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)

    foreach ($dir in @(Get-ChildItem -LiteralPath $sourceFull -Directory -Recurse)) {
        $rel = $dir.FullName.Substring($sourceFull.Length + 1)
        $null = $expectedDirs.Add($rel)
        $destDir = Join-Path $targetFull $rel
        if (-not (Test-Path -LiteralPath $destDir)) { New-Item -ItemType Directory -Force -Path $destDir | Out-Null }
    }
    foreach ($file in @(Get-ChildItem -LiteralPath $sourceFull -File -Recurse)) {
        $rel = $file.FullName.Substring($sourceFull.Length + 1)
        $null = $expectedFiles.Add($rel)
        $destFile = Join-Path $targetFull $rel
        $parent = Split-Path $destFile
        if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
        Copy-Item -LiteralPath $file.FullName -Destination $destFile -Force
    }
    foreach ($file in @(Get-ChildItem -LiteralPath $targetFull -File -Recurse)) {
        $rel = $file.FullName.Substring($targetFull.Length + 1)
        if (-not $expectedFiles.Contains($rel)) {
            try { Remove-Item -LiteralPath $file.FullName -Force -ErrorAction Stop } catch { }
        }
    }
    $targetDirs = @(Get-ChildItem -LiteralPath $targetFull -Directory -Recurse | Sort-Object { $_.FullName.Length } -Descending)
    foreach ($dir in $targetDirs) {
        $rel = $dir.FullName.Substring($targetFull.Length + 1)
        if (-not $expectedDirs.Contains($rel)) {
            try { Remove-Item -LiteralPath $dir.FullName -Recurse -Force -ErrorAction Stop } catch { }
        }
    }
}

function Move-ItemWithRetry([string]$SourcePath, [string]$DestinationPath, [int]$Attempts = 4, [int]$DelayMs = 250) {
    for ($i = 1; $i -le $Attempts; $i++) {
        try {
            Move-Item -LiteralPath $SourcePath -Destination $DestinationPath -ErrorAction Stop
            return $true
        } catch [System.IO.IOException], [System.UnauthorizedAccessException] {
            if ($i -eq $Attempts) { return $false }
            Start-Sleep -Milliseconds $DelayMs
        }
    }
    return $false
}

function Install-AntigravityPackage([string]$Name, [string]$Source, [string]$TargetHome, [string]$Backup, [string]$StagingBase = $TargetHome) {
    $pluginsRoot = Join-Path $TargetHome 'plugins'
    $dest = Join-Path $pluginsRoot $Name
    $stagingRoot = Join-Path $StagingBase '.staging'
    $staging = Join-Path $stagingRoot ($Name + '-' + [guid]::NewGuid().ToString('N'))
    $old = Join-Path $stagingRoot ('old-' + $Name + '-' + [guid]::NewGuid().ToString('N'))
    $updatedInPlace = $false
    try {
        New-Item -ItemType Directory -Force -Path $pluginsRoot, $stagingRoot | Out-Null
        Copy-Item -LiteralPath $Source -Destination $staging -Recurse
        if (Test-Path -LiteralPath $dest) {
            $backupDest = Join-Path $Backup "plugins\$Name"
            New-Item -ItemType Directory -Force -Path (Split-Path $backupDest) | Out-Null
            Copy-Item -LiteralPath $dest -Destination $backupDest -Recurse
            if (Move-ItemWithRetry $dest $old) {
                if (-not (Move-ItemWithRetry $staging $dest)) {
                    $null = Move-ItemWithRetry $old $dest
                    if (Test-Path -LiteralPath $dest) {
                        Sync-DirectoryInPlace $Source $dest
                        $updatedInPlace = $true
                    } else {
                        New-Item -ItemType Directory -Force -Path $dest | Out-Null
                        Sync-DirectoryInPlace $Source $dest
                        $updatedInPlace = $true
                    }
                }
            } else {
                Sync-DirectoryInPlace $Source $dest
                $updatedInPlace = $true
            }
        } else {
            if (-not (Move-ItemWithRetry $staging $dest)) {
                New-Item -ItemType Directory -Force -Path $dest | Out-Null
                Sync-DirectoryInPlace $Source $dest
                $updatedInPlace = $true
            }
        }
    } finally {
        if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue }
        if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force -ErrorAction SilentlyContinue }
        if ((Test-Path -LiteralPath $stagingRoot) -and @(Get-ChildItem -LiteralPath $stagingRoot -Force -ErrorAction SilentlyContinue).Count -eq 0) {
            Remove-Item -LiteralPath $stagingRoot -Force -ErrorAction SilentlyContinue
        }
    }
    if ($updatedInPlace) {
        Write-Output "Antigravity ${Name}: updated in place from $Source (folder was locked by a running process)"
    } else {
        Write-Output "Antigravity ${Name}: installed from $Source"
    }
}

function Find-ClaudeCommand {
    if ($ClaudeCommand) { return $ClaudeCommand }
    $command = Get-Command claude -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $desktopRoot = Join-Path $env:LOCALAPPDATA 'Claude-Data'
    $candidates = @(Get-ChildItem -LiteralPath $desktopRoot -Filter 'claude.exe' -File -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match '[\\/]claude-code[\\/]' } | Sort-Object LastWriteTime -Descending)
    if ($candidates.Count) { return $candidates[0].FullName }
    throw 'Claude Code executable was not found. Pass -ClaudeCommand with its path, or use -Client Codex.'
}

if ($LocalCodexBuild -and $Client -ne 'Codex') { throw 'LocalCodexBuild requires -Client Codex.' }
if ($Client -in @('All', 'Codex')) {
    if ($CodexCommand -eq 'codex' -and -not (Get-Command codex -ErrorAction SilentlyContinue)) {
        $bundledCodexRoot = Join-Path $env:LOCALAPPDATA 'OpenAI\Codex\bin'
        $bundledCodex = Get-ChildItem -LiteralPath $bundledCodexRoot -Filter 'codex.exe' -File -Recurse -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $bundledCodex) { throw 'Codex CLI was not found. Pass -CodexCommand with the full path to codex.exe.' }
        $CodexCommand = $bundledCodex.FullName
    }
    $installOptions = @()
    $listOptions = @('plugin', 'list', '--json')
    if ($LocalCodexBuild) {
        # Override the source for this installation only. Keep the user's Git marketplace registration.
        $root = (Resolve-Path -LiteralPath $RepositoryRoot).Path
        if ($root.Contains("'")) { throw "The local Codex marketplace path contains an apostrophe: $root" }
        $installOptions = @('-c', "marketplaces.$marketplaceName={source_type='local',source='$root'}")
        $listOptions += @('--marketplace', $marketplaceName)
    } else {
        Invoke-Client $CodexCommand @('plugin', 'marketplace', 'add', $repositoryUrl, '--ref', 'main', '--json') | Write-Output
    }
    $before = (Invoke-Client $CodexCommand $listOptions | ConvertFrom-Json).installed |
        Where-Object { $_.marketplaceName -eq $marketplaceName }
    if (-not $LocalCodexBuild) {
        $upgrade = Invoke-Client $CodexCommand @('plugin', 'marketplace', 'upgrade', $marketplaceName, '--json') | ConvertFrom-Json
        if (@($upgrade.errors | Where-Object { $_ }).Count -gt 0) { throw ($upgrade.errors | ConvertTo-Json -Depth 6) }
    }
    $selected = @($before | Where-Object { $_.enabled } | ForEach-Object { $_.name })
    if ($InstallDefaults) { $selected += $defaults }
    foreach ($name in @($selected | Sort-Object -Unique)) {
        if (@($before | Where-Object { $_.name -eq $name -and -not $_.enabled }).Count) { continue }
        Invoke-Client $CodexCommand ($installOptions + @('plugin', 'add', "$name@$marketplaceName", '--json')) | Write-Output
    }
    $after = (Invoke-Client $CodexCommand $listOptions | ConvertFrom-Json).installed
    foreach ($plugin in $before) {
        $updated = $after | Where-Object { $_.pluginId -eq $plugin.pluginId }
        if (-not $updated -or $updated.enabled -ne $plugin.enabled) { throw "Plugin selection changed unexpectedly: $($plugin.pluginId)" }
    }
}

if ($Client -in @('All', 'Kimi')) {
    if (-not $KimiHomes -or $KimiHomes.Count -eq 0) {
        $KimiHomes = @(
            (Join-Path $env:APPDATA 'kimi-desktop\daimon-share\daimon\runtime\kimi-code\home'),
            (Join-Path $env:USERPROFILE '.kimi-code')
        ) | Where-Object { Test-Path -LiteralPath $_ }
    }
    if (-not $KimiHomes -or $KimiHomes.Count -eq 0) {
        if ($Client -eq 'Kimi') { throw 'No Kimi home found. Start Kimi Code once or pass -KimiHomes.' }
        Write-Output 'Kimi Code is not installed; skipped Kimi synchronization.'
    } else {
        Update-MarketplaceRepository
        $catalog = Get-Content -LiteralPath (Join-Path $RepositoryRoot '.claude-plugin\marketplace.json') -Raw | ConvertFrom-Json
        $catalogNames = @($catalog.plugins | ForEach-Object { $_.name })
        foreach ($kimiHome in @($KimiHomes | Sort-Object -Unique)) {
            $kimiHome = (Resolve-Path -LiteralPath $kimiHome).Path
            $installedPath = Join-Path $kimiHome 'plugins\installed.json'
            $installed = if (Test-Path -LiteralPath $installedPath) {
                Get-Content -LiteralPath $installedPath -Raw | ConvertFrom-Json
            } else { [pscustomobject]@{ version = 1; plugins = @() } }
            $before = @($installed.plugins | Where-Object { $catalogNames -contains $_.id })
            $selected = @($before | ForEach-Object { $_.id })
            if ($InstallDefaults) { $selected += $defaults }
            $backup = Join-Path $kimiHome ('backups\marketplace-sync-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
            if (Test-Path -LiteralPath $installedPath) {
                New-Item -ItemType Directory -Force -Path $backup | Out-Null
                Copy-Item -LiteralPath $installedPath -Destination (Join-Path $backup 'installed.json')
            }
            foreach ($name in @($selected | Sort-Object -Unique)) {
                $source = Join-Path $RepositoryRoot "kimi\plugins\$name"
                if (-not (Test-Path -LiteralPath (Join-Path $source 'kimi.plugin.json'))) { throw "Kimi package is missing: $source" }
                $existing = @($before | Where-Object { $_.id -eq $name }) | Select-Object -First 1
                Install-KimiPackage $name $source $kimiHome $backup $installed $existing
            }
            $after = Get-Content -LiteralPath $installedPath -Raw | ConvertFrom-Json
            foreach ($plugin in $before) {
                $updated = @($after.plugins | Where-Object { $_.id -eq $plugin.id }) | Select-Object -First 1
                if (-not $updated -or $updated.enabled -ne $plugin.enabled) { throw "Kimi plugin selection changed unexpectedly: $($plugin.id)" }
            }
            Write-Output "Kimi marketplace synchronized in $kimiHome. Backups: $backup"
        }
    }
}

if ($Client -in @('All', 'Qwen')) {
    $qwenExecutable = $null
    try { $qwenExecutable = Find-QwenCommand } catch {
        if ($Client -eq 'Qwen') { throw }
        Write-Output 'Qwen Code CLI was not found; skipped Qwen synchronization.'
    }
    if ($qwenExecutable) {
        Update-MarketplaceRepository
        $catalog = Get-Content -LiteralPath (Join-Path $RepositoryRoot '.claude-plugin\marketplace.json') -Raw | ConvertFrom-Json
        $catalogNames = @($catalog.plugins | ForEach-Object { $_.name })
        $qwenExtensionsRoot = Join-Path $env:USERPROFILE '.qwen\extensions'
        $linked = @()
        if (Test-Path -LiteralPath $qwenExtensionsRoot) {
            $linked = @(Get-ChildItem -LiteralPath $qwenExtensionsRoot -Directory | Where-Object { $catalogNames -contains $_.Name } | ForEach-Object { $_.Name })
        }
        $selected = @($linked)
        if ($InstallDefaults) { $selected += $defaults }
        foreach ($name in @($selected | Sort-Object -Unique)) {
            $source = Join-Path $RepositoryRoot "qwen\plugins\$name"
            if (-not (Test-Path -LiteralPath (Join-Path $source 'qwen-extension.json'))) { throw "Qwen package is missing: $source" }
            if ($linked -contains $name) {
                Write-Output "Qwen ${name}: already linked; rebuilt files apply live"
                continue
            }
            # The generated manifests carry no `settings` prompts, so a single consent answer suffices.
            $linkOutput = ('y' | & $qwenExecutable extensions link $source 2>&1 | Out-String)
            if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $qwenExtensionsRoot $name))) {
                throw "Qwen extensions link failed for ${name}: $linkOutput"
            }
            Write-Output "Qwen ${name}: linked from $source"
        }
        Write-Output 'Qwen extensions synchronized. Enable/disable choices in extension-enablement.json are kept. Restart Qwen Code to load them.'
    }
}

if ($Client -in @('All', 'Antigravity')) {
    if (-not (Test-Path -LiteralPath $AntigravityHome)) {
        if ($Client -eq 'Antigravity') { New-Item -ItemType Directory -Force -Path $AntigravityHome | Out-Null }
        else { Write-Output 'Antigravity config home was not found; skipped Antigravity synchronization.' }
    }
    if (Test-Path -LiteralPath $AntigravityHome) {
        Update-MarketplaceRepository
        $resolvedAgyHome = (Resolve-Path -LiteralPath $AntigravityHome).Path
        $catalog = Get-Content -LiteralPath (Join-Path $RepositoryRoot '.claude-plugin\marketplace.json') -Raw | ConvertFrom-Json
        $catalogNames = @($catalog.plugins | ForEach-Object { $_.name })
        $pluginsRoot = Join-Path $resolvedAgyHome 'plugins'
        $installed = @()
        if (Test-Path -LiteralPath $pluginsRoot) {
            $installed = @(Get-ChildItem -LiteralPath $pluginsRoot -Directory | Where-Object { $catalogNames -contains $_.Name } | ForEach-Object { $_.Name })
        }
        $selected = if ($PluginNames -and $PluginNames.Count -gt 0) {
            @($PluginNames | Where-Object { $catalogNames -contains $_ })
        } else {
            $items = @($installed)
            if ($InstallDefaults) { $items += $defaults }
            $items
        }
        $effectiveBackupRoot = if ($BackupRoot) {
            if (-not (Test-Path -LiteralPath $BackupRoot)) { New-Item -ItemType Directory -Force -Path $BackupRoot | Out-Null }
            (Resolve-Path -LiteralPath $BackupRoot).Path
        } else { $resolvedAgyHome }
        $backup = Join-Path $effectiveBackupRoot ('backups\marketplace-sync-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
        foreach ($name in @($selected | Sort-Object -Unique)) {
            $source = Join-Path $RepositoryRoot "antigravity\plugins\$name"
            if (-not (Test-Path -LiteralPath (Join-Path $source 'plugin.json'))) { throw "Antigravity package is missing: $source" }
            Install-AntigravityPackage $name $source $resolvedAgyHome $backup $effectiveBackupRoot
        }
        Write-Output "Antigravity marketplace synchronized in $resolvedAgyHome. Enable/disable choices in config.json are kept."
    }
}

if ($Client -in @('All', 'Claude')) {
    $claudeExecutable = Find-ClaudeCommand
    $installed = Invoke-Client $claudeExecutable @('plugin', 'list', '--json') | ConvertFrom-Json
    $before = @($installed | Where-Object { $_.id -like "*@$marketplaceName" })
    $markets = Invoke-Client $claudeExecutable @('plugin', 'marketplace', 'list', '--json') | ConvertFrom-Json
    $current = $markets | Where-Object { $_.name -eq $marketplaceName }
    if (-not $current) {
        Invoke-Client $claudeExecutable @('plugin', 'marketplace', 'add', $repositoryUrl, '--json') | Write-Output
    } elseif ($current.url -ne $repositoryUrl) {
        throw "Claude marketplace has another source: $($current.url). Reconcile it explicitly before updating."
    }
    Invoke-Client $claudeExecutable @('plugin', 'marketplace', 'update', $marketplaceName, '--json') | Write-Output
    foreach ($plugin in $before) {
        Invoke-Client $claudeExecutable @('plugin', 'update', $plugin.id, '--scope', $plugin.scope, '--json') | Write-Output
    }
    if ($InstallDefaults) {
        foreach ($name in $defaults) {
            if ($before.id -contains "$name@$marketplaceName") { continue }
            Invoke-Client $claudeExecutable @('plugin', 'install', "$name@$marketplaceName", '--scope', 'user') | Write-Output
        }
    }
    $after = Invoke-Client $claudeExecutable @('plugin', 'list', '--json') | ConvertFrom-Json
    foreach ($plugin in $before) {
        $updated = $after | Where-Object { $_.id -eq $plugin.id -and $_.scope -eq $plugin.scope }
        if (-not $updated -or $updated.enabled -ne $plugin.enabled) { throw "Plugin selection changed unexpectedly: $($plugin.id)" }
    }
}
if ($LocalCodexBuild) { Write-Output 'Local Codex build installed. Open a new chat to load it.'; return }
Write-Output 'Marketplace synchronized from Git. Open new Claude and Codex chats; in Kimi open a new chat or run /plugins reload; restart Qwen Code for linked extensions; Antigravity picks up updated plugins on the next turn.'
