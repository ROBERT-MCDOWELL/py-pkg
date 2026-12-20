# git for the later steps of a job on a Windows runner (build-*.cmd fetch their sources with it): a runner installed as
# a service (NETWORK SERVICE, SYSTEM) sees neither a Git for Windows installed for one user nor a machine PATH changed
# after the service started. The git of PATH, else the one of the machine PATH as it is now, else the Git for Windows
# installed for every user, else MinGit (Git for Windows' portable git for applications, no installer, no admin rights)
# fetched once into $BUILD_ROOT\mingit, its sha256 checked against the digest GitHub keeps for the release asset: a Git
# installed for one user only is out of a service's reach. Its folder goes to $GITHUB_PATH.
# env: BUILD_ROOT (default py-pkg-build at the root of the runner's drive, as in server.yml and torch.yml),
# GITHUB_WORKSPACE, GH_TOKEN (optional, the API's rate limit), RUNNER_ARCH, GITHUB_PATH
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$git = Get-Command git.exe -ErrorAction SilentlyContinue
if ($git) { & $git.Path --version; exit 0 }
$root = if ($env:BUILD_ROOT) { $env:BUILD_ROOT } else { Join-Path (Split-Path -Qualifier $env:GITHUB_WORKSPACE) 'py-pkg-build' }
$mingit = Join-Path $root 'mingit'
$dir = $null
# the machine PATH as it is now, not as the service got it; Git for Windows installed for all users wherever it is (its
# installer keeps InstallPath in HKLM); its default folder; the MinGit of an earlier run
$dirs = @([Environment]::GetEnvironmentVariable('Path', 'Machine') -split ';')
$gfw = Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\GitForWindows' -ErrorAction SilentlyContinue
if ($gfw -and $gfw.InstallPath) { $dirs += Join-Path $gfw.InstallPath 'cmd' }
$dirs += @("$env:ProgramFiles\Git\cmd", "$mingit\cmd")
foreach ($d in $dirs) {
    $d = [Environment]::ExpandEnvironmentVariables($d.Trim().Trim('"'))
    if (-not $d) { continue }
    try { if (Test-Path -LiteralPath (Join-Path $d 'git.exe')) { $dir = $d; break } } catch { }
}
if (-not $dir) {
    # this machine's MinGit, the x64 one on arm64 when the release has no arm64 one (Windows 11 runs it emulated)
    $archs = if ($env:RUNNER_ARCH -eq 'ARM64') { @('arm64', '64-bit') } else { @('64-bit') }
    $headers = @{}
    if ($env:GH_TOKEN) { $headers.Authorization = "Bearer $env:GH_TOKEN" }
    $rel = Invoke-RestMethod -Headers $headers -Uri 'https://api.github.com/repos/git-for-windows/git/releases/latest'
    $asset = $null
    foreach ($a in $archs) {
        $asset = $rel.assets | Where-Object { $_.name -match "^MinGit-[\d.]+-$a\.zip$" } | Select-Object -First 1
        if ($asset) { break }
    }
    if (-not $asset) { throw "no MinGit zip for $env:RUNNER_ARCH in Git for Windows $($rel.tag_name): install Git for Windows for all users" }
    if ($asset.digest -match '^sha256:([0-9a-f]{64})$') { $sha = $Matches[1] } else { throw "no sha256 digest for $($asset.name): install Git for Windows for all users" }
    "fetching $($asset.name) ($($rel.tag_name)) into $mingit"
    New-Item -ItemType Directory -Force -Path $root | Out-Null
    $zip = Join-Path $root $asset.name
    $tmp = "$mingit.part"
    Invoke-WebRequest -UseBasicParsing -Uri $asset.browser_download_url -OutFile $zip
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne $sha) { Remove-Item -Force -LiteralPath $zip; throw "checksum mismatch for $($asset.name)" }
    if (Test-Path -LiteralPath $tmp) { Remove-Item -Recurse -Force -LiteralPath $tmp }
    Expand-Archive -Force -LiteralPath $zip -DestinationPath $tmp
    Remove-Item -Force -LiteralPath $zip
    if (Test-Path -LiteralPath $mingit) { Remove-Item -Recurse -Force -LiteralPath $mingit }
    Move-Item -LiteralPath $tmp -Destination $mingit
    $dir = "$mingit\cmd"
    if (-not (Test-Path -LiteralPath "$dir\git.exe")) { throw "$($asset.name) has no cmd\git.exe" }
}
& "$dir\git.exe" --version
"git from $dir"
$dir | Out-File -FilePath $env:GITHUB_PATH -Encoding utf8 -Append
