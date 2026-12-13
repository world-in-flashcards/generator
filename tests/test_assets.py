import io

import pytest
from PIL import Image, ImageDraw

from src import assets, datasets


def png(path, size, mode="RGB"):
    Image.new(mode, size, (200, 30, 40)).save(path, format="PNG")
    return path


def attribution(tmp_path, rows):
    path = tmp_path / assets.ATTRIBUTION_FILE
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write("file\tsource\tlicence\tcredit\tnote\n")
        for name, url in rows:
            fh.write(f"{name}\t{url}\t\t\t\n")
    return path


def test_find_discovers_by_filename_alone(tmp_path):
    # No index: a correctly named file dropped into the directory is picked up next run.
    # That is the payoff for making the role recoverable from the name by regex.
    for name in ("SWE-f1.png", "SWE-f3.png", "SWE-e1.png", "NOR-f1.png"):
        png(tmp_path / name, (8, 8))
    found = assets.find(tmp_path, "SWE")
    assert [(role, ordinal) for role, ordinal, _ in found] == [
        ("flag", 1), ("flag", 3), ("emblem", 1)
    ]


def test_find_ignores_a_map_and_an_unrelated_code(tmp_path):
    png(tmp_path / "SWE-m.png", (8, 8))
    png(tmp_path / "DEU-f1.png", (8, 8))
    assert assets.find(tmp_path, "SWE") == []


def test_a_taller_source_is_pinned_to_the_spec_height(tmp_path):
    # 235 distinct heights arrived in the import. A deck whose flags vary that way looks
    # broken for the same reason a deck of mixed-projection maps does.
    src = png(tmp_path / "SWE-f1.png", (2000, 1000))
    stats = assets.prepare(src, tmp_path / "out.png")
    assert stats["height"] == assets.DEFAULT_ASSET_SPEC.height_px
    assert stats["width"] == 1024                      # aspect ratio kept
    assert stats["source_height"] == 1000


def test_a_shorter_source_is_never_upscaled(tmp_path):
    # Upscaling invents detail, and invents it worst on emblems - the images carrying the
    # fine line work. A small emblem is better than a blurry one.
    src = png(tmp_path / "SWE-e1.png", (60, 40))
    stats = assets.prepare(src, tmp_path / "out.png")
    assert (stats["width"], stats["height"]) == (60, 40)


def test_every_output_lands_in_one_colour_mode(tmp_path):
    # Five modes arrived: RGBA, P, RGB, L and one bilevel. Each is normalised to RGBA; oxipng then
    # stores it in the smallest colour type that keeps every pixel (2026-11-14), so the file's own
    # mode may be narrower, and what is held is that it decodes to the same RGBA pixels.
    for mode, name in (("P", "a.png"), ("L", "b.png"), ("1", "c.png"), ("RGBA", "d.png")):
        Image.new(mode, (10, 10)).save(tmp_path / name, format="PNG")
        assets.prepare(tmp_path / name, tmp_path / ("out-" + name))
        with Image.open(tmp_path / name) as src, Image.open(tmp_path / ("out-" + name)) as out:
            expected = src.convert(assets.DEFAULT_ASSET_SPEC.mode)
            assert out.convert(assets.DEFAULT_ASSET_SPEC.mode).tobytes() == expected.tobytes()


SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="0 0 200 100">
  <rect width="200" height="100" fill="#0053a5"/><circle cx="100" cy="50" r="30" fill="#ffd200"/>
