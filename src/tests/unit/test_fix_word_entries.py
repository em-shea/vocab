"""scripts/fix_word_entries.py against a fake table: only the wrong records change."""
import importlib.util
import os

_PATH = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'scripts', 'fix_word_entries.py')
_spec = importlib.util.spec_from_file_location('fix_word_entries', _PATH)
fix_word_entries = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fix_word_entries)

HSK5 = fix_word_entries.LIST_BY_LEVEL[5]
HSK6 = fix_word_entries.LIST_BY_LEVEL[6]


def _word(table, list_id, word_id, simplified, pinyin, definition, sk='WORD#'):
    table.put_item(Item={'PK': f'LIST#{list_id}', 'SK': f'{sk}{word_id}', 'Word': {
        'Word id': word_id, 'Simplified': simplified, 'Traditional': simplified, 'Pinyin': pinyin,
        'Definition': definition, 'HSK Level': '6', 'Audio file key': 'a.mp3'}})


def test_fixes_only_the_wrong_records(dynamodb_table):
    table = dynamodb_table
    _word(table, HSK6, 'K', '扛', 'gāng', 'to raise aloft with both hands')
    _word(table, HSK5, 'J5', '尽量', 'jìn liàng', 'to the full')
    _word(table, HSK6, 'J6', '尽量', 'jǐn liàng', 'as much as possible; to the greatest extent')
    _word(table, HSK6, 'X', '兴隆', 'Xīng lóng', 'Xinglong county in Chengde 承德 Chéng dé, Hebei')
    _word(table, HSK6, 'C', '馋', 'chán', 'slander; defame; misrepresent; to speak maliciously')
    _word(table, HSK6, 'A', '挨', 'ái', 'to suffer from')
    # A past send keeps its copy of the old entry.
    _word(table, HSK6, '2026-01-01', '扛', 'gāng', 'to raise aloft with both hands', sk='DATESENT#')

    found = fix_word_entries.plan(table)
    assert sorted(i['SK'] for _, i in found) == ['WORD#C', 'WORD#J5', 'WORD#K', 'WORD#X']
    assert fix_word_entries.apply(table, found) == 4

    def word(list_id, sk):
        return table.get_item(Key={'PK': f'LIST#{list_id}', 'SK': sk})['Item']['Word']

    assert word(HSK6, 'WORD#K')['Pinyin'] == 'káng'
    assert word(HSK6, 'WORD#K')['Audio file key'] == 'a.mp3'
    assert word(HSK5, 'WORD#J5') == {**word(HSK5, 'WORD#J5'), 'Pinyin': 'jǐn liàng',
                                    'Definition': 'as much as possible; to the greatest extent'}
    assert word(HSK6, 'WORD#C')['Definition'].startswith('gluttonous')
    assert word(HSK6, 'WORD#X')['Pinyin'] == 'xīng lóng'
    assert word(HSK6, 'WORD#A')['Pinyin'] == 'ái'
    assert word(HSK6, 'DATESENT#2026-01-01')['Pinyin'] == 'gāng'
    # Running again finds nothing.
    assert fix_word_entries.plan(table) == []


def test_reports_fixes_with_no_record_and_never_overwrites_a_later_edit(dynamodb_table):
    table = dynamodb_table
    _word(table, HSK6, 'Y', '熨', 'yù', 'reconciled; smooth')
    _word(table, HSK6, 'W', '井', 'jǐng', 'well (for water); neat; orderly')
    found = fix_word_entries.plan(table)
    assert [i['SK'] for _, i in found] == ['WORD#Y']
    missing = {f['word'] for f in fix_word_entries.unmatched(table, found)}
    assert '粉色' in missing and not missing & {'熨', '井'}

    # Someone edits the record between the read and the write.
    _word(table, HSK6, 'Y', '熨', 'yù', 'edited by hand')
    assert fix_word_entries.apply(table, found) == 0
    assert table.get_item(Key={'PK': f'LIST#{HSK6}', 'SK': 'WORD#Y'})['Item']['Word']['Definition'] == 'edited by hand'


def test_every_fix_changes_something_and_is_listed_once():
    fixes = fix_word_entries.FIXES
    assert len({(f['word'], f['level']) for f in fixes}) == len(fixes)
    assert all(f['old'] != f['new'] and f['new']['english'] and f['new']['pinyin'] for f in fixes)
