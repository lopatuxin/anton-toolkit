# antigravity-hook-lib.ps1 — shared helpers for Antigravity hook wrappers (dot-sourced).
# Translates Antigravity camelCase protojson payloads to the shared anton-toolkit hook scripts
# and returns Antigravity's stdout JSON contract with exit 0.

. (Join-Path $PSScriptRoot 'common.ps1')

function Get-AntigravitySessionId {
  param($HookEvent)
  $id = [string](Get-Prop $HookEvent 'conversationId')
  if (-not $id) { $id = [string](Get-Prop $HookEvent 'session_id') }
  return $id
}

function Get-AntigravityCwd {
  param($HookEvent, $ToolArgs)
  $cwd = $null
  if ($ToolArgs) {
    $cwd = [string](Get-Prop $ToolArgs 'Cwd')
    if (-not $cwd) { $cwd = [string](Get-Prop $ToolArgs 'cwd') }
    if (-not $cwd) { $cwd = [string](Get-Prop $ToolArgs 'workdir') }
  }
  if (-not $cwd) { $cwd = [string](Get-Prop $HookEvent 'cwd') }
  if (-not $cwd) {
    $workspaces = Get-Prop $HookEvent 'workspacePaths'
    if ($workspaces) {
      $first = @($workspaces | Select-Object -First 1)
      if ($first.Count -gt 0) { $cwd = [string]$first[0] }
    }
  }
  if (-not $cwd) { $cwd = (Get-Location).ProviderPath }
  return (ConvertTo-WindowsPath $cwd)
}

function Invoke-SharedHookScript {
  param([string]$ScriptName, [hashtable]$Payload, [int]$TimeoutMs = 20000)
  $scriptPath = Join-Path $PSScriptRoot $ScriptName
  $jsonInput = ($Payload | ConvertTo-Json -Compress -Depth 8)
  $result = @{ ExitCode = -1; StdOut = ''; StdErr = '' }
  $process = $null
  try {
    $psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    if (-not [System.IO.File]::Exists($psExe)) { $psExe = 'powershell.exe' }
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $psExe
    $info.Arguments = ConvertTo-ArgumentString @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $scriptPath)
    $info.WorkingDirectory = $PSScriptRoot
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = $script:Utf8NoBom
    $info.StandardErrorEncoding = $script:Utf8NoBom
    $process = [System.Diagnostics.Process]::Start($info)
    $bytes = $script:Utf8NoBom.GetBytes($jsonInput)
    $process.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $process.StandardInput.BaseStream.Flush()
    $process.StandardInput.Close()
    $outTask = $process.StandardOutput.ReadToEndAsync()
    $errTask = $process.StandardError.ReadToEndAsync()
    if (-not $process.WaitForExit($TimeoutMs)) {
      try { $process.Kill() } catch { }
      return $result
    }
    $tasks = [System.Threading.Tasks.Task[]]@($outTask, $errTask)
    if (-not [System.Threading.Tasks.Task]::WaitAll($tasks, 5000)) { return $result }
    $result.ExitCode = $process.ExitCode
    $result.StdOut = [string]$outTask.Result
    $result.StdErr = [string]$errTask.Result
  } catch {
    $result.ExitCode = -1
  } finally {
    if ($process) { try { $process.Dispose() } catch { } }
  }
  return $result
}

function Write-HookJson {
  param([hashtable]$Object)
  try {
    [Console]::Out.Write(($Object | ConvertTo-Json -Compress -Depth 6))
  } catch { }
}
