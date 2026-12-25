#!/usr/bin/env bash
# Install one Linux package on a clean system and check that HekmatDesk works.
# Usage: test_linux.sh deb|rpm|rpm-suse|appimage <folder with packages> <version>
# Run by the hekmat-test-linux job; needs sudo (deb), Docker (rpm) and FUSE-less AppImage support.
set -euo pipefail
kind=$1 dir=$(realpath "$2") version=$3
base=$dir/HekmatDesk-$version-x86_64
server=desk.aryatag.ir
server_ip=192.0.2.10 # stand-in address (TEST-NET-1), see block_server
mkdir -p shots
# The plugins find the bundled Flutter engine only through the app that loads them, so give ldd its path.
check_libs='lib=/usr/share/hekmatdesk/lib; if LD_LIBRARY_PATH=$lib ldd /usr/share/hekmatdesk/hekmatdesk $lib/*.so | grep "not found"; then exit 1; fi'
fail() { echo "::error::$kind: $*"; exit 1; }

# Test machines must not register themselves on our server, so its name points to a stand-in address
# here. The counter of the first rule (the ID server's port) also proves that the app connects by name.
block_server() {
  echo "$server_ip $server" | sudo tee -a /etc/hosts >/dev/null
  sudo iptables -I OUTPUT -d "$server_ip" -j DROP
  sudo iptables -I OUTPUT -d "$server_ip" -p udp --dport 21116 -j DROP
}
server_attempts() { sudo iptables -nvxL OUTPUT | awk '/dpt:21116/ {print $1; exit}'; }

# Start the app on a virtual screen and look for a HekmatDesk window.
check_window() {
  # libegl1 + Mesa: every desktop has them, the CI machines do not
  sudo apt-get install -y xvfb openbox xdotool imagemagick dbus-x11 libegl1 libgl1 libgl1-mesa-dri >/dev/null
  Xvfb :99 -screen 0 1280x800x24 & sleep 2
  export DISPLAY=:99
  openbox & sleep 1
  dbus-launch --exit-with-session "$@" >app.log 2>&1 &
  local found=""
  for _ in $(seq 30); do
    found=$(xdotool search --onlyvisible --class hekmatdesk 2>/dev/null | head -1) && [ -n "$found" ] && break
    sleep 1
  done
  sleep 8 # let the first frame and the ID/password show up
  import -window root "shots/$kind.png" || true
  tail -30 app.log
  [ -n "$found" ] || fail "no HekmatDesk window appeared"
  xdotool search --onlyvisible --class hekmatdesk >/dev/null || fail "the window closed again"
}

case $kind in
deb)
  block_server
  sudo apt-get update -y >/dev/null
  sudo apt-get install -y "$base.deb"
  [ "$(hekmatdesk --version | tail -1)" = "$version" ] || fail "wrong version: $(hekmatdesk --version)"
  [ ! -e /usr/bin/rustdesk ] && [ ! -e /usr/share/rustdesk ] || fail "uses RustDesk's paths"
  bash -c "$check_libs" || fail "missing libraries"
  sleep 5
  systemctl is-enabled hekmatdesk && systemctl is-active hekmatdesk || fail "service is not running"
  check_window hekmatdesk
  for _ in $(seq 30); do [ "$(server_attempts)" -gt 0 ] && break; sleep 1; done
  echo "packets to $server: $(server_attempts)"
  [ "$(server_attempts)" -gt 0 ] || fail "never contacted $server"
  sudo apt-get remove -y hekmatdesk
  ! systemctl is-active hekmatdesk || fail "service still runs after removal"
  [ ! -e /usr/bin/hekmatdesk ] || fail "files left after removal"
  ;;
rpm | rpm-suse)
  if [ "$kind" = rpm ]; then
    image=fedora:latest install="dnf install -y systemd desktop-file-utils >/dev/null; dnf install -y /p/${base##*/}.rpm" remove="dnf remove -y hekmatdesk"
  else
    image=opensuse/tumbleweed:latest remove="zypper -n remove hekmatdesk"
    # the package scripts need these two; an installed system always has them
    install="zypper -n install systemd desktop-file-utils >/dev/null; zypper -n install --allow-unsigned-rpm /p/${base##*/}-suse.rpm"
  fi
  # no network to our server: the container only runs --version
  docker run --rm -v "$dir:/p:ro" "$image" bash -euc "
    $install
    [ \"\$(hekmatdesk --version | tail -1)\" = '$version' ]
    $check_libs
    test -f /etc/systemd/system/hekmatdesk.service
    test -f /usr/share/applications/hekmatdesk.desktop
    test ! -e /usr/share/rustdesk
    $remove
    test ! -e /usr/bin/hekmatdesk" || fail "install test failed on $image"
  ;;
appimage)
  block_server
  sudo apt-get update -y >/dev/null
  chmod +x "$base.AppImage"
  export APPIMAGE_EXTRACT_AND_RUN=1
  "$base.AppImage" --version | tee version.txt
  grep -qx "$version" version.txt || fail "wrong version"
  check_window "$base.AppImage"
  ;;
*) fail "unknown package kind" ;;
esac
echo "$kind OK"
