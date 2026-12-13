# ANI local chat: remove everything install.ps1 added (Windows 11).
#
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1           # launcher, shortcut, model volume, images
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1 -Purge    # also the Podman VM and Podman itself
#
# Safe to run more than once. Hyper-V stays enabled.
param([switch]$Purge)

$Image  = "ghcr.io/ggml-org/llama.cpp:light-b12921"
$Helper = "docker.io/library/alpine:3.20"
$Volume = "ani-thalamus-models"
function Say($m) { Write-Host "`n== $m" -ForegroundColor Cyan }
$env:CONTAINERS_MACHINE_PROVIDER = "hyperv"

$hasPodman = [bool](Get-Command podman -ErrorAction SilentlyContinue)
if ($hasPodman) {
  podman machine start *> $null
  Say "Stopping any running chat"
  $ids = podman ps -aq --filter "ancestor=$Image" 2>$null
  if ($ids) { podman rm -f $ids *> $null }
  Say "Removing the model volume $Volume"
  podman volume rm -f $Volume *> $null
  Say "Removing the container images"
  podman rmi $Image *> $null
  podman rmi $Helper *> $null
} else { Write-Host "Podman is not installed; nothing to remove inside it." }

Say "Removing the launcher and desktop shortcut"
Remove-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA "ani-thalamus") -ErrorAction SilentlyContinue
foreach ($n in "ANI_Chat.lnk", "ANI Chat.lnk") {  # second name: earlier versions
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
if (Test-Path (Join-Path $env:LOCALAPPDATA "ani-thalamus\ani-chat.cmd")) { $left += "launcher" }
if ($hasPodman -and -not $Purge) {
  podman volume exists $Volume *> $null; if ($LASTEXITCODE -eq 0) { $left += "volume" }
  podman image exists $Image *> $null;   if ($LASTEXITCODE -eq 0) { $left += "image" }
}
if ($left.Count -eq 0) { Say "Done. ANI local chat is removed." }
else { Say ("Some parts could not be removed: " + ($left -join ", ")); exit 1 }
