"""Local-only OSS signing; remote workers receive bounded object capabilities."""
import configparser
import json
from pathlib import Path
import oss2

CONFIG = json.loads((Path(__file__).resolve().parents[1] / '.local/storage.json').read_text())
BUCKET = CONFIG['bucket']
PREFIX = CONFIG['project_prefix']


def bucket():
    cfg = configparser.ConfigParser()
    cfg.read(Path.home() / '.ossutilconfig')
    c = cfg['Credentials']
    return oss2.Bucket(oss2.Auth(c['accesskeyid'], c['accesskeysecret']),
                       CONFIG['endpoint'], BUCKET)


def sign(method, key, content_type=None):
    if not key.startswith(PREFIX) or '..' in key.split('/'):
        raise ValueError('Object outside authorized project prefix')
    return bucket().sign_url(method, key, 86400,
                            headers={'Content-Type':content_type} if content_type else None)
