#!/usr/bin/env bash
# What the daily build workflows build: the newest upstream release of a project, against what its build script
# builds now (its default). Writes key=value lines to $GITHUB_OUTPUT (stdout when run by hand).
#   latest.sh audiocpp|zonos2|zonos3   build=true when upstream is newer than the script's default
#   latest.sh torch                    matrix = the $TARGETS whose wheels of the newest versions are not published yet
# env: GH_TOKEN (gh), VERSION (a tag, zonos3: a full commit, built instead of the newest one), FORCE=true (build even when
#      up to date), REPO (this repository, default $GITHUB_REPOSITORY); torch: TARGETS (JSON list of {target, runner,
#      plat}), PYS (default 3.12), TORCH / AUDIO / CODEC (versions instead of the newest ones)
set -euo pipefail
P="${1:?usage: $0 audiocpp|zonos2|zonos3|torch}"
VERSION="${VERSION:-}"
FORCE="${FORCE:-false}"
REPO="${REPO:-${GITHUB_REPOSITORY:-ROBERT-MCDOWELL/py-pkg}}"
out(){ echo "$1=$2" >> "${GITHUB_OUTPUT:-/dev/stdout}"; }
summary(){ echo "$*"; echo "$*" >> "${GITHUB_STEP_SUMMARY:-/dev/null}"; }
newer(){ # version $1 is newer than $2 (v prefix allowed)
  [ "${1#v}" != "${2#v}" ] && [ "$(printf '%s\n%s\n' "${1#v}" "${2#v}" | sort -V | tail -1)" = "${1#v}" ]
}
default(){ # the default of $2 in build script $1, the VAR=${VAR:-value} line
  local v
  v="$(sed -n "s/^$2=\${$2:-\(.*\)}\$/\1/p" "$1")"
  [ -n "$v" ] || { echo "$1: no $2=\${$2:-...} line" >&2; exit 1; }
  echo "$v"
}
latest_tag(){ gh api "repos/$1/releases/latest" --jq .tag_name; }
case "$P" in
  audiocpp|zonos2)
    case "$P" in
      audiocpp) SCRIPT=audio.cpp/build-audiocpp.sh UP=0xShug0/audio.cpp TITLE=Audio.cpp;;
      zonos2) SCRIPT=zonos2/build-zonos2.sh UP=Zyphra/zonos2.cpp TITLE=Zonos2.cpp;;
    esac
    CURRENT="$(default "$SCRIPT" TAG)"
    LATEST="$(latest_tag "$UP")"
    if [ -n "$VERSION" ]; then V="v${VERSION#v}"; else V="$LATEST"; fi
    BUILD=false
    if [ "$FORCE" = true ] || { [ -n "$VERSION" ] && [ "$V" != "$CURRENT" ]; } || { [ -z "$VERSION" ] && newer "$LATEST" "$CURRENT"; }; then BUILD=true; fi
    out script "$SCRIPT"; out flag --tag; out dir "$V"
    # same names in the same release: e2a downloads them from there (the release notes name the version they are)
    out release "$P"; out title "$TITLE"; out notes "$V";;
  zonos3)
    SCRIPT=zonos3/build-zonos3.sh UP=Zyphra/ZONOS3-Mini
    CURRENT="$(default "$SCRIPT" COMMIT)"
    # zonos3.cpp has no release tags: its newest version is the newest ZONOS3-Mini commit that changes what
    # zonos3-server is built from (servers/ggml with its ggml submodule, zyphra-textnorm, and the registries and the
    # OpenAPI spec it embeds), not every commit of the repository
    LATEST="$(for p in servers/ggml third_party/zyphra-textnorm model/src/zonos3/registries servers/api/openapi.json; do
      gh api "repos/$UP/commits?path=$p&per_page=1" --jq '.[0] | "\(.commit.committer.date) \(.sha)"'
    done | sort | tail -1 | cut -d' ' -f2)"
    [ -n "$LATEST" ] || { echo "no commit found in $UP"; exit 1; }
    V="${VERSION:-$LATEST}"
    [[ "$V" =~ ^[0-9a-f]{40}$ ]] || { echo "zonos3 builds a full 40 character commit, not $V"; exit 1; }
    # ahead (or rewritten upstream: diverged, or the old commit gone) of the scripts' commit, not behind it
    STATUS="$(gh api "repos/$UP/compare/$CURRENT...$LATEST" --jq .status 2>/dev/null || echo unknown)"
    BUILD=false
    if [ "$FORCE" = true ] || { [ -n "$VERSION" ] && [ "$V" != "$CURRENT" ]; }; then BUILD=true; fi
    if [ -z "$VERSION" ]; then case "$STATUS" in ahead|diverged|unknown) BUILD=true;; esac; fi
    out script "$SCRIPT"; out flag --commit; out dir "${V:0:7}"
    # a release of its own per commit (zonos3/README.md): the server refuses GGUFs of another schema and e2a downloads
    # a package once per URL, so packages of a new commit over the old names would break the installs on the old weights
    out release "zonos3-${V:0:7}"; out title "Zonos3.cpp ${V:0:7}"
    out notes "zonos3.cpp (ZONOS3-Mini ${V:0:7}) packages for e2a's zonos3 engine, built from $V";;
  torch)
    PYS="${PYS:-3.12}"
    assets(){ gh api "repos/$REPO/releases/tags/$1" --jq '.assets[].name' 2>/dev/null || true; }
    A_TORCH="$(assets torch)"; A_AUDIO="$(assets torchaudio)"; A_CODEC="$(assets torchcodec)"
    CURRENT="$(printf '%s\n' "$A_TORCH" | sed -n 's/^torch-\([0-9.]*\)+vulkan-.*/\1/p' | sort -V | tail -1)"
    if [ -z "${TORCH:-}" ]; then
      # the newest torch release that still has the Vulkan backend (build-torch-vulkan.sh stops on one without it)
      TORCH="$CURRENT"
      for t in $(gh api "repos/pytorch/pytorch/releases?per_page=30" --jq '.[] | select((.draft or .prerelease) | not) | .tag_name' | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sed 's/^v//' | sort -Vr); do
        [ -z "$CURRENT" ] || newer "$t" "$CURRENT" || break
        if gh api "repos/pytorch/pytorch/contents/aten/src/ATen/native/vulkan?ref=v$t" --silent 2>/dev/null; then TORCH="$t"; break; fi
        echo "::warning::torch $t has no Vulkan backend (aten/src/ATen/native/vulkan): not built"
      done
      [ -n "$TORCH" ] || { echo "no torch release with the Vulkan backend found"; exit 1; }
    fi
    AUDIO="${AUDIO:-$(latest_tag pytorch/audio)}"; AUDIO="${AUDIO#v}"
    CODEC="${CODEC:-$(latest_tag meta-pytorch/torchcodec)}"; CODEC="${CODEC#v}"
    TORCH="${TORCH#v}"
    MATRIX="[]"
    while read -r e; do
      T="$(jq -r .target <<<"$e")"; PLAT="$(jq -r .plat <<<"$e")"
      miss=""
      for py in $PYS; do
        tag="cp${py/./}"
        grep -qxF "torch-$TORCH+vulkan-$tag-$tag-$PLAT.whl" <<<"$A_TORCH" || miss="$miss torch"
        grep -qxF "torchaudio-$AUDIO+vulkan-$tag-$tag-$PLAT.whl" <<<"$A_AUDIO" || miss="$miss torchaudio"
        grep -qxF "torchcodec-$CODEC+vulkan-$tag-$tag-$PLAT.whl" <<<"$A_CODEC" || miss="$miss torchcodec"
      done
      if [ "$FORCE" = true ] || [ -n "$miss" ]; then
        if [ -n "$miss" ]; then summary "- $T: building, not published:$miss"; else summary "- $T: building (forced)"; fi
        MATRIX="$(jq -c --argjson e "$e" '. + [$e]' <<<"$MATRIX")"
      else
        summary "- $T: up to date"
      fi
    done < <(jq -c '.[]' <<<"${TARGETS:?TARGETS is not set}")
    summary "torch $TORCH (newest published +vulkan: ${CURRENT:-none}), torchaudio $AUDIO, torchcodec $CODEC, python $PYS"
    out torch "$TORCH"; out audio "$AUDIO"; out codec "$CODEC"; out matrix "$MATRIX"
    if [ "$MATRIX" = "[]" ]; then out build false; else out build true; fi
    exit 0;;
  *) echo "unknown project $P (audiocpp, zonos2, zonos3, torch)"; exit 1;;
esac
out current "$CURRENT"; out version "$V"; out build "$BUILD"
if [ "$BUILD" = true ]; then
  summary "$P: the scripts build $CURRENT, upstream's newest is $LATEST: building $V"
else
  summary "$P: up to date, the scripts build $CURRENT, upstream's newest is $LATEST"
fi
