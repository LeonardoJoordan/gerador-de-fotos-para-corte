"""Prévias e tarefas em segundo plano usadas pela janela principal."""

from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import (QColor, QFont, QImage, QPainter, QPen, QPixmap, QPolygonF,
                           QTransform)
from PySide6.QtWidgets import QSizePolicy, QWidget

import engine

THUMBNAIL_PX = 320
POINTS_PER_MM = 72 / 25.4


class ThumbnailLoader(QObject):
    """Lê miniaturas fora da thread da interface."""

    loaded = Signal(object, QImage)  # PhotoItem, imagem
    failed = Signal(object, str)  # PhotoItem, motivo

    def __init__(self, parent=None):
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=3)

    def request(self, photo):
        self._executor.submit(self._load, photo)

    def _load(self, photo):
        try:
            img = engine.load_image(photo.path, THUMBNAIL_PX)
            img.thumbnail((THUMBNAIL_PX, THUMBNAIL_PX))
            data = img.tobytes()
            image = QImage(data, img.width, img.height, img.width * 3, QImage.Format.Format_RGB888)
            self.loaded.emit(photo, image.copy())
        except Exception as exc:
            self.failed.emit(photo, str(exc) or type(exc).__name__)

    def shutdown(self):
        self._executor.shutdown(wait=True, cancel_futures=True)


class PdfWorker(QThread):
    progress = Signal(int, int)
    succeeded = Signal(object)  # GenerationResult
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, photos, options, output_path, parent=None):
        super().__init__(parent)
        self._photos = photos
        self._options = options
        self._output_path = output_path

    def run(self):
        try:
            result = engine.generate_pdf(
                self._photos,
                self._options,
                self._output_path,
                progress=self.progress.emit,
                is_cancelled=self.isInterruptionRequested,
            )
        except engine.GenerationCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.succeeded.emit(result)


class PixmapStore:
    """Miniaturas por foto, com a versão girada guardada para redesenhar rápido."""

    def __init__(self):
        self._originals = {}
        self._rotated = {}

    def add(self, photo, image):
        self._originals[photo] = QPixmap.fromImage(image)
        self._rotated.pop(photo, None)

    def discard(self, photo):
        self._originals.pop(photo, None)
        self._rotated.pop(photo, None)

    def get(self, photo):
        original = self._originals.get(photo)
        if original is None or not photo.rotation % 360:
            return original
        rotation, pixmap = self._rotated.get(photo, (None, None))
        if rotation != photo.rotation:
            pixmap = original.transformed(QTransform().rotate(photo.rotation))
            self._rotated[photo] = photo.rotation, pixmap
        return pixmap


def draw_photo(painter, rect, photo, pixmap):
    """Desenha a foto no retângulo com o mesmo enquadramento do PDF."""
    if pixmap is None:
        painter.fillRect(rect, QColor("#d5d9e0"))
        return
    if photo.fit == engine.FIT_CONTAIN:
        painter.fillRect(rect, Qt.GlobalColor.white)
        width, height = engine.contain_size(
            pixmap.width(), pixmap.height(), rect.width(), rect.height()
        )
        target = QRectF(0, 0, width, height)
        target.moveCenter(rect.center())
        painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
    else:
        left, top, right, bottom = engine.crop_box(
            pixmap.width(), pixmap.height(), rect.width(), rect.height(),
            photo.focus_x, photo.focus_y,
        )
        painter.drawPixmap(rect, pixmap, QRectF(left, top, right - left, bottom - top))


