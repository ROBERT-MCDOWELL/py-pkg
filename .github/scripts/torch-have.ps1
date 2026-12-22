# the wheels already published into dist\TARGET, where build-torch-vulkan.cmd takes them instead of building them
# (torch.yml, torch-part.yml). env: HAVE (their names, space separated), TARGET, REPO, BUILD_ROOT (default py-pkg-build
# at the root of the runner's drive), GITHUB_WORKSPACE
$ErrorActionPreference = 'Stop'
$root = if ($env:BUILD_ROOT) { $env:BUILD_ROOT } else { Join-Path (Split-Path -Qualifier $env:GITHUB_WORKSPACE) 'py-pkg-build' }
$dist = Join-Path $root "torch\dist\$env:TARGET"
New-Item -ItemType Directory -Force -Path $dist | Out-Null
foreach ($n in -split "$env:HAVE") {
  $f = Join-Path $dist $n
  if (Test-Path -LiteralPath $f) { continue }
  curl.exe -fsSL -o "$f.part" "https://github.com/$env:REPO/releases/download/$($n.Split('-')[0])/$($n.Replace('+', '%2B'))"
  if ($LASTEXITCODE -eq 0) { Move-Item -Force -LiteralPath "$f.part" -Destination $f; "published, reused: $n" } else { Remove-Item -Force -ErrorAction SilentlyContinue -LiteralPath "$f.part" }
}
exit 0
