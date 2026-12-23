from collect import keep_articles, procedure_rows, search_jobs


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


def test_procedure_rows_keeps_chosen_articles_with_domains():
    import config
    arts = [{"article": "제230조", "citation": "형사소송법 제230조"}, {"article": "제1조", "citation": "형사소송법 제1조"}]
    rows = procedure_rows("형사소송법", arts)
    assert [r["article"] for r in rows] == ["제230조"]                  # 고른 조문만
    assert rows[0]["domains"] == config.PROCEDURE_DOMAINS["형사소송법"]   # 형사 절차는 형사 분야에만
    civil = procedure_rows("민사조정법", [{"article": "제2조", "citation": "민사조정법 제2조"}])
    assert civil[0]["domains"] == list(config.DOMAINS)                   # 지정이 없으면 전체 분야
