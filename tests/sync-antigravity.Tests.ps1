# Regression test: sync-marketplace.ps1 -Client Antigravity installs default plugins into
# <AntigravityHome>\plugins, preserves unrelated third-party plugins and config.json, and backs up updates.
$ErrorActionPreference = 'Stop'
$syncScript = Join-Path $PSScriptRoot '..\scripts\sync-marketplace.ps1'
$homeDir = Join-Path ([IO.Path]::GetTempPath()) ('anton-agy-sync-' + [guid]::NewGuid().ToString('N'))
$utf8 = New-Object System.Text.UTF8Encoding($false)

try {
    $pluginsDir = Join-Path $homeDir 'plugins'
    $thirdParty = Join-Path $pluginsDir 'custom-other'
    New-Item -ItemType Directory -Force -Path $thirdParty | Out-Null
    [IO.File]::WriteAllText((Join-Path $thirdParty 'plugin.json'), '{"name":"custom-other"}', $utf8)
    $configPath = Join-Path $homeDir 'config.json'
    $configContent = '{"plugins":{"anton-toolkit":{"enabled":true}}}'
    [IO.File]::WriteAllText($configPath, $configContent, $utf8)

    & $syncScript -Client Antigravity -AntigravityHome $homeDir -InstallDefaults -SkipRepositoryUpdate | Out-Null

    foreach ($name in @('anton-toolkit', 'blender-modeling', 'lichnost', 'plugin-builder', 'system-designer', 'youtube-toolkit')) {
        if (-not (Test-Path -LiteralPath (Join-Path $pluginsDir "$name\plugin.json"))) {
            throw "Expected default Antigravity plugin to be installed: $name"
        }
    }
    if (Test-Path -LiteralPath (Join-Path $pluginsDir 'vibe-coding-course')) {
        throw 'Non-default plugin vibe-coding-course should not be installed automatically'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $thirdParty 'plugin.json'))) {
        throw 'Third-party plugin was removed unexpectedly'
    }
    if ([IO.File]::ReadAllText($configPath) -ne $configContent) {
        throw 'config.json must never be modified by sync-marketplace.ps1'
    }

    # Re-run without -InstallDefaults: updates installed catalog plugins and creates a backup
    & $syncScript -Client Antigravity -AntigravityHome $homeDir -SkipRepositoryUpdate | Out-Null
    $backups = @(Get-ChildItem -LiteralPath (Join-Path $homeDir 'backups') -Directory -ErrorAction SilentlyContinue)
    if ($backups.Count -lt 1) { throw 'Expected backup directory on plugin update' }
    if (-not (Test-Path -LiteralPath (Join-Path $backups[0].FullName 'plugins\anton-toolkit\plugin.json'))) {
        throw 'Expected anton-toolkit backup on re-sync'
    }

    # Regression: a running process (such as an MCP server) holding a plugin directory as its CWD locks it on Windows.
    # Re-sync must update in place without deleting plugin.json and remove unlocked stale files.
    $lockedPlugin = Join-Path $pluginsDir 'youtube-toolkit'
    $staleFile = Join-Path $lockedPlugin 'obsolete-stale-file.txt'
    [IO.File]::WriteAllText($staleFile, 'stale', $utf8)
    $windowsLock = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
    $lockProc = $null
    if ($windowsLock) {
        $lockProc = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-Command', 'Start-Sleep -Seconds 30') -WorkingDirectory $lockedPlugin -WindowStyle Hidden -PassThru
    }
    try {
        if ($windowsLock) { Start-Sleep -Milliseconds 300 }
        $lockedOut = (& $syncScript -Client Antigravity -AntigravityHome $homeDir -SkipRepositoryUpdate | Out-String)
        if (-not (Test-Path -LiteralPath (Join-Path $lockedPlugin 'plugin.json'))) {
            throw 'Locked plugin lost plugin.json during re-sync'
        }
        if (Test-Path -LiteralPath $staleFile) {
            throw 'Stale file inside locked plugin should have been removed during in-place sync'
        }
        if ($windowsLock -and $lockedOut -notmatch 'youtube-toolkit: updated in place') {
            throw "Expected in-place update message for locked plugin, got: $lockedOut"
        }
    } finally {
        if ($lockProc -and -not $lockProc.HasExited) { Stop-Process -Id $lockProc.Id -Force -ErrorAction SilentlyContinue }
        if ($windowsLock) { Start-Sleep -Milliseconds 200 }
    }

    # Project-scoped sync: -PluginNames + -BackupRoot installs only requested plugins into <project>\.agents\plugins
    # and keeps backups outside the project folder.
    $projectAgents = Join-Path $homeDir 'sample-project\.agents'
    & $syncScript -Client Antigravity -AntigravityHome $projectAgents -BackupRoot $homeDir -PluginNames @('lichnost', 'system-designer') -SkipRepositoryUpdate | Out-Null
    foreach ($name in @('lichnost', 'system-designer')) {
        if (-not (Test-Path -LiteralPath (Join-Path $projectAgents "plugins\$name\plugin.json"))) {
            throw "Expected project-scoped plugin to be installed: $name"
        }
    }
    if (Test-Path -LiteralPath (Join-Path $projectAgents 'plugins\anton-toolkit')) {
        throw 'Unrequested plugin should not be installed when -PluginNames is passed'
    }
    if (Test-Path -LiteralPath (Join-Path $projectAgents 'backups')) {
        throw 'Project .agents folder must not receive backups when -BackupRoot is set'
    }
    Write-Output 'Antigravity marketplace synchronization checks passed.'
} finally {
    if (Test-Path $homeDir) { Remove-Item $homeDir -Recurse -Force }
}
