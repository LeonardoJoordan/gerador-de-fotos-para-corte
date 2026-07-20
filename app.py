import json
import sys
from pathlib import Path
from PySide6.QtCore import QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QFileDialog,
                               QComboBox, QFrame, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPushButton, QSizePolicy, QSpinBox, QVBoxLayout,
                               QWidget)
from engine import generate_mosaic_pdf


class PhotoPreviewWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.item_width = 30
        self.item_height = 40
        self.setMinimumSize(210, 180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_dimensions(self, width, height):
        self.item_width = max(1, width)
        self.item_height = max(1, height)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        canvas_rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        painter.setPen(QPen(QColor("#36363d"), 1))
        painter.setBrush(QColor("#141416"))
        painter.drawRoundedRect(canvas_rect, 7, 7)

        bounds = canvas_rect.adjusted(24, 18, -24, -18)
        ratio = self.item_width / self.item_height

        if bounds.width() / bounds.height() > ratio:
            photo_h = bounds.height()
            photo_w = photo_h * ratio
        else:
            photo_w = bounds.width()
            photo_h = photo_w / ratio

        photo_rect = QRectF(
            bounds.center().x() - (photo_w / 2),
            bounds.center().y() - (photo_h / 2),
            photo_w,
            photo_h,
        )

        shadow_rect = photo_rect.translated(5, 6)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 70))
        painter.drawRoundedRect(shadow_rect, 5, 5)

        painter.setPen(QPen(QColor("#2dd4bf"), 2))
        painter.setBrush(QColor("#edf2f7"))
        painter.drawRoundedRect(photo_rect, 5, 5)

        icon_size = min(photo_rect.width(), photo_rect.height())
        head_radius = max(5, icon_size * 0.12)
        center_x = photo_rect.center().x()
        head_y = photo_rect.top() + (photo_rect.height() * 0.34)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#2f80ed"))
        painter.drawEllipse(
            QRectF(center_x - head_radius, head_y - head_radius, head_radius * 2, head_radius * 2)
        )

        shoulder_w = icon_size * 0.48
        shoulder_h = icon_size * 0.22
        shoulder_y = head_y + (head_radius * 1.45)
        painter.drawRoundedRect(
            QRectF(center_x - (shoulder_w / 2), shoulder_y, shoulder_w, shoulder_h),
            shoulder_h / 2,
            shoulder_h / 2,
        )


class MosaicApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("GeradorDeFotosParaCorte", "GeradorDeFotosParaCorte")
        self.presets = {}
        self._restoring_settings = True
        self.setWindowTitle("Gerador de Mosaico com Marcas de Corte")
        self.resize(720, 620)
        self.selected_folder = None

        central_widget = QWidget()
        central_widget.setObjectName("root")
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        layout.setContentsMargins(24, 22, 24, 24)
        layout.setSpacing(16)

        self.setStyleSheet("""
            QWidget#root {
                background: #101012;
                color: #f3f4f6;
                font-size: 14px;
            }
            QDialog {
                background: #101012;
                color: #f3f4f6;
            }
            QLabel {
                color: #f3f4f6;
            }
            QLabel#title {
                color: #f9fafb;
                font-size: 22px;
                font-weight: 700;
            }
            QLabel#subtitle,
            QLabel#folderPath {
                color: #a8adb8;
            }
            QFrame#panel {
                background: #1a1a1d;
                border: 1px solid #2f3037;
                border-radius: 8px;
            }
            QSpinBox {
                background: #222228;
                border: 1px solid #3a3b44;
                border-radius: 6px;
                color: #f8fafc;
                min-height: 40px;
                padding: 0 12px;
                selection-background-color: #2dd4bf;
                selection-color: #101012;
            }
            QSpinBox:focus {
                border-color: #2dd4bf;
            }
            QSpinBox::up-button,
            QSpinBox::down-button {
                width: 0;
                height: 0;
                border: none;
                background: transparent;
            }
            QComboBox,
            QLineEdit {
                background: #222228;
                border: 1px solid #3a3b44;
                border-radius: 6px;
                color: #f8fafc;
                min-height: 36px;
                padding: 0 10px;
                selection-background-color: #2dd4bf;
                selection-color: #101012;
            }
            QComboBox:focus,
            QLineEdit:focus {
                border-color: #2dd4bf;
            }
            QComboBox QAbstractItemView {
                background: #222228;
                border: 1px solid #3a3b44;
                color: #f8fafc;
                selection-background-color: #0f766e;
                selection-color: #ffffff;
                outline: none;
            }
            QPushButton {
                background: #222228;
                border: 1px solid #3a3b44;
                border-radius: 6px;
                color: #f3f4f6;
                min-height: 36px;
                padding: 0 14px;
            }
            QPushButton:hover {
                background: #2b2c33;
                border-color: #4b4d57;
            }
            QPushButton:disabled {
                background: #1d1d21;
                border-color: #2c2d33;
                color: #6f737d;
            }
            QPushButton#primaryButton {
                background: #2f80ed;
                border-color: #2f80ed;
                color: #ffffff;
                font-weight: 700;
                min-height: 42px;
            }
            QPushButton#primaryButton:hover {
                background: #1f6fd2;
                border-color: #1f6fd2;
            }
            QPushButton#primaryButton:disabled {
                background: #275484;
                border-color: #275484;
            }
            QPushButton#toggleButton {
                background: #2a2b31;
                border-color: #44454f;
                color: #d7dbe3;
                font-weight: 700;
                min-width: 128px;
            }
            QPushButton#toggleButton:checked {
                background: #0f766e;
                border-color: #14b8a6;
                color: #ffffff;
            }
        """)

        header_layout = QVBoxLayout()
        header_layout.setSpacing(4)
        title = QLabel("Gerador de fotos para corte")
        title.setObjectName("title")
        subtitle = QLabel("Monte o PDF em A4 com marcas de corte e escolha se o verso deve ser incluído.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        header_layout.addWidget(title)
        header_layout.addWidget(subtitle)
        layout.addLayout(header_layout)

        # Dimensões
        dim_panel = QFrame()
        dim_panel.setObjectName("panel")
        dim_layout = QVBoxLayout(dim_panel)
        dim_layout.setContentsMargins(16, 16, 16, 16)
        dim_layout.setSpacing(14)

        preset_layout = QHBoxLayout()
        preset_layout.setSpacing(8)
        preset_label = QLabel("Predefinição")
        self.preset_combo = QComboBox()
        self.preset_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.preset_combo.currentIndexChanged.connect(self.apply_selected_preset)
        self.btn_save_preset = QPushButton("Salvar atual")
        self.btn_save_preset.clicked.connect(self.create_preset)
        self.btn_delete_preset = QPushButton("Excluir")
        self.btn_delete_preset.setEnabled(False)
        self.btn_delete_preset.clicked.connect(self.delete_selected_preset)
        preset_layout.addWidget(preset_label)
        preset_layout.addWidget(self.preset_combo, 1)
        preset_layout.addWidget(self.btn_save_preset)
        preset_layout.addWidget(self.btn_delete_preset)
        dim_layout.addLayout(preset_layout)

        dim_content_layout = QHBoxLayout()
        dim_content_layout.setSpacing(18)

        dim_controls_layout = QVBoxLayout()
        dim_controls_layout.setSpacing(10)

        dim_label = QLabel("Tamanho de cada foto")
        self.input_width = QSpinBox()
        self.input_width.setRange(1, 300)
        self.input_width.setValue(30)
        self.input_width.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.input_width.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.input_height = QSpinBox()
        self.input_height.setRange(1, 300)
        self.input_height.setValue(40)
        self.input_height.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.input_height.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        width_layout = QVBoxLayout()
        width_layout.setSpacing(5)
        width_layout.addWidget(QLabel("Largura (mm):"))
        width_layout.addWidget(self.input_width)

        height_layout = QVBoxLayout()
        height_layout.setSpacing(5)
        height_layout.addWidget(QLabel("Altura (mm):"))
        height_layout.addWidget(self.input_height)

        dim_controls_layout.addWidget(dim_label)
        dim_controls_layout.addLayout(width_layout)
        dim_controls_layout.addLayout(height_layout)
        dim_controls_layout.addStretch()

        self.preview = PhotoPreviewWidget()
        self.input_width.valueChanged.connect(self.handle_dimensions_changed)
        self.input_height.valueChanged.connect(self.handle_dimensions_changed)

        dim_content_layout.addLayout(dim_controls_layout, 1)
        dim_content_layout.addWidget(self.preview, 2)
        dim_layout.addLayout(dim_content_layout)
        layout.addWidget(dim_panel)
        self.update_preview()

        # Seleção de Pasta
        folder_panel = QFrame()
        folder_panel.setObjectName("panel")
        folder_layout = QHBoxLayout(folder_panel)
        folder_layout.setContentsMargins(16, 14, 16, 14)
        folder_layout.setSpacing(12)

        self.btn_folder = QPushButton("Selecionar Pasta")
        self.btn_folder.clicked.connect(self.select_folder)
        self.lbl_folder = QLabel("Nenhuma pasta selecionada")
        self.lbl_folder.setObjectName("folderPath")
        self.lbl_folder.setWordWrap(True)
        self.lbl_folder.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.lbl_folder.setTextInteractionFlags(Qt.TextSelectableByMouse)
        folder_layout.addWidget(self.btn_folder)
        folder_layout.addWidget(self.lbl_folder)
        layout.addWidget(folder_panel)

        # Opções
        options_panel = QFrame()
        options_panel.setObjectName("panel")
        options_layout = QHBoxLayout(options_panel)
        options_layout.setContentsMargins(16, 14, 16, 14)
        options_layout.setSpacing(12)

        options_text_layout = QVBoxLayout()
        options_text_layout.setSpacing(2)
        option_title = QLabel("Verso com nomes")
        option_detail = QLabel("Cria a página espelhada com o nome dos arquivos.")
        option_detail.setObjectName("folderPath")
        option_detail.setWordWrap(True)
        options_text_layout.addWidget(option_title)
        options_text_layout.addWidget(option_detail)

        self.toggle_back = QPushButton("Ligado")
        self.toggle_back.setObjectName("toggleButton")
        self.toggle_back.setCheckable(True)
        self.toggle_back.setChecked(True)
        self.toggle_back.clicked.connect(self.update_option_labels)

        options_layout.addLayout(options_text_layout)
        options_layout.addStretch()
        options_layout.addWidget(self.toggle_back)
        layout.addWidget(options_panel)

        # Botão Gerar
        self.btn_generate = QPushButton()
        self.btn_generate.setObjectName("primaryButton")
        self.btn_generate.clicked.connect(self.generate_pdf)
        layout.addWidget(self.btn_generate)
        self.update_option_labels()
        self.load_presets()
        self.restore_session_state()

    def select_folder(self):
        initial_folder = self.selected_folder or ""
        folder = QFileDialog.getExistingDirectory(
            self,
            "Selecione a pasta com as fotos",
            initial_folder,
        )
        if folder:
            self.set_selected_folder(folder)
            self.save_session_state()

    def set_selected_folder(self, folder):
        self.selected_folder = str(folder)
        folder_path = Path(folder)
        self.lbl_folder.setText(f"{folder_path.name} - {folder_path}")
        self.lbl_folder.setToolTip(str(folder_path))

    def update_option_labels(self, *args):
        if self.toggle_back.isChecked():
            self.toggle_back.setText("Ligado")
            self.btn_generate.setText("Gerar PDF com verso")
        else:
            self.toggle_back.setText("Desligado")
            self.btn_generate.setText("Gerar PDF só com fotos")
        if not self._restoring_settings:
            self.settings.setValue("session/include_back", self.toggle_back.isChecked())

    def update_preview(self, *args):
        self.preview.set_dimensions(self.input_width.value(), self.input_height.value())

    def handle_dimensions_changed(self, *args):
        self.update_preview()
        self.sync_preset_selection()
        if not self._restoring_settings:
            self.settings.setValue("session/width", self.input_width.value())
            self.settings.setValue("session/height", self.input_height.value())

    def load_presets(self):
        self.presets = {}
        raw_presets = self.settings.value("presets/items", "{}")
        try:
            saved_presets = json.loads(raw_presets) if isinstance(raw_presets, str) else {}
        except (TypeError, json.JSONDecodeError):
            saved_presets = {}

        if isinstance(saved_presets, dict):
            for name, dimensions in saved_presets.items():
                if not isinstance(name, str) or not name.strip() or not isinstance(dimensions, dict):
                    continue
                try:
                    width = int(dimensions["width"])
                    height = int(dimensions["height"])
                except (KeyError, TypeError, ValueError):
                    continue
                if 1 <= width <= 300 and 1 <= height <= 300:
                    self.presets[name.strip()] = {"width": width, "height": height}

        self.refresh_preset_combo()

    def save_presets(self):
        self.settings.setValue(
            "presets/items",
            json.dumps(self.presets, ensure_ascii=False),
        )
        self.settings.sync()

    def refresh_preset_combo(self, selected_name=None):
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem("Escolha uma predefinição", None)
        for name in sorted(self.presets, key=str.casefold):
            self.preset_combo.addItem(name, name)

        selected_index = self.preset_combo.findData(selected_name)
        self.preset_combo.setCurrentIndex(max(0, selected_index))
        self.preset_combo.blockSignals(False)
        self.btn_delete_preset.setEnabled(selected_index > 0)

    def sync_preset_selection(self):
        if not hasattr(self, "preset_combo"):
            return

        width = self.input_width.value()
        height = self.input_height.value()
        matching_name = next(
            (
                name
                for name, dimensions in self.presets.items()
                if dimensions["width"] == width and dimensions["height"] == height
            ),
            None,
        )
        self.refresh_preset_combo(matching_name)

    def apply_selected_preset(self, index):
        preset_name = self.preset_combo.itemData(index)
        self.btn_delete_preset.setEnabled(bool(preset_name))
        if not preset_name or preset_name not in self.presets:
            return

        dimensions = self.presets[preset_name]
        self.input_width.blockSignals(True)
        self.input_height.blockSignals(True)
        try:
            self.input_width.setValue(dimensions["width"])
            self.input_height.setValue(dimensions["height"])
        finally:
            self.input_width.blockSignals(False)
            self.input_height.blockSignals(False)
        self.handle_dimensions_changed()

    def create_preset(self):
        width = self.input_width.value()
        height = self.input_height.value()
        suggested_name = f"{width} x {height}"
        name, accepted = QInputDialog.getText(
            self,
            "Nova predefinição",
            "Nome da predefinição:",
            QLineEdit.EchoMode.Normal,
            suggested_name,
        )
        name = name.strip()
        if not accepted or not name:
            return

        existing_name = next(
            (saved_name for saved_name in self.presets if saved_name.casefold() == name.casefold()),
            None,
        )
        if existing_name:
            answer = QMessageBox.question(
                self,
                "Substituir predefinição",
                f'A predefinição "{existing_name}" já existe. Deseja atualizá-la?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            del self.presets[existing_name]

        self.presets[name] = {"width": width, "height": height}
        self.save_presets()
        self.refresh_preset_combo(name)

    def delete_selected_preset(self):
        preset_name = self.preset_combo.currentData()
        if not preset_name or preset_name not in self.presets:
            return

        answer = QMessageBox.question(
            self,
            "Excluir predefinição",
            f'Deseja excluir a predefinição "{preset_name}"?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        del self.presets[preset_name]
        self.save_presets()
        self.refresh_preset_combo()

    def restore_session_state(self):
        try:
            width = self.settings.value("session/width", 30, int)
            height = self.settings.value("session/height", 40, int)
            include_back = self.settings.value("session/include_back", True, bool)
            self.input_width.setValue(width)
            self.input_height.setValue(height)
            self.toggle_back.setChecked(include_back)

            saved_folder = self.settings.value("session/folder", "", str)
            if saved_folder and Path(saved_folder).is_dir():
                self.set_selected_folder(saved_folder)

            geometry = self.settings.value("window/geometry")
            if geometry:
                self.restoreGeometry(geometry)
        finally:
            self._restoring_settings = False

        self.update_preview()
        self.update_option_labels()
        self.sync_preset_selection()

    def save_session_state(self):
        if self._restoring_settings:
            return
        self.settings.setValue("session/width", self.input_width.value())
        self.settings.setValue("session/height", self.input_height.value())
        self.settings.setValue("session/include_back", self.toggle_back.isChecked())
        self.settings.setValue("session/folder", self.selected_folder or "")
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.sync()

    def generate_pdf(self):
        if not self.selected_folder or not Path(self.selected_folder).is_dir():
            QMessageBox.warning(self, "Aviso", "Selecione uma pasta primeiro.")
            return

        w_mm = self.input_width.value()
        h_mm = self.input_height.value()

        output_directory = self.settings.value("session/output_directory", "", str)
        if not output_directory or not Path(output_directory).is_dir():
            output_directory = self.selected_folder
        suggested_output = str(Path(output_directory) / "Mosaico.pdf")
        output_path, _ = QFileDialog.getSaveFileName(
            self,
            "Salvar PDF",
            suggested_output,
            "PDF Files (*.pdf)",
        )
        
        if not output_path:
            return

        if not output_path.lower().endswith(".pdf"):
            output_path = f"{output_path}.pdf"
        self.settings.setValue("session/output_directory", str(Path(output_path).parent))

        try:
            self.btn_generate.setEnabled(False)
            self.btn_generate.setText("Gerando...")
            QApplication.processEvents() # Força a atualização da UI

            include_back_page = self.toggle_back.isChecked()
            generate_mosaic_pdf(self.selected_folder, w_mm, h_mm, output_path, include_back_page=include_back_page)

            mode = "com verso" if include_back_page else "somente com as fotos"
            QMessageBox.information(self, "Sucesso", f"PDF {mode} gerado com sucesso em:\n{output_path}")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Ocorreu um erro ao gerar o PDF:\n{str(e)}")
        finally:
            self.btn_generate.setEnabled(True)
            self.update_option_labels()

    def closeEvent(self, event):
        self.save_session_state()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MosaicApp()
    window.show()
    sys.exit(app.exec())
