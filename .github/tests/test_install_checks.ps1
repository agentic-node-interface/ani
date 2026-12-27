# Automated checks for install.ps1: friendly stop, nothing changed, on the wrong system or too-small hardware.
# Runs with PowerShell 7 (pwsh) on Linux, macOS or Windows. No Podman, network or elevation needed.
#   pwsh .github/tests/test_install_checks.ps1
$ErrorActionPreference = "Continue"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$installer = Join-Path $root "ANI_Windows/support/install.ps1"
$pass = 0; $fail = 0
$vars = "ANI_TEST_OS","ANI_TEST_ARCH","ANI_TEST_EDITION","ANI_TEST_MEM_GB","ANI_TEST_DISK_GB","ANI_PREFLIGHT_ONLY","ANI_CONFIRM_ADULT","ANI_ASK_ADULT"

function Run-Case($name, $envs, $expRc, $expText, $extra = @()) {
  foreach ($v in $vars) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
  foreach ($k in $envs.Keys) { Set-Item "Env:$k" $envs[$k] }
  $out = & pwsh -NoProfile -File $installer @extra *>&1 | Out-String
  $rc = $LASTEXITCODE
  $ok = ($rc -eq $expRc) -and ($out -match [regex]::Escape($expText))
  if ($expRc -eq 3) { $ok = $ok -and ($out -match "Nothing was changed") }
  if ($ok) { $script:pass++; "ok   $name" } else { $script:fail++; "FAIL $name (exit $rc)"; $out }
}
$win = @{ ANI_TEST_OS = "Windows"; ANI_TEST_ARCH = "AMD64"; ANI_TEST_EDITION = "Microsoft Windows 11 Pro"; ANI_TEST_MEM_GB = "16"; ANI_TEST_DISK_GB = "100" }

# $env:OS, not $IsWindows: Windows PowerShell 5.1 has no $IsWindows, and on a real Windows PC this case would run the
# real installer (2026-12-27: it switched Hyper-V on, on sandcrawler, once the 18+ question no longer stopped it first).
if ($env:OS -ne "Windows_NT") {
  # The real case: the Windows installer started on this Linux or Mac machine, no pretending.
  $sys = if ($IsMacOS) { "a Mac" } else { "Linux" }
  Run-Case "Windows installer run on $sys" @{} 3 "this looks like $sys"
}
Run-Case "Windows installer on a Mac (simulated)"   @{ ANI_TEST_OS = "Darwin" } 3 "Start_ANI.command"
Run-Case "Windows installer on Linux (simulated)"   @{ ANI_TEST_OS = "Linux" }  3 "Start_ANI.sh"
$e = $win.Clone(); $e.ANI_TEST_ARCH = "ARM64";  Run-Case "Windows on ARM"            $e 3 "64-bit Intel or AMD"
$e = $win.Clone(); $e.ANI_TEST_EDITION = "Microsoft Windows 11 Home"; Run-Case "Windows 11 Home (no Hyper-V)" $e 3 "Windows Home does not include"
$e = $win.Clone(); $e.ANI_TEST_MEM_GB = "4";    Run-Case "PC with 4 GB"              $e 3 "at least 8 GB"
$e = $win.Clone(); $e.ANI_TEST_DISK_GB = "3";   Run-Case "Too little disk"           $e 3 "Free some space"
$e = $win.Clone(); $e.ANI_PREFLIGHT_ONLY = "1"; Run-Case "Windows 11 Pro 16 GB passes" $e 0 "Checks passed"
# 18 or older (2026-12-24, task e4e794b8): "no" stops before anything changes and records nothing. A throwaway
# LOCALAPPDATA, so the answer file of whoever runs the tests is never touched.
$keepLad = $env:LOCALAPPDATA; $env:LOCALAPPDATA = Join-Path ([IO.Path]::GetTempPath()) ("ani-adult-" + [guid]::NewGuid())
# The question is off by default (Phil 2026-12-26 23:58, task ee91bb9e): ANI_ASK_ADULT=1 or the ask-adult file turns it on.
$e = $win.Clone(); $e.ANI_CONFIRM_ADULT = "no"; $e.ANI_ASK_ADULT = "1"; Run-Case "18+: no stops the install, nothing changed" $e 3 "adults only (18 or older)"
if (Test-Path (Join-Path $env:LOCALAPPDATA "ANI/adult-confirmed")) { $fail++; "FAIL 18+: no was recorded" } else { $pass++; "ok   18+: no is not recorded" }
New-Item -ItemType Directory -Force (Join-Path $env:LOCALAPPDATA "ANI") | Out-Null; New-Item -ItemType File (Join-Path $env:LOCALAPPDATA "ANI/ask-adult") | Out-Null
$e = $win.Clone(); $e.ANI_CONFIRM_ADULT = "no"; Run-Case "18+ flag on by the ask-adult file: no stops the install" $e 3 "adults only (18 or older)"
Remove-Item -Recurse -Force $env:LOCALAPPDATA -ErrorAction SilentlyContinue; $env:LOCALAPPDATA = $keepLad
foreach ($v in $vars) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
# The PowerShell scripts must at least parse.
foreach ($f in "install.ps1", "uninstall.ps1", "launch.ps1") {
  $errs = $null
  [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root "ANI_Windows/support/$f"), [ref]$null, [ref]$errs)
  if ($errs.Count -eq 0) { $pass++; "ok   $f parses" } else { $fail++; "FAIL $f does not parse"; $errs }
}

