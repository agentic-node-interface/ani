# Agentic Node Interface (ANI): installs a local chat in Podman on Windows 11.
# Uses Podman's Hyper-V machine (NO WSL). Normally started by Start_ANI.cmd in the folder above. By hand:
#
#   powershell -ExecutionPolicy Bypass -File install.ps1            # Gemma 3n E2B (about 3 GB)
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Small     # Gemma 3 1B (about 1 GB)
#
# Afterwards double-click Start_ANI.cmd again or the ANI icon on the desktop (no elevation needed).
# The screen shows a few plain lines; the full detail goes to the install log.
param([switch]$Small)
$ErrorActionPreference = "Stop"

$Image  = "ghcr.io/ggml-org/llama.cpp:light-b12921@sha256:e267d0ad694b513ee0270ea4b5354ca1478975956464d660e590a3e5986f4936"   # pinned by digest (= ANI_Linux governor/manifest.json images.model)
$Helper = "docker.io/library/alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc"   # = manifest.json images.helper
$Volume = "ani-models"
$Memory = "ani-memory"                       # ANI's memory of your chats, encrypted; mounted at /memory in the chat
$AgeVer = "v1.4.0"                           # age (https://age-encryption.org) does the encryption
$AgeShaAmd64 = "63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd"
$AgeShaArm64 = "2d6f8a8c3eb30f365103993601a71fce71e57eeccf6a4c43c42192f899eab436"
if ($Small) {
  $Repo = "unsloth/gemma-3-1b-it-GGUF"; $Rev = "f0b45be0aac41bd6a100a4b5734cad5f67255bfb"
  $File = "gemma-3-1b-it-Q4_K_M.gguf"; $Sha = "8270790f3ab69fdfe860b7b64008d9a19986d8df7e407bb018184caa08798ebd"
  $Name = "Gemma 3 1B (small)"; $Size = "806058272"; $About = "about 1 GB"
} else {
  $Repo = "unsloth/gemma-3n-E2B-it-GGUF"; $Rev = "d7bd20d510eff26f3f95260c50f032fee8931a35"
  $File = "gemma-3n-E2B-it-Q4_K_M.gguf"; $Sha = "189d42b4303cb1078ea8d00963f437cd6d884069b7ba2ba80b38cd09585dc415"
  $Name = "Gemma 3n E2B"; $Size = "3026881888"; $About = "about 3 GB"
}
$Url = "https://huggingface.co/$Repo/resolve/$Rev/$File"
$More = ""   # the other parts of a split model, four words each (see get_model.sh); none for these files
function Say($m) { Write-Host "`n$m" -ForegroundColor Cyan }

# 0. Friendly checks before changing anything ---------------------------------------------------------------------
# The ANI_TEST_* variables exist only so the automated tests can pretend to be another system.
function Stop-Friendly($m) { Write-Host "`n$m`n`nNothing was changed on this computer." -ForegroundColor Yellow; exit 3 }
if ($env:ANI_TEST_OS) { $os = $env:ANI_TEST_OS }
elseif ($PSVersionTable.PSEdition -eq "Core" -and -not $IsWindows) { $os = if ($IsMacOS) { "Darwin" } else { "Linux" } }
else { $os = "Windows" }
if ($os -eq "Darwin") { Stop-Friendly "Hey, this looks like a Mac. This installer is for Windows.`nOn a Mac, open the ANI_Mac folder from the same download and double-click Start_ANI.command instead." }
if ($os -ne "Windows") { Stop-Friendly "Hey, this looks like Linux. This installer is for Windows.`nOn Linux, open the ANI_Linux folder from the same download and double-click Start_ANI.sh instead." }
$arch = if ($env:ANI_TEST_ARCH) { $env:ANI_TEST_ARCH } else { $env:PROCESSOR_ARCHITECTURE }
if ($arch -ne "AMD64") { Stop-Friendly "Hey, this PC has a $arch processor. On Windows, ANI needs a 64-bit Intel or AMD processor." }
$edition = if ($env:ANI_TEST_EDITION) { $env:ANI_TEST_EDITION } else { (Get-CimInstance Win32_OperatingSystem).Caption }
if ($edition -match "Home") { Stop-Friendly "Hey, this is $edition. ANI needs Hyper-V, which Windows Home does not include.`nIt works on Windows 11 Pro, Enterprise or Education." }
$memGB = if ($env:ANI_TEST_MEM_GB) { [double]$env:ANI_TEST_MEM_GB } else { [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1) }
if ($memGB -lt 7.5) { Stop-Friendly "Hey, this PC has about $memGB GB of memory. On Windows, ANI runs inside a 6 GB virtual machine,`nso it needs at least 8 GB." }
$needGB = if ($Small) { 6 } else { 12 }
$freeGB = if ($env:ANI_TEST_DISK_GB) { [double]$env:ANI_TEST_DISK_GB } else { [math]::Round((Get-PSDrive ($env:SystemDrive.TrimEnd(":"))).Free / 1GB, 1) }
if ($freeGB -lt $needGB) { Stop-Friendly "Hey, there is only about $freeGB GB free on the system drive. ANI needs about $needGB GB.`nFree some space and run the installer again." }
if ($env:ANI_PREFLIGHT_ONLY -eq "1") { Write-Host "Checks passed: Windows $arch, $memGB GB memory."; exit 0 }

