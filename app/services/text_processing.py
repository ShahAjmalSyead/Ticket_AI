import re

# Common words that carry no meaning for search. "not" and "cannot" are kept on purpose,
# because negation changes the meaning of a support question.
STOPWORDS = frozenset(
    """
    a an the and or of to in on for with at by from as is are was were be been being
    it its this that these those i me my we our you your they them their he she his her
    do does did so if then than there here what which who how why when where please
    hi hello thanks thank can could would should will just some any am im
    """.split()
)

_WORD = re.compile(r"[a-z0-9]+")


def stem(word: str) -> str:
    """A very small stemmer: 'charged' -> 'charg', 'payments' -> 'payment'.

    It only needs to match the same word in different forms, not produce real words.
    """
    if len(word) > 4 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 4 and word.endswith("ed"):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    if len(word) > 4 and word.endswith("e"):
        word = word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    """Lower-case words, without stopwords, in stemmed form."""
    return [stem(word) for word in _WORD.findall(text.lower()) if word not in STOPWORDS]
