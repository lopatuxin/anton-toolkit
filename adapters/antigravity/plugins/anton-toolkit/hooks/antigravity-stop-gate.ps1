# antigravity-stop-gate.ps1 — Antigravity Stop wrapper for stop-gate.ps1.
# Blocks normal turn completion with {"decision":"continue","reason":...} while edited code files are unreviewed.
# Fast-exits without spawning a child PowerShell outside review-gate repos, and caps continuation loops.

$response = @{ decision = 'allow' }
try {
  . (Join-Path $PSScriptRoot 'antigravity-hook-lib.ps1')
  $hookEvent = Read-HookInput
  if ($hookEvent) {
    $termReason = [string](Get-Prop $hookEvent 'terminationReason')
    $fullyIdle = Get-Prop $hookEvent 'fullyIdle'
    $continuationActive = (Get-Prop $hookEvent 'continuationActive') -eq $true
    $execNumRaw = Get-Prop $hookEvent 'executionNum'
    $execNum = if ($null -ne $execNumRaw) { [int]$execNumRaw } else { 1 }
    $skipReasons = @(
      'USER_CANCELED', 'ERROR', 'MAX_INVOCATIONS', 'MAX_FORCED_INVOCATIONS',
      'MAX_TOKEN_BUDGET_EXCEEDED', 'TERMINAL_STEP_TYPE', 'TERMINAL_CUSTOM_HOOK',
      'INJECTED_RESPONSE', 'error', 'max_steps_exceeded'
    )
    $loopCapped = $continuationActive -and ($execNum -ge 3)
    $shouldCheck = ($skipReasons -notcontains $termReason) -and ($fullyIdle -ne $false) -and (-not $loopCapped)
    if ($shouldCheck) {
      $sessionId = Get-AntigravitySessionId $hookEvent
      if ($sessionId) {
        $cwd = Get-AntigravityCwd -HookEvent $hookEvent -ToolArgs $null
        if (Find-GateRoot $cwd) {
          $payload = @{
            session_id      = $sessionId
            cwd             = $cwd
            hook_event_name = 'Stop'
          }
          $run = Invoke-SharedHookScript -ScriptName 'stop-gate.ps1' -Payload $payload -TimeoutMs 15000
          if ($run.ExitCode -eq 2) {
            $reason = ''
            if ($run.StdOut) {
              try {
                $parsed = $run.StdOut | ConvertFrom-Json
                $reason = [string](Get-Prop $parsed 'reason')
              } catch { }
            }
            if (-not $reason) { $reason = $run.StdErr.Trim() }
            if (-not $reason) { $reason = 'Review gate: review the edited code files before finishing.' }
            $reason = ($reason -replace 'anton-toolkit:code-reviewer', 'code-reviewer') +
              ' If a code-reviewer subagent is already running, wait for its result instead of launching a second one.'
            $response = @{ decision = 'continue'; reason = $reason }
          }
        }
      }
    }
  }
} catch {
  $response = @{ decision = 'allow' }
}
Write-HookJson $response
exit 0
