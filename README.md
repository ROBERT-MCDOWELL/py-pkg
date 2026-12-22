python wheels and binary prebuilts not officially available.

## Weekly builds

`.github/workflows/` checks every Monday at 12:00 UTC the version of each asset against upstream's newest one, builds
the outdated targets on the self-hosted runners (Linux aarch64 and Windows arm64 on GitHub's) and uploads them here,
each build job as soon as it has built its packages or wheels, without waiting for the other runners:

| Workflow | Upstream | Release |
|---|---|---|
| `audiocpp` | 0xShug0/audio.cpp releases | `audiocpp`, each asset overwritten |
| `zonos2` | Zyphra/zonos2.cpp releases | `zonos2`, each asset overwritten |
| `zonos3` | Zyphra/ZONOS3-Mini commits that change zonos3.cpp | `zonos3`, each asset overwritten |
| `torch` | pytorch, audio, torchcodec releases (torch: the newest with the Vulkan backend) | `torch`, `torchaudio`, `torchcodec`: the new wheels added; an older one deleted once e2a no longer installs it |

The version of a server package is the first line of its `NOTICE`; the workflows read it once per asset and keep it with
the asset's sha256 in the release notes, so an asset uploaded by hand is read again; one the network keeps from being
read waits for the next check, one without a readable `NOTICE` is rebuilt. A wheel's version is its name; an older
version of a wheel (same package, local tag and platform) stays as long as ebook2audiobook's `torch_matrix`, on its
default branch or its latest release, installs it, and while e2a cannot be read. The torch run's summary also says
whether e2a's vulkan row can move to the newest `+vulkan` torch: its wheels, with the torchaudio e2a pairs with it and
(macOS) a torchcodec, on every vulkan target, Apple Silicon and Windows included. A target that fails keeps its asset
and is built again the next Monday. Each workflow also runs by hand (Actions, Run workflow) with a version or `force`. While a run is not finished, a new
run of the same workflow, weekly or by hand, builds nothing and ends at its check: cancel the unfinished one first to
replace it.

Runners: each self-hosted one carries its name as a label; which target builds where is the `targets` list of each
workflow (Windows targets build with the `.cmd` scripts). The `windows-arm64-*` targets build on GitHub's own
`windows-11-arm` runner, `linux-aarch64*` and `jetson*` on its `ubuntu-24.04-arm`: a job there is stopped at 6 hours,
and nothing of it is kept for the next run. `audiocpp`, `zonos2` and `zonos3` build in one job per runner: its script
runs once with all of that runner's outdated targets (`--only "<targets>"`), so the source tree, its patches and the
tools are set up once; it stops at the first target that fails, and the packages built before it are still uploaded. On
`ubuntu-24.04-arm` each target has a job of its own. `torch` builds one job per target. The Docker targets call `sudo
docker` unless the runner runs as root. Sources and build trees stay in `~/py-pkg-build` on each runner (repository
variable `BUILD_ROOT`), on Windows in `py-pkg-build` at the root of the runner's drive (under a service's profile,
`C:\Windows\ServiceProfiles\NetworkService`, the deepest build paths pass Windows' 260 characters), the Windows tools
(CUDA, the build venv) in `<project>-tools` next to them; `BUILD_JOBS` sets `--jobs`. Windows runners: git is the one of
the runner's PATH, else Git for Windows installed for all users, else MinGit fetched once into `BUILD_ROOT\mingit`
(`.github/scripts/git.ps1`): a runner installed as a service sees neither a Git installed for one user nor a PATH
changed after the service started.
