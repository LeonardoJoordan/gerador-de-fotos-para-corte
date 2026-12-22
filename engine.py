"""Motor do gerador: leitura das fotos, diagramação das folhas e escrita do PDF.

Toda a geometria é calculada em milímetros, com origem no canto superior
esquerdo da folha. A prévia da interface e o PDF usam as mesmas funções, então
o que aparece na tela é o que será impresso.
"""

import io
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageCms, ImageOps
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

VALID_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
    VALID_EXTENSIONS |= {".heic", ".heif"}
except ImportError:
    pass  # O HEIC é opcional; os demais formatos continuam funcionando.

# O limite padrão do Pillow recusa fotos de 200 MP feitas por celulares atuais.
Image.MAX_IMAGE_PIXELS = 300_000_000

PAPER_SIZES = {
    "A4": (210.0, 297.0),
    "A3": (297.0, 420.0),
    "A5": (148.0, 210.0),
    "Carta": (215.9, 279.4),
    "Ofício (Legal)": (215.9, 355.6),
    "Foto 10 × 15 cm": (100.0, 150.0),
    "Foto 13 × 18 cm": (130.0, 180.0),
}

FIT_CROP = "crop"
FIT_CONTAIN = "contain"

BACK_NONE = "none"
BACK_INTERLEAVED = "interleaved"
BACK_SEPARATE = "separate"

DPI = 300
MIN_MARGIN_MM = 5
CROP_MARKS_MM = 5.0  # Faixa reservada para as marcas de corte em cada lado.
PRINTER_SAFE_MM = 3.0  # Faixa junto à borda que a maioria das impressoras não imprime.
EPSILON = 1e-6  # Absorve erros de ponto flutuante ao contar colunas e linhas.
BACK_FONT = "Helvetica"


class GenerationCancelled(Exception):
    """O usuário cancelou a geração."""


@dataclass(eq=False)
class PhotoItem:
    path: Path
    copies: int = 1
    fit: str = FIT_CROP
    rotation: int = 0  # Graus no sentido horário: 0, 90, 180 ou 270.
    focus_x: float = 0.5  # 0 mantém o lado esquerdo no corte; 1, o direito.
    focus_y: float = 0.5  # 0 mantém o topo no corte; 1, a base.


@dataclass(frozen=True)
class LayoutOptions:
    item_w: float
    item_h: float
    paper: tuple = PAPER_SIZES["A4"]
    margin: float = MIN_MARGIN_MM  # Margem de sangria; 0 a desativa.
    gap: float = 0
    crop_marks: bool = True
    back_mode: str = BACK_SEPARATE
    auto_rotate: bool = True

    @property
    def border(self):
        """Distância mínima entre as fotos e cada borda do papel."""
        return self.margin + (CROP_MARKS_MM if self.crop_marks else 0)


@dataclass(frozen=True)
class Cell:
    photo: PhotoItem
    x: float
    y: float
    w: float
    h: float


@dataclass
class Page:
    cols: int
    rows: int
    rotated: bool  # Fotos giradas 90° no sentido horário para caber mais.
    cells: list
    marks: list  # Segmentos (x1, y1, x2, y2).
    number: int = 1


@dataclass(frozen=True)
class FeedGuides:
    """Setas e textos que indicam a borda do papel que entra primeiro."""

    arrows: list  # Polígonos: listas de pontos (x, y).
    texts: list  # Tuplas (x, y da linha de base, texto).
    font_size: float  # Em pontos.


@dataclass
class GenerationResult:
    photos: int
    sheets: int
    skipped: list = field(default_factory=list)  # Pares (caminho, motivo).


# --- Arquivos -------------------------------------------------------------

def natural_key(path):
    """Ordena foto2 antes de foto10."""
    parts = re.split(r"(\d+)", Path(path).name.casefold())
    return [int(part) if index % 2 else part for index, part in enumerate(parts)]


