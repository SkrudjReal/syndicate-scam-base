"""Run the vendored metadata parsers in a bounded, disposable process."""
import json
import os
import resource
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from core.vendor.metadata_dumper import MetaDataDumper, _kv


class Engine(MetaDataDumper):
    def __init__(self):
        self.config = {'SHOW_RAW_EXIFTOOL': True}
        self._et_task = None
        self._et_reason = 'ExifTool не установлен; использованы встроенные парсеры'
        self._et_ver = 'system'
        self._et_src = 'system'

    def _s(self, key, **values):
        return self.strings[key].format(**values)

    def _telegram_blocks(self, message, media, report):
        report.add('telegram', 'Сообщение Telegram', [_kv(k, v) for k, v in message.telegram.items()])

    def _media_blocks(self, media, report):
        report.add('telegram', 'Атрибуты медиа', [_kv(k, v) for k, v in media.telegram.items()])


def inspect_file(path, metadata):
    engine = Engine()
    facts, tech, tags, parsers = engine._analyze_local(path, os.path.getsize(path), False)
    et = None
    if shutil.which('exiftool'):
        try:
            with open(Path(path).with_suffix('.exif.json'), 'wb') as output:
                result = subprocess.run(['exiftool','-j','-a','-G1','-u','-s',path],
                                        stdout=output, stderr=subprocess.DEVNULL, timeout=15)
            if result.returncode == 0:
                dump = json.loads(Path(path).with_suffix('.exif.json').read_text())
                et = {k:v for k,v in dump[0].items() if k != 'SourceFile' and not k.startswith('System:')}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    reply = SimpleNamespace(date=None, **metadata['message'])
    media = SimpleNamespace(telegram=metadata['media'], photo=SimpleNamespace(date=None))
    doc = None if metadata['kind']=='photo' else SimpleNamespace(mime_type=metadata['mime'],date=None)
    info = dict(media=media,doc=doc,filename=metadata['name'],voice=metadata['voice'],
                photo=metadata['kind']=='photo',vw=metadata['media'].get('width'),vh=metadata['media'].get('height'))
    report = engine._build_report(reply,info,metadata['kind'],metadata['name'],os.path.getsize(path),
                                  facts,tech,tags,parsers,et,False)
    return {'pages':report.rendered,'format':facts['format']}


if __name__ == '__main__':
    resource.setrlimit(resource.RLIMIT_AS,(512*1024*1024,512*1024*1024))
    resource.setrlimit(resource.RLIMIT_CPU,(20,20))
    resource.setrlimit(resource.RLIMIT_FSIZE,(4*1024*1024,4*1024*1024))
    result=inspect_file(sys.argv[1],json.loads(Path(sys.argv[2]).read_text()))
    print(json.dumps(result,ensure_ascii=False))
