#!/usr/bin/env bash
# Moves the default version of a project's build scripts (.sh and .cmd) from OLD to NEW once NEW's packages are
# published, so the daily check compares upstream against what the scripts build from then on.
# usage: bump.sh audiocpp|zonos2|zonos3 OLD NEW
set -euo pipefail
P="${1:?usage: $0 audiocpp|zonos2|zonos3 OLD NEW}"
OLD="${2:?usage: $0 $P OLD NEW}"
NEW="${3:?usage: $0 $P OLD NEW}"
case "$P" in
  audiocpp) DIR=audio.cpp NAME=audiocpp KEY=TAG OPT=--tag;;
  zonos2) DIR=zonos2 NAME=zonos2 KEY=TAG OPT=--tag;;
  zonos3) DIR=zonos3 NAME=zonos3 KEY=COMMIT OPT=--commit;;
  *) echo "unknown project $P (audiocpp, zonos2, zonos3)"; exit 1;;
esac
SH="$DIR/build-$NAME.sh" CMD="$DIR/build-$NAME.cmd"
re(){ printf '%s' "$1" | sed 's/[][\.*^$/]/\\&/g'; }
# only the default (TAG=${TAG:-v1.2.3}, set "TAG=v1.2.3") and the --help line naming it: the comments about what an
# older release needed stay as they are
SED="/$KEY=\|$OPT /s/$(re "$OLD")/$NEW/"
# build-zonos3.cmd's --help shows the commit shortened to 7 characters
[ "$P" = zonos3 ] && SED="$SED;/$OPT /s/$(re "${OLD:0:7}")\.\.\./${NEW:0:7}.../"
sed -i "$SED" "$SH" "$CMD"
grep -qxF "$KEY=\${$KEY:-$NEW}" "$SH" || { echo "$SH: its $KEY default is not $NEW"; exit 1; }
grep -qF "set \"$KEY=$NEW\"" "$CMD" || { echo "$CMD: its $KEY default is not $NEW"; exit 1; }
