"""scripts/move_audio_to_prod.py against a fake table and fake buckets."""
import importlib.util
import os

import boto3
import pytest

_PATH = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'scripts', 'move_audio_to_prod.py')
_spec = importlib.util.spec_from_file_location('move_audio_to_prod', _PATH)
move = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(move)

OLD = move.prefix('vocab-audio-staging')
NEW = move.prefix('vocab-audio-prod')


def _word(key):
    return {'Simplified': '爱', 'Pinyin': 'ài', 'Audio file key': OLD + key if key else ''}


def _quiz_word(key):
    return {'word': {'simplified': '爱', 'audio_file_key': OLD + key}}


@pytest.fixture
def setup(dynamodb_table):
    s3 = boto3.client('s3', region_name='us-east-1')
    for b in ('vocab-audio-staging', 'vocab-audio-prod'):
        s3.create_bucket(Bucket=b)
    for k in ('audio/.a.mp3', 'audio/.b.mp3', 'audio/.c.mp3'):
        s3.put_object(Bucket='vocab-audio-staging', Key=k, Body=b'mp3', ContentType='audio/mpeg')
    t = dynamodb_table
    t.put_item(Item={'PK': 'LIST#1', 'SK': 'WORD#1', 'Word': _word('audio/.a.mp3')})
    t.put_item(Item={'PK': 'LIST#1', 'SK': 'WORD#2', 'Word': _word('')})
    t.put_item(Item={'PK': 'LIST#1', 'SK': 'DATESENT#2026-01-01', 'GSI1PK': 'x', 'GSI1SK': 'y',
                     'Word': _word('audio/.a.mp3')})
    t.put_item(Item={'PK': 'USER#u', 'SK': 'DATE#2026-01-02', 'Sentence': '我爱你', 'Word': _word('audio/.b.mp3')})
    t.put_item(Item={'PK': 'USER#u', 'SK': 'QUIZ#2026-01-03', 'Correct answers': 1, 'Quiz data': [
        {'answer_submitted': _quiz_word('audio/.b.mp3'), 'correct_answer': _quiz_word('audio/.c.mp3')}]})
    t.put_item(Item={'PK': 'USER#u', 'SK': 'USER', 'Email': 'x@example.com'})
    return t, s3


def _items(t):
    return {(i['PK'], i['SK']): i for i in t.scan()['Items']}


def test_dry_run_writes_nothing(setup, capsys):
    t, s3 = setup
    before = _items(t)
    move.run(t, s3, apply=False)
    assert _items(t) == before
    assert move.keys_in(s3, 'vocab-audio-prod') == set()
    out = capsys.readouterr().out
    assert 'pointing at vocab-audio-staging: 4' in out
    assert 'distinct objects: 3' in out
    assert 'to copy: 3' in out


def test_apply_copies_then_rewrites(setup):
    t, s3 = setup
    move.run(t, s3, apply=True)

    assert move.keys_in(s3, 'vocab-audio-prod') == {'audio/.a.mp3', 'audio/.b.mp3', 'audio/.c.mp3'}
    head = s3.head_object(Bucket='vocab-audio-prod', Key='audio/.a.mp3')
    assert head['ContentType'] == 'audio/mpeg'
    # Staging keeps its copies.
    assert len(move.keys_in(s3, 'vocab-audio-staging')) == 3

    items = _items(t)
    assert items[('LIST#1', 'WORD#1')]['Word']['Audio file key'] == NEW + 'audio/.a.mp3'
    assert items[('LIST#1', 'WORD#2')]['Word']['Audio file key'] == ''
    assert items[('LIST#1', 'DATESENT#2026-01-01')]['Word']['Audio file key'] == NEW + 'audio/.a.mp3'
    assert items[('LIST#1', 'DATESENT#2026-01-01')]['GSI1PK'] == 'x'
    assert items[('USER#u', 'DATE#2026-01-02')]['Word']['Audio file key'] == NEW + 'audio/.b.mp3'
    assert items[('USER#u', 'DATE#2026-01-02')]['Sentence'] == '我爱你'
    quiz = items[('USER#u', 'QUIZ#2026-01-03')]['Quiz data'][0]
    assert quiz['answer_submitted']['word']['audio_file_key'] == NEW + 'audio/.b.mp3'
    assert quiz['correct_answer']['word']['audio_file_key'] == NEW + 'audio/.c.mp3'
    assert items[('USER#u', 'USER')] == {'PK': 'USER#u', 'SK': 'USER', 'Email': 'x@example.com'}
    assert move.find_items(t, OLD) == []


def test_second_run_changes_nothing(setup, capsys):
    t, s3 = setup
    move.run(t, s3, apply=True)
    after = _items(t)
    move.run(t, s3, apply=True)
    assert _items(t) == after
    assert 'Nothing to do.' in capsys.readouterr().out


def test_item_changed_since_read_is_skipped(setup):
    t, s3 = setup
    found = move.find_items(t, OLD)
    t.update_item(Key={'PK': 'LIST#1', 'SK': 'WORD#1'}, UpdateExpression='SET #w.#p = :p',
                  ExpressionAttributeNames={'#w': 'Word', '#p': 'Pinyin'}, ExpressionAttributeValues={':p': 'ai4'})
    updated, skipped = move.rewrite_items(t, found, OLD, NEW)
    assert (updated, skipped) == (3, 1)
    word = _items(t)[('LIST#1', 'WORD#1')]['Word']
    assert word['Pinyin'] == 'ai4'
    assert word['Audio file key'] == OLD + 'audio/.a.mp3'


def test_no_rewrite_when_copy_fails(setup, monkeypatch):
    t, s3 = setup
    monkeypatch.setattr(move, 'copy_objects', lambda *a: 0)
    with pytest.raises(SystemExit):
        move.run(t, s3, apply=True)
    assert len(move.find_items(t, OLD)) == 4