def is_image_file(path):
    path = Path(path)
    return (
        path.suffix.lower() in VALID_EXTENSIONS
        and not path.name.startswith(".")  # Inclui os "._foto.jpg" do macOS.
        and path.is_file()
    )


def list_images(folder):
    return sorted((p for p in Path(folder).iterdir() if is_image_file(p)), key=natural_key)


# --- Imagens --------------------------------------------------------------

def _to_rgb(img):
    if img.mode.startswith("I"):
        # 16 bits por canal: reduz para 8 bits em vez de estourar para branco.
        return img.convert("I").point(lambda value: value * (1 / 257)).convert("L").convert("RGB")
    if img.has_transparency_data:
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return img


def load_image(path, min_pixels):
    """Abre a foto em pé, em sRGB e sem transparência.

    Fotos JPEG maiores que o necessário já são decodificadas em escala reduzida,
    sem que o menor lado fique abaixo de ``min_pixels``.
    """
    with Image.open(path) as source:
        source.draft(None, (min_pixels, min_pixels))
        profile = source.info.get("icc_profile")
        img = _to_rgb(ImageOps.exif_transpose(source))

    if profile:
        try:
            return ImageCms.profileToProfile(
                img,
                ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                ImageCms.createProfile("sRGB"),
                outputMode="RGB",
            )
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass  # Perfil inválido ou incompatível: usa a conversão simples.
    return img.convert("RGB")


def crop_box(image_w, image_h, target_w, target_h, focus_x=0.5, focus_y=0.5):
    """Maior área da imagem com a proporção do alvo, sem distorcer."""
    scale = min(image_w / target_w, image_h / target_h)
    box_w = min(image_w, target_w * scale)
    box_h = min(image_h, target_h * scale)
    left = (image_w - box_w) * focus_x
    top = (image_h - box_h) * focus_y
    return left, top, left + box_w, top + box_h


def contain_size(image_w, image_h, target_w, target_h):
    scale = min(target_w / image_w, target_h / image_h)
    return image_w * scale, image_h * scale


def _pixels(length_mm):
    return max(1, round(length_mm / 25.4 * DPI))


