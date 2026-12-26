import os
import tempfile
from pathlib import Path

ROOT = Path(os.getenv('LOCALAPPDATA') or os.getenv('XDG_CONFIG_HOME') or Path.home() / '.config') / 'bili-dl-agent'
COOKIE = ROOT / 'session.txt'


def save(cookie):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=ROOT, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(cookie)
            f.close()
            tmp.replace(COOKIE)
        finally:
            tmp.unlink(missing_ok=True)


def load():
    try:
        return COOKIE.read_text(encoding='utf8').strip()
    except OSError:
        return ''


def clear():
    COOKIE.unlink(missing_ok=True)
