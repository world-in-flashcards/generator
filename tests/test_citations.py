"""The sources a card's `#why` cites, as the links `source` lists under "Values" (ruled 2026-11-15)."""

from src import attribution, boundaries, geonames
from src.citations import Resolver, headed, values_lines


def resolver() -> Resolver:
    return Resolver(titles={("de", "13"): "Vaduz", ("enwiktionary", "7"): "Vaduz"},
                    web={"0123456789abcdef": "https://www.itu.int/e164.pdf"})


def test_each_kind_of_cite_becomes_its_link():
    r = resolver()
    got = r.links("from wiki:de:13@270 and wiki:enwiktionary:7@9; web:0123456789abcdef; geonames:3042030; "
                  "https://www.wikidata.org/wiki/Q1844 and https://en.wikipedia.org/wiki/Municipalities_of_Liechtenstein")
    assert got == [
        ("Vaduz (de.wikipedia)", "https://de.wikipedia.org/w/index.php?oldid=270"),
        ("Vaduz (en.wiktionary)", "https://en.wiktionary.org/w/index.php?oldid=9"),
        ("itu.int", "https://www.itu.int/e164.pdf"),
        ("GeoNames 3042030", "https://www.geonames.org/3042030"),
        ("Wikidata Q1844", "https://www.wikidata.org/wiki/Q1844"),
        ("Municipalities of Liechtenstein (en.wikipedia)",
         "https://en.wikipedia.org/wiki/Municipalities_of_Liechtenstein"),
    ]


def test_a_url_ending_in_a_bracket_pair_reaches_the_card_whole():
    # Not a stored Wikipedia page, so no revision repairs it: the URL itself must keep its `)`.
    r = resolver()
    got = r.links("see https://example.org/Crooked_Island_(Bahamas) and "
                  "(https://en.wikipedia.org/wiki/Free_state_(polity)).")
    assert [url for _text, url in got] == ["https://example.org/Crooked_Island_(Bahamas)",
                                           "https://en.wikipedia.org/wiki/Free_state_(polity)"]


def test_a_cite_is_listed_once_and_what_a_learner_cannot_open_is_left_out_and_counted():
    r = resolver()
    got = r.links("wiki:de:13@270, again wiki:de:13@270; web:ffffffffffffffff; data:0123456789abcdef; "
                  "https://github.com/nordmarj/geo-deck-generator/issues/15; "
                  "https://github.com/world-in-flashcards/generator/issues/2; wiki:fr:99@1")
    assert got == [("Vaduz (de.wikipedia)", "https://de.wikipedia.org/w/index.php?oldid=270"),
                   ("page 99 (fr.wikipedia)", "https://fr.wikipedia.org/w/index.php?oldid=1")]
    assert r.unresolved == {"web": 1, "private": 2}


def test_a_page_is_linked_once_at_its_newest_revision():
    r = Resolver(titles={("en", "5"): "Euro", ("fr", "6"): "Euro"})
    assert r.links("https://en.wikipedia.org/wiki/Euro, wiki:en:5@99 (Euro), then wiki:en:5@100; wiki:en:5@7; "
                   "wiki:fr:6@8") == [
        ("Euro (en.wikipedia)", "https://en.wikipedia.org/w/index.php?oldid=100"),
        ("Euro (fr.wikipedia)", "https://fr.wikipedia.org/w/index.php?oldid=8")]


def test_one_address_spelled_in_two_ways_is_one_link_and_two_pages_of_a_site_read_apart():
    r = resolver()
    assert r.links("https://a.example/caf%C3%A9/ http://www.a.example/caf\u00e9") == [
        ("a.example", "https://a.example/caf%C3%A9/")]
    assert r.links("https://www.b.example/x_1.html https://c.example/ https://b.example/caf%C3%A9?p=2") == [
        ("b.example/x_1.html", "https://www.b.example/x_1.html"), ("c.example", "https://c.example/"),
        ("b.example/caf\u00e9?p=2", "https://b.example/caf%C3%A9?p=2")]


def test_only_fields_on_the_card_are_listed_and_fields_sharing_links_go_together():
    reasons = attribution.parse("placeEng, category: per wiki:de:13@270 ;; placeOri: wiki:de:13@270 ;; "
                                "capitalEng: no cite at all ;; mem: wiki:de:13@270 ;; "
                                "* : re-keyed, https://www.wikidata.org/wiki/Q1")
    fields = {"placeEng": "Vaduz", "placeOri": "Vaduz", "category": "municipality", "capitalEng": "Vaduz",
              "mem": "", "source": "x"}
    assert values_lines(reasons, fields, resolver()) == [
        '<i>English name, Native name, Type</i>: '
        '<a href="https://de.wikipedia.org/w/index.php?oldid=270">Vaduz (de.wikipedia)</a>']


