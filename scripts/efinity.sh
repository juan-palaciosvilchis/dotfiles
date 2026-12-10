#!/usr/bin/env bash
# efinity: unpack the downloaded tarball, add usb cable rules, write a launcher
set -euo pipefail

if [[ -z $TOOL_SOURCE ]]; then
  echo "efinity: download the linux tarball from the efinix support center into ~/Downloads, then rerun" >&2
  exit 3
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
echo "efinity: unpacking $TOOL_SOURCE"
tar -xjf "$TOOL_SOURCE" -C "$tmp"
setup=$(find "$tmp" -path '*/bin/setup.sh' -print -quit)
[[ -n $setup ]] || { echo "efinity: no bin/setup.sh in $TOOL_SOURCE" >&2; exit 1; }
cp -r "$(dirname "$(dirname "$setup")")"/. "$TOOL_PREFIX"/
[[ -x $TOOL_PREFIX/bin/efinity ]] || { echo "efinity: no bin/efinity in $TOOL_SOURCE" >&2; exit 1; }

# usb programming cable rules (unplug the board first)
if [[ -x $TOOL_PREFIX/bin/install_usb_driver.sh ]]; then
  sudo "$TOOL_PREFIX/bin/install_usb_driver.sh"
  sudo udevadm control --reload-rules
  sudo udevadm trigger
fi

# # efinity needs its setup.sh environment, so launch it through a wrapper
# mkdir -p "$TOOL_PREFIX/launch"
# cat > "$TOOL_PREFIX/launch/efinity" <<LAUNCH
# #!/usr/bin/env bash
# source "$TOOL_PREFIX/bin/setup.sh"
# exec "$TOOL_PREFIX/bin/efinity" "\$@"
# LAUNCH
# chmod 755 "$TOOL_PREFIX/launch/efinity"
