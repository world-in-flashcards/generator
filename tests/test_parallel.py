"""Fanning the renderer out across processes without changing what it produces."""

from pathlib import Path

from src.cli import MAX_WORKERS, _render_all, _worker_count
from src.config import RunConfig
from src.workers import RenderJob, store_for


def test_worker_count_never_exceeds_the_work():
    # Eight processes for two regions would pay eight dataset loads to save one render.
    assert _worker_count(None, 2) <= 2
    assert _worker_count(8, 1) == 1


def test_worker_count_respects_an_explicit_request():
    assert _worker_count(1, 50) == 1  # --jobs 1 stays serial
    assert _worker_count(3, 50) == 3


def test_worker_count_is_capped():
    # A default that grows with the machine would oversubscribe the cores.
    assert _worker_count(None, 500) <= MAX_WORKERS
    assert _worker_count(0, 10) == 1  # never zero, whatever is asked for


def test_nothing_to_render_starts_no_pool():
    assert _render_all([], workers=8) == {}


def test_workers_never_download(tmp_path):
    """The parent fetches during validation; a worker that fetched would race its
    siblings over the same partial file."""
    config = RunConfig(data_dir=tmp_path)
    assert store_for(config).allow_download is False


def test_a_store_is_built_once_per_process(tmp_path):
    # Loading the datasets is the expensive part of a worker's life; a render is cheap
    # by comparison, so the store has to outlive the job.
    config = RunConfig(data_dir=tmp_path)
    assert store_for(config) is store_for(RunConfig(data_dir=tmp_path))


def test_a_job_carries_only_what_can_cross_a_process_boundary(tmp_path):
    import pickle

    job = RenderJob(
        code="FIN",
        level=0,
        country="FIN",
        out_path=str(tmp_path / "FIN-m.png"),
        config=RunConfig(data_dir=tmp_path),
    )
    restored = pickle.loads(pickle.dumps(job))
    assert restored.region.value == "FIN"
    assert restored.region.is_country
    assert Path(restored.out_path).name == "FIN-m.png"


def test_subdivision_sources_are_read_per_country(tmp_path):
    from src.config import load_subdivision_sources

    path = tmp_path / "sources.toml"
    path.write_text('default = "gadm"\n[country]\nFIN = "ne"\ndeu = "ne"\n', encoding="utf-8")
    default, sources = load_subdivision_sources(path)

    assert default == "gadm"
    assert sources["FIN"] == "ne"
    assert sources["DEU"] == "ne"  # keys normalise to upper case

    config = RunConfig(subdivision_default=default, subdivision_sources=sources)
    assert config.subdivision_source("FIN") == "ne"
    assert config.subdivision_source("KEN") == "gadm"  # unlisted falls back


def test_a_missing_sources_file_means_all_gadm(tmp_path):
    from src.config import load_subdivision_sources

    assert load_subdivision_sources(tmp_path / "absent.toml") == ("gadm", {})


def test_a_config_naming_a_sources_file_that_is_absent_is_refused(tmp_path):
    """The lenient default is right for a project with no policy file and wrong for a
    config that points at one. `sources_file` is resolved against the config's own
    directory, so a config.toml copied elsewhere would lose every per-country source,
    the no_subdivisions list and gadm_adm1_stale at once - and render GADM for all of
    them without a word."""
    import pytest

    config = tmp_path / "config.toml"
    config.write_text('[subdivisions]\nsources_file = "sources.toml"\n', encoding="utf-8")
    with pytest.raises(FileNotFoundError) as caught:
        RunConfig.load(config)

    message = str(caught.value)
    assert "sources.toml" in message  # the path it looked for
    assert str(tmp_path) in message  # resolved against the config's own directory
    assert "config.toml" in message  # and which config asked for it


