# Regression test: the Antigravity package's review-gate hook wrappers work with Antigravity's
# camelCase protojson payloads (conversationId, toolCall.args.CommandLine / Path, Stop decision=continue).
$ErrorActionPreference = 'Continue'
$hooks = Join-Path $PSScriptRoot '..\antigravity\plugins\anton-toolkit\hooks'
$root = Join-Path ([IO.Path]::GetTempPath()) ('anton-agy-hooks-' + [guid]::NewGuid().ToString('N'))
$utf8 = New-Object System.Text.UTF8Encoding($false)
$payload = Join-Path $root 'payload.json'

function Invoke-Hook([string]$Script, [string]$Json) {
    [IO.File]::WriteAllText($payload, $Json, $utf8)
    $ErrorActionPreference = 'Continue'
    $out = (Get-Content $payload -Raw | powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $hooks $Script) 2>&1 | Out-String)
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    return @{ Code = $code; Out = $out.Trim() }
}

try {
    New-Item -ItemType Directory -Force -Path $root | Out-Null
    git -C $root init -q 2>$null
    New-Item -ItemType Directory -Force -Path (Join-Path $root '.claude') | Out-Null
    [IO.File]::WriteAllText((Join-Path $root '.claude\review-gate'), 'opt-in', $utf8)
    [IO.File]::WriteAllText((Join-Path $root 'Sample.kt'), "fun main() { println(1) }`n", $utf8)
    git -C $root add Sample.kt 2>$null

    $cwd = $root.Replace('\', '/')
    $nonCommit = '{"conversationId":"agy-test","cwd":"' + $cwd + '","hookEventName":"PreToolUse","toolCall":{"id":"t0","name":"run_command","args":{"CommandLine":"git status"}}}'
    $commit = '{"conversationId":"agy-test","cwd":"' + $cwd + '","hookEventName":"PreToolUse","toolCall":{"id":"t1","name":"run_command","args":{"CommandLine":"git commit -m test"}}}'
    $edit = '{"conversationId":"agy-test","cwd":"' + $cwd + '","hookEventName":"PostToolUse","toolCall":{"id":"t2","name":"edit_file","args":{"Path":"' + $cwd + '/Sample.kt"}}}'
    $stopNormal = '{"conversationId":"agy-test","cwd":"' + $cwd + '","hookEventName":"Stop","executionNum":1,"terminationReason":"NO_TOOL_CALL","fullyIdle":true}'
    $stopCanceled = '{"conversationId":"agy-test","cwd":"' + $cwd + '","hookEventName":"Stop","executionNum":1,"terminationReason":"USER_CANCELED","fullyIdle":true}'
    $stopBusy = '{"conversationId":"agy-test","cwd":"' + $cwd + '","hookEventName":"Stop","executionNum":1,"terminationReason":"NO_TOOL_CALL","fullyIdle":false}'

    # Non-commit command passes through with {"decision":"allow"} and exit 0
    $pass = Invoke-Hook 'antigravity-review-gate.ps1' $nonCommit
    if ($pass.Code -ne 0 -or ($pass.Out | ConvertFrom-Json).decision -ne 'allow') { throw "non-commit must return decision=allow: $($pass | ConvertTo-Json -Compress)" }

    # Unreviewed git commit is denied with {"decision":"deny","reason":...} and bare agent name
    $denied = Invoke-Hook 'antigravity-review-gate.ps1' $commit
    $deniedJson = $denied.Out | ConvertFrom-Json
    if ($denied.Code -ne 0 -or $deniedJson.decision -ne 'deny' -or -not $deniedJson.reason) { throw "review-gate must deny an unreviewed commit: $($denied | ConvertTo-Json -Compress)" }
    if ($deniedJson.reason -match 'anton-toolkit:code-reviewer' -or $deniedJson.reason -notmatch '\bcode-reviewer\b') { throw "review-gate reason must use bare code-reviewer name: $($deniedJson.reason)" }

    # PostToolUse edit records touched file and returns {} with exit 0
    $ledger = Invoke-Hook 'antigravity-post-edit.ps1' $edit
    if ($ledger.Code -ne 0 -or $ledger.Out -ne '{}') { throw "post-edit must exit 0 with {}: $($ledger | ConvertTo-Json -Compress)" }

    # Stop on normal completion returns {"decision":"continue","reason":...} with bare agent name
    $blocked = Invoke-Hook 'antigravity-stop-gate.ps1' $stopNormal
    $blockedJson = $blocked.Out | ConvertFrom-Json
    if ($blocked.Code -ne 0 -or $blockedJson.decision -ne 'continue' -or -not $blockedJson.reason) { throw "stop-gate must continue on unreviewed touched file: $($blocked | ConvertTo-Json -Compress)" }
    if ($blockedJson.reason -match 'anton-toolkit:code-reviewer' -or $blockedJson.reason -notmatch '\bcode-reviewer\b') { throw "stop-gate reason must use bare code-reviewer name: $($blockedJson.reason)" }

    # Stop continuation loop guard: executionNum=2 still blocks, executionNum=3 with continuationActive=true breaks the loop
    $stopCont2 = '{"conversationId":"agy-test","cwd":"' + $cwd + '","hookEventName":"Stop","executionNum":2,"continuationActive":true,"terminationReason":"NO_TOOL_CALL","fullyIdle":true}'
    $stopCont3 = '{"conversationId":"agy-test","cwd":"' + $cwd + '","hookEventName":"Stop","executionNum":3,"continuationActive":true,"terminationReason":"NO_TOOL_CALL","fullyIdle":true}'
    if ((Invoke-Hook 'antigravity-stop-gate.ps1' $stopCont2).Out | ConvertFrom-Json | ForEach-Object { $_.decision -ne 'continue' }) {
        throw 'stop-gate must still continue on continuationActive executionNum=2'
    }
    if ((Invoke-Hook 'antigravity-stop-gate.ps1' $stopCont3).Out | ConvertFrom-Json | ForEach-Object { $_.decision -ne 'allow' }) {
        throw 'stop-gate must allow stop on continuationActive executionNum=3 to prevent infinite loops'
    }

    # Non-gated repository fast path: post-edit does not create ledger and stop allows immediately
    $ungated = Join-Path $root 'ungated-sub'
    New-Item -ItemType Directory -Force -Path $ungated | Out-Null
    $ungatedRepo = Join-Path ([IO.Path]::GetTempPath()) ('anton-agy-ungated-' + [guid]::NewGuid().ToString('N'))
    try {
        New-Item -ItemType Directory -Force -Path $ungatedRepo | Out-Null
        git -C $ungatedRepo init -q 2>$null
        [IO.File]::WriteAllText((Join-Path $ungatedRepo 'Note.md'), "# note`n", $utf8)
        $uCwd = $ungatedRepo.Replace('\', '/')
        $uEdit = '{"conversationId":"agy-test","cwd":"' + $uCwd + '","hookEventName":"PostToolUse","toolCall":{"id":"t9","name":"edit_file","args":{"Path":"' + $uCwd + '/Note.md"}}}'
        $uRes = Invoke-Hook 'antigravity-post-edit.ps1' $uEdit
        if ($uRes.Code -ne 0 -or $uRes.Out -ne '{}') { throw "ungated post-edit must return {}: $($uRes | ConvertTo-Json -Compress)" }
        if (Test-Path (Join-Path $ungatedRepo '.git\anton-toolkit-touched')) { throw 'ungated post-edit must not create touched ledger' }
    } finally {
        if (Test-Path $ungatedRepo) { Remove-Item $ungatedRepo -Recurse -Force }
    }

    # Stop on USER_CANCELED or fullyIdle=false allows stop
    $canceled = Invoke-Hook 'antigravity-stop-gate.ps1' $stopCanceled
    if ($canceled.Code -ne 0 -or ($canceled.Out | ConvertFrom-Json).decision -ne 'allow') { throw "stop-gate must allow on USER_CANCELED: $($canceled | ConvertTo-Json -Compress)" }
    $busy = Invoke-Hook 'antigravity-stop-gate.ps1' $stopBusy
    if ($busy.Code -ne 0 -or ($busy.Out | ConvertFrom-Json).decision -ne 'allow') { throw "stop-gate must allow when fullyIdle=false: $($busy | ConvertTo-Json -Compress)" }

    # Manual review-mark.ps1 (as run by code-reviewer) records mark
    $markOut = (& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $hooks 'review-mark.ps1') -Path $root 2>&1 | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $markOut -notmatch 'review mark written') { throw "review-mark must write the mark: $markOut" }

    # After mark, commit and stop are both allowed
    $allowedCommit = Invoke-Hook 'antigravity-review-gate.ps1' $commit
    if ($allowedCommit.Code -ne 0 -or ($allowedCommit.Out | ConvertFrom-Json).decision -ne 'allow') { throw "review-gate must allow after mark: $($allowedCommit | ConvertTo-Json -Compress)" }
    $allowedStop = Invoke-Hook 'antigravity-stop-gate.ps1' $stopNormal
    if ($allowedStop.Code -ne 0 -or ($allowedStop.Out | ConvertFrom-Json).decision -ne 'allow') { throw "stop-gate must allow after mark: $($allowedStop | ConvertTo-Json -Compress)" }

    Write-Output 'Antigravity review-gate hooks: deny/continue/mark/allow cycle passed.'
} finally {
    if (Test-Path $root) { Remove-Item $root -Recurse -Force }
}