# ANI's memory: the launcher and the key. Stand-ins for podman and cmd record what the launcher asks for.
# The 18+ question (2026-12-24) is answered yes for the launcher cases below.
$env:ANI_CONFIRM_ADULT = "yes"
$launcher = Join-Path $root "ANI_Windows/support/launch.ps1"
function global:podman {
  $a = $args -join " "; $global:calls += "podman $a"
  if ($a -like "secret inspect*") { $global:LASTEXITCODE = if ($global:haveKey) { 0 } else { 1 } }
  elseif ($a -like "secret rm*") { $global:haveKey = $false; $global:LASTEXITCODE = 0 }
  elseif ($a -like "*ls /memory*") { $global:LASTEXITCODE = if ($global:haveMem) { 0 } else { 1 } }
  elseif ($a -like "volume exists*") { $global:LASTEXITCODE = 1 }
  elseif ($a -like "run -it*") {
    if ($global:rcs.Count -gt 0) {
      $code = $global:rcs[0]; $global:rcs = @($global:rcs | Select-Object -Skip 1)
      if ($code -eq 43) { $global:haveMem = $false }   # the real chat erases the memory files before it exits with 43
      $global:LASTEXITCODE = $code
    }
    else { $global:LASTEXITCODE = 0 }
  } else { $global:LASTEXITCODE = 0 }
}
function global:cmd {
  $a = $args -join " "; $global:calls += "cmd $a"
  if ($a -like "*secret create*") { $global:haveKey = $true }
  $global:LASTEXITCODE = 0
}
function Launch($key, $mem, $codes) {
  $global:calls = @(); $global:haveKey = $key; $global:haveMem = $mem; $global:rcs = @($codes)
  & $launcher -Image img -Model model.gguf *> $null
  return $LASTEXITCODE
}
function Has($pattern) { return [bool]($global:calls | Where-Object { $_ -like $pattern }) }
function Count($pattern) { return @($global:calls | Where-Object { $_ -like $pattern }).Count }
function Check-Case($name, $ok) { if ($ok) { $script:pass++; "ok   $name" } else { $script:fail++; "FAIL $name"; $global:calls } }

