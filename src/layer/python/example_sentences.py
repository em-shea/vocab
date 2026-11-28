"""Our own example sentences for HSK words (2026-11-28).

Written by AI at each word's HSK level and machine-checked in the frontend
repo (vocab-frontend-vue: v2/scripts/examples/). `data/example_sentences.json`
is copied from there by its build script: "simplified|pinyin" ->
[[simplified, traditional, pinyin, english], ...] (three per word).
Read-only; loaded once per Lambda container.
"""
import json
import os

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'example_sentences.json')
_data = None


def _table():
    global _data
    if _data is None:
        try:
            with open(_PATH, encoding='utf-8') as fh:
                _data = json.load(fh)
        except (OSError, ValueError) as e:
            print('Example sentences unavailable: ', e)
            _data = {}
    return _data


def _norm(pinyin):
    return ' '.join(str(pinyin or '').lower().split())


def examples_for(word, traditional=False):
    """[{'zh', 'pinyin', 'en'}] for a word record, or [] when there are none."""
    rows = _table().get(f"{word.get('simplified', '')}|{_norm(word.get('pinyin'))}", [])
    return [{'zh': t if traditional else s, 'pinyin': p, 'en': en} for s, t, p, en in rows]
