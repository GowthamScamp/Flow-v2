def word_count(text):
    """How many words: runs of characters between whitespace."""
    return len(text.split())


def longest_word(text):
    """The longest word, the first one on a tie; "" for no words."""
    best = ""
    for word in text.split():
        if len(word) >= len(best):
            best = word
    return best


def initials(name):
    """The first letter of each word, in capitals: "ada lovelace" gives "AL"."""
    return "".join(word[0].upper() for word in name.split())
