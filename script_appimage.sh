#!/usr/bin/env bash
# Gera o AppImage do Gerador de Fotos para Corte (Linux x86_64).
# Uso: ./script_appimage.sh
# Requer: bash, curl, tar, sha256sum, dpkg-deb e python3 com venv.
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ID="com.leobelisario.GeradorFotosParaCorte"
VERSION="$(sed -n 's/.*<release version="\([^"]*\)".*/\1/p' "$BASE/flatpak/$APP_ID.metainfo.xml" | head -1)"
OUTPUT="$BASE/GeradorFotosParaCorte-$VERSION-x86_64.AppImage"
WORK="$BASE/build/appimage"
CACHE="$WORK/downloads"
APPDIR="$WORK/AppDir"

mkdir -p "$CACHE"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/opt" "$APPDIR/app"

fetch() { # url sha256 arquivo
    if ! echo "$2  $CACHE/$3" | sha256sum --check --status 2>/dev/null; then
        curl -fL --retry 3 -sS -o "$CACHE/$3" "$1"
        echo "$2  $CACHE/$3" | sha256sum --check --quiet
    fi
}

echo "==> Baixando componentes"
fetch "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz" \
    ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7 python.tar.gz
fetch "https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage" \
    ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0 appimagetool
fetch "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64" \
    2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d runtime
chmod +x "$CACHE/appimagetool"

echo "==> Python e dependências"
mkdir "$APPDIR/opt/python"
tar -xzf "$CACHE/python.tar.gz" -C "$APPDIR/opt/python" --strip-components=1
PYTHON="$APPDIR/opt/python/bin/python3"
"$PYTHON" -s -E -m pip install --quiet --no-cache-dir --only-binary=:all: \
    --disable-pip-version-check --no-warn-script-location -r "$BASE/requirements.txt"

echo "==> Removendo o que o programa não usa"
SITE="$("$PYTHON" -s -E -c 'import site; print(site.getsitepackages()[0])')"
(
    cd "$SITE/PySide6"
    rm -rf Qt/qml Qt/translations Qt/plugins/{qmltooling,qmllint,qmlls,designer,platforminputcontexts/libqtvirtualkeyboardplugin.so} \
        examples glue typesystems include doc scripts support/deploy_lib \
        assistant designer linguist lupdate lrelease balsam balsamui qmlls qmlformat qmllint \
        Qt/lib/libQt6{Quick,Qml,Designer,VirtualKeyboard,Labs}* Qt{Quick,Qml,Designer}*
)
"$PYTHON" -s -E -m pip uninstall --quiet -y pip
rm -rf "$APPDIR/opt/python"/{include,share} "$APPDIR/opt/python/lib"/{tcl*,tk*,itcl*,thread*,libtcl*,libtk*} \
    "$APPDIR/opt/python/lib/python3.13"/{test,idlelib,tkinter,ensurepip,turtledemo}

echo "==> Bibliotecas X11 que nem toda distribuição instala"
python3 -m venv "$WORK/tools"
"$WORK/tools/bin/pip" install --quiet --disable-pip-version-check patchelf==0.17.2.4
# Versões do Debian 11: rodam em qualquer distribuição com glibc 2.34 (exigida pelo Qt).
DEBIAN="https://snapshot.debian.org/archive/debian/20240801T000000Z/pool/main"
rm -rf "$WORK/xlibs"
while read -r sha path; do
    fetch "$DEBIAN/$path" "$sha" "$(basename "$path")"
    dpkg-deb -x "$CACHE/$(basename "$path")" "$WORK/xlibs"
done <<'EOF'
967eab7a4160fc1d989b9a489220174654feb4c71c02c9e95e66fea5db35a605 libx/libxcb/libxcb-xinerama0_1.14-3_amd64.deb
91d9359576312d2d868114b49d4fddeb264542fe98d5dbb7bd0b7f61cec86562 libx/libxcb/libxcb-xkb1_1.14-3_amd64.deb
c786f80d1a5405e96167ebbebdd7d100b356c0a3ae0f87fb6f65f05f2e723f72 libx/libxkbcommon/libxkbcommon-x11-0_1.0.3-2_amd64.deb
d74d0b9f0a6641b44c279644c7ac627fa7a9b92350b7c6ff37da94352885bcfc libx/libxkbcommon/libxkbcommon0_1.0.3-2_amd64.deb
4c48af51fb2ac1be0490067e7450aeda27bf6c6c395165de02199eee4835336f x/xcb-util/libxcb-util1_0.4.0-1+b1_amd64.deb
bab731cd0143303f77461dd0a03ad20807bd3d767d5d6af6a11ff99c3b7aeac3 x/xcb-util-cursor/libxcb-cursor0_0.1.1-4_amd64.deb
36a381bb18c9f349a53457c66b3d1825631f3e50c4f6c12326cf05257302172d x/xcb-util-image/libxcb-image0_0.4.0-1+b3_amd64.deb
aed1436db9a3e63b10d00c4ed16248b5c82b5dd2963a83a761f406af65eb4b49 x/xcb-util-keysyms/libxcb-keysyms1_0.4.0-1+b2_amd64.deb
be4b38a63e65c84e2f1322f044d05a9baa677e0f3dc68b742a0a109a3ff40ae9 x/xcb-util-renderutil/libxcb-render-util0_0.3.9-1+b1_amd64.deb
f323194cb04cd4e5ae064fafec39db6dcf8a431cbd65a0bc53fa6c359862d8ff x/xcb-util-wm/libxcb-icccm4_0.4.1-1.1_amd64.deb
EOF
for source_path in "$WORK"/xlibs/usr/lib/x86_64-linux-gnu/*.so.?; do
    target="$SITE/PySide6/Qt/lib/$(basename "$source_path")"
    install -m644 "$(readlink -f "$source_path")" "$target"
    "$WORK/tools/bin/patchelf" --set-rpath '$ORIGIN' "$target"
done

echo "==> Aplicativo"
for module in "$BASE"/*.py; do
    case "$(basename "$module")" in script_*) ;; *) install -m644 "$module" "$APPDIR/app/" ;; esac
done
install -Dm644 "$BASE/flatpak/$APP_ID.desktop" "$APPDIR/usr/share/applications/$APP_ID.desktop"
install -Dm644 "$BASE/flatpak/$APP_ID.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/$APP_ID.png"
install -Dm644 "$BASE/flatpak/$APP_ID.metainfo.xml" "$APPDIR/usr/share/metainfo/$APP_ID.appdata.xml"
ln -s "usr/share/applications/$APP_ID.desktop" "$APPDIR/$APP_ID.desktop"
ln -s "usr/share/icons/hicolor/256x256/apps/$APP_ID.png" "$APPDIR/$APP_ID.png"
ln -s "$APP_ID.png" "$APPDIR/.DirIcon"

mkdir -p "$APPDIR/usr/bin"
cat > "$APPDIR/usr/bin/gerador-fotos-para-corte" <<'EOF'
#!/bin/sh
ROOT="$(dirname "$(readlink -f "$0")")/../.."
# Plugins Qt de outra instalação quebrariam a versão incluída aqui.
unset QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH
exec "$ROOT/opt/python/bin/python3" -s -E "$ROOT/app/app.py" "$@"
EOF
chmod 755 "$APPDIR/usr/bin"/*
ln -s usr/bin/gerador-fotos-para-corte "$APPDIR/AppRun"

# O AppImage é somente leitura: o bytecode precisa ir pronto para abrir rápido.
"$PYTHON" -s -E -m compileall -q --invalidation-mode unchecked-hash \
    "$APPDIR/app" "$APPDIR/opt/python/lib/python3.13" || true

echo "==> Empacotando"
ARCH=x86_64 "$CACHE/appimagetool" --appimage-extract-and-run --no-appstream \
    --runtime-file "$CACHE/runtime" "$APPDIR" "$OUTPUT"
echo "Pronto: $OUTPUT"
