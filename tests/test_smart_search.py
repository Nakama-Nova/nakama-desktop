from services.smart_search import smart_match, smart_score


def test_smart_match_tokens_subsequence_and_typo():
    assert smart_match("teak 6", "6-Seater Burma Teak Dining Table")
    assert smart_match("rmsh", "Ramesh", "9876543210")
    assert smart_match("ganesh", "Painted Ganesha Wood Carving")
    assert not smart_match("marble", "6-Seater Burma Teak Dining Table")


def test_smart_score_ranks_exact_and_prefix_higher():
    exact = smart_score("teak door", "Teak Door")
    multi = smart_score("teak door", "Carved Burma Teak Temple Door Frame")
    fuzzy = smart_score("teak door", "Tk Dr")
    assert exact > multi > fuzzy