def test_a_config_naming_no_sources_file_still_defaults_to_gadm(tmp_path):
    """Nothing named it, so nothing is missing: all-GADM is a reasonable project default
    and stays unrefused. Only an explicit name that does not resolve is an error."""
    config = tmp_path / "config.toml"
    config.write_text('[deck]\nname = "Test"\n', encoding="utf-8")

    cfg = RunConfig.load(config)
    assert cfg.subdivision_default == "gadm"
    assert cfg.subdivision_sources == {}


def test_a_named_sources_file_that_is_there_is_read(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('[subdivisions]\nsources_file = "sources.toml"\n', encoding="utf-8")
    (tmp_path / "sources.toml").write_text(
        'default = "gadm"\nno_subdivisions = ["MLI"]\n'
        '[country]\nESP = "ovt"\n[gadm]\nadm1_not_current = ["FIN"]\n',
        encoding="utf-8",
    )

    cfg = RunConfig.load(config)
    assert cfg.subdivision_source("ESP") == "ovt"
    assert cfg.no_subdivisions == {"MLI"}
    assert cfg.gadm_adm1_stale == {"FIN"}


def test_an_unknown_source_is_rejected_loudly(tmp_path):
    import pytest

    from src.config import load_subdivision_sources

    path = tmp_path / "sources.toml"
    path.write_text('default = "gadm"\n[country]\nFIN = "osm"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="must be one of"):
        load_subdivision_sources(path)


def test_geoboundaries_is_a_recognised_source(tmp_path):
    from src.config import load_subdivision_sources

    path = tmp_path / "sources.toml"
    path.write_text('default = "ne"\n[country]\nKEN = "gb"\n', encoding="utf-8")
    default, sources = load_subdivision_sources(path)
    config = RunConfig(subdivision_default=default, subdivision_sources=sources)
    assert config.subdivision_source("KEN") == "gb"


def test_from_config_hands_over_the_whole_policy(tmp_path):
    """The bare constructor defaults to GADM for every country, which looks exactly like a
    right answer. `gadm_adm1_stale` is the argument the near-miss drops: thirteen call
    sites passed the other three and left it out, so level 2 would have framed a card on a
    first level nobody had said was stale."""
    from src.boundaries import BoundaryStore

    cfg = RunConfig(
        data_dir=tmp_path,
        subdivision_default="ne",
        subdivision_sources={"ESP": "ovt", "BFA": "cod"},
        no_subdivisions={"MLI"},
        gadm_adm1_stale={"FIN"},
        eez_path=tmp_path / "zones.zip",
    )
    store = BoundaryStore.from_config(cfg)

    assert store.data_dir == tmp_path
    assert store.subdivision_default == "ne"
    assert store.subdivision_source("ESP") == "ovt"
    assert store.subdivision_source("BFA") == "cod"
    assert store.subdivision_source("KEN") == "ne"     # a country with no row takes the default
    assert store.no_subdivisions == {"MLI"}
    assert store.gadm_adm1_stale == {"FIN"}
    assert store.eez_path == tmp_path / "zones.zip"
    assert store.allow_download is False     # `src.fetch` gets the data, a build never


def test_from_config_lets_a_reader_refuse_downloads(tmp_path):
    """--wikipedia and --pronunciation read the mirror and never fetch, whatever the
    config allows."""
    from src.boundaries import BoundaryStore

    cfg = RunConfig(data_dir=tmp_path, allow_download=True)
    assert BoundaryStore.from_config(cfg, allow_download=False).allow_download is False
    assert BoundaryStore.from_config(cfg).allow_download is True


def test_the_real_config_routes_spain_and_burkina_faso_off_gadm():
    """The end-to-end check: the committed config plus the committed source file must put
    Spain on Overture (GADM makes Ceuta and Melilla one unit) and Burkina Faso on COD-AB
    (only OCHA has its 2025 regions). Reads the committed files, not a fixture, because
    the defect being guarded against is these two drifting apart."""
    from src.boundaries import BoundaryStore

    store = BoundaryStore.from_config(RunConfig.load(Path("config.toml")))
    assert store.subdivision_source("ESP") == "ovt"
    assert store.subdivision_source("BFA") == "cod"
    assert "MLI" not in store.no_subdivisions  # COD-AB draws Mali's subdivisions


def test_the_policy_summary_says_when_there_is_no_policy(tmp_path):
    """A store built bare reports it, so the all-GADM case is stated in a log rather than
    inferred from a card that looks plausible."""
    from src.boundaries import BoundaryStore

    bare = BoundaryStore(tmp_path).subdivision_policy()
    assert "default gadm" in bare
    assert "no per-country sources" in bare

    cfg = RunConfig(data_dir=tmp_path, subdivision_sources={"ESP": "ovt", "NAM": "ovt", "KEN": "gb"},
                    no_subdivisions={"MLI"})
    described = BoundaryStore.from_config(cfg).subdivision_policy()
    assert "2 ovt" in described and "1 gb" in described
    assert "1 with no subdivisions" in described


def test_workers_get_a_store_carrying_the_policy(tmp_path):
    config = RunConfig(data_dir=tmp_path, subdivision_default="ne", subdivision_sources={"KEN": "gb"})
    assert store_for(config).subdivision_source("KEN") == "gb"
    # A different policy is a different store, not a cached one with the wrong sources.
    other = RunConfig(data_dir=tmp_path, subdivision_default="gadm")
    assert store_for(other) is not store_for(config)


def test_the_source_policy_applies_without_a_run_config(tmp_path, monkeypatch):
    # The policy file sits at the project root and looks authoritative. Ignoring it,
    # `geo-deck FIN --level 1` with no --config would use GADM for everything, which for
    # Finland means the provinces abolished in 2010.
    from src.config import RunConfig

    monkeypatch.chdir(tmp_path)
    assert RunConfig.load(None).subdivision_source("FIN") == "gadm"     # no policy file: all GADM
    (tmp_path / "subdivision_sources.toml").write_text(
        'default = "gadm"\n\n[country]\nFIN = "ne"\n', encoding="utf-8"
    )
    cfg = RunConfig.load(None)
    assert cfg.subdivision_source("FIN") == "ne"
    assert cfg.subdivision_source("FRA") == "gadm"


# --- geoBoundaries shapeISO ---------------------------------------------------
#
# Measured across all 198 ADM1 files: 16 countries cannot be addressed by code at all
# (11 have no shapeISO, and CHL/CHN/ESP/OMN/MCO put the ISO3 country code on every
# feature, so a non-empty check passes and then collapses the country onto one key),
# and 8 store a multipart region as several features sharing one code.


def _gb_file(tmp_path, iso3, rows):
    import geopandas as gpd
    from shapely.geometry import box

    directory = tmp_path / "geoboundaries"
    directory.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame(
        {
            "shapeISO": [r[0] for r in rows],
            "shapeName": [r[1] for r in rows],
            "geometry": [box(i, i, i + 1, i + 1) for i in range(len(rows))],
        },
        crs="EPSG:4326",
    ).to_file(directory / f"geoBoundaries-{iso3}-ADM1.geojson", driver="GeoJSON")


def _gb_store(tmp_path):
    from src.boundaries import BoundaryStore

    return BoundaryStore(tmp_path, allow_download=False)


def test_multipart_features_sharing_a_code_are_dissolved(tmp_path, monkeypatch):
    # Mexico, Ecuador, Malta and Latvia among others. Without dissolving, looking the
    # code up returns a frame of parts rather than one region. The fixture's Malta has none
    # of the real file's rows, so the swap repair for MT-61/MT-63 is off here.
    from src import boundaries

    monkeypatch.setattr(boundaries, "GB_SWAPPED_GEOMETRY", {})
    _gb_file(tmp_path, "MLT", [("MT-01", "Attard"), ("MT-02", "Balzan"), ("MT-02", "Balzan")])
    gdf = _gb_store(tmp_path).admin1_gb("MLT")
    assert gdf.index.is_unique
    assert len(gdf) == 2
    assert gdf.loc["MT-02"].geometry.geom_type in {"Polygon", "MultiPolygon"}


def test_the_country_code_on_every_feature_is_not_an_address(tmp_path):
    # China's 34 provinces all carry shapeISO "CHN". Failing loudly beats collapsing
    # them onto one key.
    import pytest

    _gb_file(tmp_path, "CHN", [("CHN", "Anhui"), ("CHN", "Beijing")])
    with pytest.raises(LookupError, match="no ISO 3166-2 codes"):
        _gb_store(tmp_path).admin1_gb("CHN")


def test_near_iso_codes_are_recovered_from_the_countrys_alpha2():
    # Five shapes across geoBoundaries, all the correct code with the prefix or hyphen
    # missing. Recovered mechanically, not by a table of exceptions.
    from src.boundaries import normalise_iso3166_2 as n

    assert n("BE-BRU", "BEL", "BE") == "BE-BRU"  # already right
    assert n("BRU", "BEL", "BE") == "BE-BRU"  # no prefix at all
    assert n("EC", "ZAF", "ZA") == "ZA-EC"  # ditto, and not Ecuador
    assert n("KP01", "PRK", "KP") == "KP-01"  # no hyphen
    assert n("ZW10", "ZWE", "ZW") == "ZW-10"
    assert n("SYR-DI", "SYR", "SY") == "SY-DI"  # alpha-3 prefix
    assert n("AF_KAN", "AFG", "AF") == "AF-KAN"  # wrong separator
    assert n("CF=OP", "CAF", "CF") == "CF-OP"


def test_a_null_marker_never_becomes_a_subdivision_code():
    # "NA" is two characters and would otherwise be prefixed into a plausible-looking
    # "AU-NA" - the same R null marker that put a phantom region in GADM's GBR.
    from src.boundaries import normalise_iso3166_2 as n

    assert n("NA", "AUS", "AU") == ""
    assert n("N/A", "LBN", "LB") == "N/A"  # not a marker we know; rejected as unmatched
    assert n("", "AUS", "AU") == ""


def test_the_countrys_own_code_is_never_made_to_look_like_a_subdivision():
    # China puts "CHN" on all 34 provinces; turning that into "CN-CHN" would make an
    # unaddressable country look addressable and collapse it onto one key.
    from src.boundaries import normalise_iso3166_2 as n

    assert n("CHN", "CHN", "CN") == "CHN"
    assert n("CN", "CHN", "CN") == "CN"


def test_a_region_without_a_code_fails_rather_than_vanishing(tmp_path):
    # Iran's Tehran and Benin's Kouffo have no shapeISO. Filtering them out silently would
    # give `--level 1` a set with a province missing and no warning.
    import pytest

    _gb_file(tmp_path, "IRN", [("IR-01", "Markazi"), (None, "Tehran")])
    with pytest.raises(LookupError, match="Tehran"):
        _gb_store(tmp_path).admin1_gb("IRN")


def test_a_failed_render_hands_back_the_maps_that_were_drawn(monkeypatch):
    # One card's refusal must not cost the maps drawn before it: the caller records them, then raises the failure.
    import pytest

    from src import cli

    def fake(job):
        if job.code == "B":
            raise LookupError("B refuses")
        return job.code, {"drawn": job.code}

    monkeypatch.setattr(cli, "render_one", fake)
    monkeypatch.setattr(cli, "_report", lambda *a: None)
    jobs = [RenderJob(code=c, level=0, country=c, out_path=f"{c}.svg", config=None) for c in "AB"]
    with pytest.raises(cli.RenderFailed) as failed:
        _render_all(jobs, workers=1)
    assert failed.value.finished == {"A": {"drawn": "A"}}
    assert isinstance(failed.value.error, LookupError)


def test_a_failed_question_map_set_hands_back_the_sets_that_were_drawn(monkeypatch):
    # One set's refusal (an unlisted odd tile) must not cost the sets drawn beside it: the build records them.
    import pytest
    from types import SimpleNamespace

    from src import cli, questionmaps

    def fake(job):
        if job.stem == "B":
            raise questionmaps.OddTileUnlisted("B refuses")
        return {"drawn": job.stem}

    monkeypatch.setattr(questionmaps, "render_question", fake)
    jobs = [SimpleNamespace(stem=s) for s in "ABC"]
    with pytest.raises(cli.RenderFailed) as failed:
        cli._render_questions(jobs, workers=1)
    assert failed.value.finished == [("A", {"drawn": "A"})]
    assert isinstance(failed.value.error, questionmaps.OddTileUnlisted)


def _timed_store(tmp_path):
    """A configuration whose prepared store took these seconds over its entries."""
    import json

    config = RunConfig(build_dir=tmp_path / "build" / "media")
    for kind, name, total in (("country", "AAA", 1.0), ("supply", "AAA", 0.5), ("country", "BBB", 40.0),
                              ("country", "BBB-l2", 20.0)):
        path = tmp_path / "build" / "store" / kind / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"seconds": {"total": total}}), encoding="utf-8")
    return config


