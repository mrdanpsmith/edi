# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for Edi. The Analysis and the onedir EXE/COLLECT step are
# shared across platforms; the binary filters, the icon/version metadata and
# the macOS BUNDLE are per-platform (PyInstaller cannot cross-compile; build
# each OS's bundle on that OS).
#
# -- Linux (see Dockerfile.pyzip) -------------------------------------------
#
# libstdc++.so.6 and libgbm.so.1 are intentionally NOT bundled: the copies from
# the Ubuntu 22.04 builder are older than the ones on newer desktops, and
# bundling them makes host Mesa/LLVM fail during dlopen -- libstdc++ with
# "GLIBCXX_x.y.z not found", and libgbm (Mesa's buffer manager) with
# "did not find extension DRI_Mesa version 1" / "EGL: Failed to initialize GBM
# device" in QtWebEngine's GPU process. The host always ships its own
# libstdc++/libgbm (glibc 2.35+ systems, plus the libgbm1 package dependency),
# so relying on them is safe.
#
# PySide6.QtQml and PySide6.QtQuick are excluded on every platform: Edi uses
# only the QtWebEngine *widgets* API (QWebEngineView/Page), never the QML API.
# QtWebEngineCore links against libQt6Qml/libQt6Quick (so those shared libs are
# still pulled in by PyInstaller's binary dependency analysis), but the Python
# modules would fire hook-PySide6.QtQml, whose collect_qtqml_files() drags in
# the ENTIRE qml/ tree (~4850 plugin files) plus every Qt library those plugins
# reference (Qt3D, QtQuick3D, QtCharts, QtGraphs, QtVirtualKeyboard, ...).
# Excluding them keeps the bundle to what WebEngine actually needs (roughly
# -120 MB smaller).

import re
import sys

