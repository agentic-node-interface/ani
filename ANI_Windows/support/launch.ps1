# Opens the ANI chat. Install puts this file in place as ani-chat.ps1; ani-chat.cmd next to it calls it with the
# engine image and the AI model file.
#
# The chat container has no network. It gets two things: the AI model (read-only) and ANI's memory volume.
# The memory is encrypted with a key that ANI makes for itself the first time; the key is kept as a Podman secret,
# apart from the memory volume. Nothing of this is written to your own folders.
param([string]$Image, [string]$Model, [string]$Volume = "ani-models", [string]$Memory = "ani-memory",
      [string]$KeyName = "ani-memory-key", [Parameter(ValueFromRemainingArguments = $true)]$Rest)
$env:CONTAINERS_MACHINE_PROVIDER = "hyperv"
podman machine start *> $null

# Your local time zone as a plain offset, so saved times (kept in UTC) can be shown in local time.
$o = [TimeZoneInfo]::Local.GetUtcOffset([DateTime]::Now)
$sign = if ($o.Ticks -lt 0) { "" } else { "-" }
$zone = "LOC{0}{1:00}:{2:00}" -f $sign, [Math]::Abs($o.Hours), [Math]::Abs($o.Minutes)

podman volume exists $Memory *> $null
if ($LASTEXITCODE -ne 0) { podman volume create $Memory *> $null }
function Test-Key { podman secret inspect $KeyName *> $null; return ($LASTEXITCODE -eq 0) }
$extra = @(); if ($Rest) { $extra = @($Rest) }
while ($true) {
  if (-not (Test-Key)) {
    # No key. ANI makes one, but only when there is no memory yet: memory files without their key are left
    # exactly as they are, and ANI says that it cannot open them.
    podman run --rm --network none -v "${Memory}:/memory:ro" --entrypoint sh $Image -c "ls /memory/*.age >/dev/null 2>&1"
    if ($LASTEXITCODE -ne 0) {
      # Through cmd, so the new key passes from one program to the other untouched and is never written to a file.
      cmd /c "podman run --rm --network none -v ${Volume}:/models:ro --entrypoint /models/bin/age-keygen $Image 2>nul | podman secret create $KeyName - >nul 2>&1"
    }
  }
  $secret = @(); if (Test-Key) { $secret = @("--secret", "$KeyName,target=ani-memory-key") }
  podman run -it --rm --network none -e "TZ=$zone" -v "${Volume}:/models:ro" -v "${Memory}:/memory" @secret --entrypoint sh $Image /models/ani_chat.sh $Model @extra
  $rc = $LASTEXITCODE
  if ($rc -eq 42) { continue }                                          # ANI asked to start again
  if ($rc -eq 43) { podman secret rm $KeyName *> $null; continue }      # everything forgotten: the old key goes too
  exit $rc
}
