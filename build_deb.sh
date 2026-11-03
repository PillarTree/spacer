#!/usr/bin/env bash
# Build the Spacer greeter .deb package (Cadet packaging system).
# Usage: ./build_deb.sh
set -euo pipefail

cd "$(dirname "$0")"

VER="2.0.0"
REL="1"
PKG="spacer-greeter_${VER}-${REL}_all"
STAGE="debian/${PKG}"
OUT="spacer-greeter_${VER}-${REL}.deb"

rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN"
mkdir -p "$STAGE/usr/bin"
mkdir -p "$STAGE/usr/lib/python3/dist-packages"
mkdir -p "$STAGE/usr/share/xgreeters"
mkdir -p "$STAGE/etc/lightdm/lightdm.conf.d"
mkdir -p "$STAGE/usr/share/doc/spacer-greeter"
mkdir -p "$STAGE/usr/share/man/man1"

# --- Python package ------------------------------------------------------
cp -r spacer "$STAGE/usr/lib/python3/dist-packages/spacer"
find "$STAGE/usr/lib/python3/dist-packages/spacer" -name '__pycache__' \
    -type d -exec rm -rf {} + 2>/dev/null || true

# --- launcher ------------------------------------------------------------
cat > "$STAGE/usr/bin/spacer-greeter" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 -m spacer "$@"
EOF
chmod 755 "$STAGE/usr/bin/spacer-greeter"

# --- greeter registration + lightdm config --------------------------------
cp data/spacer-greeter.desktop "$STAGE/usr/share/xgreeters/spacer-greeter.desktop"
cp data/50-spacer.conf "$STAGE/etc/lightdm/lightdm.conf.d/50-spacer.conf"
printf '%s\n' "/etc/lightdm/lightdm.conf.d/50-spacer.conf" \
    > "$STAGE/DEBIAN/conffiles"

# --- man page ------------------------------------------------------------
cat > "$STAGE/usr/share/man/man1/spacer-greeter.1" <<'EOF'
.TH SPACER-GREETER 1 "September 2026" "spacer-greeter 1.0.4" "User Commands"
.SH NAME
spacer-greeter \- LightDM greeter written in pure Xlib
.SH SYNOPSIS
.B spacer-greeter
[\fI--config FILE\fR] [\fI--smoke\fR] [\fI--version\fR]
.SH DESCRIPTION
.B spacer-greeter
is a LightDM greeter written entirely in Python on top of python\-xlib.
.SH OPTIONS
.TP
.B \-\-config FILE
Use a custom spacer configuration file.
.TP
.B \-\-smoke
Run the user interface without a LightDM daemon.
.TP
.B \-\-version
Print the version and exit.
.SH FILES
.TP
.I /usr/share/xgreeters/spacer-greeter.desktop
Registers the greeter with LightDM.
.TP
.I /etc/lightdm/lightdm.conf.d/50-spacer.conf
Enables the greeter (greeter\-session=spacer\-greeter).
.SH AUTHOR
Spacer Developers.
EOF
gzip -9 -n -f "$STAGE/usr/share/man/man1/spacer-greeter.1"

# --- docs ----------------------------------------------------------------
cat > "$STAGE/usr/share/doc/spacer-greeter/README" <<'EOF'
Spacer - a LightDM greeter written in pure Xlib
================================================

A login screen for LightDM written entirely in Python on top of
python-xlib.

Installation already registers the greeter with LightDM.  To activate it
manually afterwards, set in /etc/lightdm/lightdm.conf.d/50-spacer.conf:

    [Seat:*]
    greeter-session=spacer-greeter

Run `spacer-greeter --smoke` to preview the UI without a LightDM daemon.
EOF
cp debian/copyright "$STAGE/usr/share/doc/spacer-greeter/copyright"
cp debian/changelog "$STAGE/usr/share/doc/spacer-greeter/changelog.Debian"
gzip -9 -n -f "$STAGE/usr/share/doc/spacer-greeter/changelog.Debian"

# --- control -------------------------------------------------------------
find "$STAGE" -type d -exec chmod 755 {} +
find "$STAGE" -type f -exec chmod 644 {} +
chmod 755 "$STAGE/usr/bin/spacer-greeter"

INSTALLED=$(du -sk "$STAGE" | awk '{print $1}')
cat > "$STAGE/DEBIAN/control" <<EOF
Package: spacer-greeter
Version: ${VER}-${REL}
Section: x11
Priority: optional
Architecture: all
Maintainer: Spacer Developers <spacer@users.noreply.github.com>
Installed-Size: ${INSTALLED}
Depends: python3 (>= 3.8), python3-customtkinter (>= 5.2.0), lightdm
Recommends: xfonts-base
Description: Spacer - a LightDM greeter written with customtkinter
 Spacer is a LightDM greeter written in Python on top of customtkinter.
 It provides a modern login screen with user selection and
 a clean, keyboard-friendly interface.
 .
 The greeter registers itself as an X greeter through
 /usr/share/xgreeters/spacer-greeter.desktop and can be enabled by
 setting 'greeter-session=spacer-greeter' in lightdm's configuration.
EOF

# --- build ---------------------------------------------------------------
dpkg-deb --build --root-owner-group "$STAGE" "$OUT"
rm -rf "$STAGE"
echo "Built: $OUT"