a = Analysis(
    ['run_edi.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('dist', 'dist'),
        # Beside backend/shell/window.py, which finds it there.
        ('backend/shell/qwebchannel.js', 'backend/shell'),
        ('scripts/assets/app-icon.png', 'assets'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PySide6.QtQml', 'PySide6.QtQuick'],
    noarchive=False,
)

if sys.platform == 'linux':
    # Linux-only: shared-library filtering does not make sense on Windows/macOS
    # bundling (the matches are ELF sonames).
    GL_HOST_DEPS = {'libstdc++.so.6', 'libgbm.so.1'}
    a.binaries = [b for b in a.binaries if b[0] not in GL_HOST_DEPS]

    # Edi never uses the on-screen virtual keyboard; drop its input-context
    # plugin, which would otherwise drag in libQt6VirtualKeyboard and
    # libQt6VirtualKeyboardQml.
    QT_DEAD_PREFIXES = (
        'PySide6/Qt/plugins/platforminputcontexts/libqtvirtualkeyboard',
        'PySide6/Qt/lib/libQt6VirtualKeyboard',
        'libQt6VirtualKeyboard',
    )
    a.binaries = [b for b in a.binaries if not b[0].startswith(QT_DEAD_PREFIXES)]

pyz = PYZ(a.pure)

# Version for the Windows version resource and the macOS Info.plist, read from
# backend/__init__.py at spec-evaluation time so it cannot drift from the tag.
_VERSION_STR = None
if sys.platform in ('win32', 'darwin'):
    with open('backend/__init__.py', encoding='utf-8') as fh:
        _m = re.search(r'__version__ = "([^"]+)"', fh.read())
    _VERSION_STR = _m.group(1) if _m else None
# Windows' fixed version numbers and macOS's bundle versions are integers only, so
# a release candidate (1.0.0-rc.1) gives them its release's numbers (1.0.0); the
# full version stays in the strings that show it, in Edi's own About box, and in
# the macOS Info.plist's EdiVersion, which install.sh compares.
_VERSION_NUM = (_VERSION_STR or '0.0.0').split('-', 1)[0]

if sys.platform == 'win32':
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    _v4 = (*map(int, _VERSION_NUM.split('.')), 0, 0, 0, 0)[:4]

    vs_version_info = VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=_v4,
            prodvers=_v4,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        '040904B0',
                        [
                            StringStruct('CompanyName', 'Edi'),
                            StringStruct('FileDescription', 'Edi'),
                            StringStruct('FileVersion', _VERSION_STR or '0.0.0'),
                            StringStruct('InternalName', 'Edi'),
                            StringStruct('OriginalFilename', 'Edi.exe'),
                            StringStruct('ProductName', 'Edi'),
                            StringStruct('ProductVersion', _VERSION_STR or '0.0.0'),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct('Translation', [1033, 1200])]),
        ],
    )

    # QtWebEngineCore.dll's Qt dependencies are resolved on Linux via ELF
    # DT_NEEDED (which PyInstaller's binary analysis follows) but on Windows are
    # imported by Qt6WebEngineCore.dll in a way the import-table analysis misses
    # (delay-load / versioned imports). A packaged run then dies at
    # `import QtWebEngineCore` with "DLL load failed ... could not be found" even
    # though extraction succeeded. Explicitly bundle the companion set into
    # PySide6/ (deduped against what the Analysis already collected).
    import os as _os

    _pyside_dir = _os.path.dirname(__import__('PySide6').__file__)
    _webengine_companions = (
        'Qt6WebEngineCore.dll',
        'Qt6WebEngineWidgets.dll',
        'Qt6Network.dll',
        'Qt6Positioning.dll',
        'Qt6PrintSupport.dll',
        'Qt6Qml.dll',
        'Qt6QmlModels.dll',
        'Qt6QmlWorkerscript.dll',
        'Qt6Quick.dll',
        'Qt6QuickWidgets.dll',
        'Qt6WebChannel.dll',
    )
    _collected_dests = {b[0].lower() for b in a.binaries}
    for _dll in _webengine_companions:
        _dll_src = _os.path.join(_pyside_dir, _dll)
        _dest = 'PySide6/' + _dll
        if _os.path.isfile(_dll_src) and _dest.lower() not in _collected_dests:
            a.binaries.append((_dest, _dll_src, 'BINARY'))

    # Qt6Core.dll hard-imports icuuc.dll / icuin.dll (Windows' system ICU).
    # The build script stages System32's copies next to Qt6Core.dll so the Qt
    # metadata probe and the import-table analysis can resolve them; bundle
    # them so the exe also boots on any no-ICU Windows. Deduped like the
    # companion set above.
    _icu_srcs = ['icu.dll', 'icuuc.dll', 'icuin.dll']
    for _icu in _icu_srcs:
        _icu_src = _os.path.join(_pyside_dir, _icu)
        _dest = 'PySide6/' + _icu
        if _os.path.isfile(_icu_src) and _dest.lower() not in _collected_dests:
            a.binaries.append((_dest, _icu_src, 'BINARY'))

    _exe_options = dict(name='Edi', icon='scripts/assets/app-icon.ico', version=vs_version_info)

elif sys.platform == 'darwin':
    from pathlib import Path

    _icns = Path('scripts/assets/app-icon.icns')
    if not _icns.is_file():
        raise SystemExit('error: scripts/assets/app-icon.icns missing; run node scripts/generate-icon.mjs')
    _exe_options = dict(name='Edi', icon=str(_icns))

else:
    _exe_options = dict(name='edi')


def _exe(**overrides):
    """A onedir launcher: the binaries and data go in COLLECT, not the exe."""
    return EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        # Merged, not passed beside them, so an override (the twin's
        # console=True) replaces the default instead of repeating it.
        **{'console': False, **_exe_options, **overrides},
    )


