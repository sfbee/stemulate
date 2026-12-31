"""Offline Markdown help and full-text search for the desktop."""
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLineEdit, QListWidget, QPushButton,
                               QTextBrowser, QVBoxLayout)


def documents():
    package = Path(__file__).resolve().parent
    docs = package / "help_docs"
    root = package / "help_root"
    if not docs.is_dir():
        root = package.parents[1]
        docs = root / "docs"
    paths = [*sorted(docs.glob("*.md")), root / "README.md", root / "CLAUDE.md"]
    return {path.name: path for path in paths if path.is_file()}


class HelpViewer(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Stemulate Help")
        self.resize(860, 680)
        self.pages = documents()
        self.text = {name: path.read_text(encoding="utf-8") for name, path in self.pages.items()}
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        home = QPushButton("Help index")
        home.clicked.connect(lambda: self.open_page("index.md"))
        bar.addWidget(home)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search all help documents")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.find_pages)
        self.search.returnPressed.connect(self.next_match)
        bar.addWidget(self.search, 1)
        next_button = QPushButton("Next match")
        next_button.clicked.connect(self.next_match)
        bar.addWidget(next_button)
        layout.addLayout(bar)
        self.results = QListWidget()
        self.results.setMaximumHeight(150)
        self.results.hide()
        self.results.itemActivated.connect(self.show_result)
        self.results.itemClicked.connect(self.show_result)
        layout.addWidget(self.results)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self.follow)
        layout.addWidget(self.browser)
        self.open_page("index.md")

    def open_page(self, name):
        if name not in self.pages:
            self.browser.setPlainText("This help document is unavailable.")
            return
        self.page = name
        base = self.pages[name].parent
        self.browser.document().setBaseUrl(QUrl.fromLocalFile(str(base) + "/"))
        self.browser.setMarkdown(self.text[name])
        self.browser.moveCursor(QTextCursor.MoveOperation.Start)

    def follow(self, url):
        if url.scheme() in ("https", "http"):
            QDesktopServices.openUrl(url)
        elif Path(url.path()).name in self.pages:
            self.open_page(Path(url.path()).name)
            if url.fragment():
                self.browser.scrollToAnchor(url.fragment())
        elif url.fragment():
            self.browser.scrollToAnchor(url.fragment())

    def find_pages(self, query):
        self.results.clear()
        query = query.strip().casefold()
        self.results.setVisible(bool(query))
        if not query:
            return
        for name, text in self.text.items():
            matches = text.casefold().count(query)
            if matches:
                title = text.splitlines()[0].lstrip("# ")
                self.results.addItem(f"{title} · {matches} matches")
                self.results.item(self.results.count()-1).setData(Qt.ItemDataRole.UserRole, name)
        if not self.results.count():
            self.results.addItem("No matching documents")
        else:
            self.results.setCurrentRow(0)
            self.show_result(self.results.currentItem())

    def show_result(self, item):
        name = item.data(Qt.ItemDataRole.UserRole)
        if name:
            self.open_page(name)
            self.browser.find(self.search.text().strip())

    def next_match(self):
        query = self.search.text().strip()
        if query and not self.browser.find(query):
            self.browser.moveCursor(QTextCursor.MoveOperation.Start)
            self.browser.find(query)
