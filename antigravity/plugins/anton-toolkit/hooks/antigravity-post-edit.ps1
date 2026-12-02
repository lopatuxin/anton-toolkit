# antigravity-post-edit.ps1 — Antigravity PostToolUse hook for touched-files ledger and Go formatting.
# Runs directly in-process (no nested powershell.exe) and exits immediately outside review-gate repos for non-Go files.

function Write-TouchedLedgerDirect {
  param([string]$File, [string]$SessionId)
  if (-not $SessionId) { return }
  if (-not (Test-GitAvailable)) { return }
  $dir = [System.IO.Path]::GetDirectoryName($File)
  if (-not $dir -or -not (Test-Path -LiteralPath $dir -PathType Container)) { return }
  $output = Invoke-Git -WorkDir $dir -GitArgs @('rev-parse', '--show-toplevel', '--git-dir', '--show-prefix')
  if ($script:GitExitCode -ne 0) { return }
  $lines = @($output -split "`r?`n")
  if ($lines.Count -lt 2) { return }
  $gitDir = $lines[1].Trim()
  if (-not $gitDir) { return }
  if (-not [System.IO.Path]::IsPathRooted($gitDir)) {
    $gitDir = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine($dir, $gitDir))
  }
  $prefix = ''
  if ($lines.Count -ge 3) { $prefix = $lines[2].Trim() }
  $rel = ($prefix + [System.IO.Path]::GetFileName($File)).Replace('\', '/')
  $null = Add-TouchedEntry -GitDir $gitDir -SessionId $SessionId -RelPath $rel
}

function Invoke-GofmtDirect {
  param([string]$File)
  if (-not [System.IO.File]::Exists($File)) { return }
  $gofmt = Get-Command gofmt -CommandType Application -ErrorAction SilentlyContinue
  if (-not $gofmt) { return }
  $gofmtPath = @($gofmt)[0].Source
  $workDir = [System.IO.Path]::GetDirectoryName($File)
  $listing = Invoke-Process -FilePath $gofmtPath -Arguments @('-l', $File) -WorkDir $workDir
  if ($listing.ExitCode -ne 0 -or -not $listing.StdOut.Trim()) { return }
  $null = Invoke-Process -FilePath $gofmtPath -Arguments @('-w', $File) -WorkDir $workDir
}

try {
  . (Join-Path $PSScriptRoot 'antigravity-hook-lib.ps1')
  $hookEvent = Read-HookInput
  if ($hookEvent) {
    $toolCall = Get-Prop $hookEvent 'toolCall'
    $args = Get-Prop $toolCall 'args'
    $file = $null
    foreach ($key in @('Path', 'TargetFile', 'file_path', 'path')) {
      $candidate = [string](Get-Prop $args $key)
      if ($candidate) { $file = $candidate; break }
    }
    if (-not $file) {
      $file = [string](Get-Prop (Get-Prop $hookEvent 'tool_input') 'file_path')
    }
    if ($file) {
      $cwd = Get-AntigravityCwd -HookEvent $hookEvent -ToolArgs $args
      $resolved = ConvertTo-WindowsPath $file
      if (-not [System.IO.Path]::IsPathRooted($resolved)) {
        $resolved = [System.IO.Path]::Combine($cwd, $resolved)
      }
      $fullPath = [System.IO.Path]::GetFullPath($resolved)
      $isGo = $fullPath.ToLowerInvariant().EndsWith('.go')
      $parentDir = [System.IO.Path]::GetDirectoryName($fullPath)
      $gateRoot = if ($parentDir) { Find-GateRoot $parentDir } else { $null }
      if ($gateRoot) {
        Write-TouchedLedgerDirect -File $fullPath -SessionId (Get-AntigravitySessionId $hookEvent)
      }
      if ($isGo) {
        Invoke-GofmtDirect -File $fullPath
      }
    }
  }
} catch { }
Write-HookJson @{}
exit 0
