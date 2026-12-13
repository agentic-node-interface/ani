# Automated checks for install.ps1: friendly stop, nothing changed, on the wrong system or too-small hardware.
# Runs with PowerShell 7 (pwsh) on Linux, macOS or Windows. No Podman, network or elevation needed.
#   pwsh .github/tests/test_install_checks.ps1
$ErrorActionPreference = "Continue"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$installer = Join-Path $root "ANI_Windows/support/install.ps1"
$pass = 0; $fail = 0
$vars = "ANI_TEST_OS","ANI_TEST_ARCH","ANI_TEST_EDITION","ANI_TEST_MEM_GB","ANI_TEST_DISK_GB","ANI_PREFLIGHT_ONLY"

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

if (-not $IsWindows) {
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
foreach ($v in $vars) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
# Both PowerShell scripts must at least parse.
foreach ($f in "install.ps1", "uninstall.ps1") {
  $errs = $null
  [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root "ANI_Windows/support/$f"), [ref]$null, [ref]$errs)
  if ($errs.Count -eq 0) { $pass++; "ok   $f parses" } else { $fail++; "FAIL $f does not parse"; $errs }
}
"$pass passed, $fail failed"
if ($fail -gt 0) { exit 1 }