# 18 or older (Phil, 2026-12-24): ANI is for adults. Asked once, before anything changes, with a plain yes or no; no ID
# check. The answer is kept on this PC only ($AdultFile), never sent anywhere; the launcher asks again only when that
# file is missing. With no keyboard to ask on (a script) ANI_CONFIRM_ADULT=yes says it instead.
$AdultFile = Join-Path (Join-Path $env:LOCALAPPDATA "ANI") "adult-confirmed"
# Whether to ask it at all (Phil 2026-12-26 23:58: keep the question, but off for now). ANI_ASK_ADULT=1 (or yes, on)
# asks and ANI_ASK_ADULT=0 (or no, off) does not; with neither, it is asked only when %LOCALAPPDATA%\ANI\ask-adult
# exists. Off: no question, nothing written, and the install or chat goes on.
$AskAdult = switch -Regex ("$env:ANI_ASK_ADULT".Trim()) {
  '^(1|y|yes|on)$' { $true; break }
  '^(0|n|no|off)$' { $false; break }
  default { Test-Path (Join-Path (Join-Path $env:LOCALAPPDATA "ANI") "ask-adult") } }
if ($AskAdult -and -not (Test-Path $AdultFile)) {
  $how = "env"; $ans = "$env:ANI_CONFIRM_ADULT".Trim()
  if (-not $ans) {
    $how = "asked"
    if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
      Write-Host "`nANI is for adults only."; $ans = "$(Read-Host 'Are you 18 or older? Type yes or no, then Enter')".Trim()
    }
  }
  if (-not $ans) { Stop-Friendly "ANI is for adults only, and the question `"Are you 18 or older?`" could not be asked here (no keyboard).`nRun this again in a window you can type in. In a script, set ANI_CONFIRM_ADULT=yes, which says that you are 18 or older." }
  if ($ans -notmatch '^(y|yes)$') { Stop-Friendly "ANI is for adults only (18 or older), so it was not installed." }
  New-Item -ItemType Directory -Force (Split-Path $AdultFile) | Out-Null
  "confirmed=yes`nwhen=$((Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'))`nhow=$how" | Out-File -Encoding ascii $AdultFile
}

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  # Double-clicked without elevation: relaunch this script as Administrator (one UAC prompt) and keep its window open.
  $a = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""; if ($Small) { $a += " -Small" }
  $p = Start-Process powershell -Verb RunAs -ArgumentList $a -Wait -PassThru; exit $p.ExitCode
}

# From here on things change. The screen gets a few plain lines; everything else goes to the log.
$dir = Join-Path $env:LOCALAPPDATA "ANI"; New-Item -ItemType Directory -Force $dir | Out-Null
$Log = Join-Path $dir "install.log"
function Note($m) { "-- $m" | Out-File -Append $Log }
Note "==== ANI install $(Get-Date): Windows $arch, $memGB GB memory, $Name"
# Keep the window open on any error so it can be read.
trap {
  Write-Host "`n$_`nNothing is broken; you can simply try again.`nThe details are in: $Log" -ForegroundColor Red
  Read-Host "Press Enter to close"; exit 1
}
# Native programs write progress to their error stream; that must not stop the script, so results are checked by hand.
$ErrorActionPreference = "Continue"
function Check($m) { if ($LASTEXITCODE -ne 0) { throw $m } }

Say "Installing ANI (Agentic Node Interface). This needs the internet and can take a while."
Write-Host "The full install log is kept in: $Log"

# 1. Hyper-V (Podman's machine runs as a Hyper-V VM; WSL is not used) ---------------------------------------------
$hv = Get-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V-All
if ($hv.State -ne "Enabled") {
  Say "Switching on Hyper-V, the Windows feature ANI runs in"
  Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V-All -All -NoRestart | Out-Null
  Write-Host "Please restart the computer, then double-click Start_ANI.cmd again."
  Read-Host "Press Enter to close"; exit 2
}
# Let the desktop user start the VM later without elevation.
$me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$hvAdmins = (New-Object Security.Principal.SecurityIdentifier("S-1-5-32-578")).Translate([Security.Principal.NTAccount]).Value
try { Add-LocalGroupMember -Group ($hvAdmins -split '\\')[-1] -Member $me -ErrorAction Stop } catch { }

