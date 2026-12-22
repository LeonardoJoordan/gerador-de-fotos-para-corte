import json
import time

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

import app as app_module
import engine
from sizes import SizesDialog


@pytest.fixture(scope="session")
def qt():
    return QApplication.instance() or QApplication([])


def wait_until(condition, timeout=10):
    limit = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < limit, "tempo esgotado"
        QApplication.processEvents()
        time.sleep(0.005)


@pytest.fixture
def window(qt, tmp_path, monkeypatch):
    # Arquivo próprio: os testes não podem tocar nas preferências reais.
    settings_file = str(tmp_path / "config.ini")
    monkeypatch.setattr(
        app_module, "QSettings", lambda *args: QSettings(settings_file, QSettings.Format.IniFormat)
    )
    win = app_module.MosaicApp()
    yield win
    win.close()


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "fotos"
    path.mkdir()
    for index in range(3):
        Image.new("RGB", (80, 60), "red").save(path / f"foto{index}.jpg")
    (path / "ruim.jpg").write_bytes(b"lixo")
    return path


def loaded(window):
    return all(window.pixmaps.get(i.data(app_module.PHOTO_ROLE)) or i.data(app_module.PHOTO_ROLE)
               in window.unreadable for i in window._items())


def use_dialog(monkeypatch, action):
    monkeypatch.setattr(SizesDialog, "exec", action)


def test_sizes_with_same_measure_stay_selected(window):
    window.sizes = {name: {"width": 30, "height": 40} for name in ("Documento", "RG escola")}
    window.refresh_size_combo("Documento")
    window.size_combo.setCurrentIndex(window.size_combo.findData("RG escola"))
    assert window.size_combo.currentData() == "RG escola"
    assert window.settings.value("session/size") == "RG escola"


def test_size_dialog_add_update_delete(window, monkeypatch):
    def add(dialog):
        dialog.name_edit.clear()
        dialog.width_spin.setValue(30)
        dialog.height_spin.setValue(25)
        dialog.add_size()

    use_dialog(monkeypatch, add)
    window.edit_sizes()
    assert window.size_combo.currentData() == "30 x 25"
    assert (window.current_options().item_w, window.current_options().item_h) == (30, 25)

    def update(dialog):
        dialog.height_spin.setValue(26)
        dialog.update_size()

    use_dialog(monkeypatch, update)
    window.edit_sizes()
    assert window.size_combo.currentData() == "30 x 26"
    assert "30 x 25" not in window.sizes

    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    use_dialog(monkeypatch, lambda dialog: dialog.delete_size())
    window.edit_sizes()
    assert "30 x 26" not in window.sizes
    assert window.size_combo.currentData() in window.sizes
    assert json.loads(window.settings.value("presets/items")) == window.sizes


def test_size_dialog_refuses_duplicate_name(window, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a))
    before = dict(window.sizes)

    def add(dialog):
        dialog.name_edit.setText("5X7")
        dialog.add_size()

    use_dialog(monkeypatch, add)
    window.edit_sizes()
    assert warnings and window.sizes == before


def test_old_settings_keep_saved_and_last_used_sizes(window):
    window.settings.remove("session/size")
    window.settings.setValue("presets/items", '{"30 x 25": {"width": 30, "height": 25}}')
    window.settings.setValue("session/width", 35)
    window.settings.setValue("session/height", 45)
    assert window.load_sizes() == "35 x 45"
    assert set(window.sizes) == {"30 x 25", "35 x 45"}


def test_unreadable_photo_is_excluded(window, folder):
    window.open_folder(folder)
    wait_until(lambda: loaded(window))
    assert len(window.included_photos()) == 3
    assert window.summary.text().startswith("3 fotos em 1 folha")
    window.photo_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert window.summary.text().startswith("2 fotos")


def test_batch_adjustments(window, folder):
    window.open_folder(folder)
    wait_until(lambda: loaded(window))
    window.photo_list.selectAll()
    window.copies_spin.setValue(8)
    window.rotate_selected(-90)
    assert all(p.copies == 8 and p.rotation == 270 for p in window.included_photos())
    assert window.summary.text().startswith("24 fotos")


def test_generates_pdf_in_background(window, folder, tmp_path, monkeypatch):
    window.open_folder(folder)
    wait_until(lambda: loaded(window))
    out = tmp_path / "saida.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(out), ""))
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.text()))
    window.generate_pdf()
    wait_until(lambda: shown)
    assert out.read_bytes().startswith(b"%PDF")
    assert "ruim.jpg" in shown[0]
    assert window.worker is None and window.btn_generate.isEnabled()


def test_confirms_overwrite_when_extension_is_added(window, tmp_path, monkeypatch):
    (tmp_path / "saida.pdf").write_bytes(b"antigo")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "saida"), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    assert window.ask_output_path() is None


def test_old_back_setting_is_migrated(window):
    window.settings.remove("session/back_order")
    window.settings.setValue("session/include_back", False)
    window.restore_session_state()
    assert window.back_combo.currentData() == engine.BACK_NONE


def test_dragging_moves_the_crop(window, folder):
    window.open_folder(folder)
    wait_until(lambda: loaded(window))
    window.show()
    editor = window.crop_editor
    photo = window._current_photo()
    center = editor.rect().center()
    QTest.mousePress(editor, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(editor, center + QPoint(30, 0))
    QTest.mouseRelease(editor, Qt.MouseButton.LeftButton, pos=center + QPoint(30, 0))
    assert photo.focus_x < 0.5
    assert photo.focus_y == 0.5


def test_closing_during_generation_is_safe(window, folder, tmp_path, monkeypatch):
    window.open_folder(folder)
    wait_until(lambda: loaded(window))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "x.pdf"), ""))
    monkeypatch.setattr(QMessageBox, "exec", lambda box: None)
    window.generate_pdf()
    window.close()
    wait_until(lambda: window.worker is None)


def test_margin_and_crop_marks_checkboxes(window):
    assert window.current_options().margin == 5
    assert window.current_options().crop_marks
    window.margin_check.setChecked(False)
    window.marks_check.setChecked(False)
    assert window.current_options().margin == 0
    assert not window.current_options().crop_marks
    window.margin_check.setChecked(True)
    assert window.current_options().margin == 5