</svg>"""


def test_an_svg_is_rasterised_at_the_pinned_height(tmp_path):
    """SVG is rendered by `resvg`, a renderer with no native dependency.

    Rendered *at* the height rather than rendered and resampled, which is the whole reason
    to keep the vector: the difference shows worst on the fine line work an emblem is
    mostly made of.
    """
    from PIL import Image

    src = tmp_path / "SWE-f1.svg"
    src.write_text(SVG, encoding="utf-8")
    out = tmp_path / "SWE-f1.png"
    got = assets.prepare(src, out, assets.AssetSpec(height_px=256))
    assert got["height"] == 256 and got["width"] == 512     # the 2:1 viewBox is kept
    with Image.open(out) as image:
        assert image.format == "PNG" and image.height == 256
        assert image.convert("RGBA").getpixel((5, 5))[:3] == (0, 83, 165)   # it actually drew something


def test_each_height_is_its_own_render_not_a_resize(tmp_path):
    # Rendering at 512 and rendering at 64 are two renders. That is the whole reason to
    # keep the vector rather than a PNG saved at today's size. A hairline one unit wide is
    # one solid pixel column at 512, which no resize of a smaller render could draw, and
    # thinner than a pixel at 64, where it can only be grey.
    src = tmp_path / "SWE-f1.svg"
    src.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="512" viewBox="0 0 1024 512">'
                   '<rect width="1024" height="512" fill="#ffffff"/>'
                   '<rect x="100" width="1" height="512" fill="#000000"/></svg>', encoding="utf-8")
    renders = {}
    for height in (64, 512):
        with Image.open(io.BytesIO(assets.rasterise(src, height))) as image:
            renders[height] = image.convert("RGB")
    assert renders[64].size == (128, 64) and renders[512].size == (1024, 512)
    row = [renders[512].getpixel((x, 256)) for x in (99, 100, 101)]
    assert row == [(255, 255, 255), (0, 0, 0), (255, 255, 255)]
    small = {renders[64].getpixel((x, 32)) for x in range(128)}
    assert (0, 0, 0) not in small and len(small) > 1


@pytest.mark.parametrize("width,height", [("432pt", "216pt"), ("160mm", "80mm"),
                                          ("3in", "1.5in"), ("12cm", "6cm")])
def test_an_svg_sized_in_physical_units_renders(tmp_path, width, height):
    """`resvg-py` defaults to zero DPI, which turns a point or a millimetre into zero pixels.

    Three of the first 110 Commons downloads would fail with "SVG has an invalid size", all
    sized in `pt` or `mm` - and Inkscape saves in millimetres by default, so this is a class of
    file rather than an oddity, and a test on files sized in pixels alone would not show it.
    """
    src = tmp_path / "SWE-f1.svg"
    src.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        'viewBox="0 0 2 1"><rect width="2" height="1" fill="#0053a5"/></svg>',
        encoding="utf-8")
    got = assets.prepare(src, tmp_path / "out.png", assets.AssetSpec(height_px=256))
    # The height is pinned exactly. The width is allowed a pixel, because a millimetre is
    # not a whole number of pixels and the conversion rounds - `160mm` wide came out 513.
    # Every size here is 2:1: the width and height attributes set the aspect, not the
    # viewBox, so a 3:2 size would correctly render 3:2 whatever the viewBox says.
    assert got["height"] == 256
    assert abs(got["width"] - 512) <= 1


def test_an_svg_that_will_not_parse_is_refused_rather_than_crashing(tmp_path):
    src = tmp_path / "SWE-f1.svg"
    src.write_text("<svg not really", encoding="utf-8")
    with pytest.raises(assets.AssetProblem) as excinfo:
        assets.prepare(src, tmp_path / "out.png")
    assert "SWE-f1.svg" in str(excinfo.value)


def drawn_blue(path):
    with Image.open(path) as image:
        return image.convert("RGBA").getpixel((5, 5))[:3] == (0, 83, 165)


@pytest.mark.parametrize("codec", ["utf-16", "utf-16-be", "utf-8-sig", "utf-32"])
def test_an_svg_saved_in_another_unicode_encoding_renders(tmp_path, codec):
    # Three coats of arms in the download were UTF-16 with a byte order mark.
    src = tmp_path / "ARM.4_1-e1.svg"
    declared = SVG.replace("<svg", f'<?xml version="1.0" encoding="{codec}"?>\n<svg', 1)
    data = declared.encode(codec)
    if codec == "utf-16-be":
        data = b"\xfe\xff" + data          # Python's -be codec writes no mark of its own
    src.write_bytes(data)
    assets.prepare(src, tmp_path / "out.png", assets.AssetSpec(height_px=64))
    assert drawn_blue(tmp_path / "out.png")


def test_an_svg_without_a_mark_follows_its_xml_declaration(tmp_path):
    src = tmp_path / "X-e1.svg"
    text = SVG.replace("<svg", '<?xml version="1.0" encoding="iso-8859-1"?>\n<!-- Ñ --><svg', 1)
    src.write_bytes(text.encode("iso-8859-1"))
    assets.prepare(src, tmp_path / "out.png", assets.AssetSpec(height_px=64))
    assert drawn_blue(tmp_path / "out.png")


def test_an_undeclared_editor_prefix_is_declared_rather_than_refused(tmp_path):
    # Inkscape's own attributes left behind with their namespace declarations stripped.
    src = tmp_path / "HND.14_1-e1.svg"
    src.write_text(SVG.replace("<circle", '<sodipodi:namedview inkscape:zoom="1"/><circle '
                                          'sodipodi:type="arc"', 1), encoding="utf-8")
    assets.prepare(src, tmp_path / "out.png", assets.AssetSpec(height_px=64))
    assert drawn_blue(tmp_path / "out.png")


def test_declaring_prefixes_leaves_a_well_formed_file_alone():
    declared = SVG.replace("<svg", '<svg xmlns:xlink="http://www.w3.org/1999/xlink"', 1) \
        .replace("<circle", '<circle xlink:href="#a" xml:space="preserve"', 1)
    assert assets.declare_prefixes(declared) == declared
    assert assets.declare_prefixes(SVG) == SVG       # a URL or a style colon is not a prefix


def test_an_empty_fill_inherits_rather_than_painting_black(tmp_path):
    # Hamburg's arms: a shield outline with `fill=""` inside a red group rendered solid black.
    src = tmp_path / "DEU.6_1-e1.svg"
    src.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20">'
                   '<g fill="#e30613"><rect width="20" height="20" fill=""/></g></svg>',
                   encoding="utf-8")
    assets.prepare(src, tmp_path / "out.png", assets.AssetSpec(height_px=20))
    with Image.open(tmp_path / "out.png") as image:
        assert image.convert("RGBA").getpixel((10, 10))[:3] == (227, 6, 19)


def test_only_empty_paint_is_dropped():
    text = '<path d="" style="" fill="" stroke = \'\' fill-rule="evenodd" fill="#fff"/>'
    assert assets.drop_empty_paint(text) == '<path d="" style="" fill-rule="evenodd" fill="#fff"/>'


def corrupt_chunk(data: bytes, kind: bytes) -> bytes:
    at = data.index(kind) + len(kind)
    return data[:at] + bytes([data[at] ^ 0xFF]) + data[at + 1:]


def png_bytes_with_profile(tmp_path):
    source = png(tmp_path / "src.png", (40, 20))
    with Image.open(source) as image:
        image.save(tmp_path / "icc.png", icc_profile=b"\0" * 64)
    return (tmp_path / "icc.png").read_bytes()


def test_a_png_with_a_damaged_colour_profile_still_renders(tmp_path):
    # `IRL.4_1`'s arms: an iCCP chunk whose checksum is wrong, and every pixel intact.
    src = tmp_path / "IRL.4_1-e1.png"
    src.write_bytes(corrupt_chunk(png_bytes_with_profile(tmp_path), b"iCCP"))
    with pytest.raises(Exception):
        Image.open(src).load()                        # what Pillow does on its own
    got = assets.prepare(src, tmp_path / "out.png", assets.AssetSpec(height_px=20))
    assert (got["width"], got["height"]) == (40, 20)


def test_a_png_with_damaged_image_data_is_still_refused(tmp_path):
    # Only ancillary chunks may be dropped; a damaged IDAT would be half an image.
    src = tmp_path / "X-e1.png"
    src.write_bytes(corrupt_chunk(png_bytes_with_profile(tmp_path), b"IDAT"))
    with pytest.raises(OSError, match="broken data stream"):
        assets.prepare(src, tmp_path / "out.png", assets.AssetSpec(height_px=20))


def test_an_intact_png_passes_through_byte_for_byte():
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="PNG")
    data = buffer.getvalue()
    assert assets.png_without_broken_chunks(data) == data


def test_the_asset_algorithm_version_is_part_of_the_cache_key(tmp_path, monkeypatch):
    # A change to how pictures are drawn bumps ASSET_ALGORITHM_VERSION, so every asset
    # re-renders once. That is the contract: the key covers everything that changes pixels.
    svg = tmp_path / "SWE-f1.svg"
    svg.write_text(SVG, encoding="utf-8")
    raster = png(tmp_path / "SWE-e1.png", (30, 20))
    spec = assets.AssetSpec()
    before = {p: assets.source_fingerprint(p, spec) for p in (svg, raster)}
    assert before == {p: assets.source_fingerprint(p, spec) for p in (svg, raster)}
    monkeypatch.setattr(assets, "ASSET_ALGORITHM_VERSION", assets.ASSET_ALGORITHM_VERSION + 1)
    for path, key in before.items():
        assert assets.source_fingerprint(path, spec) != key, path.name


def test_an_asset_with_no_attribution_row_is_refused(tmp_path):
    # `source` is the licence trail and the schema says populate it always, so an image
    # nobody recorded a source for must not reach a deck.
    src = png(tmp_path / "SWE-f1.png", (8, 8))
    attribution(tmp_path, [("SWE-e1.png", "https://x/other")])
    table = assets.load_attribution(tmp_path)
    with pytest.raises(assets.AssetProblem) as excinfo:
        assets.attribution_for(table, src)
    assert "licence trail" in str(excinfo.value)


def test_an_empty_source_cell_is_still_a_row(tmp_path):
    # 80 files arrived with no URL because their note's URL count did not match its
    # images. That is a row saying "unknown", which is different from no row at all.
    src = png(tmp_path / "SWE-f1.png", (8, 8))
    attribution(tmp_path, [("SWE-f1.png", "")])
    assert assets.attribution_for(assets.load_attribution(tmp_path), src) == ""


def test_a_row_with_no_credit_gives_its_url_alone_byte_for_byte(tmp_path):
    # Byte-stability: a picture whose row has no credit puts exactly what it always did in `source`.
    src = png(tmp_path / "SWE-f1.png", (8, 8))
    url = "https://commons.wikimedia.org/wiki/File:Flag_of_Sweden.svg"
    for credit in ("", "   "):
        row = {"file": src.name, "source": url, "licence": "Public domain", "credit": credit, "note": ""}
        assert assets.attribution_for({src.name: row}, src) == url
    assert assets.attribution_for({src.name: {"file": src.name, "source": url}}, src) == url


def test_a_credit_travels_into_source_after_the_url(tmp_path):
    # Ruled 2026-10-23 by Jens Nordmark (@nordmarj): Guam's village flags are released on condition
    # that their designer is credited, and a CC BY / CC BY-SA author must be credited too.
    gov = tmp_path / "government"
    gov.mkdir()
    src = png(gov / "GUM.10_1-f1.png", (8, 8))
    row = {"file": src.name, "source": "https://mcog.guam.gov/sites/default/files/merizo_flag_b_0.JPG",
           "licence": "Not copyright protected: the designer's release", "credit": "Designed by Gerard V. Aflague",
           "note": "page snapshot web:0123456789abcdef", "keyline": ""}
    assert assets.attribution_for({src.name: row}, src) == \
        "https://mcog.guam.gov/sites/default/files/merizo_flag_b_0.JPG (credit: Designed by Gerard V. Aflague)"


def test_a_credit_is_one_line_and_cannot_inject_markup(tmp_path):
    # `source` is HTML, its entries joined with <br>; a credit copied from a wiki may carry a stray tag.
    src = png(tmp_path / "AR-U-f1.png", (8, 8))
    row = {"file": src.name, "source": "https://x/y.svg", "credit": "  Roxana  Jones & Co </ref> "}
    assert assets.source_line(row) == "https://x/y.svg (credit: Roxana Jones &amp; Co &lt;/ref&gt;)"
    assert assets.attribution_for({src.name: row}, src) == assets.source_line(row)


def test_a_picture_line_names_its_licence_and_our_changes():
    # A CC BY or BY-SA licence asks for its name beside the credit and for changes to be indicated.
    row = {"source": "https://commons.wikimedia.org/wiki/File:X.svg", "licence": "CC BY-SA 4.0", "credit": ""}
    line = assets.source_line(row)
    assert assets.with_terms(line, row, keyline=True, masked=True) == (
        "https://commons.wikimedia.org/wiki/File:X.svg [CC BY-SA 4.0; changes: keyline added, "
        "name masked on the question]")
    assert assets.with_terms(line, row, keyline=False, masked=False) == f"{line} [CC BY-SA 4.0]"
    # A row's reasoning after the licence stays off the card.
    statute = {"licence": "Public domain in Nigeria: Copyright Act 2022 s. 3(c), official state symbols (web:75c6)"}
    assert assets.licence_label(statute["licence"]) == "Public domain in Nigeria"
    assert assets.licence_label("Not copyright protected: the designer's release ('...')") == "Not copyright protected"
    assert assets.with_terms("u", {"licence": ""}, keyline=False, masked=False) == "u"


def test_a_fotw_row_keeps_its_own_line(tmp_path):
    # FOTW's terms have their own shape (image by <author>, <site>); the generic credit does not apply.
    from src import fotw

    layer = tmp_path / fotw.IMAGES_LAYER
    layer.mkdir()
    src = layer / "BS-CI-f1.gif"
    row = {"file": src.name, "source": "https://www.crwflags.com/fotw/images/b/bs-cat.gif",
           "licence": fotw.IMAGE_LICENCE, "credit": fotw.credit_line("Jean-Marc Merklin"),
           "note": "page web:0123456789abcdef"}
    try:
        line = assets.attribution_for({src.name: row}, src)
        assert line == fotw.source_line(row)
        assert "(credit:" not in line
    finally:
        fotw.reset_shipped()


def test_the_cache_key_follows_the_bytes_not_the_timestamp(tmp_path):
    a = png(tmp_path / "a.png", (10, 10))
    b = png(tmp_path / "b.png", (11, 11))
    spec = assets.DEFAULT_ASSET_SPEC
    assert assets.source_fingerprint(a, spec) == assets.source_fingerprint(a, spec)
    assert assets.source_fingerprint(a, spec) != assets.source_fingerprint(b, spec)
    # ...and the constants are in the key too, so changing the pin re-renders.
    taller = assets.AssetSpec(height_px=256)
    assert assets.source_fingerprint(a, spec) != assets.source_fingerprint(a, taller)


def test_the_deck_basename_is_png_whatever_the_source_was():
    assert assets.deck_basename("SWE", "flag", 1) == "SWE-f1.png"
    assert assets.deck_basename("DEU.2_1", "emblem", 2) == "DEU.2_1-e2.png"


# --- the flag keyline ----------------------------------------------------------

GREY = (140, 140, 140, 255)


def solid(size, colour=(255, 255, 255, 255)):
    return Image.new("RGBA", size, colour)


def test_a_white_field_flag_gets_a_keyline_on_all_four_edges():
    """Estonia's county flags and Alajuela's are the arms on white, and vanish on a white card.

    The canvas edge has to count as an edge. Without padding the alpha before eroding it,
    a flag opaque to its very edge - the ordinary rectangular case - gets no keyline at all.
    """
    out = assets.draw_keyline(solid((60, 40)), 2, "#8c8c8c")
    for xy in ((30, 0), (30, 39), (0, 20), (59, 20), (30, 1)):
        assert out.getpixel(xy) == GREY, xy
    assert out.getpixel((30, 2)) == (255, 255, 255, 255)      # exactly two pixels wide
    assert out.getpixel((30, 20)) == (255, 255, 255, 255)     # the field itself untouched


def test_the_keyline_follows_a_shaped_flag_rather_than_boxing_it():
    # Ohio's swallowtail and Nepal's pennants: a rectangle would draw across transparency.
    from PIL import ImageDraw

    tail = solid((60, 40), (0, 0, 0, 0))
    ImageDraw.Draw(tail).polygon([(0, 0), (59, 0), (40, 20), (59, 39), (0, 39)],
                                 fill=(200, 30, 30, 255))
    out = assets.draw_keyline(tail, 2, "#8c8c8c")
    assert out.getpixel((59, 20)) == (0, 0, 0, 0)             # the notch stays empty
    assert out.getpixel((40, 20)) == GREY                     # its edge is traced


def test_a_zero_keyline_changes_nothing():
    img = solid((20, 10), (0, 83, 165, 255))
    assert assets.draw_keyline(img, 0, "#8c8c8c").tobytes() == img.tobytes()


def test_prepare_draws_the_keyline_only_when_asked(tmp_path):
    src = png(tmp_path / "SWE-f1.png", (60, 40), mode="RGBA")
    assets.prepare(src, tmp_path / "plain.png", assets.AssetSpec(height_px=40), keyline=False)
    assets.prepare(src, tmp_path / "lined.png", assets.AssetSpec(height_px=40), keyline=True)
    with Image.open(tmp_path / "plain.png") as a, Image.open(tmp_path / "lined.png") as b:
        assert a.convert("RGBA").getpixel((0, 20)) != GREY
        assert b.convert("RGBA").getpixel((0, 20)) == GREY


def table(tmp_path, rows):
    path = tmp_path / assets.ATTRIBUTION_FILE
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write("\t".join(("file", "source", "licence", "credit", "note", "keyline")) + "\n")
        for name, keyline in rows:
            fh.write("\t".join((name, "https://x", "", "", "", keyline)) + "\n")
    return assets.load_attribution(tmp_path)


def test_a_newly_sourced_flag_gets_a_keyline_by_default(tmp_path):
    # Opt-out, because the two directions fail differently: a new flag nobody remembered to
    # mark must not silently lose the fix that made Limon's flag read as three stripes.
    rows = table(tmp_path, [("SWE-f1.svg", "")])
    assert assets.wants_keyline(rows, tmp_path / "SWE-f1.svg", "flag")


def test_a_flag_marked_no_is_left_as_it_is(tmp_path):
    # The flags imported from geosiwk: that deck already prepared them for a card.
    rows = table(tmp_path, [("ABW-f1.png", "no"), ("ABW-f2.png", "No ")])
    assert not assets.wants_keyline(rows, tmp_path / "ABW-f1.png", "flag")
    assert not assets.wants_keyline(rows, tmp_path / "ABW-f2.png", "flag")


def test_an_emblem_never_gets_a_keyline_whatever_its_row_says(tmp_path):
    # A line around a coat of arms outlines every crown and lion.
    rows = table(tmp_path, [("SWE-e1.svg", "")])
    assert not assets.wants_keyline(rows, tmp_path / "SWE-e1.svg", "emblem")


def test_a_table_written_before_the_column_existed_still_draws_the_keyline(tmp_path):
    # A sources.tsv may have no keyline column at all. Absent must read
    # as empty, and empty means draw it.
    attribution(tmp_path, [("SWE-f1.svg", "https://x")])
    rows = assets.load_attribution(tmp_path)
    assert assets.wants_keyline(rows, tmp_path / "SWE-f1.svg", "flag")


# The geosiwk flags given the keyline after all (ruled 2026-11-19 by Jens Nordmark (@nordmarj), "Keyline it, check
# the rest", on PNG-f2, the Naval Ensign of Papua New Guinea, whose white field vanished on the card): every
# exempt flag whose rendered outermost pixel ring is at least 5% near-white (relative luminance >= 0.80) - 571
# of the 1,080, measured 2026-11-19. Their `keyline` cell reads `yes`.
KEYLINED_GEOSIWK_FLAGS = frozenset({
    "AFG-f1.png", "AIA-f1.png", "ALB-f3.png", "AR-C-f1.png", "AR-D-f1.png", "AR-E-f1.png", "AR-F-f1.png",
    "AR-G-f1.png", "AR-H-f1.png", "AR-J-f1.png", "AR-J-f2.png", "AR-L-f1.png", "AR-M-f1.png", "AR-N-f1.png",
    "AR-P-f1.png", "AR-Q-f1.png", "AR-R-f1.png", "AR-T-f1.png", "AR-V-f1.png", "AR-W-f1.png", "AR-X-f1.png",
    "AR-Y-f1.png", "ARE-f1.png", "ARG-f1.png", "ARG-f2.png", "ASM-f1.png", "AT-2-f1.png", "AT-4-f1.png",
    "AT-5-f1.png", "AT-6-f1.png", "AT-7-f1.png", "AT-8-f1.png", "AT-9-f1.png", "ATG-f2.png", "AU-NSW-f1.png",
    "AU-QLD-f1.png", "AU-SA-f1.png", "AU-TAS-f1.png", "AU-VIC-f1.png", "AU-WA-f1.png", "AUS-f1.png", "AUT-f1.png",
    "AUT-f2.png", "BA-SRP-f1.png", "BDI-f1.png", "BEL-f3.png", "BGD-f3.png", "BGR-f1.png",
    "BGR-f3.png", "BHR-f1.png", "BHS-f2.png", "BHS-f3.png", "BHS-f4.png", "BMU-f1.png", "BO-H-f1.png",
    "BO-N-f1.png", "BO-P-f1.png", "BO-S-f1.png", "BO-T-f1.png", "BOL-f3.png", "BQ-BO-f1.png", "BR-AL-f1.png",
    "BR-AM-f1.png", "BR-BA-f1.png", "BR-DF-f1.png", "BR-ES-f1.png", "BR-MA-f1.png", "BR-MG-f1.png", "BR-MS-f1.png",
    "BR-PA-f1.png", "BR-PE-f1.png", "BR-RN-f1.png", "BR-RR-f1.png", "BR-RS-f1.png", "BR-SP-f1.png", "BR-TO-f1.png",
    "BRB-f2.png", "BRN-f1.png", "CA-BC-f1.png", "CA-MB-f1.png", "CA-NL-f1.png", "CA-NS-f1.png", "CA-NT-f1.png",
    "CA-NU-f1.png", "CA-ON-f1.png", "CA-PE-f1.png", "CA-QC-f1.png", "CA-YT-f1.png", "CAF-f1.png", "CAN-f1.png",
    "CAN-f2.png", "CH-AI-f1.png", "CH-AR-f1.png", "CH-BL-f1.png", "CH-BS-f1.png", "CH-FR-f1.png", "CH-GR-f1.png",
    "CH-JU-f1.png", "CH-LU-f1.png", "CH-NE-f1.png", "CH-OW-f1.png", "CH-SO-f1.png", "CH-TG-f1.png", "CH-VD-f1.png",
    "CH-VS-f1.png", "CH-ZG-f1.png", "CH-ZH-f1.png", "CHL-f1.png", "CIV-f1.png", "CL-AI-f1.png", "CL-CO-f1.png",
    "CL-LR-f1.png", "CL-NB-f1.png", "CO-AMA-f1.png", "CO-ANT-f1.png", "CO-ATL-f1.png", "CO-BOY-f1.png",
    "CO-CAQ-f1.png", "CO-CES-f1.png", "CO-COR-f1.png", "CO-GUV-f1.png", "CO-HUI-f1.png", "CO-LAG-f1.png",
    "CO-MET-f1.png", "CO-PUT-f1.png", "CO-SAP-f1.png", "CO-SUC-f1.png", "CO-VAC-f1.png", "CO-VAU-f1.png",
    "COK-f1.png", "CRI-f1.png", "CRI-f2.png", "CUB-f1.png", "CYM-f1.png", "CYN-f1.png", "CYP-f1.png", "CZ-20-f1.png", "CZ-31-f1.png",
    "CZ-63-f1.png", "CZ-64-f1.png", "CZE-f1.png", "DE-BB-f1.png", "DE-BE-f1.png", "DE-BY-f1.png", "DE-BY-f2.png",
    "DE-HB-f1.png", "DE-HB-f2.png", "DE-HB-f3.png", "DE-HE-f1.png", "DE-HE-f2.png", "DE-MV-f1.png", "DE-MV-f2.png",
    "DE-NW-f1.png", "DE-NW-f2.png", "DE-SH-f1.png", "DE-SH-f2.png", "DE-SN-f1.png", "DE-SN-f2.png", "DE-TH-f1.png",
    "DE-TH-f2.png", "DJI-f1.png", "DMA-f1.png", "DNK-f1.png", "DNK-f2.png", "DNK-f3.png", "DOM-f2.png",
    "DZA-f1.png", "DZA-f2.png", "EC-D-f1.png", "EC-E-f1.png", "EC-G-f1.png", "EC-I-f1.png", "EC-M-f1.png",
    "EC-N-f1.png", "EC-R-f1.png", "EC-SD-f1.png", "EC-U-f1.png", "EC-W-f1.png", "EC-Z-f1.png", "EE-37-f1.png",
    "EE-39-f1.png", "EE-45-f1.png", "EE-50-f1.png", "EE-52-f1.png", "EE-56-f1.png", "EE-60-f1.png", "EE-64-f1.png",
    "EE-68-f1.png", "EE-71-f1.png", "EE-74-f1.png", "EE-79-f1.png", "EE-81-f1.png", "EE-84-f1.png", "EE-87-f1.png",
    "EGY-f1.png", "EGY-f2.png", "ES-AN-f1.png", "ES-AN-f2.png", "ES-CB-f1.png", "ES-CE-f1.png", "ES-CL-f1.png",
    "ES-CM-f1.png", "ES-CN-f1.png", "ES-CN-f2.png", "ES-EX-f1.png", "ES-EX-f2.png", "ES-GA-f1.png", "ES-GA-f2.png",
    "ES-PV-f1.png", "ES-RI-f1.png", "ES-RI-f2.png", "EST-f1.png", "EST-f2.png", "FI-05-f1.png", "FI-07-f1.png",
    "FI-13-f1.png", "FI-18-f1.png", "FIN-f1.png", "FIN-f2.png", "FIN-f3.png", "FJI-f1.png", "FJI-f2.png",
    "FJI-f3.png", "FJI-f4.png", "FLK-f1.png", "FLK-f2.png", "FR-20R-f1.png", "FR-BFC-f1.png", "FR-BRE-f1.png",
    "FR-CVL-f1.png", "FR-NAQ-f1.png", "FR-PAC-f1.png", "FRA-f1.png", "FRA-f2.png", "FRO-f1.png", "GB-ENG-f1.png",
    "GB-SCT-f1.png", "GB-WLS-f1.png", "GBR-f1.png", "GEO-f1.png", "GEO-f2.png", "GEO-f3.png", "GGY-f1.png",
    "GGY.1_1-f1.png", "GHA-f3.png", "GIB-f1.png", "GNQ-f1.png", "GRC-f1.png", "GRL-f1.png", "GTM-f1.png",
    "GTM-f2.png", "HR-01-f1.png", "HR-02-f1.png", "HR-03-f1.png", "HR-05-f1.png", "HR-09-f1.png", "HR-10-f1.png",
    "HR-12-f1.png", "HR-13-f1.png", "HR-16-f1.png", "HR-19-f1.png", "HR-20-f1.png", "HRV-f1.png", "HRV-f2.png",
    "HU-BK-f1.png", "HU-BU-f1.png", "HU-HB-f1.png", "HU-VE-f1.png", "HUN-f1.png", "ID-JK-f1.png", "IDN-f1.png",
    "IND-f1.png", "IND-f4.png", "IRL-f1.png", "IRN-f1.png", "IRQ-f1.png", "ISL-f1.png", "ISL-f2.png", "ISR-f1.png",
    "ISR-f3.png", "IT-32-f1.png", "IT-52-f1.png", "IT-57-f1.png", "IT-82-f1.png", "IT-88-f1.png", "ITA-f1.png",
    "ITA-f2.png", "ITA-f4.png", "JAM-f3.png", "JEY-f1.png", "JOR-f1.png", "JP-02-f1.png", "JP-11-f1.png",
    "JP-13-f2.png", "JP-14-f1.png", "JP-16-f1.png", "JP-21-f1.png", "JP-29-f1.png", "JP-30-f1.png", "JP-38-f1.png",
    "JP-44-f1.png", "JP-46-f1.png", "JP-47-f1.png", "JPN-f1.png", "KAZ-f3.png", "KIR-f1.png", "KNA-f2.png",
    "KOR-f1.png", "KR-11-f1.png", "KR-49-f1.png", "KWT-f1.png", "LBN-f1.png", "LBR-f1.png", "LKA-f2.png",
    "LSO-f1.png", "LTU-f3.png", "LUX-f1.png", "LUX-f2.png", "LVA-f1.png", "LVA-f2.png", "MCO-f1.png", "MCO-f2.png",
    "MD-BA-f1.png", "MD-CL-f1.png", "MD-CS-f1.png", "MD-CT-f1.png", "MD-CU-f1.png", "MD-ED-f1.png", "MD-FA-f1.png",
    "MD-GA-f1.png", "MD-GL-f1.png", "MD-LE-f1.png", "MD-OR-f1.png", "MD-RE-f1.png", "MD-RI-f1.png", "MD-SI-f1.png",
    "MD-SO-f1.png", "MD-ST-f1.png", "MD-SV-f1.png", "MD-TE-f1.png", "MD-UN-f1.png", "MDA.15_1-f1.png",
    "MDA.4_1-f1.png", "MDG-f1.png", "MEX-f1.png", "MLT-f1.png", "MLT-f2.png", "MSR-f1.png", "MUS-f4.png",
    "MX-BCS-f1.png", "MX-DUR-f1.png", "MX-GRO-f1.png", "MX-QUE-f1.png", "MX-ROO-f1.png", "MX-TAM-f1.png",
    "MX-YUC-f1.png", "MY-04-f1.png", "MY-06-f1.png", "MY-07-f1.png", "MY-08-f1.png", "MY-11-f1.png", "MY-12-f1.png",
    "MY-14-f1.png", "MY-15-f1.png", "MY-16-f1.png", "MYS-f1.png", "MYS-f4.png", "NER-f1.png", "NFK-f1.png",
    "NGA-f1.png", "NGA-f2.png", "NGA-f3.png", "NGA-f4.png", "NGA-f5.png", "NIU-f1.png", "NL-DR-f1.png",
    "NL-FR-f1.png", "NL-GR-f1.png", "NL-LI-f1.png", "NL-NB-f1.png", "NL-UT-f1.png", "NL-ZE-f1.png", "NL-ZH-f1.png",
    "NLD-f1.png", "NO-31-f1.png", "NO-32-f1.png", "NO-33-f1.png", "NO-50-f1.png", "NOR-f1.png", "NOR-f2.png",
    "NZL-f1.png", "NZL-f2.png", "OMN-f1.png", "OMN-f2.png", "PAK-f1.png", "PAN-f1.png", "PCN-f1.png",
    "PE-APU-f1.png", "PE-HUC-f1.png", "PE-LAL-f1.png", "PE-PIU-f1.png", "PER-f1.png", "PER-f2.png", "PER-f3.png",
    "PHL-f1.png", "PK-JK-f1.png", "PL-04-f1.png", "PL-06-f1.png", "PL-08-f1.png", "PL-08-f2.png", "PL-12-f1.png",
    "PL-18-f1.png", "PL-20-f1.png", "PL-26-f1.png", "PL-28-f1.png", "PL-32-f1.png", "PNG-f2.png", "POL-f1.png",
    "POL-f2.png", "POL-f3.png", "PRI-f1.png", "PRY-f1.png", "PRY-f2.png", "PSE-f1.png", "PSE-f2.png",
    "PT-20-f1.png", "PYF-f1.png", "QAT-f1.png", "REU-f1.png", "RU-AL-f1.png", "RU-ARK-f1.png", "RU-BA-f1.png",
    "RU-BEL-f1.png", "RU-BU-f1.png", "RU-CE-f1.png", "RU-CHU-f1.png", "RU-IN-f1.png", "RU-IRK-f1.png",
    "RU-KAM-f1.png", "RU-KB-f1.png", "RU-KGD-f1.png", "RU-KGN-f1.png", "RU-KHA-f1.png", "RU-KHM-f1.png",
    "RU-KIR-f1.png", "RU-KK-f1.png", "RU-KLU-f1.png", "RU-KO-f1.png", "RU-KRS-f1.png", "RU-KRY-f1.png",
    "RU-LEN-f1.png", "RU-ME-f1.png", "RU-MO-f1.png", "RU-NEN-f1.png", "RU-NGR-f1.png", "RU-NIZ-f1.png",
    "RU-NVS-f1.png", "RU-OMS-f1.png", "RU-PER-f1.png", "RU-PRI-f1.png", "RU-PSK-f1.png", "RU-ROS-f1.png",
    "RU-RYA-f1.png", "RU-SAM-f1.png", "RU-SAR-f1.png", "RU-SE-f1.png", "RU-STA-f1.png", "RU-SVE-f1.png",
    "RU-TY-f1.png", "RU-TYU-f1.png", "RU-UD-f1.png", "RU-VLG-f1.png", "RU-YEV-f1.png", "RUS-f1.png", "SDN-f1.png",
    "SE-AC-f1.png", "SE-BD-f1.png", "SE-O-f1.png", "SE-S-f1.png", "SE-T-f1.png", "SE-U-f1.png", "SE-X-f1.png",
    "SE-Y-f1.png", "SE-Z-f1.png", "SEN-f1.png", "SGP-f1.png", "SGS-f1.png", "SH-AC-f1.png", "SH-HL-f1.png",
    "SH-TA-f1.png", "SHN-f1.png", "SK-BC-f1.png", "SK-BL-f1.png", "SK-PV-f1.png", "SK-TC-f1.png", "SLE-f1.png",
    "SLE-f2.png", "SLV-f3.png", "SMR-f1.png", "SOL-f1.png", "SPM-f1.png", "SRB-f1.png", "SUR-f1.png", "SVK-f1.png",
    "SVN-f1.png", "SXM-f1.png", "SYC-f1.png", "SYR-f1.png", "TCA-f1.png", "THA-f1.png", "THA-f2.png", "TJK-f1.png",
    "TON-f1.png", "TON-f2.png", "TTO-f1.png", "TTO-f2.png", "TUV-f1.png", "UA-07-f1.png", "UA-12-f1.png",
    "UA-18-f1.png", "UA-26-f1.png", "UA-35-f1.png", "UA-43-f1.png", "UA-51-f1.png", "UA-56-f1.png", "UA-65-f1.png",
    "UA-74-f1.png", "UKR-f3.png", "URY-f1.png", "US-AL-f1.png", "US-CO-f1.png", "US-DC-f1.png", "US-GA-f1.png",
    "US-HI-f1.png", "US-MA-f1.png", "US-MD-f1.png", "US-MO-f1.png", "US-NC-f1.png", "US-OH-f1.png", "US-RI-f1.png",
    "US-TX-f1.png", "US-UT-f1.png", "USA-f1.png", "UY-AR-f1.png", "UY-CA-f1.png", "UY-CL-f1.png", "UY-CO-f1.png",
    "UY-MA-f1.png", "UY-PA-f1.png", "UY-RN-f1.png", "UY-SO-f1.png", "UY-TT-f1.png", "UZB-f1.png", "VAT-f1.png",
    "VE-E-f1.png", "VE-J-f1.png", "VE-K-f1.png", "VE-L-f1.png", "VE-R-f1.png", "VE-T-f1.png", "VE-U-f1.png",
    "VE-W-f1.png", "VE-X-f1.png", "VGB-f1.png", "VIR-f1.png", "VNM-f3.png", "VUT-f2.png", "YEM-f1.png",
    "ZAF-f1.png", "ZAF-f3.png", "ZWE-f1.png",
})


def test_every_flag_imported_from_geosiwk_is_exempt():
    """Against the committed file. Those flags display correctly as they are."""
    import re
    from pathlib import Path

    if not datasets.resolve("assets/media").is_dir():
        pytest.skip("no media checkout: the pictures are in no public repository")
    rows = assets.load_attribution(datasets.resolve("assets/media"))
    # A flag a ruling replaced with a current Commons file is not geosiwk's any more, and gets the
    # keyline like any newly sourced flag - Santa Elena's, 2026-09-14 - and so does a staged file
    # a ruling promoted into this folder (Guadeloupe's council flag, 2026-10-03), and a pre-blanked copy
    # replaced by hand with its unredacted original (Fejér, Utah, 2026-11-18).
    flags = [name for name, row in rows.items() if re.search(r"-f[1-5]\.[a-z]+$", name)
             and "--replace-outdated" not in row.get("note", "")
             and not row.get("note", "").startswith("replaced ")
             and "promoted" not in row.get("note", "")
             and name not in KEYLINED_GEOSIWK_FLAGS]
    assert flags, "no flags in the committed attribution table"
    lined = [n for n in flags if assets.wants_keyline(rows, datasets.resolve("assets/media") / n, "flag")]
    assert not lined, f"{len(lined)} geosiwk flags would gain a keyline, e.g. {lined[:3]}"
    # ... and the listed ones carry it, every one still a row of the table.
    assert KEYLINED_GEOSIWK_FLAGS <= set(rows)
    assert all(assets.wants_keyline(rows, datasets.resolve("assets/media") / n, "flag") for n in KEYLINED_GEOSIWK_FLAGS)


def test_the_keyline_does_not_change_the_pinned_height(tmp_path):
    # Drawn inside rather than around: outside, every flag would be four pixels taller than
    # every emblem.
    src = png(tmp_path / "SWE-f1.png", (900, 600))
    got = assets.prepare(src, tmp_path / "out.png", assets.AssetSpec(height_px=300), keyline=True)
    assert got["height"] == 300 and got["width"] == 450


def test_moving_the_keyline_re_renders_only_what_carries_one(tmp_path):
    """Emblems and exempt flags stay cached - the map-constant argument, one level down."""
    thin, thick = assets.AssetSpec(flag_border_px=1), assets.AssetSpec(flag_border_px=4)
    assert thin.fingerprint(keyline=True) != thick.fingerprint(keyline=True)
    assert thin.fingerprint(keyline=False) == thick.fingerprint(keyline=False)

    src = png(tmp_path / "SWE-f1.png", (8, 8))
    assert (assets.source_fingerprint(src, thin, True)
            != assets.source_fingerprint(src, thick, True))
    assert (assets.source_fingerprint(src, thin, False)
            == assets.source_fingerprint(src, thick, False))


# --- text that names the answer ----------------------------------------------------------

CHALATENANGO = """<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200" viewBox="0 0 300 200">
  <rect width="300" height="200" fill="#ffffff"/>
  <text x="20" y="110" font-size="40" fill="#d4a017">CHALATENANGO</text>
  <text x="20" y="180" font-size="20" fill="#d4a017">1824</text>