def test_a_licence_asking_for_credit_is_credited_once_and_only_for_a_shown_field():
    reasons = attribution.parse("capitalCoord: R1 picked geonames:3042030, overture:"
                                "0123abcd-0123-4567-89ab-0123456789ab agrees ;; capitalIPA: geonames:1 ;; "
                                "mem: overture:ffffffff-0123-4567-89ab-0123456789ab")
    fields = {"capitalIPA": "[vaˈduːts]", "capitalCoord": "47.141, 9.521", "mem": ""}
    lines = values_lines(reasons, fields, resolver())
    assert lines[-2:] == [geonames.ATTRIBUTION, boundaries.OVERTURE_ATTRIBUTION]
    assert sum(geonames.ATTRIBUTION in line for line in lines) == 1
    assert not any("overture:" in line for line in lines)
    assert values_lines(reasons, {"mem": "x"}, resolver()) == [boundaries.OVERTURE_ATTRIBUTION]
    assert values_lines(reasons, {"capitalEng": "Vaduz"}, resolver()) == []


def test_a_compilers_page_cited_web_resolves_to_its_url_and_the_snapshot_index_comes_first(tmp_path):
    # A Flags of the World page is cited `web:<sha16>` like a snapshot, but indexed in its own store: reading only
    # `data/web/index.tsv` would leave such cites out of the cards' `source` (39 on 2026-11-19).
    web, fotw, hotw = tmp_path / "web", tmp_path / "fotw", tmp_path / "hotw"
    for d in (web, fotw, hotw):
        d.mkdir()
    (web / "index.tsv").write_text("sha\turl\tfinal_url\n1111111111111111\thttps://a.example/x\t\n",
                                   encoding="utf-8")
    (fotw / "index.tsv").write_text(
        "url\tpage\tsha16\thttp_status\n"
        "https://www.crwflags.com/fotw/flags/mx.html\tmx\t04c2c4e817998c9f\t200\n"
        "https://b.example/shadowed\tz\t1111111111111111\t200\n"
        "https://b.example/gone\tg\t2222222222222222\t404\n", encoding="utf-8")
    (fotw / "superseded.tsv").write_text("url\tpage\tsha16\nhttps://www.crwflags.com/fotw/flags/re.html\tre\t"
                                         "3333333333333333\n", encoding="utf-8")
    (hotw / "index.tsv").write_text("title\turl\tsha16\thttp_status\nX\thttps://c.example/h\t4444444444444444\t200\n"
                                    "Y\thttps://c.example/later\t04c2c4e817998c9f\t200\n", encoding="utf-8")
    r = Resolver.load(mirror=tmp_path / "nomirror", web=web, compilers=(fotw, hotw, tmp_path / "absent"))
    assert r.web == {"1111111111111111": "https://a.example/x",
                     "04c2c4e817998c9f": "https://www.crwflags.com/fotw/flags/mx.html",
                     "3333333333333333": "https://www.crwflags.com/fotw/flags/re.html",
                     "4444444444444444": "https://c.example/h"}
    assert r.links("web:04c2c4e817998c9f; web:2222222222222222") == [
        ("crwflags.com", "https://www.crwflags.com/fotw/flags/mx.html")]
    assert r.unresolved == {"web": 1}


def test_headed_drops_an_empty_group_and_a_repeated_line():
    assert headed([("Map", ["Natural Earth", "Natural Earth"]), ("Pictures", []), ("Values", ["<i>Type</i>: x"])]) \
        == "<b>Map</b><br>Natural Earth<br><b>Values</b><br><i>Type</i>: x"
    assert headed([("Map", [])]) == ""


def test_a_bare_wikipedia_url_links_the_stored_revision():
    # A bare page link in `source` points at the live page, not the revision read (3,422 of them on 2026-11-22).
    from src.citations import wiki_page
    r = Resolver(revisions={("en", "Ciudad del Este"): ("Ciudad del Este", "123"),
                            ("en", "Kyiv"): ("Kyiv", "456")})
    assert wiki_page("https://en.wikipedia.org/wiki/Ciudad_del_Este#History") == ("en", "Ciudad del Este")
    assert wiki_page("https://en.wiktionary.org/wiki/kyiv") == ("enwiktionary", "Kyiv")
    assert wiki_page("https://en.wikipedia.org/w/index.php?oldid=9") is None
    assert r.links("https://en.wikipedia.org/wiki/Ciudad_del_Este") == [
        ("Ciudad del Este (en.wikipedia)", "https://en.wikipedia.org/w/index.php?oldid=123")]
    assert r.links("https://en.wikipedia.org/wiki/Nowhere") == [
        ("Nowhere (en.wikipedia)", "https://en.wikipedia.org/wiki/Nowhere")]


def test_a_bare_url_with_a_comma_links_its_own_page_not_the_title_before_the_comma():
    r = Resolver(revisions={("en", "Aberdeen"): ("Aberdeen", "1"),
                            ("en", "Aberdeen, Hong Kong"): ("Aberdeen, Hong Kong", "2"),
                            ("en", "Sal (island)"): ("Sal (island)", "3")})
    assert r.links("(https://en.wikipedia.org/wiki/Aberdeen,_Hong_Kong); https://en.wikipedia.org/wiki/Sal_(island).") \
        == [("Aberdeen, Hong Kong (en.wikipedia)", "https://en.wikipedia.org/w/index.php?oldid=2"),
            ("Sal (island) (en.wikipedia)", "https://en.wikipedia.org/w/index.php?oldid=3")]
    # Not stored: the link is the page as written, whole.
    assert r.links("https://en.wikipedia.org/wiki/Dog_Island,_Anguilla: the islet") == [
        ("Dog Island, Anguilla (en.wikipedia)", "https://en.wikipedia.org/wiki/Dog_Island,_Anguilla")]
