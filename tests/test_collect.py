from collect import keep_articles


def test_keep_articles_filters_listed_only():
    arts = [{"article": "제5조의3"}, {"article": "제5조의11"}, {"article": "제2조"}]
    assert keep_articles(arts, ("제5조의11",)) == [{"article": "제5조의11"}]


def test_keep_articles_without_filter_keeps_all():
    arts = [{"article": "제1조"}, {"article": "제2조"}]
    assert keep_articles(arts, None) == arts
