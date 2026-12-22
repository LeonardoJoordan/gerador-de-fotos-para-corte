"""Janela para cadastrar os tamanhos de foto usados no dia a dia."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractSpinBox, QDialog, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QSpinBox, QVBoxLayout)

MAX_ITEM_MM = 400


def size_label(name, size):
    """Nome do tamanho com a medida, sem repeti-la se o nome já for a medida."""
    width, height = size["width"], size["height"]
    if name.casefold().replace(" ", "").replace("×", "x") == f"{width}x{height}":
        return f"{name} mm"
    return f"{name} ({width} × {height} mm)"


class SizesDialog(QDialog):
    """Edita uma cópia dos tamanhos; leia ``sizes`` e ``active`` ao fechar."""

    def __init__(self, sizes, active, parent=None):
        super().__init__(parent)
        self.sizes = {name: dict(size) for name, size in sizes.items()}
        self.active = active
        self.setWindowTitle("Tamanhos de fotos")
        self.resize(400, 440)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._show_current)
        layout.addWidget(self.list, 1)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Opcional: usa a medida como nome")
        self.width_spin = self._spin(30)
        self.height_spin = self._spin(40)
        form = QGridLayout()
        form.addWidget(QLabel("Nome"), 0, 0, 1, 2)
        form.addWidget(self.name_edit, 1, 0, 1, 2)
        form.addWidget(QLabel("Largura"), 2, 0)
        form.addWidget(QLabel("Altura"), 2, 1)
        form.addWidget(self.width_spin, 3, 0)
        form.addWidget(self.height_spin, 3, 1)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        self.btn_add = QPushButton("Adicionar novo")
        self.btn_add.clicked.connect(self.add_size)
        self.btn_update = QPushButton("Alterar")
        self.btn_update.setToolTip("Aplica o nome e a medida ao tamanho selecionado")
        self.btn_update.clicked.connect(self.update_size)
        self.btn_delete = QPushButton("Excluir")
        self.btn_delete.clicked.connect(self.delete_size)
        self.btn_close = QPushButton("Concluir")
        self.btn_close.clicked.connect(self.accept)
        for button in (self.btn_add, self.btn_update, self.btn_delete):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.btn_close.setAutoDefault(False)
        layout.addWidget(self.btn_close)
        self._fill(active)

    def _spin(self, value):
        spin = QSpinBox()
        spin.setRange(1, MAX_ITEM_MM)
        spin.setValue(value)
        spin.setSuffix(" mm")
        spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        return spin

    def _current_name(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _fill(self, selected):
        self.list.clear()
        for name in sorted(self.sizes, key=str.casefold):
            item = QListWidgetItem(size_label(name, self.sizes[name]))
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.list.addItem(item)
            if name == selected:
                self.list.setCurrentItem(item)
        # Sempre resta pelo menos um tamanho para montar a folha.
        self.btn_delete.setEnabled(len(self.sizes) > 1)

    def _show_current(self, *args):
        name = self._current_name()
        if name:
            self.name_edit.setText(name)
            self.width_spin.setValue(self.sizes[name]["width"])
            self.height_spin.setValue(self.sizes[name]["height"])

    def _read_form(self, editing=None):
        """Retorna (nome, tamanho), ou None se o nome já estiver em uso."""
        size = {"width": self.width_spin.value(), "height": self.height_spin.value()}
        name = self.name_edit.text().strip()
        previous = self.sizes.get(editing or self._current_name())
        measure = f"{size['width']} x {size['height']}"
        # Um nome que era só a medida antiga acompanha a medida nova.
        if not name or (previous and name == f"{previous['width']} x {previous['height']}"):
            name = measure
        if any(other.casefold() == name.casefold() for other in self.sizes if other != editing):
            QMessageBox.warning(
                self, "Nome em uso", f'Já existe um tamanho chamado "{name}". Escolha outro nome.'
            )
            return None
        return name, size

    def add_size(self):
        entry = self._read_form()
        if entry:
            name, self.sizes[entry[0]] = entry
            self.active = name
            self._fill(name)

    def update_size(self):
        current = self._current_name()
        entry = self._read_form(editing=current) if current else None
        if entry:
            del self.sizes[current]
            name, self.sizes[entry[0]] = entry
            if self.active == current:
                self.active = name
            self._fill(name)

    def delete_size(self):
        current = self._current_name()
        if not current or len(self.sizes) == 1:
            return
        answer = QMessageBox.question(
            self,
            "Excluir tamanho",
            f'Deseja excluir o tamanho "{current}"?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            del self.sizes[current]
            remaining = sorted(self.sizes, key=str.casefold)
            if self.active == current:
                self.active = remaining[0]
            self._fill(remaining[0])
