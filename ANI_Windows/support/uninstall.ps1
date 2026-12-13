# Agentic Node Interface (ANI): remove everything install.ps1 added (Windows 11).
# Normally started by Uninstall_ANI.cmd in the folder above. By hand:
#
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1           # launcher, shortcut, AI model, ANI's memory
#                                                                    # and its key, install log, images
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1 -Purge    # also the Podman VM and Podman itself
#
# Safe to run more than once. Hyper-V stays enabled.
param([switch]$Purge)

$Image  = "ghcr.io/ggml-org/llama.cpp:light-b12921"
$Helper = "docker.io/library/alpine:3.20"
$Volume = "ani-models"
$Memory = "ani-memory"
$KeyName = "ani-memory-key"
function Say($m) { Write-Host "`n$m" -ForegroundColor Cyan }
$env:CONTAINERS_MACHINE_PROVIDER = "hyperv"

$hasPodman = [bool](Get-Command podman -ErrorAction SilentlyContinue)
if ($hasPodman) {
  podman machine start *> $null
  Say "Stopping any running chat"
  $ids = podman ps -aq --filter "ancestor=$Image" 2>$null
  if ($ids) { podman rm -f $ids *> $null }
  Say "Removing the AI model"
  # Earlier versions used a longer volume name (ani-<word>-models); remove that too.
  $vols = @($Volume) + @(podman volume ls -q 2>$null | Where-Object { $_ -match '^ani-[a-z]+-models$' })
  foreach ($v in $vols) { podman volume rm -f $v *> $null }
  Say "Removing ANI's memory of your chats, and the key that locked it"
  podman volume rm -f $Memory *> $null
  podman secret rm $KeyName *> $null
  Say "Removing the container images"
  podman rmi $Image *> $null
  podman rmi $Helper *> $null
} else { Write-Host "Podman is not installed; nothing to remove inside it." }

Say "Removing the launcher, install log and desktop shortcut"
# The folder is "ANI"; earlier versions used "ani-<word>". Only folders that hold the ANI launcher are removed.
$dirs = @(Get-ChildItem -Directory $env:LOCALAPPDATA -ErrorAction SilentlyContinue |
  Where-Object { $_.Name -match '^ani(-[a-z]+)?$' -and (Test-Path (Join-Path $_.FullName "ani-chat.cmd")) })
foreach ($d in $dirs) { Remove-Item -Recurse -Force $d.FullName -ErrorAction SilentlyContinue }
foreach ($n in "ANI.lnk", "ANI_Chat.lnk", "ANI Chat.lnk") {  # later names: earlier versions
  Remove-Item -Force (Join-Path ([Environment]::GetFolderPath("Desktop")) $n) -ErrorAction SilentlyContinue
}

if ($Purge -and $hasPodman) {
  Say "Removing the Podman VM and Podman (-Purge)"
  podman machine stop *> $null
  podman machine rm -f *> $null
  winget uninstall -e --id RedHat.Podman --silent
  [Environment]::SetEnvironmentVariable("CONTAINERS_MACHINE_PROVIDER", $null, "User")
}

$left = @()
if (Test-Path (Join-Path $env:LOCALAPPDATA "ANI\ani-chat.cmd")) { $left += "launcher" }
if ($hasPodman -and -not $Purge) {
  if (@(podman volume ls -q 2>$null | Where-Object { $_ -match '^ani(-[a-z]+)?-models$' }).Count -gt 0) { $left += "model" }
  podman volume exists $Memory *> $null; if ($LASTEXITCODE -eq 0) { $left += "memory" }
  podman secret inspect $KeyName *> $null; if ($LASTEXITCODE -eq 0) { $left += "key" }
  podman image exists $Image *> $null;   if ($LASTEXITCODE -eq 0) { $left += "image" }
}
if ($left.Count -eq 0) { Say "Done. ANI is removed." }
else { Say ("Some parts could not be removed: " + ($left -join ", ")); exit 1 }
