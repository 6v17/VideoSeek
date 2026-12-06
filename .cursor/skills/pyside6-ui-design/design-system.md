# VideoSeek Widgets design system (quick ref)

Source of truth: this file + `docs/pyside6_ui_architecture.md` (Widgets shell), `ui/widgets/styles.py`, `ui/widgets/layout.py`, `ui/widgets/scaffold.py`.

## App chrome

| Piece | Implementation |
|-------|----------------|
| Root | `QMainWindow` → horizontal `AppRoot` |
| Sidebar | `NavigationSidebar`, width `COMPONENT_SIZES["sidebar_width"]` (248). Footer activity (`SidebarActivity`) shows decode rate, search time, and index queue on the roomy plans; short windows hide it with the social icons. |
| Content | `ContentArea` + `QStackedWidget` |
| Nav order | search → library → understanding → (Pro: clone) → link → settings |
| Scroll | Search/library/link/understanding in `QScrollArea`; settings usually not |

## Page building blocks

| Component | File | Notes |
|-----------|------|-------|
| `PageScaffold` | `scaffold.py` | header + `content_layout` |
| `PageHeader` | `scaffold.py` | title, subtitle, `#RuntimeBanner` |
| `VSCard` | `scaffold.py` | `PanelCard` / `SubPanelCard` / `NoticeCard` / dialog |
| `VSProgressStatusRow` | `scaffold.py` | progress + status |
| `SearchPanel` / `PreviewPanel` | `search_panel.py` / `preview_panel.py` | search page split |
| `ResultView` | `result_view.py` | table host, thumbs, busy/empty |
| `SettingsPage` | `widgets/settings/page.py` | five `VSCard` groups |

## Button objectNames

Every main-window `QPushButton` uses one action role via `ui.widgets.button_roles.set_button_role`.

| Role | objectName |
|------|------------|
| Primary | `PrimaryButton` |
| Accent secondary | `AccentGhostButton` |
| Neutral secondary | `GhostButton` |
| Danger | `DangerGhostButton` |
| Success/add | `SuccessGhostButton` |

Special chrome (nav, wizard steps, mode segments, toggles) keeps the role objectName and sets Qt property `chrome` for QSS overrides, e.g. `#GhostButton[chrome="nav"]`, `#GhostButton[chrome="wizardStep"]`, `#GhostButton[chrome="mobileToggle"]`.

| Chrome | Typical role | Notes |
|--------|--------------|-------|
| `nav` | GhostButton | Sidebar page switch (checkable) |
| `wizardStep` | GhostButton | Understanding step chips |
| `modeSegment` | GhostButton | Library / results view segment |
| `sidebarFooter` / `sidebarFooterGhost` | GhostButton | Sidebar bottom text actions |
| `mobileToggle` / `mobileQr` | Ghost / AccentGhost | Settings mobile bridge |
| Settings Save | PrimaryButton | Stays primary when clean; dirty only enables it |
| Understanding model test/save | Ghost / Ghost | Left side of the select-step card; 下一步 stays the only primary |
| Sidebar icon tools | `SidebarIconButton` / `SidebarDonateButton` | `QToolButton`, not a QPushButton role |
| Line-edit clear | `FieldClearButton` | Qt clear `QToolButton` after `setClearButtonEnabled` |
| Table corner | `TableCornerButton` | Bare `QAbstractButton` on `QTableWidget` |
| Horizontal chip scroll | `ScrollLeftButton` / `ScrollRightButton` | Tag/chip strip arrows |

## Key layout constants (`layout.py`)

- Main window preferred ~2040×850, min 1100×680 when the screen can hold it. Smaller desktops fit the work area; sidebar, results toolbar, and preview column shrink with the window.
- Card gutter is `COMPONENT_SIZES["card_gap"]` (16): page header to body, stacked cards, and the search results/preview split. Nav items use `nav_button_height` (44).  
- `search_compare_baseline_height` 540  
- `result_table_min_height` 420  
- `settings_input_width` 116, `settings_path_input_width` 520  

## Type

One prose stack, Chinese first, so mixed Chinese and English in the same control share one size: `"Microsoft YaHei UI", "Segoe UI"` (`FONT_UI`).

Digits that change while the user watches (preview clock, in/out points, chunk time, strip captions, result rank / time / score) use Consolas at a weight that face actually ships: 400 or 700 (`FONT_TABULAR`). Consolas has no 500 or 600, and Qt then substitutes YaHei, which makes `1` narrower than `8`.

Weights are three steps only: 400 regular, 600 emphasis, 700 title.

Size steps down inside the page. Row labels stay the same size as the sidebar nav; only the titles step up.

| Layer | Token | Use |
|-------|-------|-----|
| Page name | LG 18 / 700 | `#TopBarTitle` |
| Section | MD 16 / 700 | `#CardTitle`, settings section titles |
| Nav and settings rows | SM 14 / 400 | Sidebar items and the settings page only. Other pages keep the app font. |
| Hint | XS 12 / 400 | `#CardHint`, captions, table meta |

## Theme

- Global QSS only via `MainWindow.apply_theme()` → `QApplication.setStyleSheet`  
- Tokens in `STYLE_TEMPLATE` + dark/light color maps  
- Optional JSON tokens: `resources/tokens_*.json` → `theme_tokens.py`  
- After dynamic property changes: `repolish_widget()`

## Results UX

- Local search: 7-column `ResultTable` (thumb in col 2)  
- Network/link: `LinkResultTable`  
- Do not unify into card masonry without an explicit product decision  

## State surfaces

| State | Mechanism |
|-------|-----------|
| Resources missing | one `RuntimeInlineTip` above the page stack |
| Understanding model test/save | inside the select-step card, not beside 下一步 |
| Indexing | search-page notice + library progress |
| Inference/GPU text | settings via `gui_runtime` / `ui_state` |

## Copy

- Keys in `src/app/i18n.py`  
- Team client label: **用户机** (EN: user machine / User PC)
