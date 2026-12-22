import io
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from reportlab.pdfbase.pdfmetrics import stringWidth

import engine
from engine import LayoutOptions, PhotoItem


def save(path, size=(60, 80), color="red", mode="RGB", **kwargs):
    Image.new(mode, size, color).save(path, **kwargs)
    return path


def render(photo, options=LayoutOptions(30, 40), rotated=False):
    return Image.open(io.BytesIO(engine.render_photo(photo, options, rotated))).convert("RGB")


def is_color(pixel, expected):
    return all(abs(a - b) < 25 for a, b in zip(pixel, expected))


RED, BLUE, WHITE = (255, 0, 0), (0, 0, 255), (255, 255, 255)


def photos(count, copies=1):
    return [PhotoItem(Path(f"foto{i}.jpg"), copies=copies) for i in range(count)]


def test_natural_order_and_ignored_entries(tmp_path):
    for name in ("foto10.png", "foto2.png", "Foto1.png", "._foto1.png"):
        save(tmp_path / name)
    (tmp_path / "pasta.jpg").mkdir()
    (tmp_path / "nota.txt").write_text("x")
    assert [p.name for p in engine.list_images(tmp_path)] == ["Foto1.png", "foto2.png", "foto10.png"]


def test_crop_does_not_distort(tmp_path):
    img = Image.new("RGB", (1600, 900), "white")
    ImageDraw.Draw(img).ellipse((650, 300, 950, 600), fill="black")
    img.save(tmp_path / "a.png")
    out = render(PhotoItem(tmp_path / "a.png")).convert("L").point(lambda v: 255 * (v < 128))
    left, top, right, bottom = out.getbbox()
    assert abs((right - left) - (bottom - top)) <= 2


