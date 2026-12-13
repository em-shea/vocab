"""scripts/make_everyone_public.py against a fake table: everyone ends up public
and named; names already chosen and handles already held are kept."""
import importlib.util
import os

_PATH = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'scripts', 'make_everyone_public.py')
_spec = importlib.util.spec_from_file_location('make_everyone_public', _PATH)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


def _user(table, sub, **attrs):
    table.put_item(Item={'PK': f'USER#{sub}', 'SK': f'USER#{sub}', 'GSI1PK': 'USER', 'GSI1SK': f'USER#{sub}',
                         'Email address': f'{sub}@test.com', **attrs})


def _get(table, pk):
    return table.get_item(Key={'PK': pk, 'SK': pk}).get('Item')


def test_names_and_publishes_everyone_once(dynamodb_table):
    t = dynamodb_table
    _user(t, 'a', **{'User alias': 'Not set', 'User alias pinyin': 'Not set'})
    _user(t, 'b', **{'User alias': '小安', 'User alias pinyin': 'xiǎo ān', 'Public profile': False, 'Public handle': 'bbbbbbbb'})
    _user(t, 'c', **{'User alias': '小卞', 'User alias pinyin': 'xiǎo biàn', 'Public profile': True, 'Public handle': 'cccccccc'})
    # A subscription item shares GSI1PK 'USER' and must be skipped.
    t.put_item(Item={'PK': 'USER#a', 'SK': 'LIST#x#SIMPLIFIED', 'GSI1PK': 'USER', 'GSI1SK': 'USER#a#LIST#x'})

    found = list(script.users(t))
    assert sorted(i['PK'] for i in found) == ['USER#a', 'USER#b', 'USER#c']

    for item in found:
        if script.unnamed(item):
            assert script.give_name(t, item['PK'], {'character': '小常', 'pinyin': 'xiǎo cháng'})
        if item.get('Public profile') is not True:
            script.make_public(t, item)

    a, b, c = (_get(t, f'USER#{s}') for s in 'abc')
    assert a['User alias'] == '小常' and a['Public profile'] is True and len(a['Public handle']) == 8
    assert _get(t, 'PUBLIC#' + a['Public handle'])['Cognito id'] == 'a'
    # A chosen name stays; an existing handle is reused.
    assert b['User alias'] == '小安' and b['Public profile'] is True and b['Public handle'] == 'bbbbbbbb'
    assert _get(t, 'PUBLIC#bbbbbbbb')['Public profile'] is True
    assert c == {**c, 'User alias': '小卞', 'Public handle': 'cccccccc'}
    # A name set meanwhile is never overwritten.
    assert not script.give_name(t, 'USER#b', {'character': '小蔡', 'pinyin': 'xiǎo cài'})
    assert _get(t, 'USER#b')['User alias'] == '小安'
