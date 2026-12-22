# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

# Корневые SSL-сертификаты для HTTPS-запросов requests к удалённому VPS
certifi_datas = collect_data_files('certifi')

# Секретные/локальные файлы, которые НИКОГДА не должны попадать внутрь сборки
_FORBIDDEN_DATA_NAMES = {'.env', 'config.json', 'diary_client.json', 'study_diary.db'}

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=certifi_datas,
    hiddenimports=[
        'PySide6.QtCore',
        'PySide6.QtGui',
        'PySide6.QtWidgets',
        'version',
        'chat_widget',
        'updater',
        'requests',
        'requests.adapters',
        'urllib3',
        'urllib3.util.retry',
        'certifi',
        'charset_normalizer',
        'idna',
        'dotenv',
        'dotenv.main',
        'dotenv.parser',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'server',
        'server_db',
        'fastapi',
        'uvicorn',
        'starlette',
        'pydantic',
        'pydantic_core',
        'anyio',
        'h11',
        'httptools',
        'watchfiles',
        'websockets',
        'multipart',
        'python_multipart',
    ],
    noarchive=False,
    optimize=0,
)

# Дополнительная гарантия, что .env и локальная БД не вшиты в пакет
a.datas = [
    item for item in a.datas
    if not any(
        part.lower() in _FORBIDDEN_DATA_NAMES or part.lower() == 'local_data'
        for part in str(item[0]).replace('\\', '/').split('/')
    )
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='StudyDiary7',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='StudyDiary7',
)