def _begin_canvas(widget, message=""):
    painter = QPainter(widget)
    painter.setRenderHints(
        QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
    )
    painter.setPen(QPen(QColor("#36363d"), 1))
    painter.setBrush(QColor("#141416"))
    painter.drawRoundedRect(QRectF(widget.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
    if message:
        painter.setPen(QColor("#a8adb8"))
        painter.drawText(
            QRectF(widget.rect()).adjusted(20, 20, -20, -20),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            message,
        )
    return painter


class CropEditor(QWidget):
    """Mostra uma foto na proporção final; arrastar reposiciona o corte."""

    focus_changed = Signal()

    def __init__(self, pixmaps):
        super().__init__()
        self._pixmaps = pixmaps
        self._photo = None
        self._options = None
        self._drag_from = None
        self.setMinimumSize(200, 210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_photo(self, photo, options):
        self._photo = photo
        self._options = options
        movable = photo is not None and photo.fit == engine.FIT_CROP
        self.setCursor(Qt.CursorShape.OpenHandCursor if movable else Qt.CursorShape.ArrowCursor)
        self.update()

    def _photo_rect(self):
        opts = self._options
        bounds = QRectF(self.rect()).adjusted(14, 14, -14, -14)
        scale = min(bounds.width() / opts.item_w, bounds.height() / opts.item_h)
        rect = QRectF(0, 0, opts.item_w * scale, opts.item_h * scale)
        rect.moveCenter(bounds.center())
        return rect

    def paintEvent(self, event):
        if self._photo is None:
            _begin_canvas(self, "Selecione uma foto para ajustar").end()
            return
        painter = _begin_canvas(self)
        rect = self._photo_rect()
        draw_photo(painter, rect, self._photo, self._pixmaps.get(self._photo))
        painter.setPen(QPen(QColor("#2dd4bf"), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        painter.end()

    def mousePressEvent(self, event):
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._photo is not None
            and self._photo.fit == engine.FIT_CROP
        ):
            self._drag_from = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        pixmap = self._pixmaps.get(self._photo) if self._photo else None
        if self._drag_from is None or pixmap is None:
            return
        delta = event.position() - self._drag_from
        self._drag_from = event.position()
        rect = self._photo_rect()
        left, top, right, bottom = engine.crop_box(
            pixmap.width(), pixmap.height(), rect.width(), rect.height()
        )
        source_per_pixel = (right - left) / rect.width()

        def moved(focus, distance, slack):
            if slack < 0.5:
                return focus  # A foto já aparece inteira nesse eixo.
            return min(1.0, max(0.0, focus - distance * source_per_pixel / slack))

        self._photo.focus_x = moved(
            self._photo.focus_x, delta.x(), pixmap.width() - (right - left)
        )
        self._photo.focus_y = moved(
            self._photo.focus_y, delta.y(), pixmap.height() - (bottom - top)
        )
        self.update()
        self.focus_changed.emit()

    def mouseReleaseEvent(self, event):
        if self._drag_from is not None:
            self._drag_from = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)


class SheetPreview(QWidget):
    """Desenha uma página do PDF. Clicar em uma foto a seleciona."""

    photo_clicked = Signal(object)

    def __init__(self, pixmaps):
        super().__init__()
        self._pixmaps = pixmaps
        self._page = None
        self._is_back = False
        self._options = None
        self._message = ""
        self._highlighted = set()
        self.setMinimumSize(280, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_page(self, page, is_back, options):
        self._page, self._is_back, self._options = page, is_back, options
        self.update()

    def set_message(self, message):
        self._page = None
        self._message = message
        self.update()

    def set_highlighted(self, photos):
        self._highlighted = set(photos)
        self.update()

    def _sheet(self):
        """Retorna o canto da folha e a escala em pixels por milímetro."""
        paper_w, paper_h = self._options.paper
        scale = min((self.width() - 32) / paper_w, (self.height() - 32) / paper_h)
        origin = QPointF(
            (self.width() - paper_w * scale) / 2, (self.height() - paper_h * scale) / 2
        )
        return origin, scale

    def _cell_rect(self, cell):
        origin, scale = self._sheet()
        x = engine.back_cell_x(cell, self._options) if self._is_back else cell.x
        return QRectF(
            origin.x() + x * scale, origin.y() + cell.y * scale, cell.w * scale, cell.h * scale
        )

    def paintEvent(self, event):
        if self._page is None:
            _begin_canvas(self, self._message).end()
            return
        painter = _begin_canvas(self)
        origin, scale = self._sheet()
        paper_w, paper_h = self._options.paper
        painter.fillRect(
            QRectF(origin.x(), origin.y(), paper_w * scale, paper_h * scale),
            Qt.GlobalColor.white,
        )
        for cell in self._page.cells:
            self._draw_cell(painter, cell, scale)

        painter.setPen(QPen(QColor("#333333"), 0.8))
        for x1, y1, x2, y2 in self._page.marks:
            painter.drawLine(
                origin + QPointF(x1 * scale, y1 * scale), origin + QPointF(x2 * scale, y2 * scale)
            )

        self._draw_guides(painter, origin, scale)

        painter.setPen(QPen(QColor("#14b8a6"), 2.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for cell in self._page.cells:
            if cell.photo in self._highlighted:
                painter.drawRect(self._cell_rect(cell))
        painter.end()

    def _draw_guides(self, painter, origin, scale):
        guides = engine.feed_guides(self._page, self._is_back, self._options)
        if guides is None:
            return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#111111"))
        for points in guides.arrows:
            painter.drawPolygon(
                QPolygonF([origin + QPointF(x * scale, y * scale) for x, y in points])
            )
        painter.setPen(QColor("#111111"))
        zoom = scale / POINTS_PER_MM / 10
        font = QFont("Helvetica")
        font.setPixelSize(round(guides.font_size * 10))
        for x, y, text in guides.texts:
            painter.save()
            painter.translate(origin + QPointF(x * scale, y * scale))
            painter.scale(zoom, zoom)
            painter.setFont(font)
            painter.drawText(QPointF(0, 0), text)
            painter.restore()

    def _draw_cell(self, painter, cell, scale):
        opts = self._options
        painter.save()
        painter.translate(self._cell_rect(cell).center())
        if self._is_back:
            if self._page.rotated:
                painter.rotate(-90)
            self._draw_name(painter, cell.photo, scale)
        else:
            if self._page.rotated:
                painter.rotate(90)
            width, height = opts.item_w * scale, opts.item_h * scale
            rect = QRectF(-width / 2, -height / 2, width, height)
            draw_photo(painter, rect, cell.photo, self._pixmaps.get(cell.photo))
        painter.restore()

    def _draw_name(self, painter, photo, scale):
        size, lines = engine.fit_back_text(
            photo.path.stem, self._options.item_w, self._options.item_h
        )
        # Fonte grande com escala reduzida: o Qt não aceita tamanhos fracionários.
        zoom = scale / POINTS_PER_MM / 10
        painter.scale(zoom, zoom)
        font = QFont("Helvetica")
        font.setPixelSize(size * 10)
        painter.setFont(font)
        painter.setPen(QColor("#222222"))
        leading = size * 12
        top = -len(lines) * leading / 2
        for index, line in enumerate(lines):
            painter.drawText(
                QRectF(-20000, top + index * leading, 40000, leading),
                Qt.AlignmentFlag.AlignCenter,
                line,
            )

    def mousePressEvent(self, event):
        if self._page is None:
            return
        for cell in self._page.cells:
            if self._cell_rect(cell).contains(event.position()):
                self.photo_clicked.emit(cell.photo)
                return
