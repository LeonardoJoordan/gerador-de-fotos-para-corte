import json
import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication,
                               QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
                               QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QProgressDialog,
                               QPushButton, QScrollArea, QSizePolicy, QSpinBox,
                               QVBoxLayout, QWidget)

import engine
from sizes import MAX_ITEM_MM, SizesDialog, size_label
from style import STYLESHEET
from widgets import CropEditor, PdfWorker, PixmapStore, SheetPreview, ThumbnailLoader

DEFAULT_SIZES = {
    "3x4": {"width": 30, "height": 40},
    "5x7": {"width": 50, "height": 70},
    "10x15": {"width": 100, "height": 150},
}
PHOTO_ROLE = Qt.ItemDataRole.UserRole


def plural(count, singular, plural_form):
    return f"{count} {singular if count == 1 else plural_form}"


class MosaicApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("GeradorDeFotosParaCorte", "GeradorDeFotosParaCorte")
        self.sizes = {}
        self.selected_folder = None
        self.pixmaps = PixmapStore()
        self.unreadable = {}
        self.sequence = []
        self.page_index = 0
        self.worker = None
        self.output_path = None
        self.progress_dialog = None
        self._restoring_settings = True
        self._updating_list = False
        self._updating_editor = False

        self.loader = ThumbnailLoader(self)
        self.loader.loaded.connect(self.handle_thumbnail_loaded)
        self.loader.failed.connect(self.handle_thumbnail_failed)

        self.setWindowTitle("Gerador de Mosaico com Marcas de Corte")
        self.setAcceptDrops(True)
        self.setStyleSheet(STYLESHEET)
        self.resize(1240, 800)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        columns = QHBoxLayout(root)
        columns.setContentsMargins(20, 18, 20, 18)
        columns.setSpacing(16)
        columns.addWidget(self._build_controls())
        columns.addLayout(self._build_photos_column(), 2)
        columns.addLayout(self._build_preview_column(), 3)

        self.restore_session_state()

    # --- Construção da interface -----------------------------------------

    def _panel(self, title):
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("sectionTitle")
        layout.addWidget(label)
        return panel, layout

    def _spin(self, minimum, maximum, value, suffix="", decimals=0):
        spin = QDoubleSpinBox() if decimals else QSpinBox()
        if decimals:
            spin.setDecimals(decimals)
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSuffix(suffix)
        spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        return spin

    def _build_controls(self):
        content = QWidget()
        content.setObjectName("controls")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        layout.addWidget(self._build_editor())

        panel, print_layout = self._panel("Impressão")
        self.paper_combo = QComboBox()
        self.paper_combo.addItems(list(engine.PAPER_SIZES))
        self.margin_spin = self._spin(engine.MIN_MARGIN_MM, 40, engine.MIN_MARGIN_MM, " mm")
        self.gap_spin = self._spin(0, 30, 0, " mm", decimals=1)
        self.margin_check = QCheckBox("Margem de sangria")
        self.margin_check.setChecked(True)
        self.marks_check = QCheckBox("Marcas de corte")
        self.marks_check.setChecked(True)
        self.back_combo = QComboBox()
        self.back_combo.addItem("Todas as frentes, depois os versos", engine.BACK_SEPARATE)
        self.back_combo.addItem("Frente e verso, folha por folha", engine.BACK_INTERLEAVED)
        self.back_combo.addItem("Sem verso", engine.BACK_NONE)
        self.back_combo.setToolTip(
            "Todas as frentes, depois os versos: páginas frente 1, frente 2, verso 1, verso 2.\n"
            "Folha por folha: páginas frente 1, verso 1, frente 2, verso 2.\n"
            "Com verso, o PDF traz setas indicando a borda do papel que entra primeiro."
        )
        self.back_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.margin_hint = QLabel()
        grid = QGridLayout()
        for row, (label, widget) in enumerate((
            (QLabel("Papel"), self.paper_combo),
            (self.margin_check, self.margin_spin),
            (self.margin_hint, None),
            (QLabel("Espaço entre fotos"), self.gap_spin),
        )):
            if widget is None:
                label.setObjectName("hint")
                label.setWordWrap(True)
                grid.addWidget(label, row, 0, 1, 2)
            else:
                grid.addWidget(label, row, 0)
                grid.addWidget(widget, row, 1)
        print_layout.addLayout(grid)
        self.marks_check.setText(
            f"Marcas de corte (reserva {engine.CROP_MARKS_MM:.0f} mm de cada lado)"
        )
        print_layout.addWidget(self.marks_check)
        print_layout.addWidget(QLabel("Verso"))
        print_layout.addWidget(self.back_combo)
        self.rotate_check = QCheckBox("Girar fotos para economizar papel")
        self.rotate_check.setChecked(True)
        print_layout.addWidget(self.rotate_check)
        self.paper_combo.currentIndexChanged.connect(self.handle_options_changed)
        self.margin_spin.valueChanged.connect(self.handle_options_changed)
        self.margin_check.toggled.connect(self.handle_options_changed)
        self.marks_check.toggled.connect(self.handle_options_changed)
        self.gap_spin.valueChanged.connect(self.handle_options_changed)
        self.back_combo.currentIndexChanged.connect(self.handle_options_changed)
        self.rotate_check.toggled.connect(self.handle_options_changed)
        layout.addWidget(panel)
        layout.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        scroll.setFixedWidth(330)
        return scroll

    def _build_editor(self):
        self.editor_panel, editor_layout = self._panel("Ajuste da foto")
        self.crop_editor = CropEditor(self.pixmaps)
        self.crop_editor.focus_changed.connect(self.refresh_sheet)
        editor_layout.addWidget(self.crop_editor)
        self.editor_hint = QLabel()
        self.editor_hint.setObjectName("subtitle")
        self.editor_hint.setWordWrap(True)
        editor_layout.addWidget(self.editor_hint)

        self.fit_combo = QComboBox()
        self.fit_combo.addItem("Cortar para preencher", engine.FIT_CROP)
        self.fit_combo.addItem("Encaixar inteira", engine.FIT_CONTAIN)
        self.fit_combo.activated.connect(self.apply_fit)
        self.copies_spin = self._spin(1, 999, 1)
        self.copies_spin.valueChanged.connect(self.apply_copies)
        row = QHBoxLayout()
        row.addWidget(self.fit_combo, 1)
        row.addWidget(QLabel("Cópias"))
        row.addWidget(self.copies_spin)
        editor_layout.addLayout(row)

        row = QHBoxLayout()
        for text, tooltip, handler in (
            ("⟲", "Girar para a esquerda", lambda: self.rotate_selected(-90)),
            ("⟳", "Girar para a direita", lambda: self.rotate_selected(90)),
            ("Centralizar", "Voltar o corte ao centro", self.center_selected),
        ):
            button = QPushButton(text)
            button.setToolTip(tooltip)
            button.clicked.connect(handler)
            row.addWidget(button)
        editor_layout.addLayout(row)
        return self.editor_panel

    def _build_photos_column(self):
        layout = QVBoxLayout()
        layout.setSpacing(10)

        buttons = QHBoxLayout()
        self.btn_folder = QPushButton("Selecionar pasta")
        self.btn_folder.clicked.connect(self.select_folder)
        self.btn_add = QPushButton("Adicionar fotos")
        self.btn_add.clicked.connect(self.select_files)
        buttons.addWidget(self.btn_folder)
        buttons.addWidget(self.btn_add)
        layout.addLayout(buttons)

        self.photo_list = QListWidget()
        self.photo_list.setIconSize(QSize(44, 44))
        self.photo_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.photo_list.setMinimumWidth(260)
        self.photo_list.itemChanged.connect(self.handle_item_changed)
        self.photo_list.itemSelectionChanged.connect(self.handle_selection_changed)
        self.photo_list.currentItemChanged.connect(self.handle_selection_changed)
        layout.addWidget(self.photo_list, 1)

        list_buttons = QHBoxLayout()
        self.btn_select_all = QPushButton("Selecionar todas")
        self.btn_select_all.clicked.connect(self.photo_list.selectAll)
        self.btn_remove = QPushButton("Remover")
        self.btn_remove.clicked.connect(self.remove_selected)
        list_buttons.addWidget(self.btn_select_all)
        list_buttons.addWidget(self.btn_remove)
        layout.addLayout(list_buttons)

        layout.addWidget(QLabel("Tamanho das fotos"))
        size_row = QHBoxLayout()
        self.size_combo = QComboBox()
        self.size_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.size_combo.currentIndexChanged.connect(self.handle_options_changed)
        self.btn_sizes = QPushButton("Tamanhos...")
        self.btn_sizes.setToolTip("Cadastrar, alterar ou excluir tamanhos de fotos")
        self.btn_sizes.clicked.connect(self.edit_sizes)
        size_row.addWidget(self.size_combo, 1)
        size_row.addWidget(self.btn_sizes)
        layout.addLayout(size_row)
        return layout

    def _build_preview_column(self):
        layout = QVBoxLayout()
        layout.setSpacing(10)
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.sheet = SheetPreview(self.pixmaps)
        self.sheet.photo_clicked.connect(self.select_photo)
        layout.addWidget(self.sheet, 1)

        navigation = QHBoxLayout()
        self.btn_previous = QPushButton("Anterior")
        self.btn_previous.clicked.connect(lambda: self.show_page(self.page_index - 1))
        self.btn_next = QPushButton("Próxima")
        self.btn_next.clicked.connect(lambda: self.show_page(self.page_index + 1))
        self.page_label = QLabel()
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        navigation.addWidget(self.btn_previous)
        navigation.addWidget(self.page_label)
        navigation.addWidget(self.btn_next)
        layout.addLayout(navigation)

        self.btn_generate = QPushButton("Gerar PDF")
        self.btn_generate.setObjectName("primaryButton")
        self.btn_generate.clicked.connect(self.generate_pdf)
        layout.addWidget(self.btn_generate)
        return layout

    # --- Lista de fotos ---------------------------------------------------

    def _items(self):
        return [self.photo_list.item(row) for row in range(self.photo_list.count())]

    def included_photos(self):
        return [
            item.data(PHOTO_ROLE)
            for item in self._items()
            if item.checkState() == Qt.CheckState.Checked
        ]

    def selected_photos(self):
        return [item.data(PHOTO_ROLE) for item in self.photo_list.selectedItems()]

    def _current_photo(self):
        """Foto mostrada no editor: a atual, se ela fizer parte da seleção."""
        selected = self.photo_list.selectedItems()
        current = self.photo_list.currentItem()
        if not selected:
            return None
        return (current if current in selected else selected[0]).data(PHOTO_ROLE)

    def _update_item_text(self, item):
        photo = item.data(PHOTO_ROLE)
        text = photo.path.name
        if photo in self.unreadable:
            text += "\nNão foi possível ler"
        elif photo.copies > 1:
            text += f"\n{photo.copies} cópias"
        self._updating_list = True
        item.setText(text)
        self._updating_list = False

    def add_photos(self, paths):
        known = {item.data(PHOTO_ROLE).path for item in self._items()}
        placeholder = QPixmap(44, 44)
        placeholder.fill(Qt.GlobalColor.transparent)
        self._updating_list = True
        for path in paths:
            path = Path(path)
            if path in known:
                continue
            known.add(path)
            photo = engine.PhotoItem(path)
            item = QListWidgetItem(QIcon(placeholder), path.name)
            item.setData(PHOTO_ROLE, photo)
            item.setToolTip(str(path))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.photo_list.addItem(item)
            self.loader.request(photo)
        self._updating_list = False
        if self.photo_list.currentItem() is None and self.photo_list.count():
            self.photo_list.setCurrentRow(0)
        self.refresh_layout()

    def clear_photos(self):
        for item in self._items():
            self._forget(item.data(PHOTO_ROLE))
        self.photo_list.clear()

    def _forget(self, photo):
        self.pixmaps.discard(photo)
        self.unreadable.pop(photo, None)

    def remove_selected(self):
        for item in self.photo_list.selectedItems():
            self._forget(item.data(PHOTO_ROLE))
            self.photo_list.takeItem(self.photo_list.row(item))
        self.handle_selection_changed()
        self.refresh_layout()

    def _item_for(self, photo):
        return next((i for i in self._items() if i.data(PHOTO_ROLE) is photo), None)

    def select_photo(self, photo):
        item = self._item_for(photo)
        if item:
            self.photo_list.setCurrentItem(item)

    def handle_thumbnail_loaded(self, photo, image):
        item = self._item_for(photo)
        if item is None:
            return  # Removida enquanto a miniatura carregava.
        self.pixmaps.add(photo, image)
        self._updating_list = True
        item.setIcon(QIcon(self.pixmaps.get(photo)))
        self._updating_list = False
        self.sheet.update()
        self.crop_editor.update()

    def handle_thumbnail_failed(self, photo, reason):
        item = self._item_for(photo)
        if item is None:
            return
        self.unreadable[photo] = reason
        self._updating_list = True
        item.setCheckState(Qt.CheckState.Unchecked)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
        item.setToolTip(f"{photo.path}\n{reason}")
        self._updating_list = False
        self._update_item_text(item)
        self.refresh_layout()

    def handle_item_changed(self, item):
        if not self._updating_list:
            self.refresh_layout()

    def handle_selection_changed(self, *args):
        self.refresh_editor()
        self.sheet.set_highlighted(self.selected_photos())

    def select_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Selecione a pasta com as fotos", self.selected_folder or ""
        )
        if not folder:
            return
        if self.photo_list.count():
            box = QMessageBox(self)
            box.setWindowTitle("Selecionar pasta")
            box.setText("Já existem fotos na lista. O que deseja fazer?")
            replace_button = box.addButton("Substituir", QMessageBox.ButtonRole.AcceptRole)
            add_button = box.addButton("Adicionar", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is replace_button:
                self.clear_photos()
            elif box.clickedButton() is not add_button:
                return
        self.open_folder(folder)
        self.save_session_state()

    def open_folder(self, folder, warn=True):
        try:
            images = engine.list_images(folder)
        except OSError as exc:
            if warn:
                QMessageBox.warning(self, "Aviso", f"Não foi possível abrir a pasta:\n{exc}")
            return
        self.selected_folder = str(folder)
        self.add_photos(images)
        if warn and not images:
            QMessageBox.warning(self, "Aviso", "Nenhuma imagem válida encontrada na pasta.")

    def select_files(self):
        patterns = " ".join(
            f"*{ext} *{ext.upper()}" for ext in sorted(engine.VALID_EXTENSIONS)
        )
        files, _ = QFileDialog.getOpenFileNames(
            self, "Adicionar fotos", self.selected_folder or "", f"Imagens ({patterns})"
        )
        self.add_photos(files)

    def dragEnterEvent(self, event):
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = []
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            try:
                if path.is_dir():
                    paths += engine.list_images(path)
                elif engine.is_image_file(path):
                    paths.append(path)
            except OSError:
                continue
        event.acceptProposedAction()
        self.add_photos(paths)

    # --- Ajustes por foto -------------------------------------------------

    def refresh_editor(self):
        photo = self._current_photo()
        count = len(self.photo_list.selectedItems())
        self.editor_panel.setEnabled(photo is not None)
        self.btn_remove.setEnabled(photo is not None)
        self.crop_editor.set_photo(photo, self.current_options())
        if count > 1:
            self.editor_hint.setText(
                f"{count} fotos selecionadas: os botões valem para todas; arrastar, só para esta."
            )
        else:
            self.editor_hint.setText("Arraste a foto para reposicionar o corte.")
        if photo:
            self._updating_editor = True
            self.fit_combo.setCurrentIndex(self.fit_combo.findData(photo.fit))
            self.copies_spin.setValue(photo.copies)
            self._updating_editor = False

    def apply_fit(self, *args):
        for photo in self.selected_photos():
            photo.fit = self.fit_combo.currentData()
        self.refresh_editor()
        self.refresh_sheet()

    def apply_copies(self, value):
        if self._updating_editor:
            return
        for item in self.photo_list.selectedItems():
            item.data(PHOTO_ROLE).copies = value
            self._update_item_text(item)
        self.refresh_layout()

    def rotate_selected(self, degrees):
        for photo in self.selected_photos():
            photo.rotation = (photo.rotation + degrees) % 360
            photo.focus_x = photo.focus_y = 0.5
        self.refresh_editor()
        self.refresh_sheet()

    def center_selected(self):
        for photo in self.selected_photos():
            photo.focus_x = photo.focus_y = 0.5
        self.refresh_editor()
        self.refresh_sheet()

    # --- Prévia da folha --------------------------------------------------

    def current_options(self):
        size = self.sizes[self.size_combo.currentData()]
        return engine.LayoutOptions(
            item_w=size["width"],
            item_h=size["height"],
            paper=engine.PAPER_SIZES[self.paper_combo.currentText()],
            margin=self.margin_spin.value() if self.margin_check.isChecked() else 0,
            gap=self.gap_spin.value(),
            crop_marks=self.marks_check.isChecked(),
            back_mode=self.back_combo.currentData(),
            auto_rotate=self.rotate_check.isChecked(),
        )

    def refresh_layout(self):
        """Refaz a diagramação após mudar fotos, cópias ou opções."""
        photos = self.included_photos()
        options = self.current_options()
        self.sequence = []
        try:
            pages = engine.plan_pages(photos, options)
        except ValueError as exc:
            self.summary.setText("A foto não cabe no papel")
            self.sheet.set_message(str(exc))
        else:
            self.sequence = engine.page_sequence(pages, options.back_mode)
            if pages:
                total = sum(photo.copies for photo in photos)
                text = f"{plural(total, 'foto', 'fotos')} em {plural(len(pages), 'folha', 'folhas')}"
                if pages[0].rotated:
                    text += " · fotos giradas para economizar papel"
                self.summary.setText(text)
            else:
                self.summary.setText("Nenhuma foto na folha")
                self.sheet.set_message("Selecione uma pasta ou arraste fotos para esta janela.")
        self.btn_generate.setEnabled(bool(self.sequence) and self.worker is None)
        self.show_page(self.page_index)

    def show_page(self, index):
        total = len(self.sequence)
        self.page_index = max(0, min(index, total - 1))
        self.btn_previous.setEnabled(self.page_index > 0)
        self.btn_next.setEnabled(self.page_index < total - 1)
        if not total:
            self.page_label.setText("")
            return
        page, is_back = self.sequence[self.page_index]
        side = "verso" if is_back else "frente"
        self.page_label.setText(f"Página {self.page_index + 1} de {total} ({side})")
        self.sheet.set_page(page, is_back, self.current_options())

    def refresh_sheet(self):
        self.sheet.update()

    def update_option_widgets(self):
        self.margin_spin.setEnabled(self.margin_check.isChecked())
        self.margin_hint.setText(
            "Borda que a impressora não alcança; fica totalmente livre."
            if self.margin_check.isChecked()
            else "Sem margem, a impressora pode cortar as fotos da borda. O modo "
                 "\"sem bordas\" costuma ampliar a página e mudar o tamanho das fotos."
        )

    def handle_options_changed(self, *args):
        if self._restoring_settings:
            return
        self.update_option_widgets()
        self.refresh_editor()
        self.refresh_layout()
        self.save_options()

    # --- Tamanhos de fotos ------------------------------------------------

    def load_sizes(self):
        """Carrega os tamanhos salvos e retorna o último usado."""
        self.sizes = {}
        try:
            saved = json.loads(self.settings.value("presets/items", "{}"))
        except (TypeError, json.JSONDecodeError):
            saved = {}
        for name, size in saved.items() if isinstance(saved, dict) else ():
            try:
                width, height = int(size["width"]), int(size["height"])
            except (KeyError, TypeError, ValueError):
                continue
            if name.strip() and 1 <= width <= MAX_ITEM_MM and 1 <= height <= MAX_ITEM_MM:
                self.sizes[name.strip()] = {"width": width, "height": height}
        self.sizes = self.sizes or {name: dict(size) for name, size in DEFAULT_SIZES.items()}

        active = self.settings.value("session/size", "", str)
        if active in self.sizes:
            return active
        # Versões anteriores guardavam só a medida, que podia não ter sido salva.
        try:
            last = {
                "width": int(self.settings.value("session/width", 30)),
                "height": int(self.settings.value("session/height", 40)),
            }
        except (TypeError, ValueError):
            last = None
        active = next((name for name, size in self.sizes.items() if size == last), None)
        if active is None and last and all(1 <= v <= MAX_ITEM_MM for v in last.values()):
            active = f"{last['width']} x {last['height']}"
            self.sizes[active] = last
        return active or next(iter(self.sizes))

    def refresh_size_combo(self, active):
        self.size_combo.blockSignals(True)
        self.size_combo.clear()
        for name in sorted(self.sizes, key=str.casefold):
            self.size_combo.addItem(size_label(name, self.sizes[name]), name)
        self.size_combo.setCurrentIndex(max(0, self.size_combo.findData(active)))
        self.size_combo.blockSignals(False)

    def edit_sizes(self):
        dialog = SizesDialog(self.sizes, self.size_combo.currentData(), self)
        dialog.exec()
        self.sizes = dialog.sizes
        self.refresh_size_combo(dialog.active)
        dialog.deleteLater()
        self.settings.setValue("presets/items", json.dumps(self.sizes, ensure_ascii=False))
        self.handle_options_changed()
        self.settings.sync()

    # --- Sessão -----------------------------------------------------------

    def restore_session_state(self):
        def number(key, default, kind=int):
            try:
                return kind(self.settings.value(key, default))
            except (TypeError, ValueError):
                return default

        try:
            self.refresh_size_combo(self.load_sizes())
            self.margin_spin.setValue(number("session/margin", engine.MIN_MARGIN_MM))
            self.gap_spin.setValue(number("session/gap", 0.0, float))
            self.marks_check.setChecked(self.settings.value("session/crop_marks", True, bool))
            self.margin_check.setChecked(self.settings.value("session/use_margin", True, bool))
            self.rotate_check.setChecked(self.settings.value("session/auto_rotate", True, bool))
            self.paper_combo.setCurrentIndex(
                max(0, self.paper_combo.findText(self.settings.value("session/paper", "A4", str)))
            )
            # Versões anteriores guardavam apenas se o verso estava ligado.
            had_back = self.settings.value("session/include_back", True, bool)
            back_mode = self.settings.value(
                "session/back_order", engine.BACK_SEPARATE if had_back else engine.BACK_NONE, str
            )
            self.back_combo.setCurrentIndex(max(0, self.back_combo.findData(back_mode)))

            geometry = self.settings.value("window/geometry_v2")
            if geometry:
                self.restoreGeometry(geometry)
        finally:
            self._restoring_settings = False

        self.update_option_widgets()
        self.refresh_editor()
        self.refresh_layout()
        saved_folder = self.settings.value("session/folder", "", str)
        if saved_folder and Path(saved_folder).is_dir():
            self.open_folder(saved_folder, warn=False)

    def save_options(self):
        self.settings.setValue("session/size", self.size_combo.currentData())
        self.settings.setValue("session/margin", self.margin_spin.value())
        self.settings.setValue("session/gap", self.gap_spin.value())
        self.settings.setValue("session/auto_rotate", self.rotate_check.isChecked())
        self.settings.setValue("session/paper", self.paper_combo.currentText())
        self.settings.setValue("session/use_margin", self.margin_check.isChecked())
        self.settings.setValue("session/crop_marks", self.marks_check.isChecked())
        self.settings.setValue("session/back_order", self.back_combo.currentData())

    def save_session_state(self):
        self.save_options()
        self.settings.setValue("session/folder", self.selected_folder or "")
        self.settings.setValue("window/geometry_v2", self.saveGeometry())
        self.settings.sync()

    # --- Geração do PDF ---------------------------------------------------

    def ask_output_path(self):
        directory = self.settings.value("session/output_directory", "", str)
        if not directory or not Path(directory).is_dir():
            directory = self.selected_folder or str(Path.home())
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Salvar PDF", str(Path(directory) / "Mosaico.pdf"), "PDF (*.pdf)"
        )
        if not chosen:
            return None
        if not chosen.lower().endswith(".pdf"):
            chosen += ".pdf"
            # O diálogo só confirmou a substituição do nome sem a extensão.
            if Path(chosen).exists():
                answer = QMessageBox.question(
                    self,
                    "Substituir arquivo",
                    f"O arquivo já existe. Deseja substituí-lo?\n{chosen}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return None
        self.settings.setValue("session/output_directory", str(Path(chosen).parent))
        return chosen

    def generate_pdf(self):
        photos = self.included_photos()
        if not photos or self.worker is not None:
            return
        output_path = self.ask_output_path()
        if not output_path:
            return

        self.progress_dialog = QProgressDialog("Preparando fotos...", "Cancelar", 0, len(photos), self)
        self.progress_dialog.setWindowTitle("Gerando PDF")
        self.progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.progress_dialog.setMinimumDuration(0)
        self.progress_dialog.setAutoClose(False)
        self.progress_dialog.setAutoReset(False)
        self.progress_dialog.setValue(0)

        self.output_path = output_path
        # Cópias: a thread não pode ver ajustes feitos durante a geração.
        self.worker = PdfWorker(
            [replace(photo) for photo in photos], self.current_options(), output_path, self
        )
        self.btn_generate.setEnabled(False)
        self.progress_dialog.canceled.connect(self.worker.requestInterruption)
        self.worker.progress.connect(self.handle_progress)
        self.worker.succeeded.connect(self.handle_success)
        self.worker.failed.connect(self.handle_failure)
        self.worker.cancelled.connect(self.finish_generation)
        self.worker.start()

    def handle_progress(self, done, total):
        if self.progress_dialog and not self.progress_dialog.wasCanceled():
            self.progress_dialog.setValue(done)
            if done == total:
                self.progress_dialog.setLabelText("Gravando o PDF...")

    def finish_generation(self):
        self.worker.wait()
        self.worker.deleteLater()
        self.worker = None
        self.progress_dialog.canceled.disconnect()
        self.progress_dialog.close()
        self.progress_dialog.deleteLater()
        self.progress_dialog = None
        self.btn_generate.setEnabled(bool(self.sequence))

    def handle_failure(self, message):
        self.finish_generation()
        QMessageBox.critical(self, "Erro", f"Ocorreu um erro ao gerar o PDF:\n{message}")

    def handle_success(self, result):
        output_path = self.output_path
        self.finish_generation()
        skipped = [(photo.path, reason) for photo, reason in self.unreadable.items()]
        skipped += [entry for entry in result.skipped if entry[0] not in dict(skipped)]

        box = QMessageBox(self)
        box.setWindowTitle("PDF gerado")
        box.setIcon(QMessageBox.Icon.Warning if skipped else QMessageBox.Icon.Information)
        text = (
            f"{plural(result.photos, 'foto', 'fotos')} em "
            f"{plural(result.sheets, 'folha', 'folhas')}.\n{output_path}\n\n"
            "Na impressão, use escala 100% (tamanho real), sem ajustar à página."
        )
        if skipped:
            ignored = plural(len(skipped), "arquivo ignorado", "arquivos ignorados")
            text += f"\n\n{ignored} por não poder ser lido:\n"
            text += "\n".join(path.name for path, _ in skipped[:8])
            if len(skipped) > 8:
                text += "\n..."
            box.setDetailedText("\n".join(f"{path}: {reason}" for path, reason in skipped))
        box.setText(text)
        open_pdf = box.addButton("Abrir PDF", QMessageBox.ButtonRole.ActionRole)
        open_folder = box.addButton("Abrir pasta", QMessageBox.ButtonRole.ActionRole)
        close = box.addButton("Fechar", QMessageBox.ButtonRole.RejectRole)
        box.setEscapeButton(close)
        box.exec()
        if box.clickedButton() is open_pdf:
            self.open_path(output_path)
        elif box.clickedButton() is open_folder:
            self.open_path(Path(output_path).parent)

    def open_path(self, path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(self, "Aviso", f"Não foi possível abrir:\n{path}")

    def closeEvent(self, event):
        if self.worker is not None:
            self.worker.requestInterruption()
            self.worker.wait()
        self.loader.shutdown()
        self.save_session_state()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MosaicApp()
    window.show()
    sys.exit(app.exec())
