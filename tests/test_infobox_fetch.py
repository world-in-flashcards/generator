"""`geo-deck --fetch-infobox`: the licence check it shares with the Commons fetch.

Every shipped picture is shareable and there is no "too simple to copyright" route (ruled
2026-10-20 and 2026-10-21 by Jens Nordmark (@nordmarj)). English Wikipedia's infoboxes name
local uploads free in the United States alone - Hong Kong's district logos among them - whose
licence record reads `PD` like any free file's; the dry run must set them aside, not stage them.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from src import cli
from src import commons
from src import infobox

EASTERN = "Eastern D.svg"          # `{{PD-ineligible-USonly}}`, as read on 2026-12-22
JEJU = "Seal of Jeju.svg"          # `{{PD}}`


class Answer:
    def __init__(self, payload):
        self.payload = payload
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class EnglishWikipedia:
    """English Wikipedia's api.php for two local uploads; Commons knows neither."""

    PAGES = {EASTERN: [commons.US_ONLY_CATEGORY], JEJU: []}

    def __init__(self):
        self.asked = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.asked.append((url, dict(params or {})))
        pages = {}
        for number, title in enumerate(params["titles"].split("|")):
            name = title.removeprefix("File:")
            if url != commons.EN_API or name not in self.PAGES:
                pages[str(-number - 1)] = {"title": title, "missing": ""}
                continue
            page = {"title": title, "imagerepository": "local", "imageinfo": [{"extmetadata": {
                "LicenseShortName": {"value": "PD"}, "UsageTerms": {"value": "Public domain"},
                "Artist": {"value": "A district council"}}}]}
            if "categories" in params.get("prop", ""):
                cats = [c for c in self.PAGES[name] if c in params.get("clcategories", "").split("|")]
                if cats:
                    page["categories"] = [{"ns": 14, "title": c} for c in cats]
            pages[str(number)] = page
        return Answer({"query": {"pages": pages}})


def offer(code, country, file):
    blank = {name: "" for name in infobox.OFFERS_COLUMNS}
    return infobox.Offer(**{**blank, "code": code, "role": "arms", "country": country, "file": file,
                            "format": "svg", "state": infobox.STATE_OFFER, "wiki": "en"})


def test_the_infobox_dry_run_sets_aside_a_file_free_in_the_united_states_alone(tmp_path, monkeypatch, capsys):
    reports, staging = tmp_path / "reports", tmp_path / "commons"
    staging.mkdir()
    infobox.write_offers([offer("HKG.2_1", "HKG", EASTERN), offer("KR-49", "KOR", JEJU)], reports)
    wiki = EnglishWikipedia()
    monkeypatch.setattr(commons.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(cli, "requests_session", lambda: wiki)
    monkeypatch.setattr(commons, "categories", lambda names, session=None: {n: [] for n in names})
    monkeypatch.setattr(infobox, "canonical", lambda names, session=None: {})
    monkeypatch.setattr(cli, "_asked_roles", lambda cfg: {})
    monkeypatch.setattr(cli, "_english_pages", lambda scope=None: {})
    monkeypatch.setattr(cli, "_national_evidence", lambda cfg, scope, pages, layers, tables: {})
    monkeypatch.setattr(cli, "_files_in_use", lambda layers, tables: {})
    for name in ("store", "stage_from_store", "add_sources", "fetch"):
        monkeypatch.setattr(commons, name, lambda *a, **k: (_ for _ in ()).throw(AssertionError(name)))
    cfg = SimpleNamespace(reports_dir=reports, notes_file=tmp_path / "regions.tsv", asset_layers=[staging])

    assert cli._fetch_infobox(cfg, [], staging, apply=False) == 0
    said = capsys.readouterr().out
    assert "2 offer(s) in 2 countries: 1 to stage" in said
    assert f"1 set aside: {commons.SET_ASIDE_US_ONLY}" in said
    rows = {r["code"]: r for r in json.loads((reports / "infobox_fetch.json").read_text(encoding="utf-8"))["rows"]}
    assert rows["HKG.2_1"]["set_aside"] == commons.SET_ASIDE_US_ONLY
    assert rows["HKG.2_1"]["detail"] == f"the file page is in {commons.US_ONLY_CATEGORY}"
    assert rows["KR-49"]["set_aside"] == ""
    assert list(staging.iterdir()) == []
