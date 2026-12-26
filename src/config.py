"""Run configuration: everything that is not a region code.

Policy lives here rather than in code - output paths, deck name, render constants,
and the English-name override table. A run is fully described by a config file plus a
code list, which is what makes runs repeatable.
"""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import level0 as level0_mod
from .assets import DEFAULT_ASSET_SPEC, AssetSpec
from wif_map.render import DEFAULT_SPEC, RenderSpec
from . import datasets

DEFAULT_SOURCES_FILE = "subdivision_sources.toml"
DEFAULT_LEVEL0_FILE = level0_mod.DEFAULT_FILE
DEFAULT_NOTES_FILE = "assets/notes/regions.tsv"
DEFAULT_STATUS_FILE = "assets/notes/status.toml"
DEFAULT_TYPES_FILE = "assets/notes/types.tsv"
DEFAULT_ASSETS_DIR = "assets/media"
SUBDIVISION_SOURCES = ("gadm", "ne", "gb", "gb2", "ovt", "ovt2", "cod", "wb")


def load_subdivision_sources(path: Path) -> tuple[str, dict[str, str]]:
    """Read the per-country subdivision-source file.

    An absent file means all-GADM, which is the right answer for a project with no policy
    file at all and the wrong one for a config that *names* a file that is not there.
    This loader cannot tell those apart - it is handed a path either way - so the second
    case is refused in `RunConfig.load`, which is where the distinction is visible.
    """
    if not Path(path).exists():
        return "gadm", {}
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    default = str(data.get("default", "gadm"))
    sources = {str(k).upper(): str(v).lower() for k, v in data.get("country", {}).items()}

    unknown = {c: v for c, v in sources.items() if v not in SUBDIVISION_SOURCES}
    if default not in SUBDIVISION_SOURCES or unknown:
        bad = ", ".join(f"{c}={v}" for c, v in sorted(unknown.items())) or f"default={default}"
        raise ValueError(
            f"{path}: source must be one of {', '.join(SUBDIVISION_SOURCES)} ({bad})"
        )
    return default, sources


def load_no_subdivisions(path: Path) -> set[str]:
    """Countries whose subdivisions are stale in *every* dataset.

    Not a tier disagreement and not an ISO artefact: no source has the current set, so any
    card would teach a division that no longer exists. Refused at every level rather than
    rendered wrongly.
    """
    if not Path(path).exists():
        return set()
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    return {str(c).upper() for c in data.get("no_subdivisions", [])}


def load_gadm_adm1_stale(path: Path) -> set[str]:
    """Countries whose GADM first level is not the current administrative set.

    Level 2 takes its whole lineage from GADM - the parent it is framed on and the peers
    it is tinted against - so a stale first level makes a level-2 card place its answer
    inside a region that no longer exists. Being stale is a judgement, not something a
    row count can show (France's 13 GADM regions differ from Natural Earth's 101
    departements without either being out of date), so it is recorded as data here.
    """
    if not Path(path).exists():
        return set()
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    return {str(c).upper() for c in data.get("gadm", {}).get("adm1_not_current", [])}


