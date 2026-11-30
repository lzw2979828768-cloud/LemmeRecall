from dataclasses import replace
from uuid import uuid4
import pytest
from PySide6.QtCore import Qt, QItemSelectionModel
from lemme_recall.application import CategoryAssignment, MemoryStore, OrganizationEdit
from lemme_recall.domain import Entry, Record, ImportProblem
from lemme_recall.vault import VaultStore
from lemme_recall.ui import MainWindow, ManualDialog
from lemme_recall.management_ui import AssignCategoriesDialog, NewCategoryDialog


def seed(store):
    ids = [str(uuid4()), str(uuid4())]
    store.apply({ids[0]: Entry(ids[0], Record(name="虚构一", tags=("工作", "共同")), ()),
                 ids[1]: Entry(ids[1], Record(name="虚构二", tags=("学习", "共同")), ())}, store.revision, str(uuid4()))
    OrganizationEdit(store).commit("create", target="新分类")
    return ids


def test_add_remove_preserves_unmodified_memberships_and_history():
    store = MemoryStore()
    ids = seed(store)
    CategoryAssignment(store, ids).commit(add=("新分类",), remove=("共同",))
    assert store.entries[ids[0]].record.tags == ("工作", "新分类")
    assert store.entries[ids[1]].record.tags == ("学习", "新分类")
    assert store.entries[ids[0]].history[-1].tags == ("工作", "共同")
    revision = store.revision
    assert not CategoryAssignment(store, ids).commit(add=("新分类",))
    assert store.revision == revision


def test_revision_validation_and_cancel():
    store = MemoryStore()
    ids = seed(store)
    stale = CategoryAssignment(store, ids)
    OrganizationEdit(store).commit("create", target="其他")
    with pytest.raises(ImportProblem):
        stale.commit(add=("新分类",))
    for kwargs in ({"add": ("不存在",)}, {"add": ("工作",), "remove": ("工作",)}):
        with pytest.raises(ImportProblem):
            CategoryAssignment(store, ids).commit(**kwargs)
    with pytest.raises(ImportProblem):
        CategoryAssignment(store, ["missing"]).commit()


def test_atomic_persistence_and_failure(tmp_path, monkeypatch):
    from lemme_recall import vault
    store = VaultStore.create(tmp_path / "fictional.lmr", "FICTIONAL_MASTER_ONLY")
    ids = seed(store)
    before, disk = dict(store.entries), store.path.read_bytes()
    original = vault._atomic_write
    def fail(path, blob, **kwargs):
        if path == store.path:
            raise OSError("fictional failure")
        return original(path, blob, **kwargs)
    monkeypatch.setattr(vault, "_atomic_write", fail)
    with pytest.raises(ImportProblem):
        CategoryAssignment(store, ids).commit(add=("新分类",))
    assert dict(store.entries) == before and store.path.read_bytes() == disk
    monkeypatch.setattr(vault, "_atomic_write", original)
    CategoryAssignment(store, ids).commit(add=("新分类",))
    assert all("新分类" in e.record.tags for e in VaultStore.unlock(store.path, "FICTIONAL_MASTER_ONLY").entries.values())
    action = CategoryAssignment(store, ids)
    store.lock()
    with pytest.raises(ImportProblem):
        action.commit(add=("新分类",))


def test_panel_mixed_unchanged_filter_cancel_and_save(qt_application_lifetime):
    window = MainWindow()
    ids = seed(window.store)
    window.refresh_accounts()
    dialog = AssignCategoriesDialog(window, ids)
    assert dialog.checks["工作"].checkState() == Qt.CheckState.PartiallyChecked
    assert dialog.checks["共同"].isChecked()
    dialog.checks["新分类"].setChecked(True)
    dialog.search.setText("工作")
    assert dialog.checks["新分类"].isHidden()
    dialog.reject()
    assert all("新分类" not in e.record.tags for e in window.store.entries.values())
    dialog.deleteLater()
    dialog = AssignCategoriesDialog(window, ids)
    dialog.checks["新分类"].setChecked(True)
    dialog.checks["共同"].setChecked(False)
    dialog.save()
    assert window.store.entries[ids[0]].record.tags == ("工作", "新分类")
    assert window.store.entries[ids[1]].record.tags == ("学习", "新分类")
    dialog.deleteLater()
    window.store = MemoryStore()
    window.close()
    window.deleteLater()


def test_sidebar_create_and_selection_retained(qt_application_lifetime):
    window = MainWindow()
    ids = seed(window.store)
    window.refresh_accounts()
    window.accounts.selectionModel().select(window.accounts.model().index(1, 0), QItemSelectionModel.SelectionFlag.Select)
    window.refresh_accounts()
    assert len(window.accounts.selectionModel().selectedRows()) == 2
    dialog = NewCategoryDialog(window)
    dialog.name.setText("新建空分类")
    dialog.save()
    assert "新建空分类" in window.store.categories
    assert any(window.navigation.item(i).text() == "新建空分类" for i in range(window.navigation.count()))
    dialog.deleteLater()
    window.store = MemoryStore()
    window.close()
    window.deleteLater()


@pytest.mark.parametrize("category", ["工作", "包含;分号", ""])
def test_new_account_inherits_current_category(qt_application_lifetime, monkeypatch, category):
    window = MainWindow()
    if category:
        OrganizationEdit(window.store).commit("create", target=category)
        window.refresh_accounts()
        for i in range(window.navigation.count()):
            if window.navigation.item(i).data(Qt.ItemDataRole.UserRole) == category:
                window.navigation.setCurrentRow(i)
    def accept(dialog):
        assert dialog.default_categories == ((category,) if category else ())
        dialog.inputs["name"].setText("虚构新账号")
        dialog.preview()
        return dialog.result()
    monkeypatch.setattr(ManualDialog, "exec", accept)
    window.add_manual()
    assert next(iter(window.store.entries.values())).record.tags == ((category,) if category else ())
    window.store = MemoryStore()
    window.close()
    window.deleteLater()


def test_panel_clears_on_lock(tmp_path, qt_application_lifetime):
    window = MainWindow()
    store = VaultStore.create(tmp_path / "fictional.lmr", "FICTIONAL_MASTER_ONLY")
    ids = seed(store)
    window.use_vault(store)
    dialog = AssignCategoriesDialog(window, ids)
    dialog.show()
    window.lock_vault()
    assert not dialog.isVisible()
    assert all(not check.text() for check in dialog.checks.values())
    assert not window.new_category_button.isEnabled() and not window.assign_categories_button.isEnabled()
    dialog.deleteLater()
    window.close()
    window.deleteLater()



def test_category_checkbox_keyboard_and_whole_row_click(qt_application_lifetime):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QPoint
    from lemme_recall.management_ui import CategoryCheckBox
    check = CategoryCheckBox("虚构分类")
    check.setTristate(True)
    check.setCheckState(Qt.CheckState.PartiallyChecked)
    check.resize(300, 40)
    check.show()
    check.setFocus()
    QTest.keyClick(check, Qt.Key.Key_Space)
    assert check.checkState() == Qt.CheckState.Checked
    QTest.mouseClick(check, Qt.MouseButton.LeftButton, pos=QPoint(270, 20))
    assert check.checkState() == Qt.CheckState.Unchecked
    check.close()
    check.deleteLater()