# The 18+ flag in the launcher (task ee91bb9e), with no ANI_CONFIRM_ADULT.
$keepLad = $env:LOCALAPPDATA; $env:LOCALAPPDATA = Join-Path ([IO.Path]::GetTempPath()) ("ani-adult-" + [guid]::NewGuid())
$env:ANI_CONFIRM_ADULT = ""; $env:ANI_ASK_ADULT = ""
# A stand-in for Read-Host answers "no" if the launcher asks, so a run in a real console never waits on the keyboard.
function global:Read-Host { "no" }
[void](Launch $true $true @())
Check-Case "18+ flag off (the default): the launcher asks nothing, writes nothing, the chat opens" ((Has "*ani_chat.sh*") -and -not (Test-Path (Join-Path $env:LOCALAPPDATA "ANI/adult-confirmed")))
$env:ANI_ASK_ADULT = "1"; $rc = Launch $true $true @()
Check-Case "18+ flag on (ANI_ASK_ADULT=1), answered no: exit 3, no podman call" ($rc -eq 3 -and $global:calls.Count -eq 0)
New-Item -ItemType Directory -Force (Join-Path $env:LOCALAPPDATA "ANI") | Out-Null; New-Item -ItemType File (Join-Path $env:LOCALAPPDATA "ANI/ask-adult") | Out-Null
$env:ANI_ASK_ADULT = "0"; [void](Launch $true $true @())
Check-Case "18+ flag: ANI_ASK_ADULT=0 turns it off even with the ask-adult file" (Has "*ani_chat.sh*")
$env:ANI_ASK_ADULT = ""; $rc = Launch $true $true @()
Check-Case "18+ flag on by the ask-adult file, answered no: exit 3, no podman call" ($rc -eq 3 -and $global:calls.Count -eq 0)
Remove-Item -Recurse -Force $env:LOCALAPPDATA -ErrorAction SilentlyContinue; $env:LOCALAPPDATA = $keepLad
$env:ANI_CONFIRM_ADULT = "yes"; Remove-Item Env:ANI_ASK_ADULT -ErrorAction SilentlyContinue; Remove-Item Function:Read-Host
[void](Launch $false $false @())
Check-Case "First run: ANI's key is made, and the chat gets the memory volume and the key" ((Has "cmd *age-keygen*secret create ani-memory-key*") -and (Has "podman volume create ani-memory") -and (Has "podman run -it --rm --network none *-v ani-models:/models:ro -v ani-memory:/memory --secret ani-memory-key,target=ani-memory-key *ani_chat.sh model.gguf*"))
[void](Launch $false $true @())
Check-Case "Memory files but no key: no new key is made, the chat still opens" (-not (Has "cmd *") -and -not (Has "*--secret*") -and (Has "*ani_chat.sh*"))
[void](Launch $true $true @())
Check-Case "Key and memory both there: nothing is made or removed, one chat" (-not (Has "cmd *") -and -not (Has "podman secret rm*") -and ((Count "*ani_chat.sh*") -eq 1))
$rc = Launch $true $true @(43)
Check-Case "Exit 43 (the removed in-chat wipe, task c03b3ea8) is passed on: the key stays, no new key, the chat opens once" ($rc -eq 43 -and -not (Has "podman secret rm*") -and -not (Has "cmd *secret create*") -and ((Count "*ani_chat.sh*") -eq 1))
[void](Launch $true $false @(42))
Check-Case "Start again (chat exit 42): the chat opens again, the key stays" (-not (Has "podman secret rm*") -and ((Count "*ani_chat.sh*") -eq 2))
$rc = Launch $true $true @(7)
Check-Case "Any other exit code is passed on" ($rc -eq 7)
[void](Launch $true $true @())
Check-Case "The local time offset is passed to the chat, and no container has a network" ((Has "* -e TZ=LOC*:* *") -and -not ($global:calls | Where-Object { $_ -like "podman run*" -and $_ -notlike "*--network none*" }))

"$pass passed, $fail failed"
if ($fail -gt 0) { exit 1 }