@dataclass
class RunConfig:
    deck_name: str = "World in Flashcards::Regions"
    apkg_path: Path = Path("out/World_in_Flashcards.apkg")
    manifest_path: Path = Path("out/manifest.json")
    # Each map also written as `<code>-m.svg` beside its PNG, from the same figure (`media.svg_twin`). In no deck:
    # a note names the PNG.
    svg_maps: bool = False
    # The maps' format in the deck (ruled 2026-11-11 by Jens Nordmark (@nordmarj): "retain capability to render png
    # but the project will transition to use svg only for maps"): `svg`, each card's `<code>-m.svg`, and where its
    # country's cards share a frame its base and overlay (`src/sharedmaps.py`); `png`, the PNG as before, with
    # `svg_maps`' twin beside it.
    map_format: str = "svg"
    data_dir: Path = datasets.path("boundaries")
    build_dir: Path = Path("build/media")
    # Durable audit output - crosswalk, censuses. Gitignored, but unlike `build/` it is
    # not safe to delete casually: a survey that took minutes to compute lives here.
    reports_dir: Path = Path("reports")
    codes: list[str] = field(default_factory=list)
    codes_file: Path | None = None
    level: int | None = None
    language: str = ""
    allow_download: bool = False
    spec: RenderSpec = DEFAULT_SPEC
    # Master file of hand-entered note text. See src/notedata.py; a config that names one must have it.
    notes_file: Path | None = field(default_factory=lambda: datasets.resolve(DEFAULT_NOTES_FILE))
    # Declared completeness per country per field group. See notedata.coverage.
    status_file: Path | None = field(default_factory=lambda: datasets.resolve(DEFAULT_STATUS_FILE))
    types_file: Path | None = field(default_factory=lambda: datasets.resolve(DEFAULT_TYPES_FILE))
    # Sourced flags and emblems, and the constants that normalise them.
    assets_dir: Path = field(default_factory=lambda: datasets.resolve(DEFAULT_ASSETS_DIR))
    # Folders consulted after `assets_dir`, each supplying a flag or emblem role only where no
    # earlier folder has one - typically `data/commons`, the staged Commons files. Opt-in: a
    # staged file has not been looked at by a person, so a deck uses one only when asked to.
    assets_fallback: list[Path] = field(default_factory=list)
    asset_spec: AssetSpec = field(default_factory=lambda: DEFAULT_ASSET_SPEC)
    # The pronunciation recordings' folder (src/audio.py: `data/audio/`, fetched, with its sources.tsv),
    # read with `assets/notes/audio.tsv` beside the notes file. Opt-in like `assets_fallback`: None leaves
    # `placeAudio` and `capitalAudio` empty.
    audio_dir: Path | None = None
    # The data repository's tag a release is built from (`[release] data_tag`; ruled 2026-11-17 by Jens Nordmark
    # (@nordmarj)). Unused for now: kept for a future link to the published RULES.md at the release's tag.
    data_tag: str = ""
    # Exclusive economic zones. Never downloaded - the file sits behind a form - so this
    # is a path the user supplies. "always" tints the waters of every country that has
    # them, "auto" only where the land is too small to make a card of, "never" disables.
    # `max_land_km2` additionally decides, in every mode, whether the card is *framed* on
    # the waters: below it the waters are the subject, above it the land still is.
    eez_path: Path | None = None
    eez_mode: str = "always"
    eez_max_land_km2: float = 10_000.0
    eez_borders: bool = True  # maritime outlines for every country, like land borders
    # The most of its main map's edge a card's tinted waters may take before the tint is a background colour and is
    # left off (src/seatint.py; ruled 2026-12-19). Read by the measurement alone, whose list decides the cards: it is in
    # no cache key.
    eez_tint_max_frame_share: float = 0.70
    # Which dataset supplies first-level subdivisions, per country. The two disagree
    # about which tier is the first level and each is stale for different countries, so
    # this is a judgement recorded in a file rather than a rule in code.
    subdivision_default: str = "gadm"
    subdivision_sources: dict[str, str] = field(default_factory=dict)
    gadm_adm1_stale: set[str] = field(default_factory=set)
    no_subdivisions: set[str] = field(default_factory=set)
    # Which dataset draws a country card's own outline: Natural Earth unless the country
    # has a row in `level0_sources.toml`. See src/level0.py.
    level0: level0_mod.Level0Table = field(default_factory=lambda: level0_mod.EMPTY)

    def subdivision_source(self, iso3: str) -> str:
        return self.subdivision_sources.get(iso3, self.subdivision_default)

    @property
    def asset_layers(self) -> list[Path]:
        return [self.assets_dir, *self.assets_fallback]

    def fingerprint(self) -> str:
        """Cache key for rendered media: the render constants *plus* the EEZ policy,
        which changes pixels without touching a single render constant."""
        payload = "|".join(
            [
                self.spec.fingerprint(),
                self.eez_mode if self.eez_path else "off",
                f"{self.eez_max_land_km2:.3f}",
                "borders" if (self.eez_path and self.eez_borders) else "no-borders",
            ]
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def load(cls, path: Path | None) -> "RunConfig":
        if path is None:
            # No run config still means the subdivision-source policy applies. Without
            # this every country would silently fall back to GADM, so `geo-deck FIN --level 1`
            # would produce the five laanit abolished in 2010 while the file next to it says
            # Finland uses Natural Earth's 19 regions.
            default, sources = load_subdivision_sources(Path(DEFAULT_SOURCES_FILE))
            # The master file of hand-entered text applies here for the same reason the
            # source policy does: it is data sitting beside the code, and a run without a
            # config file is still the same deck.
            return cls(
                notes_file=datasets.resolve(DEFAULT_NOTES_FILE),
                status_file=datasets.resolve(DEFAULT_STATUS_FILE),
                types_file=datasets.resolve(DEFAULT_TYPES_FILE),
                assets_dir=datasets.resolve(DEFAULT_ASSETS_DIR),
                subdivision_default=default,
                subdivision_sources=sources,
                gadm_adm1_stale=load_gadm_adm1_stale(Path(DEFAULT_SOURCES_FILE)),
                no_subdivisions=load_no_subdivisions(Path(DEFAULT_SOURCES_FILE)),
                level0=level0_mod.load(Path(DEFAULT_LEVEL0_FILE)),
            )
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        base = Path(path).parent

        deck = data.get("deck", {})
        inp = data.get("input", {})
        out = data.get("output", {})
        paths = data.get("paths", {})
        render_overrides = data.get("render", {})
        eez = data.get("eez", {})
        subdivisions = data.get("subdivisions", {})
        sources_file = subdivisions.get("sources_file", DEFAULT_SOURCES_FILE)
        sources_path = _resolve(base, sources_file)
        # A named file that is not there is an error (`_named`), because all three readers below fall
        # back silently and the fallback is a plausible-looking wrong answer: every
        # per-country source, the `no_subdivisions` list and `gadm_adm1_stale` come from
        # this one path, so losing it silently renders GADM for the 53 countries the
        # committed file assigns elsewhere (24 geoBoundaries, 21 Overture, 5 COD-AB, 3
        # Natural Earth, measured 2026-09-20). The path is resolved
        # against the config's own directory, so a config.toml copied elsewhere loses the
        # file without the copy looking any different.
        _named(path, "subdivisions", "sources_file", subdivisions, sources_path,
               "It carries the per-country sources, no_subdivisions and gadm_adm1_stale; "
               "without it every country would fall back to GADM.")
        source_default, source_map = load_subdivision_sources(sources_path)
        stale = load_gadm_adm1_stale(sources_path)
        nosub = load_no_subdivisions(sources_path)
        # The level-0 outline table, under the same rule: named and absent is an error, because
        # the fallback - Natural Earth for every card - is the plausible-looking wrong answer that
        # silently puts Monaco back at 9x its size.
        level0_section = data.get("level0", {})
        level0_file = level0_section.get("sources_file", DEFAULT_LEVEL0_FILE)
        level0_path = _resolve(base, level0_file)
        _named(path, "level0", "sources_file", level0_section, level0_path,
               "It names the dataset that draws each country card Natural Earth draws wrongly; "
               "without it every card would fall back to Natural Earth.")
        level0_table = level0_mod.load(level0_path)

        mode = str(eez.get("mode", "always"))
        if mode not in {"auto", "always", "never"}:
            raise ValueError(f"[eez].mode must be auto, always or never (got {mode!r})")
        tint_share = float(eez.get("tint_max_frame_share", cls.eez_tint_max_frame_share))
        if not 0.0 < tint_share <= 1.0:
            raise ValueError(f"[eez].tint_max_frame_share must be a share, over 0 and at most 1 (got {tint_share})")

        unknown = set(render_overrides) - set(DEFAULT_SPEC.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown [render] key(s): {', '.join(sorted(unknown))}")

        # The tables, under the rule of the two files above. An absent table reads as an empty one, and so do the
        # measured card lists beside the notes file, so a path that leads nowhere would build a deck no map rule with
        # a list reaches.
        defaults = {"notes_file": DEFAULT_NOTES_FILE, "status_file": DEFAULT_STATUS_FILE, "types_file": DEFAULT_TYPES_FILE}
        tables = {key: _resolve(base, inp.get(key, default)) for key, default in defaults.items()}
        _named(path, "input", "notes_file", inp, tables["notes_file"],
               "The hand-entered note text is read from it, and the lists of cards each map rule reaches from the "
               "tables beside it; without it every one of them would be empty.")
        _named(path, "input", "status_file", inp, tables["status_file"],
               "It declares how complete each country's fields are; without it nothing would be checked against it.")
        _named(path, "input", "types_file", inp, tables["types_file"],
               "It holds the English words for the types of region; without it no category would have any.")

        return cls(
            deck_name=deck.get("name", cls.deck_name),
            apkg_path=_resolve(base, out.get("apkg", "out/World_in_Flashcards.apkg")),
            manifest_path=_resolve(base, out.get("manifest", "out/manifest.json")),
            svg_maps=bool(out.get("svg_maps", False)),
            map_format=_map_format(out.get("map_format", "svg")),
            asset_spec=replace(DEFAULT_ASSET_SPEC, format=_picture_format(out.get("picture_format", "png"))),
            data_dir=_resolve(base, paths.get("data", "data/boundaries")),
            build_dir=_resolve(base, paths.get("build", "build/media")),
            reports_dir=_resolve(base, paths.get("reports", "reports")),
            codes=list(inp.get("codes", [])),
            codes_file=_resolve(base, inp["codes_file"]) if inp.get("codes_file") else None,
            level=inp.get("level"),
            language=inp.get("language", ""),
            allow_download=bool(data.get("data", {}).get("allow_download", False)),
            spec=replace(DEFAULT_SPEC, **render_overrides),
            **tables,
            assets_dir=_resolve(base, paths.get("assets", DEFAULT_ASSETS_DIR)),
            assets_fallback=[_resolve(base, p) for p in paths.get("assets_fallback", [])],
            audio_dir=_resolve(base, paths["audio"]) if paths.get("audio") else None,
            data_tag=str(data.get("release", {}).get("data_tag", "")),
            eez_path=_resolve(base, eez["path"]) if eez.get("path") else None,
            eez_mode=mode,
            eez_max_land_km2=float(eez.get("max_land_km2", 10_000.0)),
            eez_borders=bool(eez.get("borders", True)),
            eez_tint_max_frame_share=tint_share,
            subdivision_default=str(subdivisions.get("default", source_default)),
            subdivision_sources=source_map,
            gadm_adm1_stale=stale,
            no_subdivisions=nosub,
            level0=level0_table,
        )


MAP_FORMATS = ("svg", "png")


# How a flag or emblem is written (ruled 2026-11-14 by Jens Nordmark (@nordmarj)): PNG, losslessly recompressed,
# until a test shows all four Anki clients reading lossless WebP, the smaller format.
PICTURE_FORMATS = ("png", "webp")


def _picture_format(value: str) -> str:
    if value not in PICTURE_FORMATS:
        raise ValueError(f"[output] picture_format must be one of {', '.join(PICTURE_FORMATS)}, not {value!r}")
    return value


def _map_format(value: str) -> str:
    if value not in MAP_FORMATS:
        raise ValueError(f"[output] map_format must be one of {', '.join(MAP_FORMATS)}, not {value!r}")
    return value


def _named(config: Path, section: str, key: str, given: dict, resolved: Path, loss: str) -> None:
    """Refuse a file the config names in ``[section] key`` that is not there; ``loss`` says what a run without it
    would get wrong. One the config does not name is a default, and may be absent."""
    if key in given and not resolved.is_file():
        raise FileNotFoundError(
            f"{config}: [{section}] {key} = {given[key]!r} does not exist. Looked for {resolved}, "
            f"resolved against the config's own directory ({Path(config).parent}). {loss}")


def _resolve(base: Path, value: str) -> Path:
    path = datasets.resolve(value, base=base)
    return path if path.is_absolute() else (base / path).resolve()
