python wheels and binary prebuilts not officially available.

## Daily builds

`.github/workflows/` checks every day the version of each asset against upstream's newest one, builds the outdated
targets on the self-hosted runners and uploads them here:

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
and is built again the next day. Each workflow also runs by hand (Actions, Run workflow) with a version or `force`.

Runners: each one carries its name as a label; which target builds where is the `targets` list of each workflow (Windows
targets build with the `.cmd` scripts). `audiocpp`, `zonos2` and `zonos3` build in one job per runner: its script runs
once with all of that runner's outdated targets (`--only "<targets>"`), so the source tree, its patches and the tools
are set up once; it stops at the first target that fails, and the packages built before it are still uploaded. `torch`
builds one job per target. The Docker targets call `sudo docker` unless the runner runs as root. Sources
and build trees stay in `~/py-pkg-build` on each runner (repository variable `BUILD_ROOT`); `BUILD_JOBS` sets `--jobs`.

## Report mails

A run that builds (an update) reports when it starts, with the targets and their runners, and when it ends, with each
job's result and time and the link to a failed one; a run whose check fails reports too. `.github/scripts/report.py`
POSTs each report as JSON to `build_reporter.lol` (kept on the web server, outside this repository), which mails it to
`ADMIN_EMAIL` once per run. Secrets: `REPORT_URL` (its https URL) and `REPORT_KEY`, the server's `BUILD_REPORT_KEY`
(`openssl rand -hex 32`): the body is signed with it (`X-Build-Signature: sha1=<HMAC-SHA1>`: the server runs PHP 4), and
a report older than 15 minutes is refused. Without the secrets nothing is sent; a report that cannot be sent is a
warning, never a failed run. Only the GitHub-hosted jobs read the secrets: they never reach the self-hosted runners.