# 2. Podman -------------------------------------------------------------------------------------------------------
if (-not (Get-Command podman -ErrorAction SilentlyContinue)) {
  Say "Step 1 of 3: Installing Podman, the program that runs ANI"
  Note "installing podman"
  winget install -e --id RedHat.Podman --accept-source-agreements --accept-package-agreements --silent *>> $Log
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
  if (-not (Get-Command podman -ErrorAction SilentlyContinue)) { throw "Podman could not be installed." }
} else {
  Say "Step 1 of 3: Podman, the program that runs ANI, is already installed"
}
[Environment]::SetEnvironmentVariable("CONTAINERS_MACHINE_PROVIDER", "hyperv", "User")
$env:CONTAINERS_MACHINE_PROVIDER = "hyperv"

podman machine inspect *> $null
if ($LASTEXITCODE -ne 0) {
  Note "creating the Podman Hyper-V VM (6 GB RAM)"
  podman machine init --memory 6144 --cpus $env:NUMBER_OF_PROCESSORS *>> $Log
  Check "The Podman virtual machine could not be created."
}
podman machine start *>> $Log

# 3. Chat engine + model ------------------------------------------------------------------------------------------
Say "Step 2 of 3: Getting the chat engine"
Note "pulling $Image and $Helper"
podman pull -q $Image *>> $Log;  Check "The chat engine could not be downloaded. Is the internet working?"
podman pull -q $Helper *>> $Log; Check "A helper for the download could not be fetched. Is the internet working?"

Say "Step 3 of 3: Getting the AI model, $Name ($About, the long part)"
Write-Host "  Gemma is provided under and subject to the Gemma Terms of Use: https://ai.google.dev/gemma/terms"
Note "model $Url into volume $Volume"
podman volume create $Volume *> $null
# The small programs that run inside the containers are kept in the volume, next to the model.
foreach ($f in "get_model.sh", "get_age.sh", "ani_chat.sh", "ani_chat.py") {
  Get-Content -Raw (Join-Path $PSScriptRoot $f) | podman run --rm -i -v "${Volume}:/models" $Helper tee "/models/$f" | Out-Null
  Check "ANI's files could not be put in place."
  podman run --rm -v "${Volume}:/models" $Helper sed -i 's/\r$//' "/models/$f" *>> $Log
}
Note "age $AgeVer into volume $Volume; memory volume $Memory"
podman run --rm -v "${Volume}:/models" -e "VER=$AgeVer" -e "SHA_AMD64=$AgeShaAmd64" -e "SHA_ARM64=$AgeShaArm64" $Helper sh /models/get_age.sh *>> $Log
Check "The program that encrypts ANI's memory could not be downloaded. Is the internet working?"
podman volume create $Memory *> $null
# Earlier versions used a longer volume name (ani-<word>-models). If one is there, its model is reused.
$old = @(podman volume ls -q 2>$null | Where-Object { $_ -match '^ani-[a-z]+-models$' }) | Select-Object -First 1
$oldArgs = @(); if ($old) { $oldArgs = @("-v", "${old}:/old:ro") }
# No redirection on this one: the percent line is drawn by the helper itself.
podman run --rm @oldArgs -v "${Volume}:/models" -e "FILE=$File" -e "URL=$Url" -e "SHA=$Sha" -e "SIZE=$Size" -e "MORE=$More" $Helper sh /models/get_model.sh
Check "The AI model could not be downloaded. Start ANI again and it carries on from where it stopped."

# 4. Launcher + desktop shortcut ----------------------------------------------------------------------------------
Copy-Item -Force (Join-Path $PSScriptRoot "launch.ps1") (Join-Path $dir "ani-chat.ps1")
$cmd = Join-Path $dir "ani-chat.cmd"
@"
@echo off
rem Opens the ANI chat. No network inside the container. The work is done by ani-chat.ps1 next to this file.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ani-chat.ps1" -Image "$Image" -Model "$File" %*
"@ | Set-Content -Encoding ASCII $cmd
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "ANI.lnk"))
$lnk.TargetPath = $cmd; $lnk.WorkingDirectory = $dir; $lnk.Save()

# 5. Offline self-test --------------------------------------------------------------------------------------------
Say "Checking that ANI answers with the network switched off"
Note "self-test"
podman run --rm --network none -v "${Volume}:/models:ro" $Image -m "/models/$File" -c 2048 `
  -p "Reply with the single word: ready" -st -n 8 --temp 0 *>> $Log
Check "ANI was installed, but its first test answer did not come back."
Say "Ready. ANI is installed."
Write-Host "Next time, open it with Start_ANI.cmd or the ANI icon on your desktop."
Write-Host "ANI remembers your chats. That memory is kept encrypted, inside Podman on this computer, and nowhere else."
