python wheels and binary prebuilts not officially available.

## Daily builds

`.github/workflows/` checks every day whether upstream has a newer release than the build scripts build, and if so
builds it on the self-hosted runners and publishes it here:

| Workflow | Upstream | Publishes to |
|---|---|---|
| `audiocpp` | 0xShug0/audio.cpp releases | `audiocpp` release, same names |
| `zonos2` | Zyphra/zonos2.cpp releases | `zonos2` release, same names |
| `zonos3` | Zyphra/ZONOS3-Mini commits that change zonos3.cpp | a new `zonos3-<short commit>` release |
| `torch` | pytorch, audio, torchcodec releases (torch: the newest with the Vulkan backend) | `torch`, `torchaudio`, `torchcodec` releases, the wheels not published yet |

audiocpp, zonos2 and zonos3 publish only once every target is built, then move the default of their `.sh` and `.cmd`
to the version built (a commit by github-actions). Windows (`build-*.cmd`) and Apple Silicon packages are not built
there: the run's summary lists them. Each workflow also runs by hand (Actions, Run workflow) with a version or `force`.

Runners: each one carries its name as a label (`mac-intel`, `node117`, `node121`, `node5`, `node86`, `node1000-gpu`);
which target builds where is the `targets` list of each workflow. The Docker targets call `sudo docker` unless the
runner runs as root, so the runner's user needs sudo without a password there. `linux-x64-vulkan` needs the Vulkan
build tools on its runner, `macos-x86_64-vulkan` the LunarG Vulkan SDK (see each script's `--help`). Sources and build
trees stay in `~/py-pkg-build` on each runner (repository variable `BUILD_ROOT`); `BUILD_JOBS` sets `--jobs`.
