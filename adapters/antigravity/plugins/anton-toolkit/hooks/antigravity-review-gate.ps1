# antigravity-review-gate.ps1 — Antigravity PreToolUse wrapper for review-gate.ps1.
# Blocks unreviewed `git commit` via {"decision":"deny","reason":...}; passes everything else with {"decision":"allow"}.

$response = @{ decision = 'allow' }
try {
  . (Join-Path $PSScriptRoot 'antigravity-hook-lib.ps1')
  $hookEvent = Read-HookInput
  if ($hookEvent) {
    $toolCall = Get-Prop $hookEvent 'toolCall'
    $args = Get-Prop $toolCall 'args'
    $command = $null
    foreach ($key in @('CommandLine', 'command', 'cmd')) {
      $candidate = [string](Get-Prop $args $key)
      if ($candidate) { $command = $candidate; break }
    }
    if (-not $command) {
      $command = [string](Get-Prop (Get-Prop $hookEvent 'tool_input') 'command')
    }
    if ($command -and ($command -match '\bgit\b[^|;&]*\bcommit\b')) {
      $cwd = Get-AntigravityCwd -HookEvent $hookEvent -ToolArgs $args
      $payload = @{
        session_id      = Get-AntigravitySessionId $hookEvent
        cwd             = $cwd
        hook_event_name = 'PreToolUse'
        tool_input      = @{ command = $command }
      }
      $run = Invoke-SharedHookScript -ScriptName 'review-gate.ps1' -Payload $payload -TimeoutMs 15000
      if ($run.ExitCode -eq 2) {
        $reason = ''
        if ($run.StdOut) {
          try {
            $parsed = $run.StdOut | ConvertFrom-Json
            $reason = [string](Get-Prop (Get-Prop $parsed 'hookSpecificOutput') 'permissionDecisionReason')
          } catch { }
        }
        if (-not $reason) { $reason = $run.StdErr.Trim() }
        if (-not $reason) { $reason = 'Review gate: code changes must be reviewed before committing.' }
        $reason = $reason -replace 'anton-toolkit:code-reviewer', 'code-reviewer'
        $response = @{ decision = 'deny'; reason = $reason }
      }
    }
  }
} catch {
  $response = @{ decision = 'allow' }
}
Write-HookJson $response
exit 0