def render_photo(photo, options, rotated=False):
    """Gera o JPEG final da foto, já na orientação da folha."""
    target = _pixels(options.item_w), _pixels(options.item_h)
    img = load_image(photo.path, 2 * max(target))
    if photo.rotation % 360:
        img = img.rotate(-photo.rotation, expand=True)

    if photo.fit == FIT_CONTAIN:
        size = tuple(max(1, round(v)) for v in contain_size(*img.size, *target))
        result = Image.new("RGB", target, "white")
        result.paste(
            img.resize(size, Image.Resampling.LANCZOS),
            ((target[0] - size[0]) // 2, (target[1] - size[1]) // 2),
        )
    else:
        box = crop_box(*img.size, *target, photo.focus_x, photo.focus_y)
        result = img.resize(target, Image.Resampling.LANCZOS, box=box)

    if rotated:
        result = result.transpose(Image.Transpose.ROTATE_270)
    buffer = io.BytesIO()
    result.save(buffer, format="JPEG", quality=95, dpi=(DPI, DPI))
    return buffer.getvalue()


# --- Diagramação ----------------------------------------------------------

def _capacity(options, item_w, item_h):
    gap = options.gap

    def count(paper_length, item_length):
        usable = paper_length - 2 * options.border
        return max(0, math.floor((usable + gap + EPSILON) / (item_length + gap)))

    return count(options.paper[0], item_w), count(options.paper[1], item_h)


def _best_grid(total, max_cols, max_rows):
    """Escolhe a grade com menos cortes e, em seguida, menos espaços vazios."""
    candidates = []
    for cols in range(1, max_cols + 1):
        rows = math.ceil(total / cols)
        if rows <= max_rows:
            candidates.append((cols + rows, cols * rows - total, abs(cols - rows), cols, rows))
    return min(candidates)[-2:]


def _crop_marks(x_edges, y_edges, options):
    left, right = x_edges[0], x_edges[-1]
    top, bottom = y_edges[0], y_edges[-1]

    def span(free_space):
        end = _free_strip(free_space, options)
        return min(2.0, end / 2), end

    marks = []
    near, far = span(top)
    for x in x_edges:
        marks.append((x, top - near, x, top - far))
        marks.append((x, bottom + near, x, bottom + far))
    near, far = span(left)
    for y in y_edges:
        marks.append((left - near, y, left - far, y))
        marks.append((right + near, y, right + far, y))
    return marks


def _free_strip(free_space, options):
    """Largura disponível para marcas e setas, a partir da borda da foto."""
    # Com as marcas ligadas, a margem de sangria fica totalmente livre.
    reserved = options.margin if options.crop_marks and options.margin else PRINTER_SAFE_MM
    return min(CROP_MARKS_MM, free_space - reserved)


def feed_guides(page, is_back, options):
    """Setas na borda superior, na mesma faixa das marcas de corte.

    A frente e o verso têm o topo na mesma borda do papel, então basta recolocar
    a folha virada com as setas apontando para o alimentador. Retorna None quando
    não há verso ou não há espaço fora das fotos.
    """
    if options.back_mode == BACK_NONE:
        return None
    top = page.cells[0].y
    strip = _free_strip(top, options)
    if strip < 1.5:
        return None

    height = min(strip * 0.8, 3.5)
    tip = top - (strip + height) / 2
    font_size = min(7.0, height * 0.9 * mm)
    side = "verso" if is_back else "frente"
    # Colunas alternam identificação e instrução, conforme couber entre as marcas.
    label = [f"Folha {page.number} · {side}", f"F{page.number} {side}"]
    instruction = ["Esta borda entra primeiro", "Entra primeiro"]
    both = [f"{label[0]} · {instruction[0].lower()}"]
    arrows, texts = [], []
    for column, cell in enumerate(page.cells[:page.cols]):
        room = cell.w - 2
        half = min(height * 0.45, room / 2)
        if half < 0.5:
            continue
        if page.cols == 1:
            candidates = both + label
        else:
            candidates = instruction if column % 2 else label
        text_room = room - 2 * half - 1
        text = next(
            (t for t in candidates if stringWidth(t, BACK_FONT, font_size) / mm <= text_room), ""
        )
        text_width = stringWidth(text, BACK_FONT, font_size) / mm
        total = 2 * half + (1 + text_width if text else 0)
        center = cell.x + (cell.w - total) / 2 + half
        neck, stem, base = tip + height * 0.55, half * 0.4, tip + height
        arrows.append([
            (center, tip), (center + half, neck), (center + stem, neck), (center + stem, base),
            (center - stem, base), (center - stem, neck), (center - half, neck),
        ])
        if text:
            texts.append((center + half + 1, tip + height / 2 + font_size * 0.36 / mm, text))
    return FeedGuides(arrows, texts, font_size)


def _edges(start, count, length, gap):
    edges = []
    for index in range(count):
        position = start + index * (length + gap)
        edges += [position, position + length]
    # Sem espaço entre as fotos, a borda de uma coincide com a da seguinte.
    return [e for i, e in enumerate(edges) if i == 0 or e - edges[i - 1] > EPSILON]


def plan_pages(photos, options):
    """Distribui as fotos (e suas cópias) nas folhas."""
    expanded = [photo for photo in photos for _ in range(photo.copies)]
    item_w, item_h = options.item_w, options.item_h
    cols, rows = _capacity(options, item_w, item_h)
    rotated = False
    if options.auto_rotate:
        turned_cols, turned_rows = _capacity(options, item_h, item_w)
        normal, turned = cols * rows, turned_cols * turned_rows
        # Só gira quando isso realmente economiza folhas.
        total = max(1, len(expanded))
        if turned and (not normal or math.ceil(total / turned) < math.ceil(total / normal)):
            rotated = True
            cols, rows = turned_cols, turned_rows
            item_w, item_h = item_h, item_w

    per_page = cols * rows
    if not per_page:
        raise ValueError(
            "A foto não cabe na área útil do papel. Escolha um tamanho menor, "
            "reduza a margem de sangria ou desative as marcas de corte."
        )

    gap = options.gap
    pages = []
    for start in range(0, len(expanded), per_page):
        batch = expanded[start:start + per_page]
        grid_cols, grid_rows = _best_grid(len(batch), cols, rows)
        left = (options.paper[0] - grid_cols * item_w - (grid_cols - 1) * gap) / 2
        top = (options.paper[1] - grid_rows * item_h - (grid_rows - 1) * gap) / 2
        cells = [
            Cell(
                photo,
                left + (index % grid_cols) * (item_w + gap),
                top + (index // grid_cols) * (item_h + gap),
                item_w,
                item_h,
            )
            for index, photo in enumerate(batch)
        ]
        marks = _crop_marks(
            _edges(left, grid_cols, item_w, gap),
            _edges(top, grid_rows, item_h, gap),
            options,
        ) if options.crop_marks else []
        pages.append(Page(grid_cols, grid_rows, rotated, cells, marks, len(pages) + 1))
    return pages


def page_sequence(pages, back_mode):
    """Ordem das páginas no PDF, em pares (página, é_verso)."""
    if back_mode == BACK_INTERLEAVED:
        return [(page, is_back) for page in pages for is_back in (False, True)]
    if back_mode == BACK_SEPARATE:
        return [(page, False) for page in pages] + [(page, True) for page in pages]
    return [(page, False) for page in pages]


def back_cell_x(cell, options):
    """Posição espelhada da foto no verso (virando a folha pela borda longa)."""
    return options.paper[0] - cell.x - cell.w


# --- Nomes no verso -------------------------------------------------------

def _wrap(text, size, width):
    lines = [""]
    for token in re.findall(r"[^\s_\-]*[\s_\-]?", text):
        if stringWidth((lines[-1] + token).rstrip(), BACK_FONT, size) <= width:
            lines[-1] += token
            continue
        if lines[-1]:
            lines.append("")
        for char in token:
            if lines[-1] and stringWidth((lines[-1] + char).rstrip(), BACK_FONT, size) > width:
                lines.append("")
            lines[-1] += char
    return [line.strip() for line in lines if line.strip()]


def fit_back_text(name, width_mm, height_mm):
    """Ajusta o nome à célula. Retorna (tamanho da fonte em pt, linhas)."""
    # O macOS grava acentos decompostos, que a fonte padrão do PDF não desenha.
    text = unicodedata.normalize("NFC", name)
    width = max(1.0, width_mm - 2) * mm
    height = max(1.0, height_mm - 2) * mm
    for size in (8, 7, 6):
        if stringWidth(text, BACK_FONT, size) <= width:
            return size, [text]
    for size in (8, 7, 6, 5):
        lines = _wrap(text, size, width)
        if len(lines) * size * 1.2 <= height:
            return size, lines
    visible = max(1, int(height // (5 * 1.2)))
    lines = lines[:visible]
    last = lines[-1][:-1]
    while last and stringWidth(last + "…", BACK_FONT, 5) > width:
        last = last[:-1]
    lines[-1] = last + "…"
    return 5, lines


# --- PDF ------------------------------------------------------------------

def _draw_front(pdf, page, options, images):
    paper_h = options.paper[1]
    for cell in page.cells:
        pdf.drawImage(
            images[cell.photo],
            cell.x * mm,
            (paper_h - cell.y - cell.h) * mm,
            width=cell.w * mm,
            height=cell.h * mm,
        )


def _draw_back(pdf, page, options):
    paper_h = options.paper[1]
    for cell in page.cells:
        size, lines = fit_back_text(cell.photo.path.stem, options.item_w, options.item_h)
        pdf.saveState()
        pdf.translate(
            (back_cell_x(cell, options) + cell.w / 2) * mm,
            (paper_h - cell.y - cell.h / 2) * mm,
        )
        if page.rotated:
            pdf.rotate(90)  # Deixa o nome em pé em relação à foto da frente.
        pdf.setFont(BACK_FONT, size)
        leading = size * 1.2
        baseline = (len(lines) - 1) * leading / 2 - size * 0.35
        for line in lines:
            pdf.drawCentredString(0, baseline, line)
            baseline -= leading
        pdf.restoreState()


def _draw_marks(pdf, page, options):
    paper_h = options.paper[1]
    pdf.setLineWidth(0.1)
    pdf.setStrokeColorRGB(0, 0, 0)
    for x1, y1, x2, y2 in page.marks:
        pdf.line(x1 * mm, (paper_h - y1) * mm, x2 * mm, (paper_h - y2) * mm)


def _draw_guides(pdf, page, is_back, options):
    guides = feed_guides(page, is_back, options)
    if guides is None:
        return
    paper_h = options.paper[1]
    pdf.setFillColorRGB(0, 0, 0)
    for points in guides.arrows:
        path = pdf.beginPath()
        for index, (x, y) in enumerate(points):
            step = path.lineTo if index else path.moveTo
            step(x * mm, (paper_h - y) * mm)
        path.close()
        pdf.drawPath(path, stroke=0, fill=1)
    pdf.setFont(BACK_FONT, guides.font_size)
    for x, y, text in guides.texts:
        pdf.drawString(x * mm, (paper_h - y) * mm, text)


def generate_pdf(photos, options, output_path, progress=None, is_cancelled=None):
    """Gera o PDF e retorna um GenerationResult.

    Arquivos ilegíveis são pulados e listados no resultado. O destino só é
    substituído no final, então um erro ou cancelamento preserva o PDF anterior.
    """
    def check_cancelled():
        if is_cancelled and is_cancelled():
            raise GenerationCancelled

    if not photos:
        raise ValueError("Nenhuma foto selecionada.")

    # A orientação é decidida antes da leitura e refeita se fotos forem puladas.
    rotated = plan_pages(photos, options)[0].rotated
    encoded = {}
    skipped = []
    for index, photo in enumerate(photos):
        check_cancelled()
        try:
            encoded[photo] = render_photo(photo, options, rotated)
        except Exception as exc:  # Um arquivo ruim não pode derrubar o lote.
            skipped.append((photo.path, str(exc) or type(exc).__name__))
        if progress:
            progress(index + 1, len(photos))

    readable = [photo for photo in photos if photo in encoded]
    if not readable:
        raise ValueError("Nenhuma das fotos selecionadas pôde ser lida.")
    pages = plan_pages(readable, options)
    if pages[0].rotated != rotated:
        for photo in readable:
            check_cancelled()
            encoded[photo] = render_photo(photo, options, pages[0].rotated)

    images = {photo: ImageReader(io.BytesIO(data)) for photo, data in encoded.items()}
    buffer = io.BytesIO()
    pdf = canvas.Canvas(
        buffer, pagesize=tuple(length * mm for length in options.paper), pdfVersion=(1, 7)
    )
    # Pede ao leitor de PDF para imprimir em 100%, sem "ajustar à página".
    pdf.setViewerPreference("PrintScaling", "None")
    for page, is_back in page_sequence(pages, options.back_mode):
        check_cancelled()
        if is_back:
            _draw_back(pdf, page, options)
        else:
            _draw_front(pdf, page, options, images)
        _draw_marks(pdf, page, options)
        _draw_guides(pdf, page, is_back, options)
        pdf.showPage()
    pdf.save()
    check_cancelled()

    output_path = Path(output_path)
    partial = output_path.with_name(f".{output_path.name}.part")
    try:
        partial.write_bytes(buffer.getvalue())
        os.replace(partial, output_path)
    finally:
        partial.unlink(missing_ok=True)
    return GenerationResult(sum(p.copies for p in readable), len(pages), skipped)