# Every platform ships onedir: <name>/<name>[.exe] plus <name>/_internal. A
# onefile unpacks the whole ~430 MB bundle into a fresh temp directory on
# every launch, and the OS then re-checks those new files at their new path
# (macOS code validation, Windows Defender), so nothing is ever cached:
# measured 8-12 s on macOS and ~1.3 s on Linux before any Python ran.
executables = [_exe()]
if sys.platform == 'win32':
    # Console twin (not shipped; build-windows.ps1 deletes it after the smoke
    # test). The windowed Edi.exe puts a fatal startup error in a modal
    # dialog, which would hang a CI run; this one prints it to the job log.
    # It shares _internal, so it costs one small launcher.
    executables.append(_exe(name='Edi-selftest', console=True))

coll = COLLECT(
    *executables,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=_exe_options['name'],
)

if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='Edi.app',
        icon=str(_icns),
        bundle_identifier='com.mrdanpsmith.edi',
        info_plist={
            'CFBundleName': 'Edi',
            'CFBundleDisplayName': 'Edi',
            'CFBundleShortVersionString': _VERSION_NUM,
            'CFBundleVersion': _VERSION_NUM,
            # The full version, candidate suffix included: the bundle versions
            # above say 1.3.0 for 1.3.0-rc.1 too, so install.sh reads this one
            # to tell whether the version it is installing is already there.
            'EdiVersion': _VERSION_STR or '0.0.0',
            # PySide6 6.11's own binding modules are built for macOS 15. Raise
            # this with the PySide6 pin; scripts/check-macos-minos.sh fails the
            # build when any bundled binary needs newer than it says.
            'LSMinimumSystemVersion': '15.0',
            'NSHighResolutionCapable': True,
            'CFBundleDevelopmentRegion': 'en',
            # Markdown is Edi's document type, so Finder can offer it in
            # "Open With" and macOS can make it the default. Plain text is
            # Alternate: Edi appears in the menu without claiming every .txt.
            # The content type (not the deprecated CFBundleTypeExtensions) is
            # what Launch Services reads.
            'CFBundleDocumentTypes': [
                {
                    'CFBundleTypeName': 'Markdown Document',
                    'CFBundleTypeRole': 'Editor',
                    'LSHandlerRank': 'Default',
                    'LSItemContentTypes': ['net.daringfireball.markdown'],
                },
                {
                    'CFBundleTypeName': 'Plain Text Document',
                    'CFBundleTypeRole': 'Editor',
                    'LSHandlerRank': 'Alternate',
                    'LSItemContentTypes': ['public.plain-text'],
                },
                # Mermaid diagram files (.mmd, .mermaid). macOS has no system
                # type for them, so the declaration below supplies one. Edi is
                # their Default handler: nothing else on a stock Mac claims them.
                {
                    'CFBundleTypeName': 'Mermaid Diagram',
                    'CFBundleTypeRole': 'Editor',
                    'LSHandlerRank': 'Default',
                    'LSItemContentTypes': ['com.mrdanpsmith.edi.mermaid'],
                },
            ],
            # Safety net: macOS defines this UTI already, but importing it
            # guarantees .md/.markdown resolve to it even on a system where
            # another app has overridden or dropped the declaration.
            'UTImportedTypeDeclarations': [
                {
                    'UTTypeIdentifier': 'net.daringfireball.markdown',
                    'UTTypeDescription': 'Markdown Document',
                    'UTTypeConformsTo': ['public.plain-text'],
                    'UTTypeTagSpecification': {
                        'public.filename-extension': ['md', 'markdown'],
                    },
                },
                # Imported, not exported: Edi does not own the Mermaid format,
                # so an app that exports its own type for these extensions wins.
                {
                    'UTTypeIdentifier': 'com.mrdanpsmith.edi.mermaid',
                    'UTTypeDescription': 'Mermaid Diagram',
                    'UTTypeConformsTo': ['public.plain-text'],
                    'UTTypeTagSpecification': {
                        'public.filename-extension': ['mmd', 'mermaid'],
                    },
                },
            ],
        },
    )