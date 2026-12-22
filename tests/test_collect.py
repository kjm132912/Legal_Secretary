from collect import keep_articles, search_jobs


def test_keep_articles_filters_listed_only():
    arts = [{"article": "제5조의3"}, {"article": "제5조의11"}, {"article": "제2조"}]
    assert keep_articles(arts, ("제5조의11",)) == [{"article": "제5조의11"}]


def test_keep_articles_without_filter_keeps_all():
    arts = [{"article": "제1조"}, {"article": "제2조"}]
    assert keep_articles(arts, None) == arts


def test_search_jobs_supreme_keywords_ignore_domain_setting():
    cfg = {"ref_laws": ["소액사건심판법"], "keywords": ["차용증"], "keywords_supreme": ["대여금"],
           "supreme_only": False}
    assert search_jobs(cfg) == [
        ("참조법령", {"ref_law": "소액사건심판법"}),
        ("본문키워드", {"query": "차용증", "search": 2, "supreme_only": False}),
        ("본문키워드(대법원)", {"query": "대여금", "search": 2, "supreme_only": True}),
    ]


def test_search_jobs_without_supreme_keywords():
    cfg = {"ref_laws": [], "keywords": ["모욕죄"], "supreme_only": True}
    assert search_jobs(cfg) == [("본문키워드", {"query": "모욕죄", "search": 2, "supreme_only": True})]
