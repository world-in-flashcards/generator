"""A page's markup in a quotation, as a reader of the page sees it."""

import pytest

from src import wikiquote

plain = wikiquote.plain


@pytest.mark.parametrize("quotation, text", [
    ("the maximum depth, reached in the [[Okinawa Trough]], is {{convert|2716|m|ft}}",
     "the maximum depth, reached in the Okinawa Trough, is 2716 m"),
    ("is a [[Federal subjects of Russia|federal subject]] (an [[oblast]])", "is a federal subject (an oblast)"),
    ("'''Malampa''' i ''provins''", "Malampa i provins"),
    ("[[States of India|state]]s", "states"),
    ("the site [https://a.example/x of the town] says", "the site of the town says"),
    ("Aragonese<ref name=\"a\">{{cite web|title=Ley 3/2013}}</ref> and Catalan<ref name=b/>", "Aragonese and Catalan"),
    ("one of the four<!--VD, GE, NE, JU--> cantons", "one of the four cantons"),
    ("Zeya<br/>Reservoir&nbsp;&ndash; 1579&nbsp;km<sup>2</sup>", "Zeya Reservoir – 1579 km²"),
    ("capital = [[File:Arms of A.svg|20px]] [[Cobán]]", "capital = Cobán"),
])
def test_links_styles_notes_and_entities(quotation, text):
    assert plain(quotation) == text


@pytest.mark.parametrize("quotation, text", [
    ("{{convert|53|km2}}", "53 km2"),
    ("{{convert|1,250|km2|sqmi|0|abbr=on}}", "1,250 km2"),
    ("{{convert|order=flip|802|ft|m|abbr=on}}", "802 ft"),
    ("{{Convert|37|-|40|m|ft|0|abbr=on}}", "37–40 m"),
    ("between {{convert|2000|and|6000|km2|mi2}}", "between 2000 and 6000 km2"),
    ("{{cvt|630|mi2}}", "630 sq mi"),
    ("{{cvt|−28|m|ft|0}}", "−28 m"),
])
def test_a_measure_is_the_source_s_own_number_and_unit(quotation, text):
    assert plain(quotation) == text


@pytest.mark.parametrize("quotation, text", [
    ("{{langx|ar|عِبْرِي|ʿIbrī}}", "Arabic: عِبْرِي, romanized: ʿIbrī"),
    ("{{lang|ja|大分県}}", "大分県"),
    ("{{lang-rus|Москва|r=Moskva|p=mɐˈskva|a=Москва.ogg}}", "Russian: Москва, romanized: Moskva, IPA: [mɐˈskva]"),
    ("{{native name|fr|Terres australes}}", "Terres australes (French)"),
    ("{{lang-zh|s=银川|p=Yínchuān|l=Silver River}}", "simplified Chinese: 银川; pinyin: Yínchuān; lit. 'Silver River'"),
    ("{{IPA|es|sonsoˈnate}}", "Spanish pronunciation: [sonsoˈnate]"),
    ("{{IPA|nl|maːˈstrɪxt|lang|145 Maastricht.ogg}}", "Dutch: [maːˈstrɪxt]"),
    ("{{IPA|prs|kʰɑːˈbʊl|pron}}", "pronounced [kʰɑːˈbʊl]"),
    ("{{IPAc-en|audio=En-au-Canberra-ACT.ogg|ˈ|k|æ|n|b|r|ə}}", "/ˈkænbrə/"),
    ("{{IPAc-cmn|AUD|Zh-Beijing.ogg|b|ei|3|.|j|ing|1}}", "[pèɪ.tɕíŋ]"),
    ("{{IPAc-yue|w|ong|4|.|d|aai|6|.|s|in|1}}", "[wɔŋ˩.taj˨.sin˥]"),
    ("{{hlist|[[Hindi]]|[[Indian English|English]]}}", "Hindi · English"),
    ("{{coord|22|54|40|S|43|12|20|W|region:BR-RJ}}", "22°54′40″S 43°12′20″W"),
    ("[[Bangkok]]{{efn|Officially {{lang|th|Krung Thep}}}}", "Bangkok [note: Officially Krung Thep]"),
    ("Павлодар {{Pronunciation|Kk-pavlodar.ogg|listen}}; a city", "Павлодар; a city"),
])
def test_a_template_reads_as_the_page_shows_it(quotation, text):
    assert plain(quotation) == text


@pytest.mark.parametrize("quotation, text", [
    ("is the capital of the [[Mexico|Mexica", "is the capital of the Mexica"),
    ("capitals in China|capital]] of [[Shaanxi]]", "capital of Shaanxi"),
    ("e-date=13 June 2015}}</ref> is the capital", "is the capital"),
    ("'''Bern''' ({{IPAc-en|", "Bern ("),
    ("{{langx|ar|المنطقة الشرقية", "Arabic: المنطقة الشرقية"),
])
def test_a_quotation_cut_inside_markup_keeps_its_text(quotation, text):
    assert plain(quotation) == text


@pytest.mark.parametrize("quotation", [
    "{{FIAV|111110}}",                                         # a template with no reading
    "{{IPAc-mh|harnhew}}",
    "{{convert|about|ten|m}}",                                 # one it knows, used in a way it does not
    "|fr|dɛmbeni}}; also",                                     # the template's name is not in the quotation
    "{{IPA|lv|",                                               # nothing would be left
    "<type> of <state>",
])
def test_what_has_no_certain_reading_stays_as_written(quotation):
    assert plain(quotation) == quotation


def test_an_unread_template_leaves_the_rest_plain():
    assert plain("[[Port-Louis]] ({{en langue|mfe|Porlwi}}) est la '''capitale'''") == \
        "Port-Louis ({{en langue|mfe|Porlwi}}) est la capitale"


@pytest.mark.parametrize("quotation", ["", "-", "wiki:en:3@9", "a  b ", "AT&T's 5 < 6", "x[1] {y} | z", "NL-LI placeOri"])
def test_a_quotation_without_markup_is_untouched(quotation):
    assert plain(quotation) == quotation
