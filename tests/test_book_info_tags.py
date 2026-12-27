import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.modules.setdefault("images_rc", types.ModuleType("images_rc"))

from PySide6.QtWidgets import QApplication

from component.list.tag_list_widget import TagListWidget
from qt_owner import QtOwner
from server.book_mapping import DbBook
from tools.book import Book, BookMgr
from tools.status import Status
from view.info.book_info_view import BookInfoView


class BookInfoTagsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._orig_books = dict(BookMgr().books)
        self.addCleanup(self._restore_books)

    def _restore_books(self):
        BookMgr().books.clear()
        BookMgr().books.update(self._orig_books)

    def _collect_tag_list_texts(self, widget: TagListWidget):
        return [widget.itemWidget(widget.item(i)).text() for i in range(widget.count())]

    def _collect_flow_texts(self, view: BookInfoView):
        texts = []
        for i in range(view.flowLayout.count()):
            w = view.flowLayout.itemAt(i).widget()
            if w is not None:
                texts.append(w.text())
        return texts

    def test_tag_list_widget_ignores_blank_items(self):
        widget = TagListWidget(None)
        self.addCleanup(widget.deleteLater)

        self.assertIsNone(widget.AddItem(""))
        self.assertIsNone(widget.AddItem("   \u3000\u200b "))
        self.assertIsNone(widget.AddItem(None))
        self.assertEqual(widget.count(), 0)

        item = widget.AddItem("  POETTO (ハリュー)  ")
        self.assertIsNotNone(item)
        self.assertEqual(self._collect_tag_list_texts(widget), ["POETTO (ハリュー)"])

    def test_book_info_view_skips_blank_author_chinese_team_categories_and_tags(self):
        view = BookInfoView()
        self.addCleanup(view.deleteLater)

        def open_with(book: Book):
            BookMgr().books[book.id] = book
            view.bookId = book.id
            with patch.object(QtOwner(), "CloseLoading"), \
                 patch.object(view, "AddDownloadTask"), \
                 patch.object(view, "AddHttpTask"), \
                 patch.object(view, "LoadHistory"):
                view.OpenBookBack({"st": Status.Ok})

        book1 = Book()
        book1._id = "b1"
        book1.title = "Test Book"
        book1.author = "POETTO (ハリュー)"
        book1.chineseTeam = ""
        book1.categories = ["", "  ", "短篇"]
        book1.tags = ["", " \u3000 ", "纯爱"]
        open_with(book1)
        self.assertEqual(self._collect_tag_list_texts(view.autorList), ["POETTO (ハリュー)"])
        self.assertEqual(self._collect_tag_list_texts(view.categoriesList), ["短篇"])
        self.assertEqual(self._collect_flow_texts(view), ["纯爱"])

        book2 = Book()
        book2._id = "b2"
        book2.title = "Same Author And Team"
        book2.author = "POETTO"
        book2.chineseTeam = " POETTO "
        open_with(book2)
        self.assertEqual(self._collect_tag_list_texts(view.autorList), ["POETTO"])

        book3 = Book()
        book3._id = "b3"
        book3.title = "Blank Author With Team"
        book3.author = "   "
        book3.chineseTeam = "某汉化组"
        open_with(book3)
        self.assertEqual(self._collect_tag_list_texts(view.autorList), ["某汉化组"])

        book4 = Book()
        book4._id = "b4"
        book4.title = "Both Author And Team"
        book4.author = "作者A"
        book4.chineseTeam = "汉化组B"
        open_with(book4)
        self.assertEqual(self._collect_tag_list_texts(view.autorList), ["作者A", "汉化组B"])

    def test_add_book_by_db_filters_empty_split_items(self):
        db_book = DbBook()
        db_book.id = "db_empty_tags"
        db_book.title = "Offline Book"
        db_book.author = "Author"
        db_book.chineseTeam = ""
        db_book.tags = ""
        db_book.categories = " , 全彩 , "

        BookMgr().books.pop(db_book.id, None)
        BookMgr().AddBookByDb(db_book)
        info = BookMgr().GetBook(db_book.id)
        self.assertIsNotNone(info)
        self.assertEqual(info.tags, [])
        self.assertEqual(info.categories, ["全彩"])


if __name__ == "__main__":
    unittest.main()