</svg>"""


def test_the_names_to_redact_leave_out_qualifiers_and_short_words():
    got = assets.redaction_names("La Rioja (Argentina)", "Sucre / La Paz", "Van", "")
    assert got == ("lapaz", "larioja", "sucre")


def test_text_naming_the_region_is_removed_and_other_text_stays():
    text, removed = assets.redact_text(CHALATENANGO, assets.redaction_names("Chalatenango"))
    assert removed == 1 and "CHALATENANGO" not in text and "1824" in text


def test_a_name_inside_a_longer_line_takes_the_whole_line():
    # Trujillo's banner is one element: `ESTADO TRUJILLO` and its dates go together.
    svg = CHALATENANGO.replace("CHALATENANGO", "ESTADO TRUJILLO 1813")
    _, removed = assets.redact_text(svg, assets.redaction_names("Trujillo"))
    assert removed == 1


def test_without_matching_text_the_file_is_returned_untouched():
    assert assets.redact_text(CHALATENANGO, ("kansas",)) == (CHALATENANGO, 0)
    broken = CHALATENANGO.replace("</svg>", "&undefined;</svg>")
    assert assets.redact_text(broken, ("chalatenango",)) == (broken, 0)


def test_the_redacted_render_shows_no_text_where_the_name_was(tmp_path):
    src = tmp_path / "SLV.3_1-f1.svg"
    src.write_text(CHALATENANGO, encoding="utf-8")
    spec = assets.AssetSpec(height_px=200)
    assets.prepare(src, tmp_path / "plain.png", spec)
    assets.prepare(src, tmp_path / "redacted.png", spec, redact=assets.redaction_names("Chalatenango"))

    def yellow(path):
        with Image.open(path) as image:
            data = image.convert("RGB").crop((20, 70, 280, 115)).tobytes()
            return sum(1 for i in range(0, len(data), 3)
                       if data[i] > 180 and data[i + 1] > 130 and data[i + 2] < 90)

    assert yellow(tmp_path / "plain.png") > 100 and yellow(tmp_path / "redacted.png") == 0


def test_the_names_are_part_of_an_svgs_cache_key_and_not_a_rasters(tmp_path, monkeypatch):
    svg = tmp_path / "X-f1.svg"
    svg.write_text(CHALATENANGO, encoding="utf-8")
    raster = png(tmp_path / "X-f1.png", (30, 20))
    spec = assets.AssetSpec()
    assert assets.source_fingerprint(svg, spec) != assets.source_fingerprint(svg, spec, redact=("x",))
    assert assets.source_fingerprint(raster, spec) == assets.source_fingerprint(raster, spec, redact=("x",))
    # A new way of redacting re-renders the redacted SVGs, and only them.
    keys = [assets.source_fingerprint(svg, spec, redact=("x",)), assets.source_fingerprint(svg, spec),
            assets.source_fingerprint(raster, spec, redact=("x",))]
    monkeypatch.setattr(assets, "REDACT_VERSION", assets.REDACT_VERSION + 1)
    assert assets.source_fingerprint(svg, spec, redact=("x",)) != keys[0]
    assert assets.source_fingerprint(svg, spec) == keys[1]
    assert assets.source_fingerprint(raster, spec, redact=("x",)) == keys[2]


def test_a_fallback_folder_supplies_a_role_only_where_the_first_has_none(tmp_path):
    from src import assets

    first, second = tmp_path / "assets", tmp_path / "commons"
    first.mkdir()
    second.mkdir()
    (first / "NO-31-f1.png").write_bytes(b"x")
    (second / "NO-31-f1.svg").write_bytes(b"x")   # the same design redrawn: must not become a second flag
    (second / "NO-31-e1.svg").write_bytes(b"x")   # no emblem in the first folder: supplied
    (second / "NO-32-f1.svg").write_bytes(b"x")
    got = assets.find_layered([first, second], "NO-31")
    assert [(role, ordinal, path.parent.name) for role, ordinal, path in got] == [
        ("flag", 1, "assets"), ("emblem", 1, "commons")]
    assert [p.parent.name for _, _, p in assets.find_layered([first, second], "NO-32")] == ["commons"]


def test_a_fallback_seal_joins_a_checked_coat_of_arms_as_the_secondary_emblem(tmp_path):
    from src import assets

    first, second = tmp_path / "media", tmp_path / "commons"
    first.mkdir()
    second.mkdir()
    (first / "US-OH-e1.png").write_bytes(b"x")          # geosiwk's arms
    (second / "US-OH-e1.svg").write_bytes(b"x")         # the same arms from Commons: not a second card
    (second / "US-OH-e2.svg").write_bytes(b"x")         # the seal: joins as emblem2
    got = [(role, ordinal, path.parent.name) for role, ordinal, path in assets.find_layered([first, second], "US-OH")]
    assert got == [("emblem", 1, "media"), ("emblem", 2, "commons")]
    # A checked folder that already fills emblem2 keeps it.
    (first / "US-OH-e2.png").write_bytes(b"x")
    assert [p.parent.name for _, _, p in assets.find_layered([first, second], "US-OH")] == ["media", "media"]
    # Nor does a flag slot open: only the secondary emblem is an exception.
    (first / "US-OH-f1.png").write_bytes(b"x")
    (second / "US-OH-f2.svg").write_bytes(b"x")
    assert ("flag", 2) not in {(r, o) for r, o, _ in assets.find_layered([first, second], "US-OH")}


def test_a_fallback_seal_that_is_already_the_checked_emblem_is_skipped(tmp_path):
    from src import assets

    first, second = tmp_path / "media", tmp_path / "commons"
    first.mkdir()
    second.mkdir()
    (first / "US-NY-e1.png").write_bytes(b"x")          # geosiwk carries New York's seal as emblem1
    (second / "US-NY-e2.svg").write_bytes(b"x")
    tables = {first: {"US-NY-e1.png": {"source": "https://en.wikipedia.org/wiki/File:Seal_of_New_York.svg"}},
              second: {"US-NY-e2.svg": {"source": "https://commons.wikimedia.org/wiki/File:Seal%20of%20New%20York.svg"}}}
    assert [o for _, o, _ in assets.find_layered([first, second], "US-NY", tables)] == [1]
    assert [o for _, o, _ in assets.find_layered([first, second], "US-NY")] == [1, 2]


def test_a_lone_seal_is_the_first_emblem(tmp_path):
    from src import assets

    first, second = tmp_path / "media", tmp_path / "commons"
    first.mkdir()
    second.mkdir()
    (first / "THA.9_1-f1.png").write_bytes(b"x")
    (second / "THA.9_1-e2.svg").write_bytes(b"x")       # Wikidata names a seal and no coat of arms
    got = [(role, ordinal, path.name) for role, ordinal, path in assets.find_layered([first, second], "THA.9_1")]
    assert got == [("flag", 1, "THA.9_1-f1.png"), ("emblem", 1, "THA.9_1-e2.svg")]
    assert assets.deck_basename("THA.9_1", "emblem", got[1][1]) == "THA.9_1-e1.png"
    # With arms in any layer, the seal stays second.
    (first / "THA.9_1-e1.png").write_bytes(b"x")
    assert [o for r, o, _ in assets.find_layered([first, second], "THA.9_1") if r == "emblem"] == [1, 2]


def test_a_deeply_nested_svg_renders_off_the_main_thread():
    from src import assets

    assert assets._on_a_deep_stack(lambda: 42) == 42
    import pytest

    with pytest.raises(ValueError):
        assets._on_a_deep_stack(lambda: (_ for _ in ()).throw(ValueError("x")))


# --- the unmasked twin, for the answer side ----------------------------------------------

# A box over the whole middle band of a 300x200 picture, in the fractions `textmask` stores.
BAND = (0.05, 0.35, 0.95, 0.35, 0.95, 0.60, 0.05, 0.60)


def lettered(path, size=(300, 200)):
    """A flag with something in the band a mask would cover - a solid colour paints out
    to itself, and a test on one would pass whether or not anything happened."""
    image = Image.new("RGB", size, (200, 30, 40))
    ImageDraw.Draw(image).rectangle(
        (int(size[0] * 0.10), int(size[1] * 0.40), int(size[0] * 0.90), int(size[1] * 0.55)),
        fill=(255, 255, 255))
    image.save(path, format="PNG")
    return path


def test_nothing_taken_out_means_no_second_file(tmp_path):
    """The copy is only information where something was removed.

    Always emitting one costs a world deck 3,789 files and about 348 MB whose content
    duplicates the file beside it; emitting only where the two differ costs 362 files and
    30 MB. `prepare` is the one place that knows, so it decides and says so.
    """
    src = png(tmp_path / "SWE-f1.png", (300, 200))
    twin = tmp_path / "SWE-f1u.png"
    stats = assets.prepare(src, tmp_path / "SWE-f1.png.out", unmasked_target=twin)
    assert stats["unmasked"] is False
    assert not twin.exists()


def test_a_painted_asset_keeps_the_picture_as_published_beside_it(tmp_path):
    src = lettered(tmp_path / "SWE-f1.png")
    spec = assets.AssetSpec(height_px=200)
    masked, twin = tmp_path / "out.png", tmp_path / "out-u.png"
    stats = assets.prepare(src, masked, spec, masks=(BAND,), unmasked_target=twin)
    assert stats["unmasked"] is True and twin.exists()
    # The twin is exactly what the source renders to with no mask at all - not merely
    # "different from the masked one".
    plain = tmp_path / "plain.png"
    assets.prepare(src, plain, spec)
    assert twin.read_bytes() == plain.read_bytes()
    assert masked.read_bytes() != plain.read_bytes()


def test_a_redacted_svg_rasterises_twice_and_the_twin_keeps_its_text(tmp_path):
    # The one case a single decode cannot serve: redaction happens before any pixel exists.
    src = tmp_path / "SLV.3_1-f1.svg"
    src.write_text(CHALATENANGO, encoding="utf-8")
    spec = assets.AssetSpec(height_px=200)
    masked, twin, plain = tmp_path / "q.png", tmp_path / "a.png", tmp_path / "plain.png"
    names = assets.redaction_names("Chalatenango")
    stats = assets.prepare(src, masked, spec, redact=names, unmasked_target=twin)
    assets.prepare(src, plain, spec)
    assert stats["unmasked"] is True
    assert twin.read_bytes() == plain.read_bytes() != masked.read_bytes()


def test_the_keyline_is_drawn_on_both_pictures(tmp_path):
    # Every other normalisation is kept - the pinned height, RGBA, the keyline - because
    # the consistent-set argument is about how the deck looks, not what the card tests.
    src = lettered(tmp_path / "SWE-f1.png")
    spec = assets.AssetSpec(height_px=200)
    twin, plain = tmp_path / "a.png", tmp_path / "plain.png"
    assets.prepare(src, tmp_path / "q.png", spec, keyline=True, masks=(BAND,), unmasked_target=twin)
    assets.prepare(src, plain, spec, keyline=True)
    assert twin.read_bytes() == plain.read_bytes()
    with Image.open(twin) as image:
        assert image.convert("RGBA").getpixel((0, 0))[:3] == (140, 140, 140)     # the keyline colour


def test_the_twins_cache_key_leaves_out_the_masks_and_the_redaction(tmp_path):
    # It does not depend on either, so editing a mask box re-renders the masked file alone.
    svg = tmp_path / "X-f1.svg"
    svg.write_text(CHALATENANGO, encoding="utf-8")
    spec = assets.AssetSpec()
    twin_key = assets.source_fingerprint(svg, spec)
    assert twin_key == assets.source_fingerprint(svg, spec)
    assert twin_key != assets.source_fingerprint(svg, spec, redact=("chalatenango",))
    assert twin_key != assets.source_fingerprint(svg, spec, masks=(BAND,))


def cache_for(tmp_path):
    from src.media import MediaCache

    return MediaCache(tmp_path / "build", "map-fp")


def test_editing_a_mask_re_renders_the_masked_file_and_leaves_its_twin(tmp_path):
    from src.codes import parse_one

    code = parse_one("SWE")
    src = png(tmp_path / "SWE-f1.png", (300, 200))
    spec = assets.AssetSpec(height_px=200)
    cache = cache_for(tmp_path)
    made = assets.prepare_cached(cache, code, src, "flag", 1, spec, masks=(BAND,))
    assert made.rendered and made.basename == "SWE-f1.png" and made.unmasked_basename == "SWE-f1u.png"
    assert made.unmasked_path.exists()

    # Nothing changed: nothing is drawn, and the twin is still named.
    again = assets.prepare_cached(cache, code, src, "flag", 1, spec, masks=(BAND,))
    assert again.rendered is False and again.unmasked_basename == "SWE-f1u.png"

    # A hand-edited box. The masked file must be redrawn; the twin must not be touched,
    # which is what the sentinel proves - a re-render would overwrite it.
    made.unmasked_path.write_bytes(b"sentinel: not re-rendered")
    moved = (0.05, 0.10, 0.95, 0.10, 0.95, 0.30, 0.05, 0.30)
    third = assets.prepare_cached(cache, code, src, "flag", 1, spec, masks=(moved,))
    assert third.rendered is True
    assert third.unmasked_path.read_bytes() == b"sentinel: not re-rendered"


def test_an_unmasked_asset_costs_no_second_cache_entry(tmp_path):
    from src.codes import parse_one

    code = parse_one("SWE")
    src = png(tmp_path / "SWE-f1.png", (300, 200))
    cache = cache_for(tmp_path)
    made = assets.prepare_cached(cache, code, src, "flag", 1)
    assert made.unmasked_basename is None and made.unmasked_path is None
    assert not (cache.dir / "SWE-f1u.png").exists()
    # ...and a warm run neither re-renders it nor goes looking for a twin every time.
    assert assets.prepare_cached(cache, code, src, "flag", 1).rendered is False
    assert "SWE-f1u.png" not in cache._index


def _lines(*lines):
    spans = "".join(f'<tspan x="150" y="{40 + 40 * i}">{line}</tspan>' for i, line in enumerate(lines))
    return CHALATENANGO.replace('<text x="20" y="110" font-size="40" fill="#d4a017">CHALATENANGO</text>',
                                f'<text x="150" font-size="30" fill="#d4a017">{spans}</text>')


def test_only_the_line_spelling_the_name_goes_from_a_text_set_in_lines():
    # Kruševo's arms: the date above the name is a line of the same `<text>`.
    text, removed = assets.redact_text(_lines("2-12-VIII-1903", "КРУШЕВО"), assets.redaction_names("Крушево"))
    assert removed == 1 and "КРУШЕВО" not in text and "2-12-VIII-1903" in text and "<text" in text


def test_a_name_split_across_lines_still_takes_the_whole_text():
    text, removed = assets.redact_text(_lines("CHALA", "TENANGO"), assets.redaction_names("Chalatenango"))
    assert removed == 1 and text.count("<text") == 1
    assert "CHALA" not in text and "TENANGO" not in text and "1824" in text


# --- lossless recompression and mask overlays (ruled 2026-11-14 by Jens Nordmark (@nordmarj)) --------------------

def noisy(size=(37, 23), seed=3):
    """An RGBA picture with every channel varied, alpha included, so a lossy step would show."""
    import random

    rng = random.Random(seed)
    image = Image.new("RGBA", size)
    image.putdata([tuple(rng.randrange(256) for _ in range(4)) for _ in range(size[0] * size[1])])
    return image


@pytest.mark.parametrize("fmt", ["png", "webp"])
def test_encoding_is_lossless_alpha_included(fmt):
    image = noisy()
    with Image.open(io.BytesIO(assets.encode(image, assets.AssetSpec(format=fmt)))) as back:
        assert back.convert("RGBA").tobytes() == image.tobytes()


def test_a_few_colour_picture_is_written_smaller_than_pillow_writes_it():
    image = lettered_image()
    plain = io.BytesIO()
    image.save(plain, format="PNG", optimize=True)
    assert len(assets.encode(image)) < len(plain.getvalue())


def lettered_image():
    image = Image.new("RGBA", (300, 200), (200, 30, 40, 255))
    ImageDraw.Draw(image).rectangle((30, 80, 270, 110), fill=(255, 255, 255, 255))
    return image


def test_a_masked_picture_ships_as_its_twin_and_an_overlay(tmp_path):
    from src.codes import parse_one

    code = parse_one("SWE")
    src = lettered(tmp_path / "SWE-f1.png")
    spec = assets.AssetSpec(height_px=200)
    cache = cache_for(tmp_path)
    made = assets.prepare_cached(cache, code, src, "flag", 1, spec, masks=(BAND,))
    assert made.overlay_basename == "SWE-f1o.png" and made.shown == ("SWE-f1u.png", "SWE-f1o.png")
    assert not made.path.exists() and set(made.files) == {made.unmasked_path, made.overlay_path}

    # The stack draws exactly the masked picture a whole copy would be.
    copy = tmp_path / "copy.png"
    assets.prepare(src, copy, spec, masks=(BAND,))
    with Image.open(copy) as image:
        assert made.question_image().tobytes() == image.convert("RGBA").tobytes()

    again = assets.prepare_cached(cache, code, src, "flag", 1, spec, masks=(BAND,))
    assert again.rendered is False and again.shown == made.shown


def test_a_mask_edit_over_a_cached_twin_keeps_a_redacted_name_off_the_question(tmp_path):
    # With the twin cached, an overlay drawn against the *redacted* render holds only the mask paint, and stacked
    # over the published twin it lets the removed `<text>` show (AR-U, EG-BH and SYR.5_1 showed their names so).
    from src.codes import parse_one

    code = parse_one("SLV")
    src = tmp_path / "SLV-f1.svg"
    src.write_text(CHALATENANGO, encoding="utf-8")
    spec = assets.AssetSpec(height_px=200)
    names = assets.redaction_names("Chalatenango")
    year = (0.05, 0.75, 0.40, 0.75, 0.40, 0.95, 0.05, 0.95)          # the "1824" line, not the name
    cache = cache_for(tmp_path)
    first = assets.prepare_cached(cache, code, src, "flag", 1, spec, redact=names, masks=(year,))
    assert first.overlay_basename and first.unmasked_path.exists()

    # A mask edit: the overlay is redrawn, the twin is fresh and reused.
    wider = (0.05, 0.72, 0.45, 0.72, 0.45, 0.97, 0.05, 0.97)
    second = assets.prepare_cached(cache, code, src, "flag", 1, spec, redact=names, masks=(wider,))
    assert second.rendered and second.overlay_basename

    def yellow(image):
        data = image.convert("RGB").crop((20, 70, 280, 115)).tobytes()
        return sum(1 for i in range(0, len(data), 3)
                   if data[i] > 180 and data[i + 1] > 130 and data[i + 2] < 90)

    with Image.open(second.unmasked_path) as twin:
        assert yellow(twin) > 100                       # the answer keeps the name
    assert yellow(second.question_image()) == 0        # the question does not
    cold = tmp_path / "cold.png"
    assets.prepare(src, cold, spec, redact=names, masks=(wider,))
    with Image.open(cold) as image:
        assert second.question_image().tobytes() == image.convert("RGBA").tobytes()


def test_an_overlay_hides_the_lettering_when_a_phone_scales_it():
    """A phone scales the twin and the overlay each on its own (on AnkiDroid an ungrown overlay showed Liberia's
    `LIBERIA` as ghost outlines). An overlay of only the changed pixels - letter-shaped where the paint matches the
    background - lets the letters' edges through its smoothed edge; grown, it does not, and still draws the masked
    picture exactly.
    Checked scaled, never only at native size: the native-size stack is exact either way."""
    import numpy as np
    from PIL import Image, ImageDraw

    twin = Image.new("RGBA", (120, 60), (255, 255, 255, 255))
    ImageDraw.Draw(twin).text((20, 20), "LIBERIA", fill=(0, 0, 0, 255))
    masked = Image.new("RGBA", twin.size, (255, 255, 255, 255))   # the paint matches the scroll
    for bare, grown in ((assets.overlay_of(twin, masked, grow_px=0), False),
                        (assets.overlay_of(twin, masked), True)):
        assert assets.stacked(twin, bare).tobytes() == masked.tobytes()
        for factor in (3, 0.5):
            size = (round(twin.width * factor), round(twin.height * factor))
            shown = Image.alpha_composite(twin.resize(size, Image.BILINEAR), bare.resize(size, Image.BILINEAR))
            darkest = int(np.asarray(shown)[..., :3].min())
            if grown:
                assert darkest == 255, factor
            elif factor == 3:
                assert darkest < 224   # the bare overlay leaks: what the phone showed


def test_overlays_can_be_turned_off(tmp_path):
    from src.codes import parse_one

    src = lettered(tmp_path / "SWE-f1.png")
    made = assets.prepare_cached(cache_for(tmp_path), parse_one("SWE"), src, "flag", 1,
                                 assets.AssetSpec(height_px=200, mask_overlays=False), masks=(BAND,))
    assert made.overlay_basename is None and made.shown == ("SWE-f1.png",) and made.path.exists()


def test_paint_left_partly_transparent_keeps_the_whole_copy():
    # An overlay pixel that is not opaque would let the lettering under it through.
    before = lettered_image()
    after = before.copy()
    ImageDraw.Draw(after).rectangle((30, 80, 270, 110), fill=(200, 30, 40, 255))
    assert assets.overlay_of(before, after) is not None
    ImageDraw.Draw(after).rectangle((30, 80, 40, 110), fill=(200, 30, 40, 128))
    assert assets.overlay_of(before, after) is None
    assert assets.overlay_of(before, before) is None          # nothing painted, nothing to stack


def test_webp_runs_name_every_file_webp(tmp_path):
    from src.codes import parse_one

    src = lettered(tmp_path / "SWE-f1.png")
    made = assets.prepare_cached(cache_for(tmp_path), parse_one("SWE"), src, "flag", 1,
                                 assets.AssetSpec(height_px=200, format="webp"), masks=(BAND,))
    assert made.shown == ("SWE-f1u.webp", "SWE-f1o.webp")
    with Image.open(made.overlay_path) as image:
        assert image.format == "WEBP"
    assert assets.question_files(tmp_path / "build", "SWE", "flag", 1) == made.files
