"""Folha de estilos da interface."""

STYLESHEET = """
QWidget#root,
QWidget#controls {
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
QSpinBox,
QDoubleSpinBox {
    background: #222228;
    border: 1px solid #3a3b44;
    border-radius: 6px;
    color: #f8fafc;
    min-height: 34px;
    padding: 0 12px;
    selection-background-color: #2dd4bf;
    selection-color: #101012;
}
QSpinBox:focus,
QDoubleSpinBox:focus {
    border-color: #2dd4bf;
}
QSpinBox::up-button,
QSpinBox::down-button,
QDoubleSpinBox::up-button,
QDoubleSpinBox::down-button {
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
QScrollArea {
    background: #101012;
    border: none;
}
QCheckBox {
    color: #f3f4f6;
    spacing: 8px;
}
QListWidget {
    background: #141416;
    border: 1px solid #36363d;
    border-radius: 7px;
    color: #f3f4f6;
    outline: none;
}
QListWidget::item {
    padding: 4px;
}
QListWidget::item:selected {
    background: #0f766e;
    color: #ffffff;
}
QLabel#sectionTitle {
    font-weight: 700;
}
QLabel#hint {
    color: #a8adb8;
    font-size: 12px;
}
QLabel#summary {
    color: #2dd4bf;
    font-weight: 700;
}
QProgressBar {
    background: #222228;
    border: 1px solid #3a3b44;
    border-radius: 6px;
    color: #f3f4f6;
    text-align: center;
}
QProgressBar::chunk {
    background: #0f766e;
    border-radius: 5px;
}
"""
