# PyInstaller recipe, used by build.bat
import re
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

with open('src/__init__.py', encoding='utf-8') as f:
    version = re.search(r'__version__ = "([\d.]+)"', f.read()).group(1)
numbers = tuple(int(n) for n in (version + '.0.0.0').split('.')[:4])

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable('040904B0', [
            StringStruct('ProductName', 'TouchFleet'),
            StringStruct('FileDescription', 'TouchFleet'),
            StringStruct('FileVersion', version),
            StringStruct('ProductVersion', version),
            StringStruct('OriginalFilename', 'TouchFleet.exe'),
        ])]),
        VarFileInfo([VarStruct('Translation', [0x409, 1200])]),
    ],
)

a = Analysis(
    ['src/main.py'],
    pathex=['.'],
    datas=[
        ('third_party/scrcpy', 'third_party/scrcpy'),
        ('assets/icon.ico', 'assets'),
        ('LICENSE', '.'),
        ('THIRD_PARTY_NOTICES.md', '.'),
    ],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='TouchFleet',
    icon='assets/icon.ico',
    version=version_info,
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name='TouchFleet', upx=False)
