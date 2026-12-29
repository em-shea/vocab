import datetime
from typing import List, Dict, Optional
from dataclasses import dataclass

@dataclass
class Subscription:
    list_name: str
    unique_list_id: str
    list_id: str
    character_set: str
    status: str
    date_subscribed: str

@dataclass
class Word:
    word_id: str
    simplified: str
    traditional: str
    pinyin: str
    definition: str
    audio_file_key: str
    difficulty_level: str
    hsk_level: str

@dataclass
class VocabList:
    list_id: str
    words: List[Word]

@dataclass
class ReviewWord:
    list_id: str
    date_sent: str
    word: Dict[str, Word]

@dataclass
class QuizQuestionData:
    answer_submitted: ReviewWord
    correct_answer: ReviewWord
    test_set: Dict[str, str]
    was_answer_correct: bool

@dataclass
class Quiz:
    quiz_id: str
    date_created: datetime.datetime
    list_id: str
    character_set: str
    quiz_data: List[QuizQuestionData]
    question_quantity: int
    correct_answers: int
    # The time it was saved ('2026-12-29T20:00:05Z'); date_created is only the day.
    # Tells a quiz from before the day's word was sent (20:00 UTC) from one after.
    # None on quizzes saved before 2026-12-29. Not read from quiz_id: its clock was
    # two hours off on GitHub's servers.
    created_at: Optional[str] = None

@dataclass
class Sentence:
    sentence_id: str
    sentence: str
    date_created: str
    list_id: str
    character_set: str
    word: Dict[str, Word]

@dataclass
class Writing:
    # A word whose characters the user practised writing on the site.
    list_id: str
    word_id: str
    date_created: str
    character_set: str = ''

@dataclass
class User:
    email_address: str
    user_id: str
    # How study content renders: 'simplified' or 'traditional'.
    character_set_preference: str
    user_alias: str
    user_alias_pinyin: str
    user_alias_emoji: str
    # Which language the interface is written in: 'en' or 'cn'. A separate axis
    # from character_set_preference - a learner can read an English interface
    # while studying traditional characters. Defaults for records written before
    # the field existed.
    language_preference: str = 'en'
    subscriptions: Optional [List[Subscription]] = None
    quizzes: Optional [List[Quiz]] = None
    sentences: Optional [List[Sentence]] = None
    writings: Optional [List[Writing]] = None
    date_created: Optional [datetime.datetime] = None
    # Opt-in public profile and leaderboard entry (public_profile_service).
    public_profile: bool = False
    public_handle: Optional [str] = None
    founding_tester: bool = False
    # Standalone feature announcement emails (not the daily email or its
    # announcement card). On unless the learner turns them off in profile
    # settings (Emily, 2026-11-30). Any sender of those emails must check it.
    feature_updates: bool = True
    # The daily word email. Off once the learner gets today's words as a push
    # notification instead (the app's "Turn on" card, Emily, 2026-12-11), or
    # by the switch in profile settings. List subscriptions stay as they are:
    # the push notification is built from them.
    daily_email: bool = True
    # False from sign-up until the learner first signs in with an emailed code,
    # which proves the address is theirs. Sign-up is public, so without this a
    # bot could put anyone's address on the daily email (it did, from 2026-12-15).
    # Records from before this field existed have no attribute and count as
    # confirmed: ~140 long-time subscribers never signed in to the web app.
    email_confirmed: bool = True
    # The quiz page's settings (Emily, 2026-12-29): list_id, date_range,
    # question_quantity and writing. None until the learner first sets them.
    quiz_settings: Optional [dict] = None
    # Where they last used the app, such as 'Europe/London'. None until it says.
    time_zone: Optional [str] = None
