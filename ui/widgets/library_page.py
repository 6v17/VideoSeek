"""Library page: toolbar, video tree, and the shared progress row."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui.widgets.flow_layout import FlowLayout
from ui.widgets.library_video_tree import LibraryGroupedVideoTree, LibraryIconButton
from ui.widgets.scaffold import PageScaffold, VSCard, VSProgressStatusRow
from ui.widgets.styles import repolish_widget


class DialogueLibraryRow(QFrame):
    """Compact card row for the shared dialogue library list."""

    def __init__(self, title: str, meta: str, badge: str, *, ready: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("DialogueLibraryRow")
        self.setProperty("selected", False)
        self.setMinimumHeight(64)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(4)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("DialogueLibraryRowTitle")
        self.title_label.setWordWrap(False)
        self.meta_label = QLabel(meta)
        self.meta_label.setObjectName("DialogueLibraryRowMeta")
        self.meta_label.setWordWrap(False)
        text_col.addWidget(self.title_label)
        text_col.addWidget(self.meta_label)

        self.badge_label = QLabel(badge)
        self.badge_label.setObjectName("DialogueLibraryRowBadge")
        self.badge_label.setProperty("ready", bool(ready))
        self.badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addLayout(text_col, 1)
        layout.addWidget(self.badge_label, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_selected(self, selected: bool):
        self.setProperty("selected", bool(selected))
        repolish_widget(self)


class LibraryPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.scaffold = PageScaffold()
        root.addWidget(self.scaffold)
        self.header = self.scaffold.header
        self.scaffold.hide_title_card()
        page_body = self.scaffold.content_layout

        def _toolbar_divider():
            divider = QFrame()
            divider.setFrameShape(QFrame.VLine)
            divider.setFrameShadow(QFrame.Plain)
            divider.setObjectName("ToolbarDivider")
            divider.setFixedSize(1, 22)
            return divider

        self.btn_add_lib = QPushButton()
        self.btn_add_lib.setObjectName("SuccessGhostButton")
        self.btn_add_lib.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove_lib = QPushButton()
        self.btn_remove_lib.setObjectName("DangerGhostButton")
        self.btn_remove_lib.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove_lib.setEnabled(False)
        self.lbl_shared_library_hint = QLabel()
        self.lbl_shared_library_hint.setObjectName("LibraryChromeHint")
        self.lbl_shared_library_hint.hide()

        # --- Panel: visual video library (one card: actions + tree) ---
        self.visual_tab = QWidget()
        visual_layout = QVBoxLayout(self.visual_tab)
        visual_layout.setContentsMargins(0, 0, 0, 0)
        visual_layout.setSpacing(0)

        self.table_card = VSCard(margins=(16, 14, 16, 14), spacing=12)
        self.toolbar_card = self.table_card
        table_layout = self.table_card.content_layout

        self.table_title = QLabel()
        self.table_title.setObjectName("CardTitle")
        self.table_title.hide()
        table_layout.addWidget(self.table_title)

        toolbar_host = QWidget()
        toolbar_host.setObjectName("LibraryToolbarFlow")
        toolbar = FlowLayout(toolbar_host, spacing=8)
        self.btn_sync_db = QPushButton()
        self.btn_sync_db.setObjectName("PrimaryButton")
        self.btn_refresh_visual_library = LibraryIconButton("refresh")
        self.btn_refresh_visual_library.setObjectName("GhostButton")
        self.btn_stop_index = QPushButton()
        self.btn_stop_index.setObjectName("DangerGhostButton")
        self.btn_stop_index.setEnabled(False)
        self.btn_stop_index.setVisible(False)
        self.btn_index_issues = QPushButton()
        self.btn_index_issues.setObjectName("GhostButton")
        self.btn_index_issues.setEnabled(False)
        self.btn_index_issues.setVisible(False)
        self.btn_fix_missing_vectors = QPushButton()
        self.btn_fix_missing_vectors.setObjectName("GhostButton")
        self.btn_fix_missing_vectors.setEnabled(False)
        self.btn_fix_missing_vectors.setVisible(False)
        self.btn_cleanup_missing = QPushButton()
        self.btn_cleanup_missing.setObjectName("GhostButton")
        self.btn_cleanup_missing.setVisible(False)
        self.btn_remove_selected_videos = QPushButton()
        self.btn_remove_selected_videos.setObjectName("DangerGhostButton")
        self.btn_remove_selected_videos.setEnabled(False)
        self.btn_vector_details = QPushButton()
        self.btn_vector_details.setObjectName("GhostButton")
        self.btn_debug_gpu_oom = QPushButton()
        self.btn_debug_gpu_oom.setObjectName("GhostButton")
        self.btn_debug_gpu_oom.setVisible(False)
        self.btn_debug_system_oom = QPushButton()
        self.btn_debug_system_oom.setObjectName("GhostButton")
        self.btn_debug_system_oom.setVisible(False)

        self.visual_video_tree = LibraryGroupedVideoTree()
        self.visual_video_tree.setMinimumHeight(280)
        self.visual_video_tree.bind_empty_action(self.btn_add_lib)
        self.library_list = self.visual_video_tree
        self.library_column_header_labels = []

        toolbar.addWidget(self.btn_add_lib)
        toolbar.addWidget(self.btn_remove_lib)
        toolbar.addWidget(_toolbar_divider())
        toolbar.addWidget(self.btn_sync_db)
        toolbar.addWidget(self.btn_refresh_visual_library)
        self.visual_repair_divider = _toolbar_divider()
        self.visual_repair_divider.setVisible(False)
        toolbar.addWidget(self.visual_repair_divider)
        toolbar.addWidget(self.btn_index_issues)
        toolbar.addWidget(self.btn_fix_missing_vectors)
        toolbar.addWidget(self.btn_cleanup_missing)
        toolbar.addWidget(self.btn_remove_selected_videos)
        toolbar.addWidget(self.btn_vector_details)
        toolbar.addWidget(self.btn_debug_gpu_oom)
        toolbar.addWidget(self.btn_debug_system_oom)
        toolbar.addWidget(self.visual_video_tree.find_bar)
        toolbar.addWidget(self.btn_stop_index)
        table_layout.addWidget(toolbar_host)
        table_layout.addWidget(self.visual_video_tree, 1)
        self.visual_video_tree.find_bar.install_shortcuts(self.table_card)
        visual_layout.addWidget(self.table_card, 1)
        page_body.addWidget(self.visual_tab, 1)

        self.progress_status = VSProgressStatusRow(line=True)
        self.progress_bar = self.progress_status.progress_bar
        self.lbl_status = self.progress_status.status_label
        self.progress_host = QWidget()
        self.progress_host_layout = QVBoxLayout(self.progress_host)
        self.progress_host_layout.setContentsMargins(0, 0, 0, 0)
        self.progress_host_layout.setSpacing(0)
        self.progress_host_layout.addWidget(self.progress_status)
        page_body.addWidget(self.progress_host)