def test_contain_keeps_whole_photo_with_white_border(tmp_path):
    out = render(PhotoItem(save(tmp_path / "a.png", (400, 100)), fit=engine.FIT_CONTAIN))
    assert is_color(out.getpixel((out.width // 2, out.height // 2)), RED)
    assert is_color(out.getpixel((out.width // 2, 5)), WHITE)


def half_and_half(path, **kwargs):
    img = Image.new("RGB", (400, 300), RED)
    img.paste(BLUE, (0, 0, 200, 300))
    img.save(path, **kwargs)
    return path


def test_exif_orientation(tmp_path):
    exif = Image.Exif()
    exif[0x112] = 6
    out = render(PhotoItem(half_and_half(tmp_path / "a.jpg", exif=exif, quality=95)))
    assert is_color(out.getpixel((out.width // 2, 10)), BLUE)
    assert is_color(out.getpixel((out.width // 2, out.height - 10)), RED)


def test_focus_and_manual_rotation(tmp_path):
    path = half_and_half(tmp_path / "a.png")
    square = LayoutOptions(20, 40)
    assert is_color(render(PhotoItem(path, focus_x=0), square).getpixel((100, 200)), BLUE)
    assert is_color(render(PhotoItem(path, focus_x=1), square).getpixel((100, 200)), RED)
    # Girar 90° no sentido horário leva o lado esquerdo para o topo.
    out = render(PhotoItem(path, rotation=90))
    assert is_color(out.getpixel((out.width // 2, 10)), BLUE)


def test_sheet_rotation_is_clockwise(tmp_path):
    img = Image.new("RGB", (300, 400), RED)
    img.paste(BLUE, (0, 0, 300, 200))
    img.save(tmp_path / "a.png")
    out = render(PhotoItem(tmp_path / "a.png"), rotated=True)
    assert out.width > out.height
    assert is_color(out.getpixel((out.width - 10, out.height // 2)), BLUE)


@pytest.mark.parametrize("mode,color,expected", [
    ("RGBA", (0, 0, 0, 0), WHITE),
    ("LA", (0, 0), WHITE),
    ("L", 255, WHITE),
    ("1", 1, WHITE),
    ("I;16", 32768, (128, 128, 128)),
])
def test_image_modes(tmp_path, mode, color, expected):
    out = render(PhotoItem(save(tmp_path / "a.png", mode=mode, color=color)))
    assert is_color(out.getpixel((50, 50)), expected)


@pytest.mark.parametrize("name", ["a.webp", "a.tiff", "a.heic", "a.bmp"])
def test_formats(tmp_path, name):
    save(tmp_path / name)
    assert engine.is_image_file(tmp_path / name)
    assert is_color(render(PhotoItem(tmp_path / name)).getpixel((50, 50)), RED)


@pytest.mark.parametrize("width", range(1, 201))
def test_no_column_lost_to_rounding(width):
    assert engine._capacity(LayoutOptions(width, 40, crop_marks=False), width, 40)[0] == 200 // width


def test_auto_rotate_only_when_it_saves_paper():
    options = LayoutOptions(70, 100, margin=0)
    assert len(engine.plan_pages(photos(8), options)) == 1
    assert engine.plan_pages(photos(8), options)[0].rotated
    assert not engine.plan_pages(photos(4), options)[0].rotated
    assert len(engine.plan_pages(photos(8), replace(options, auto_rotate=False))) == 2


def test_photo_larger_than_paper():
    with pytest.raises(ValueError):
        engine.plan_pages(photos(1), LayoutOptions(300, 300))


@pytest.mark.parametrize("paper", engine.PAPER_SIZES.values())
@pytest.mark.parametrize("margin,gap", [(5, 0), (5, 3), (12, 1.5), (0, 0)])
@pytest.mark.parametrize("size", [(50, 70), (40, 41), (30, 40), (90, 60)])
def test_everything_stays_inside_the_printable_area(paper, margin, gap, size):
    options = LayoutOptions(*size, paper=paper, margin=margin, gap=gap)
    for page in engine.plan_pages(photos(37), options):
        for cell in page.cells:
            assert cell.x >= margin + 5 - 1e-6
            assert cell.y >= margin + 5 - 1e-6
            assert cell.x + cell.w <= paper[0] - margin - 5 + 1e-6
            assert cell.y + cell.h <= paper[1] - margin - 5 + 1e-6
        limit = margin or engine.PRINTER_SAFE_MM
        for x1, y1, x2, y2 in page.marks:
            assert abs(x1 - x2) + abs(y1 - y2) >= 0.99
            for x, y in ((x1, y1), (x2, y2)):
                assert limit - 1e-6 <= x <= paper[0] - limit + 1e-6
                assert limit - 1e-6 <= y <= paper[1] - limit + 1e-6


def test_copies_and_page_order():
    pages = engine.plan_pages(photos(5, copies=10), LayoutOptions(30, 40))
    assert sum(len(page.cells) for page in pages) == 50
    first, second = pages
    assert engine.page_sequence(pages, engine.BACK_INTERLEAVED) == [
        (first, False), (first, True), (second, False), (second, True)]
    assert engine.page_sequence(pages, engine.BACK_SEPARATE) == [
        (first, False), (second, False), (first, True), (second, True)]
    assert engine.page_sequence(pages, engine.BACK_NONE) == [(first, False), (second, False)]


@pytest.mark.parametrize("name", [
    "Ana", "IMG_20260720_145532_formatura_turma", "a" * 300, "Joa\u0303o da Silva Sauro Pereira"])
@pytest.mark.parametrize("size", [(30, 40), (20, 20), (100, 8)])
def test_back_text_fits_cell(name, size):
    font, lines = engine.fit_back_text(name, *size)
    assert lines
    assert all(stringWidth(line, "Helvetica", font) <= (size[0] - 2) * engine.mm + 0.01 for line in lines)
    assert len(lines) * font * 1.2 <= (size[1] - 2) * engine.mm + 0.01
    assert "\u0303" not in "".join(lines)


def test_bad_file_is_skipped_and_reported(tmp_path):
    good = save(tmp_path / "a.jpg")
    bad = tmp_path / "b.jpg"
    bad.write_bytes(b"lixo")
    out = tmp_path / "o.pdf"
    result = engine.generate_pdf([PhotoItem(good), PhotoItem(bad)], LayoutOptions(30, 40), out)
    assert (result.photos, result.sheets) == (1, 1)
    assert [path for path, _ in result.skipped] == [bad]
    assert out.read_bytes().startswith(b"%PDF")
    assert not list(tmp_path.glob(".*"))


def test_cancel_and_failure_preserve_existing_pdf(tmp_path):
    out = tmp_path / "o.pdf"
    out.write_bytes(b"antigo")
    good = PhotoItem(save(tmp_path / "a.jpg"))
    with pytest.raises(engine.GenerationCancelled):
        engine.generate_pdf([good], LayoutOptions(30, 40), out, is_cancelled=lambda: True)
    bad = tmp_path / "b.jpg"
    bad.write_bytes(b"lixo")
    with pytest.raises(ValueError):
        engine.generate_pdf([PhotoItem(bad)], LayoutOptions(30, 40), out)
    assert out.read_bytes() == b"antigo"


@pytest.mark.parametrize("size", [(30, 40), (50, 70), (70, 100), (10, 10), (180, 270)])
def test_feed_guides_stay_outside_photos_and_marks(size):
    options = LayoutOptions(*size)
    for page in engine.plan_pages(photos(60), options):
        for is_back in (False, True):
            guides = engine.feed_guides(page, is_back, options)
            assert guides.arrows
            marks_x = [x1 for x1, _, x2, _ in page.marks if x1 == x2]
            spans = [(min(x for x, _ in a), max(x for x, _ in a)) for a in guides.arrows]
            spans += [
                (x, x + stringWidth(text, "Helvetica", guides.font_size) / engine.mm)
                for x, _, text in guides.texts
            ]
            assert not any(low <= x <= high for low, high in spans for x in marks_x)
            ys = [y for arrow in guides.arrows for _, y in arrow] + [y for _, y, _ in guides.texts]
            assert min(ys) >= engine.PRINTER_SAFE_MM
            assert max(ys) <= page.cells[0].y


def test_no_feed_guides_without_back():
    options = LayoutOptions(30, 40, back_mode=engine.BACK_NONE)
    assert engine.feed_guides(engine.plan_pages(photos(1), options)[0], False, options) is None


def test_without_margin_uses_the_whole_sheet():
    options = LayoutOptions(105, 148.5, margin=0, crop_marks=False)
    page, = engine.plan_pages(photos(4), options)
    assert len(page.cells) == 4
    assert page.marks == []
    assert engine.feed_guides(page, False, options) is None


@pytest.mark.parametrize("margin", [0, 5])
def test_pdf_has_exact_size_and_disables_scaling(tmp_path, monkeypatch, margin):
    drawn = []
    original = engine.canvas.Canvas.drawImage

    def spy(pdf, image, x, y, width, height):
        drawn.append((width / engine.mm, height / engine.mm))
        return original(pdf, image, x, y, width=width, height=height)

    monkeypatch.setattr(engine.canvas.Canvas, "drawImage", spy)
    out = tmp_path / "o.pdf"
    options = LayoutOptions(30, 40, margin=margin)
    engine.generate_pdf([PhotoItem(save(tmp_path / "a.jpg"), copies=4)], options, out)
    assert drawn == [pytest.approx((30, 40))] * 4
    page, = engine.plan_pages(photos(1, copies=4), options)
    edges = sorted({x1 for x1, _, x2, _ in page.marks if x1 == x2})
    assert edges[1] - edges[0] == pytest.approx(30)
    assert b"/PrintScaling /None" in out.read_bytes()


@pytest.mark.parametrize("margin,marks,border", [
    (0, False, 0), (5, False, 5), (0, True, 5), (5, True, 10), (8, True, 13)])
def test_crop_marks_add_their_own_border(margin, marks, border):
    options = LayoutOptions(10, 10, margin=margin, crop_marks=marks)
    assert options.border == border
    # Uma foto do tamanho exato da área útil cabe; 1 mm maior, não.
    limit = 210 - 2 * border
    fit = LayoutOptions(limit, 50, margin=margin, crop_marks=marks, auto_rotate=False)
    page, = engine.plan_pages(photos(1), fit)
    assert page.cells[0].x == pytest.approx(border)
    assert bool(page.marks) == marks
    with pytest.raises(ValueError):
        engine.plan_pages(photos(1), replace(fit, item_w=limit + 1))


def test_crop_marks_are_on_all_four_sides():
    page, = engine.plan_pages(photos(36), LayoutOptions(30, 40))
    left, right = page.cells[0].x, page.cells[-1].x + page.cells[-1].w
    top, bottom = page.cells[0].y, page.cells[-1].y + page.cells[-1].h
    assert sum(m[3] < top for m in page.marks) == sum(m[3] > bottom for m in page.marks) == page.cols + 1
    assert sum(m[2] < left for m in page.marks) == sum(m[2] > right for m in page.marks) == page.rows + 1
