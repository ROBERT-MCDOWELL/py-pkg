# One part of a Windows torch build longer than a job on GitHub's runners may be (torch-part.yml):
#   attach   the build disk on $DRIVE, made when there is none: a virtual disk file, so the next part gets the files with
#            their dates, junctions and git's index as they were, and ninja only builds what is left
#   build    torch-windows.cmd, stopped with all it started $MINUTES after the job's start ($PART_START). state into
#            $GITHUB_OUTPUT: built, or more when it was stopped
#   detach   the disk, its file complete
# env: DISK (its file), DRIVE (T:), MINUTES, PART_START (unix time), TARGET, GITHUB_OUTPUT, torch-windows.cmd's own
param([Parameter(Mandatory)][ValidateSet('attach', 'build', 'detach')][string]$Do)
$ErrorActionPreference = 'Stop'
$letter = $env:DRIVE.Substring(0, 1)

function Disk-Part([string[]]$Lines) {
    $f = Join-Path $env:RUNNER_TEMP 'diskpart.txt'
    Set-Content -Encoding ascii -LiteralPath $f -Value $Lines
    diskpart.exe /s $f
    if ($LASTEXITCODE -ne 0) { throw "diskpart failed ($LASTEXITCODE): $($Lines -join '; ')" }
}

function Show-Space {
    Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Free } | ForEach-Object { '{0}: {1:N1} GB used, {2:N1} GB free' -f $_.Name, ($_.Used / 1GB), ($_.Free / 1GB) }
    if (Test-Path -LiteralPath $env:DISK) { 'build disk file: {0:N1} GB' -f ((Get-Item -LiteralPath $env:DISK).Length / 1GB) }
}

function Attach-Disk {
    if (Test-Path -LiteralPath $env:DISK) {
        Disk-Part @("select vdisk file=`"$env:DISK`"", 'attach vdisk')
        # the letter Windows gives it on its own, or none, changed to ours
        $v = $null
        for ($i = 0; $i -lt 30 -and -not $v; $i++) {
            Start-Sleep -Seconds 1
            $v = Get-Volume -FileSystemLabel 'torch' -ErrorAction SilentlyContinue
        }
        if (-not $v) { throw 'the build disk of the part before has no volume' }
        if ($v.DriveLetter -ne $letter) { $v | Get-Partition | Set-Partition -NewDriveLetter $letter }
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path $env:DISK) | Out-Null
        Disk-Part @("create vdisk file=`"$env:DISK`" maximum=102400 type=expandable", "select vdisk file=`"$env:DISK`"", 'attach vdisk', 'convert gpt', 'create partition primary', 'format fs=ntfs quick label=torch', "assign letter=$letter")
    }
    # where the runner's antivirus is on, not on every object of the build
    try { Add-MpPreference -ExclusionPath "$env:DRIVE\" } catch { "no antivirus exclusion: $($_.Exception.Message)" }
    Show-Space
    Get-ChildItem -Force "$env:DRIVE\"
}

function Stop-Build([Diagnostics.Process]$P) {
    # in a child cmd: taskkill's "not found" for one that ended meanwhile is no error here
    cmd.exe /d /c "taskkill /PID $($P.Id) /T /F >nul 2>&1"
    Get-Process | Where-Object { $_.Path -like "$env:DRIVE\*" -or $_.Name -in 'cl', 'link', 'ninja' } | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 5
}

function Run-Build {
    $end = [DateTimeOffset]::FromUnixTimeSeconds([long]$env:PART_START).AddMinutes([int]$env:MINUTES)
    $dist = "$env:DRIVE\torch\dist\$env:TARGET"
    "building until $($end.ToString('u')), image $env:ImageOS $env:ImageVersion"
    $p = Start-Process cmd.exe -ArgumentList '/d /e:on /v:off /c call .github\scripts\torch-windows.cmd' -NoNewWindow -PassThru
    # keeps its exit code readable once it ended
    $null = $p.Handle
    $late = $false
    while (-not $p.WaitForExit(15000)) {
        if ([DateTimeOffset]::UtcNow -lt $end) { continue }
        # torch's wheel is there: only minutes are left (its DLLs, torchaudio, torchcodec), 20 more for them
        if (-not $late -and (Test-Path "$dist\torch-$env:TORCH+$env:SUFFIX-*.whl")) {
            $late = $true
            $end = $end.AddMinutes(20)
            continue
        }
        Stop-Build $p
        # a torch wheel without torchaudio's may miss its DLLs: packed again from its objects
        if (-not (Test-Path "$dist\torchaudio-*.whl")) { Remove-Item -Force "$dist\torch-*.whl" -ErrorAction SilentlyContinue }
        '::notice::{0}: stopped after {1} minutes, the next part goes on' -f $env:TARGET, $env:MINUTES
        Add-Content -Encoding ascii -LiteralPath $env:GITHUB_OUTPUT -Value 'state=more'
        Show-Space
        return
    }
    if ($p.ExitCode -ne 0) { throw "torch-windows.cmd failed ($($p.ExitCode))" }
    Add-Content -Encoding ascii -LiteralPath $env:GITHUB_OUTPUT -Value 'state=built'
    Show-Space
}

function Detach-Disk {
    Write-VolumeCache -DriveLetter $letter
    Dismount-DiskImage -ImagePath $env:DISK | Out-Null
    Show-Space
}

switch ($Do) {
    'attach' { Attach-Disk }
    'build' { Run-Build }
    'detach' { Detach-Disk }
}
exit 0
