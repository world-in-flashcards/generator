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


def test_a_picture_cut_out_of_another_says_so():
    def line(note, credit="A. Person"):
        return assets.with_terms("u", {"licence": "CC BY 4.0", "credit": credit, "note": note}, keyline=True, masked=False)

    crop = "recipe: kind=cropped-from-publication ;; box=189,81,411,293"
    assert line(f"{crop} of the 600x360 flag") == "u [CC BY 4.0; changes: cut out of the flag, keyline added]"
    assert line(f"{crop} of the scanned page") == "u [CC BY 4.0; changes: cut out of a page of the document, keyline added]"
    assert line(f"{crop} ;; page=4") == "u [CC BY 4.0; changes: cut out of a page of the document, keyline added]"
    assert line(crop) == "u [CC BY 4.0; changes: cut out of the original, keyline added]"
    # Not where the credit already says it, nor on a picture that was not cut.
    plain = "u [CC BY 4.0; changes: keyline added]"
    assert line(crop, "A. Person (cut out of the flag by World in Flashcards)") == plain
    assert line("page web:0123456789abcdef") == plain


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
# of the 1,080, measured 2026-11-19. Their `keyline` cell reads `yes`. Since 2026-12-14 the files are the originals the
# copies were made from, each measured again: nine moved, 572 carry it.
KEYLINED_GEOSIWK_FLAGS = frozenset({
    "AFG-f1.svg", "AIA-f1.svg", "ALB-f3.svg", "AR-C-f1.svg", "AR-D-f1.svg", "AR-E-f1.svg", "AR-F-f1.svg",
    "AR-G-f1.svg", "AR-H-f1.svg", "AR-J-f1.svg", "AR-J-f2.svg", "AR-L-f1.svg", "AR-M-f1.svg", "AR-N-f1.svg",
    "AR-P-f1.svg", "AR-Q-f1.svg", "AR-R-f1.svg", "AR-T-f1.svg", "AR-V-f1.svg", "AR-W-f1.svg", "AR-X-f1.svg",
    "AR-Y-f1.svg", "ARE-f1.svg", "ARG-f1.svg", "ARG-f2.svg", "ASM-f1.svg", "AT-2-f1.svg", "AT-4-f1.svg", "AT-5-f1.svg",
    "AT-6-f1.svg", "AT-7-f1.svg", "AT-8-f1.svg", "AT-9-f1.svg", "ATF-f1.svg", "ATG-f2.svg", "AU-NSW-f1.svg",
    "AU-QLD-f1.svg", "AU-SA-f1.svg", "AU-TAS-f1.svg", "AU-VIC-f1.svg", "AU-WA-f1.svg", "AUS-f1.svg", "AUT-f1.svg",
    "AUT-f2.svg", "BA-SRP-f1.svg", "BDI-f1.svg", "BE-VLG-f1.svg", "BEL-f3.svg", "BGD-f3.svg", "BGR-f1.svg",
    "BGR-f3.svg", "BHR-f1.svg", "BHS-f2.svg", "BHS-f3.svg", "BHS-f4.svg", "BMU-f1.svg", "BO-H-f1.svg", "BO-N-f1.svg",
    "BO-P-f1.svg", "BO-S-f1.svg", "BO-T-f1.svg", "BOL-f3.svg", "BQ-BO-f1.svg", "BR-AL-f1.svg", "BR-AM-f1.svg",
    "BR-BA-f1.svg", "BR-DF-f1.svg", "BR-ES-f1.svg", "BR-MA-f1.svg", "BR-MG-f1.svg", "BR-MS-f1.svg", "BR-PA-f1.svg",
    "BR-PE-f1.svg", "BR-RN-f1.svg", "BR-RR-f1.svg", "BR-RS-f1.svg", "BR-SP-f1.svg", "BR-TO-f1.svg", "BRB-f2.svg",
    "BRN-f1.svg", "CA-BC-f1.svg", "CA-MB-f1.svg", "CA-NL-f1.svg", "CA-NS-f1.svg", "CA-NT-f1.svg", "CA-NU-f1.svg",
    "CA-ON-f1.svg", "CA-PE-f1.svg", "CA-QC-f1.svg", "CA-YT-f1.svg", "CAF-f1.svg", "CAN-f1.svg", "CAN-f2.svg",
    "CH-AG-f1.svg", "CH-AI-f1.svg", "CH-AR-f1.svg", "CH-BL-f1.svg", "CH-BS-f1.svg", "CH-FR-f1.svg", "CH-GR-f1.svg",
    "CH-JU-f1.svg", "CH-LU-f1.svg", "CH-NE-f1.svg", "CH-OW-f1.svg", "CH-SO-f1.svg", "CH-TG-f1.svg", "CH-VD-f1.svg",
    "CH-VS-f1.svg", "CH-ZG-f1.svg", "CH-ZH-f1.svg", "CHL-f1.svg", "CIV-f1.svg", "CL-AI-f1.svg", "CL-CO-f1.svg",
    "CL-LR-f1.svg", "CL-NB-f1.svg", "CO-AMA-f1.svg", "CO-ANT-f1.svg", "CO-ATL-f1.svg", "CO-BOY-f1.svg",
    "CO-CAQ-f1.svg", "CO-CES-f1.svg", "CO-COR-f1.svg", "CO-GUV-f1.svg", "CO-HUI-f1.svg", "CO-LAG-f1.svg",
    "CO-MET-f1.svg", "CO-PUT-f1.svg", "CO-SAP-f1.svg", "CO-SUC-f1.svg", "CO-VAC-f1.png", "CO-VAU-f1.svg", "COK-f1.svg",
    "CRI-f1.svg", "CRI-f2.svg", "CUB-f1.svg", "CYM-f1.svg", "CYN-f1.svg", "CYP-f1.svg", "CZ-20-f1.svg", "CZ-31-f1.svg",
    "CZ-63-f1.svg", "CZ-64-f1.svg", "CZE-f1.svg", "DE-BB-f1.svg", "DE-BE-f1.svg", "DE-BY-f1.svg", "DE-BY-f2.svg",
    "DE-HB-f1.svg", "DE-HB-f2.svg", "DE-HB-f3.svg", "DE-HE-f1.svg", "DE-HE-f2.svg", "DE-MV-f1.svg", "DE-MV-f2.svg",
    "DE-NW-f1.svg", "DE-NW-f2.svg", "DE-SH-f1.svg", "DE-SH-f2.svg", "DE-SN-f1.svg", "DE-SN-f2.svg", "DE-TH-f1.svg",
    "DE-TH-f2.svg", "DJI-f1.svg", "DMA-f1.svg", "DNK-f1.svg", "DNK-f2.svg", "DNK-f3.svg", "DOM-f2.svg", "DZA-f1.svg",
    "DZA-f2.svg", "EC-D-f1.svg", "EC-E-f1.svg", "EC-G-f1.svg", "EC-I-f1.svg", "EC-M-f1.svg", "EC-N-f1.svg",
    "EC-R-f1.svg", "EC-SD-f1.svg", "EC-U-f1.svg", "EC-W-f1.svg", "EC-Z-f1.svg", "EE-37-f1.svg", "EE-39-f1.svg",
    "EE-45-f1.svg", "EE-50-f1.svg", "EE-52-f1.svg", "EE-56-f1.svg", "EE-60-f1.svg", "EE-64-f1.svg", "EE-68-f1.svg",
    "EE-71-f1.svg", "EE-74-f1.svg", "EE-79-f1.svg", "EE-81-f1.svg", "EE-84-f1.svg", "EE-87-f1.svg", "EGY-f1.svg",
    "EGY-f2.svg", "ES-AN-f1.svg", "ES-AN-f2.svg", "ES-CB-f1.svg", "ES-CE-f1.svg", "ES-CL-f1.svg", "ES-CM-f1.svg",
    "ES-CN-f1.svg", "ES-CN-f2.svg", "ES-EX-f1.svg", "ES-EX-f2.svg", "ES-GA-f1.svg", "ES-GA-f2.svg", "ES-PV-f1.svg",
    "ES-RI-f1.svg", "ES-RI-f2.svg", "EST-f1.svg", "EST-f2.svg", "FI-05-f1.svg", "FI-07-f1.svg", "FI-13-f1.svg",
    "FI-18-f1.svg", "FIN-f1.svg", "FIN-f2.svg", "FJI-f1.svg", "FJI-f2.svg", "FJI-f3.svg", "FJI-f4.svg", "FLK-f1.svg",
    "FLK-f2.svg", "FR-20R-f1.svg", "FR-BFC-f1.svg", "FR-BRE-f1.svg", "FR-CVL-f1.svg", "FR-NAQ-f1.svg", "FR-PAC-f1.svg",
    "FRA-f1.svg", "FRA-f2.svg", "FRO-f1.svg", "GB-ENG-f1.svg", "GB-SCT-f1.svg", "GB-WLS-f1.svg", "GBR-f1.svg",
    "GEO-f1.svg", "GEO-f2.svg", "GEO-f3.svg", "GGY-f1.svg", "GGY.1_1-f1.svg", "GHA-f3.svg", "GIB-f1.svg", "GNQ-f1.svg",
    "GRC-f1.svg", "GRL-f1.svg", "GTM-f1.svg", "GTM-f2.svg", "HR-01-f1.svg", "HR-02-f1.svg", "HR-03-f1.png",
    "HR-05-f1.png", "HR-09-f1.svg", "HR-10-f1.png", "HR-12-f1.svg", "HR-13-f1.png", "HR-16-f1.svg", "HR-19-f1.png",
    "HR-20-f1.svg", "HRV-f1.svg", "HRV-f2.svg", "HU-BK-f1.svg", "HU-BU-f1.svg", "HU-HB-f1.svg", "HU-VE-f1.svg",
    "HUN-f1.svg", "ID-JK-f1.svg", "IDN-f1.svg", "IND-f1.svg", "IND-f4.svg", "IRL-f1.svg", "IRN-f1.svg", "IRQ-f1.svg",
    "ISL-f1.svg", "ISL-f2.svg", "ISR-f1.svg", "ISR-f3.svg", "IT-32-f1.svg", "IT-52-f1.svg", "IT-57-f1.svg",
    "IT-82-f1.svg", "IT-88-f1.svg", "ITA-f1.svg", "ITA-f2.svg", "ITA-f4.svg", "JAM-f3.svg", "JEY-f1.svg", "JOR-f1.svg",
    "JP-02-f1.svg", "JP-11-f1.svg", "JP-13-f2.svg", "JP-14-f1.svg", "JP-16-f1.svg", "JP-21-f1.svg", "JP-29-f1.svg",
    "JP-30-f1.svg", "JP-42-f1.svg", "JP-44-f1.svg", "JP-46-f1.svg", "JP-47-f1.svg", "JPN-f1.svg", "KAZ-f3.svg",
    "KIR-f1.svg", "KNA-f2.svg", "KOR-f1.svg", "KR-11-f1.svg", "KR-49-f1.svg", "KWT-f1.svg", "LBN-f1.svg", "LBR-f1.svg",
    "LKA-f2.svg", "LSO-f1.svg", "LTU-f3.svg", "LUX-f1.svg", "LUX-f2.svg", "LVA-f1.svg", "LVA-f2.svg", "MCO-f1.svg",
    "MCO-f2.svg", "MD-BA-f1.png", "MD-CL-f1.gif", "MD-CS-f1.jpg", "MD-CT-f1.gif", "MD-CU-f1.svg", "MD-ED-f1.svg",
    "MD-FA-f1.gif", "MD-GA-f1.svg", "MD-GL-f1.gif", "MD-LE-f1.png", "MD-OR-f1.gif", "MD-RE-f1.svg", "MD-RI-f1.gif",
    "MD-SI-f1.gif", "MD-SO-f1.svg", "MD-ST-f1.gif", "MD-SV-f1.gif", "MD-TE-f1.png", "MD-UN-f1.svg", "MDA.15_1-f1.svg",
    "MDA.4_1-f1.jpg", "MDG-f1.svg", "MEX-f1.svg", "MLT-f1.svg", "MLT-f2.svg", "MSR-f1.svg", "MUS-f4.svg",
    "MX-BCS-f1.svg", "MX-DUR-f1.svg", "MX-GRO-f1.svg", "MX-QUE-f1.svg", "MX-ROO-f1.svg", "MX-TAM-f1.svg",
    "MX-YUC-f1.svg", "MY-04-f1.svg", "MY-06-f1.svg", "MY-07-f1.svg", "MY-08-f1.svg", "MY-11-f1.svg", "MY-12-f1.svg",
    "MY-14-f1.svg", "MY-15-f1.svg", "MY-16-f1.svg", "MYS-f1.svg", "MYS-f4.svg", "NER-f1.svg", "NFK-f1.svg",
    "NGA-f1.svg", "NGA-f2.svg", "NGA-f3.svg", "NGA-f4.svg", "NGA-f5.svg", "NIU-f1.svg", "NL-DR-f1.svg", "NL-FR-f1.svg",
    "NL-GR-f1.svg", "NL-LI-f1.svg", "NL-NB-f1.svg", "NL-UT-f1.svg", "NL-ZE-f1.svg", "NL-ZH-f1.svg", "NLD-f1.svg",
    "NO-31-f1.svg", "NO-32-f1.svg", "NO-33-f1.svg", "NO-50-f1.svg", "NOR-f1.svg", "NOR-f2.svg", "NZL-f1.svg",
    "NZL-f2.svg", "OMN-f1.svg", "OMN-f2.svg", "PAK-f1.svg", "PAN-f1.svg", "PCN-f1.svg", "PE-APU-f1.svg",
    "PE-LAL-f1.svg", "PE-PIU-f1.svg", "PER-f1.svg", "PER-f2.png", "PER-f3.svg", "PHL-f1.svg",
    "PK-JK-f1.svg", "PL-04-f1.svg", "PL-06-f1.svg", "PL-08-f1.svg", "PL-08-f2.svg", "PL-12-f1.svg", "PL-18-f1.svg",
    "PL-20-f1.svg", "PL-26-f1.svg", "PL-28-f1.svg", "PL-32-f1.svg", "PNG-f2.svg", "POL-f1.svg", "POL-f2.svg",
    "POL-f3.svg", "PRI-f1.svg", "PRY-f1.svg", "PRY-f2.svg", "PSE-f1.svg", "PSE-f2.svg", "PT-20-f1.svg", "PYF-f1.svg",
    "QAT-f1.svg", "REU-f1.svg", "RU-AL-f1.svg", "RU-ARK-f1.svg", "RU-BA-f1.svg", "RU-BEL-f1.svg", "RU-BU-f1.svg",
    "RU-CE-f1.svg", "RU-CHU-f1.svg", "RU-IN-f1.svg", "RU-IRK-f1.svg", "RU-KAM-f1.svg", "RU-KB-f1.svg", "RU-KGD-f1.svg",
    "RU-KGN-f1.svg", "RU-KHA-f1.svg", "RU-KHM-f1.svg", "RU-KIR-f1.svg", "RU-KK-f1.svg", "RU-KLU-f1.svg",
    "RU-KO-f1.svg", "RU-KRS-f1.svg", "RU-KRY-f1.svg", "RU-LEN-f1.svg", "RU-ME-f1.svg", "RU-MO-f1.svg", "RU-NEN-f1.svg",
    "RU-NGR-f1.svg", "RU-NIZ-f1.svg", "RU-NVS-f1.svg", "RU-OMS-f1.svg", "RU-PER-f1.svg", "RU-PRI-f1.svg",
    "RU-PSK-f1.svg", "RU-ROS-f1.svg", "RU-RYA-f1.svg", "RU-SAM-f1.svg", "RU-SAR-f1.svg", "RU-SE-f1.svg",
    "RU-STA-f1.svg", "RU-SVE-f1.svg", "RU-TOM-f1.svg", "RU-TY-f1.svg", "RU-TYU-f1.svg", "RU-UD-f1.svg",
    "RU-VLG-f1.svg", "RU-YEV-f1.svg", "RUS-f1.svg", "SDN-f1.svg", "SE-AC-f1.svg", "SE-BD-f1.svg", "SE-O-f1.svg",
    "SE-S-f1.svg", "SE-T-f1.svg", "SE-U-f1.svg", "SE-X-f1.svg", "SE-Z-f1.svg", "SEN-f1.svg", "SGP-f1.svg",
    "SGS-f1.svg", "SH-AC-f1.svg", "SH-HL-f1.svg", "SH-TA-f1.svg", "SHN-f1.svg", "SK-BC-f1.svg", "SK-BL-f1.svg",
    "SK-PV-f1.svg", "SK-TC-f1.svg", "SLE-f1.svg", "SLE-f2.svg", "SLV-f3.svg", "SMR-f1.svg", "SOL-f1.svg", "SPM-f1.svg",
    "SRB-f1.svg", "SUR-f1.svg", "SVK-f1.svg", "SVN-f1.svg", "SXM-f1.svg", "SYC-f1.svg", "SYR-f1.svg", "TCA-f1.svg",
    "THA-f1.svg", "THA-f2.svg", "TJK-f1.svg", "TON-f1.svg", "TON-f2.svg", "TTO-f1.svg", "TTO-f2.svg", "TUV-f1.svg",
    "UA-07-f1.svg", "UA-12-f1.svg", "UA-18-f1.svg", "UA-26-f1.svg", "UA-35-f1.svg", "UA-43-f1.svg", "UA-51-f1.svg",
    "UA-56-f1.svg", "UA-65-f1.svg", "UA-74-f1.svg", "UKR-f3.svg", "URY-f1.svg", "US-AL-f1.svg", "US-CO-f1.svg",
    "US-DC-f1.svg", "US-GA-f1.svg", "US-HI-f1.svg", "US-MA-f1.svg", "US-MD-f1.svg", "US-MO-f1.svg", "US-NC-f1.svg",
    "US-RI-f1.svg", "US-TX-f1.svg", "US-UT-f1.svg", "USA-f1.svg", "UY-AR-f1.svg", "UY-CA-f1.svg", "UY-CL-f1.svg",
    "UY-CO-f1.svg", "UY-MA-f1.png", "UY-PA-f1.svg", "UY-RN-f1.svg", "UY-SO-f1.svg", "UZB-f1.svg",
    "VAT-f1.svg", "VE-E-f1.svg", "VE-J-f1.svg", "VE-K-f1.svg", "VE-L-f1.svg", "VE-R-f1.svg", "VE-T-f1.svg",
    "VE-U-f1.svg", "VE-W-f1.svg", "VE-X-f1.svg", "VGB-f1.svg", "VIR-f1.svg", "VNM-f3.svg", "VUT-f2.svg", "YEM-f1.svg",
    "ZAF-f1.svg", "ZAF-f3.svg", "ZWE-f1.svg",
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
