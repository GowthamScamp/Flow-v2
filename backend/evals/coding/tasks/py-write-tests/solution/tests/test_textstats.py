from textstats import initials, longest_word, word_count


def test_word_count():
    assert word_count("one two  three") == 3


def test_longest_word():
    assert longest_word("a bbb cc") == "bbb"
    assert longest_word("aa bb") == "aa"
    assert longest_word("") == ""


def test_initials():
    assert initials("ada lovelace") == "AL"