class _Pool:
    """A pool that runs each task as it is submitted, and keeps what it was given."""

    given: list = []

    def __init__(self, max_workers):
        _Pool.given = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def submit(self, work, batch):
        from concurrent.futures import Future

        _Pool.given.append(batch)
        future = Future()
        future.set_result([(getattr(job, "stem", None) or job.code, {"drawn": True}) for job in batch])
        return future


def _question_jobs(config):
    """A small and a large country, a tier with tiles, two countries the store has no entry of, and a region map."""
    from src.codes import Level
    from src.questionmaps import QuestionJob

    def job(stem, iso3, level=Level.ADM1.value, how=None, cards=3, **more):
        return QuestionJob(stem, iso3, iso3, level, {}, tuple(range(cards)), "", config, how=how, level=level, **more)

    return [job("AAA", "AAA", cards=90), job("BBB", "BBB"),
            job("BBB-l2", "BBB", how={"X": "tile", "Y": "tile", "Z": "whole"}), job("CCC", "CCC", cards=5),
            job("CCD", "CCD", cards=6), job("M49-001", "AAA", Level.COUNTRY.value, members=("AAA", "BBB"))]


def test_the_question_maps_start_largest_first_and_come_back_in_job_order(tmp_path, monkeypatch):
    from src import cli

    monkeypatch.setattr(cli, "ProcessPoolExecutor", _Pool)
    jobs = _question_jobs(_timed_store(tmp_path))
    done = cli._render_questions(jobs, workers=2)
    assert [job.stem for batch in _Pool.given for job in batch] == ["BBB-l2", "M49-001", "BBB", "AAA", "CCD", "CCC"]
    assert done == [(job.stem, {"drawn": True}) for job in jobs]


def test_the_maps_start_with_the_country_the_store_took_longest_over(tmp_path, monkeypatch):
    # AAA has the most cards, BBB the longest coast; CCC and DDD, which the store has no entry of, go by their cards.
    from src import cli

    monkeypatch.setattr(cli, "ProcessPoolExecutor", _Pool)
    monkeypatch.setattr(cli, "_report", lambda *a: None)
    config = _timed_store(tmp_path)
    jobs = [RenderJob(code=f"{c}-{i}", level=1, country=c, out_path="", config=config)
            for c, n in (("AAA", 5), ("CCC", 2), ("BBB", 2), ("DDD", 3)) for i in range(n)]
    done = _render_all(jobs, workers=2)
    assert [batch[0].country for batch in _Pool.given] == ["BBB", "AAA", "DDD", "CCC"]
    assert list(done) == [job.code for job in jobs]
