{
  lib,
  python3Packages,
  qt6,
  wayland,
  libxkbcommon,
  kdePackages,
}:

let
  # The custom launcher bypasses buildPythonApplication's generated wrapper,
  # so use a Python interpreter that already contains the runtime packages.
  python = python3Packages.python.withPackages (ps: with ps; [
    pyside6
    pillow
    numpy
    opencv4
    onnxruntime
    huggingface-hub
    transformers
    tokenizers
    torch
  ]);
in
python3Packages.buildPythonApplication rec {
  pname = "dataset-studio";
  version = "2.17.2";

  src = ./.;
  format = "other";

  dontBuild = true;
  dontCheck = true;

  # Keep the Qt stack coherent and native Wayland. No X11/XCB packages.
  buildInputs = [
    qt6.qtbase
    qt6.qtwayland
    wayland
    libxkbcommon
    # The Plasma widget style (menus, drop-downs, buttons drawn like the desktop). Loaded through
    # QT_PLUGIN_PATH below; if it cannot be loaded the app falls back to Fusion, as before.
    kdePackages.breeze
    # Icons (folder icons in the directory strip, menu icons) and the SVG plugin that reads them.
    kdePackages.breeze-icons
    qt6.qtsvg
  ];

  # This is a Python launcher, so the Qt hook cannot discover it as an ELF
  # executable. We provide the small launcher explicitly below.
  dontWrapQtApps = true;

  installPhase = ''
    runHook preInstall

    install -Dm644 main.py \
      $out/libexec/dataset-studio/main.py
    cp -r app $out/libexec/dataset-studio/app

    install -Dm644 packaging/dataset-studio.desktop \
      $out/share/applications/dataset-studio.desktop

    install -Dm644 CHANGELOG.md \
      $out/share/doc/dataset-studio/CHANGELOG.md

    install -Dm644 packaging/dataset-studio.png \
      $out/share/icons/hicolor/512x512/apps/dataset-studio.png

    for size in 16 22 24 32 48 64 128 256; do
      install -Dm644 "packaging/dataset-studio-$size.png" \
        "$out/share/icons/hicolor/''${size}x''${size}/apps/dataset-studio.png"
    done

    substituteInPlace $out/libexec/dataset-studio/app/core.py \
      --replace-fail \
        '@DATASET_STUDIO_VERSION@' \
        '${version}' \
      --replace-fail \
        '@DATASET_STUDIO_ICON@' \
        "$out/share/icons/hicolor/512x512/apps/dataset-studio.png"

    substituteInPlace $out/libexec/dataset-studio/main.py \
      --replace-fail \
        '#!/usr/bin/env python3' \
        '#!${python.interpreter}'

    # Use the final Nix-store executable path in the desktop entry. This is
    # substituted only after the desktop file has been installed, avoiding
    # the previous install-order failure.
    substituteInPlace $out/share/applications/dataset-studio.desktop \
      --replace-fail \
        'Exec=dataset-studio' \
        "Exec=$out/bin/dataset-studio" \
      --replace-fail \
        'Icon=dataset-studio' \
        "Icon=$out/share/icons/hicolor/512x512/apps/dataset-studio.png"

    install -d $out/bin
    cat > $out/bin/dataset-studio <<EOF
#!/bin/sh
export XDG_DATA_DIRS="$out/share\''${XDG_DATA_DIRS:+:\$XDG_DATA_DIRS}"
export DATASET_STUDIO_EXECUTABLE="$out/bin/dataset-studio"
export QT_QPA_PLATFORM="wayland"
# Dataset Studio is a native Wayland application. Qt's host-portal registry
# lookup can race KDE's desktop-file cache for Nix-store applications and
# emits a non-fatal "App info not found" warning. Portal integration is not
# required by this Qt Widgets application, so disable that registration path.
export QT_NO_XDG_DESKTOP_PORTAL="1"
# KDE's KWindowSystem provides the blur-behind request used by the optional blurred
# window background (Settings > Appearance). Loaded on demand through ctypes.
export QT_PLUGIN_PATH="${kdePackages.breeze}/lib/qt-6/plugins:${qt6.qtsvg}/lib/qt-6/plugins\''${QT_PLUGIN_PATH:+:\$QT_PLUGIN_PATH}"
export DATASET_STUDIO_ICON_PATH="${kdePackages.breeze-icons}/share/icons"
export DATASET_STUDIO_KWINDOWSYSTEM_LIB="${kdePackages.kwindowsystem}/lib/libKF6WindowSystem.so.6"
exec ${python.interpreter} "$out/libexec/dataset-studio/main.py" "\$@"
EOF
    chmod 755 $out/bin/dataset-studio

    runHook postInstall
  '';

  meta = {
    description = "Image and caption editor for AI datasets";
    platforms = lib.platforms.linux;
    mainProgram = "dataset-studio";
  };
}
