"""Short Chinese definitions for HSK words, for immersion (中文) mode emails
(Emily, 2026-11-29).

`data/cn_definitions.json` and `data/cn_definitions_trad.json` are copies of
the frontend's v2/src/data/cn-definitions(-trad).json (vocab-frontend-vue;
see its scripts/cn-definitions/README.md). Keys match the site's
cnDefinitionFrom(): "simplified|pinyin|english" for a word and reading that
appears twice with different senses, otherwise "simplified|pinyin".
Read-only; each file is loaded once per Lambda container, on first use.
"""
import json
import os

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
_FILES = {False: 'cn_definitions.json', True: 'cn_definitions_trad.json'}
_tables = {}


def _table(traditional):
    if traditional not in _tables:
        try:
            with open(os.path.join(_DIR, _FILES[traditional]), encoding='utf-8') as fh:
                _tables[traditional] = json.load(fh)
        except (OSError, ValueError) as e:
            print('Chinese definitions unavailable: ', e)
            _tables[traditional] = {}
    return _tables[traditional]


def _norm(pinyin):
    return ' '.join(str(pinyin or '').lower().split())


def definition_for(word, traditional=False):
    """The Chinese definition for a word record, or '' when there is none
    (e.g. a word from a user's own list): the caller keeps the English."""
    table = _table(traditional)
    key = f"{word.get('simplified', '')}|{_norm(word.get('pinyin'))}"
    return table.get(f"{key}|{word.get('definition', '')}") or table.get(key) or ''
