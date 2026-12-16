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
targets build with the `.cmd` scripts). The Docker targets call `sudo docker` unless the runner runs as root. Sources
and build trees stay in `~/py-pkg-build` on each runner (repository variable `BUILD_ROOT`); `BUILD_JOBS` sets `--jobs`.

## Mail

A run that builds (an update) mails when it starts, with the targets and their runners, and when it ends, with each
job's result and time and the link to a failed one; a run whose check fails mails too. Repository variables `SMTP_HOST`
(e.g. `smtp.gmail.com`) and `SMTP_PORT` (465: SSL, any other: STARTTLS; default 465), secrets `SMTP_USER`,
`SMTP_PASSWORD` (Gmail: an app password), `MAIL_TO` (comma separated) and `MAIL_FROM` (default `SMTP_USER`). Without
`SMTP_HOST` or `MAIL_TO` no mail is sent; a mail that cannot be sent is a warning, never a failed run. The mails go
from the GitHub-hosted jobs only: the secrets never reach the self-hosted runners.
