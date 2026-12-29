"""Thin optional plugin registry for VideoSeek.

OSS ships an empty registry by default. Call ``run_pre_app_hooks`` before
``QApplication`` exists and ``load_plugins`` before creating ``MainWindow``.
Private plugins live in a sibling repo (``videoseek-plugin-*/videoseek_plugin_*``
next to VideoSeek is found automatically), are ``pip install``-ed, or are pointed
at with ``VIDEOSEEK_PLUGIN_PATHS``; they are never required for the open-source app.

A plugin module may define:

- ``pre_app(registry)`` — runs before ``QApplication`` exists (e.g. to register a
  QtWebEngine URL scheme). Keep module import light; this pass imports the module.
- ``register(registry)`` — adds pages, window features, strings and any of the
  service hooks below (API routes, MCP tools, health, settings rows, styles).
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


@dataclass
class PageSpec:
    page_id: str
    label_key: str
    factory: Callable[[], Any]
    insert_after: str = "understanding"
    scrollable: bool = True
    # When set, sidebar shows this page only while the callable returns True
    # (e.g. clone nav appears after the fingerprint model is installed).
    visible_fn: Optional[Callable[[], bool]] = None


@dataclass
class PackageKindSpec:
    kind: str
    detect_fn: Callable[[str], bool]
    import_fn: Callable[..., Dict[str, Any]]
    aggregate_imported_key: str = ""
    aggregate_updated_key: str = ""


@dataclass
class SettingsDrillSpec:
    """One row on the settings page: a label, the current value, and a dialog to open.

    ``on_click(row)`` gets the row widget (``row.window()`` is the dialog parent)
    instead of the built-in dialog. ``summary_fn`` returns the text shown as the
    current value.
    """

    label_key: str
    tooltip_key: str
    on_click: Callable[[Any], None]
    summary_fn: Callable[[], str]


@dataclass
class ApiRouteSpec:
    """A loopback Agent API endpoint backed by a plugin's blocking ``work``.

    ``work(**kwargs)`` runs off the event loop with ``body`` (parsed JSON, for
    methods with a body) and the URL path parameters as keyword arguments. A
    ``cancellable`` route also receives ``should_stop``: a callable that turns
    true once the request timed out, so long work can end.
    """

    method: str
    path: str
    work: Callable[..., Any]
    timeout_sec: float
    local_only: bool
    cancellable: bool = False


@dataclass
class ExportFormatSpec:
    """An extra ``format`` for ``/api/v1/export/timeline`` and the MCP tool.

    ``aliases`` answer the same way but stay out of the tool's advertised list.
    """

    format: str
    work: Callable[..., Any]
    timeout_sec: float
    description: str = ""
    aliases: tuple[str, ...] = ()


@dataclass
class McpToolSpec:
    """An MCP tool: the ``tools/list`` entry and its handler.

    ``handler(arguments, api, cancel_token=...) -> (status, payload)``, the same
    shape as the built-in tools (a thin forwarder to the Agent API).
    """

    spec: Dict[str, Any]
    handler: Callable[..., Any]


# Called on the window from this repository, but defined only after a plugin
# binds them in ``on_init``. A scan of this repo will not find the definitions.
# That is the contract: not a broken link, and not dead code.
PLUGIN_PROVIDED_WINDOW_METHODS = (
    "refresh_clone_page_status",
)


class FeatureHooks:
    """Lifecycle callbacks for an optional feature module.

    The host calls these, and a plugin implements the ones it needs.

    - ``on_init`` — ``NavigationGuiMixin._init_plugin_features``, before wiring
    - ``wire_signals`` — the same method, after every ``on_init``
    - ``apply_texts`` — ``ApplyShellTextsMixin._apply_texts_chrome``
    - ``on_page_shown`` — when the stacked page changes
    - ``is_busy`` — tray close, before quitting
    - ``shutdown`` — window close

    Methods a plugin attaches to the window, which this repository calls by
    name, are listed in ``PLUGIN_PROVIDED_WINDOW_METHODS``.
    """

    def on_init(self, window: Any) -> None:
        return None

    def wire_signals(self, window: Any) -> None:
        return None

    def apply_texts(self, window: Any) -> None:
        return None

    def on_page_shown(self, window: Any, page_id: str) -> None:
        return None

    def shutdown(self, window: Any) -> None:
        return None

    def is_busy(self, window: Any) -> bool:
        return False


@dataclass
class PluginRegistry:
    pages: List[PageSpec] = field(default_factory=list)
    features: List[FeatureHooks] = field(default_factory=list)
    package_kinds: Dict[str, PackageKindSpec] = field(default_factory=dict)
    i18n_overlays: List[tuple[Dict[str, Any], Dict[str, Any]]] = field(default_factory=list)
    loaded_modules: List[str] = field(default_factory=list)
    pre_app_done: List[str] = field(default_factory=list)
    # Builtin nav pages a plugin takes over (its sidebar button is hidden).
    hidden_pages: List[str] = field(default_factory=list)
    settings_drills: List[SettingsDrillSpec] = field(default_factory=list)
    api_routes: List[ApiRouteSpec] = field(default_factory=list)
    export_formats: Dict[str, ExportFormatSpec] = field(default_factory=dict)
    mcp_tools: Dict[str, McpToolSpec] = field(default_factory=dict)
    mcp_instructions: List[str] = field(default_factory=list)
    health_providers: List[Callable[[], Dict[str, Any]]] = field(default_factory=list)
    styles: List[Callable[[Dict[str, Any]], str]] = field(default_factory=list)

    def register_page(
        self,
        page_id: str,
        *,
        label_key: str,
        factory: Callable[[], Any],
        insert_after: str = "understanding",
        scrollable: bool = True,
        visible_fn: Optional[Callable[[], bool]] = None,
        hides: Sequence[str] = (),
    ) -> None:
        page_id = str(page_id or "").strip()
        if not page_id:
            raise ValueError("page_id is required")
        if any(spec.page_id == page_id for spec in self.pages):
            raise ValueError(f"page_id already registered: {page_id}")
        self.pages.append(
            PageSpec(
                page_id=page_id,
                label_key=str(label_key or page_id),
                factory=factory,
                insert_after=str(insert_after or "understanding"),
                scrollable=bool(scrollable),
                visible_fn=visible_fn,
            )
        )
        self.hide_pages(*hides)

    def hide_pages(self, *page_ids: str) -> None:
        """Hide builtin pages a plugin replaces; navigating to one lands on search."""
        for page_id in page_ids:
            name = str(page_id or "").strip()
            if name and name not in self.hidden_pages:
                self.hidden_pages.append(name)

    def register_feature(self, feature: FeatureHooks) -> None:
        if feature is None:
            raise ValueError("feature is required")
        self.features.append(feature)

    def register_package_kind(
        self,
        kind: str,
        *,
        detect_fn: Callable[[str], bool],
        import_fn: Callable[..., Dict[str, Any]],
        aggregate_imported_key: str = "",
        aggregate_updated_key: str = "",
    ) -> None:
        kind = str(kind or "").strip()
        if not kind:
            raise ValueError("kind is required")
        if kind in self.package_kinds:
            raise ValueError(f"package kind already registered: {kind}")
        if kind in {"understanding", "search", "unknown"}:
            raise ValueError(f"package kind reserved: {kind}")
        self.package_kinds[kind] = PackageKindSpec(
            kind=kind,
            detect_fn=detect_fn,
            import_fn=import_fn,
            aggregate_imported_key=str(aggregate_imported_key or f"{kind}_imported"),
            aggregate_updated_key=str(aggregate_updated_key or f"{kind}_updated"),
        )

    def register_i18n(
        self,
        texts_zh: Optional[Dict[str, Any]] = None,
        texts_en: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Overlay strings. ``get_texts`` applies these, then host ``COPY_OVERRIDES`` win."""
        self.i18n_overlays.append((dict(texts_zh or {}), dict(texts_en or {})))

    def register_settings_drill(
        self,
        label_key: str,
        tooltip_key: str,
        on_click: Callable[[Any], None],
        summary_fn: Callable[[], str],
    ) -> None:
        """A clickable row on the settings page (model card), after the built-in rows."""
        if not callable(on_click) or not callable(summary_fn):
            raise ValueError("settings drill needs on_click and summary_fn")
        self.settings_drills.append(
            SettingsDrillSpec(
                label_key=str(label_key or ""),
                tooltip_key=str(tooltip_key or ""),
                on_click=on_click,
                summary_fn=summary_fn,
            )
        )

    def register_api_route(
        self,
        method: str,
        path: str,
        work: Callable[..., Any],
        *,
        timeout_sec: float = 30.0,
        local_only: bool = True,
        cancellable: bool = False,
    ) -> None:
        """A loopback Agent API endpoint; ``work`` is blocking and runs in a thread."""
        method = str(method or "").strip().upper()
        path = str(path or "").strip()
        if method not in {"GET", "POST", "PUT", "DELETE", "PATCH"}:
            raise ValueError(f"unsupported route method: {method}")
        if not path.startswith("/api/"):
            raise ValueError(f"plugin routes live under /api/: {path}")
        if any(spec.path == path and spec.method == method for spec in self.api_routes):
            raise ValueError(f"route already registered: {method} {path}")
        self.api_routes.append(
            ApiRouteSpec(
                method=method,
                path=path,
                work=work,
                timeout_sec=float(timeout_sec),
                local_only=bool(local_only),
                cancellable=bool(cancellable),
            )
        )

    def register_export_format(
        self,
        fmt: str,
        work: Callable[..., Any],
        *,
        timeout_sec: float,
        description: str = "",
        aliases: Sequence[str] = (),
    ) -> None:
        """Serve ``format=fmt`` (and its aliases) on ``/api/v1/export/timeline`` with ``work(request, should_stop=...)``."""
        name = str(fmt or "").strip()
        names = (name,) + tuple(str(alias or "").strip() for alias in aliases)
        if not name or not all(names):
            raise ValueError("format is required")
        for alias in names:
            if alias in {"jianying", "fcpxml", "fcp7_xml"} or self.export_format(alias) is not None:
                raise ValueError(f"export format already served: {alias}")
        self.export_formats[name] = ExportFormatSpec(
            format=name,
            work=work,
            timeout_sec=float(timeout_sec),
            description=str(description or ""),
            aliases=tuple(names[1:]),
        )

    def export_format(self, name: str) -> Optional[ExportFormatSpec]:
        """The plugin export format a request asked for, by name or alias."""
        wanted = str(name or "").strip()
        for spec in self.export_formats.values():
            if wanted == spec.format or wanted in spec.aliases:
                return spec
        return None

    def register_mcp_tool(self, spec: Dict[str, Any], handler: Callable[..., Any]) -> None:
        name = str((spec or {}).get("name") or "").strip()
        if not name:
            raise ValueError("mcp tool spec needs a name")
        if name in self.mcp_tools:
            raise ValueError(f"mcp tool already registered: {name}")
        self.mcp_tools[name] = McpToolSpec(spec=dict(spec), handler=handler)

    def register_mcp_instructions(self, text: str) -> None:
        """Appended to the MCP server instructions and the quickstart prompt."""
        if text:
            self.mcp_instructions.append(str(text))

    def register_health_provider(self, provider: Callable[[], Dict[str, Any]]) -> None:
        """``provider()`` returns ``{"capabilities": {...}, "limits": {...}}`` for ``/health``."""
        if not callable(provider):
            raise ValueError("health provider must be callable")
        self.health_providers.append(provider)

    def register_style(self, style_fn: Callable[[Dict[str, Any]], str]) -> None:
        """``style_fn(colors)`` returns QSS added after the built-in rules.

        It may use the stylesheet's ``__TOKENS__`` (theme colors, spacing, radius,
        font sizes); they are replaced with the active theme's values.
        """
        if not callable(style_fn):
            raise ValueError("style must be callable")
        self.styles.append(style_fn)

    def plugin_health(self) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Merge every health provider: ``(capabilities, limits)``. Built-in keys win."""
        from src.app.logging_utils import note_swallowed

        capabilities: Dict[str, Any] = {}
        limits: Dict[str, Any] = {}
        for provider in self.health_providers:
            try:
                extra = dict(provider() or {})
            except Exception as exc:
                note_swallowed(exc, "src/app/plugins.py:health")
                continue
            capabilities.update(extra.get("capabilities") or {})
            limits.update(extra.get("limits") or {})
        return capabilities, limits


_REGISTRY = PluginRegistry()

# Sibling plugin checkouts: any ``videoseek-plugin-*/videoseek_plugin_*`` beside the
# app repo is found. The clone plugin's older fixed names stay for installs that
# predate the scan.
_SIBLING_PLUGIN_PREFIX = "videoseek-plugin-"
_PLUGIN_PACKAGE_PREFIX = "videoseek_plugin_"
_SIBLING_PLUGIN_ROOTS = (
    "videoseek-plugin-clone",
    "VideoSeek-plugin-clone",
)
_DEFAULT_PRIVATE_PLUGIN = "videoseek_plugin_clone"


def get_registry() -> PluginRegistry:
    return _REGISTRY


def reset_registry_for_tests() -> PluginRegistry:
    """Clear registry state (unit tests only)."""
    global _REGISTRY
    _REGISTRY = PluginRegistry()
    return _REGISTRY


def resolve_nav_page_order(
    builtin_order: Sequence[str] = ("search", "library", "understanding", "settings"),
    registry: Optional[PluginRegistry] = None,
) -> tuple[str, ...]:
    """Insert registered plugin pages after their ``insert_after`` anchors."""
    order = [str(name) for name in builtin_order]
    reg = registry if registry is not None else get_registry()
    for spec in reg.pages:
        if spec.page_id in order:
            continue
        anchor = spec.insert_after
        if anchor in order:
            idx = order.index(anchor) + 1
        elif "settings" in order:
            idx = order.index("settings")
        else:
            idx = len(order)
        order.insert(idx, spec.page_id)
    return tuple(order)


def _app_repo_root() -> str:
    # Packaged builds must use the exe directory, not a compiled module path.
    from src.infra.paths import get_app_install_dir

    return get_app_install_dir()


def _profile_plugins_path() -> str:
    local = str(os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        candidate = os.path.join(local, "VideoSeek", "profile", "plugins.json")
        if os.path.isfile(candidate):
            return candidate
    candidate = os.path.join(_app_repo_root(), "profile", "plugins.json")
    return candidate if os.path.isfile(candidate) else ""


def _sibling_plugin_packages() -> List[Tuple[str, str]]:
    """``(checkout root, package module)`` for every plugin repo beside the app."""
    found: List[Tuple[str, str]] = []
    parent = os.path.dirname(_app_repo_root())
    try:
        entries = sorted(os.listdir(parent))
    except OSError:
        return found
    for entry in entries:
        name = entry.lower()
        if not (name.startswith(_SIBLING_PLUGIN_PREFIX) or name.startswith(_PLUGIN_PACKAGE_PREFIX)):
            continue
        root = os.path.join(parent, entry)
        if not os.path.isdir(root):
            continue
        try:
            inner = sorted(os.listdir(root))
        except OSError:
            continue
        for item in inner:
            if item.startswith(_PLUGIN_PACKAGE_PREFIX) and os.path.isfile(os.path.join(root, item, "__init__.py")):
                found.append((root, item))
    return found


def ensure_plugin_search_paths() -> List[str]:
    """Put sibling plugin checkouts / explicit paths on ``sys.path``.

    Returns paths that were newly inserted.
    """
    added: List[str] = []
    seen: set[str] = {os.path.normcase(os.path.abspath(p)) for p in sys.path if p}

    def _add_path(raw: str) -> None:
        path = os.path.abspath(os.path.expanduser(str(raw or "").strip()))
        if not path or not os.path.isdir(path):
            return
        key = os.path.normcase(path)
        if key in seen:
            return
        sys.path.insert(0, path)
        seen.add(key)
        added.append(path)

    for part in str(os.environ.get("VIDEOSEEK_PLUGIN_PATHS", "") or "").replace(";", ",").split(","):
        _add_path(part)

    for root, _module in _sibling_plugin_packages():
        _add_path(root)

    for sibling in _SIBLING_PLUGIN_ROOTS:
        root = os.path.join(os.path.dirname(_app_repo_root()), sibling)
        if os.path.isdir(os.path.join(root, "videoseek_plugin_clone")):
            _add_path(root)

    # Optional in-tree plugin checkout (e.g. plugins/clone next to the app).
    legacy = os.path.join(_app_repo_root(), "plugins", "clone")
    if os.path.isdir(os.path.join(legacy, "videoseek_plugin_clone")):
        _add_path(legacy)

    return added


def _module_importable(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def discover_plugin_module_names() -> List[str]:
    """Resolve plugin module names from env, profile, sibling checkouts, and installs."""
    ensure_plugin_search_paths()
    names: List[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        for part in str(raw or "").replace(";", ",").split(","):
            name = part.strip()
            if not name or name in seen:
                continue
            seen.add(name)
            names.append(name)

    _add(os.environ.get("VIDEOSEEK_PLUGINS", ""))

    path = _profile_plugins_path()
    if path:
        try:
            with open(path, encoding="utf-8") as handle:
                payload = json.load(handle)
            if isinstance(payload, dict):
                items = payload.get("plugins") or payload.get("modules") or []
            elif isinstance(payload, list):
                items = payload
            else:
                items = []
            if isinstance(items, str):
                _add(items)
            else:
                for item in items:
                    _add(str(item))
        except (OSError, json.JSONDecodeError, TypeError):
            pass

    for _root, module in _sibling_plugin_packages():
        _add(module)

    # Private clone plugin: load only when installed or checked out beside the app.
    if _DEFAULT_PRIVATE_PLUGIN not in seen and _module_importable(_DEFAULT_PRIVATE_PLUGIN):
        _add(_DEFAULT_PRIVATE_PLUGIN)

    return names


def run_pre_app_hooks(module_names: Optional[Sequence[str]] = None) -> PluginRegistry:
    """Import plugins and call each module's optional ``pre_app(registry)``.

    Runs before ``QApplication`` exists (a plugin that ships a QtWebEngine view
    registers its URL scheme here). ``load_plugins`` later calls ``register`` on
    the same, already imported modules.
    """
    ensure_plugin_search_paths()
    registry = get_registry()
    names = list(module_names) if module_names is not None else discover_plugin_module_names()
    for name in names:
        module_name = str(name or "").strip()
        if not module_name or module_name in registry.pre_app_done:
            continue
        module = importlib.import_module(module_name)
        pre_app = getattr(module, "pre_app", None)
        if callable(pre_app):
            pre_app(registry)
        registry.pre_app_done.append(module_name)
    return registry


def load_plugins(module_names: Optional[Sequence[str]] = None) -> PluginRegistry:
    """Import plugin modules and call ``register(registry)`` on each.

    ``module_names`` overrides discovery. Duplicate loads of the same module
    name in one process are skipped.
    """
    ensure_plugin_search_paths()
    registry = get_registry()
    names = list(module_names) if module_names is not None else discover_plugin_module_names()
    for name in names:
        module_name = str(name or "").strip()
        if not module_name or module_name in registry.loaded_modules:
            continue
        module = importlib.import_module(module_name)
        register = getattr(module, "register", None)
        if not callable(register):
            raise RuntimeError(f"Plugin {module_name!r} has no register(registry) function")
        register(registry)
        registry.loaded_modules.append(module_name)
    return registry
