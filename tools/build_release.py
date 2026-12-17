"""Build an allowlisted release ZIP without local reports or scratch data."""
import argparse
import hashlib
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_SHA256 = '251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45'
ROOT_FILES = [
    'INSTALL.cmd', 'DISABLE-EXPERIMENT.cmd', 'COLLECT-LOGS.cmd', 'UNINSTALL.cmd',
    'Manage.ps1', 'README.md', 'START-HERE.txt', 'TEST-RESULTS.txt', 'LICENSE',
    'DIAGNOSE.cmd', 'Diagnostic-Test.ps1',
    'THIRD-PARTY-NOTICES.md', 'requirements-dev.txt',
]
DIRECTORIES = ['advanced', 'mod', 'tests', 'tools', 'docs', 'vendor']


def build(destination):
    runtime = ROOT / 'vendor/UE4SS_v4.0.0.zip'
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != RUNTIME_SHA256:
        raise RuntimeError('Upstream runtime archive failed SHA256 verification')
    paths = [ROOT / name for name in ROOT_FILES]
    for directory in DIRECTORIES:
        paths.extend(p for p in (ROOT / directory).rglob('*')
                     if p.is_file() and '__pycache__' not in p.parts
                     and p.suffix not in {'.pyc', '.log'})
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / 'JJKNetLab.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
        for path in sorted(paths):
            relative = path.relative_to(ROOT)
            info = zipfile.ZipInfo((Path('JJKNetLab') / relative).as_posix(),
                                   date_time=(2026, 12, 17, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, path.read_bytes())
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise RuntimeError('Release archive integrity check failed')
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (destination / 'SHA256SUMS.txt').write_text(f'{digest}  JJKNetLab.zip\n', encoding='utf-8')
    print(f'Built {archive}: {len(paths)} files, {archive.stat().st_size} bytes')
    print(f'SHA256: {digest}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    build(parser.parse_args().output)
