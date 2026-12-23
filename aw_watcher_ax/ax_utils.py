"""Low-level macOS Accessibility API helpers.

Pyobjc is imported lazily inside each function so this module can be imported
on non-macOS platforms without raising (keeps strategies.py unit-testable
anywhere). Any call to an API function without pyobjc installed raises
RuntimeError.
"""

from collections.abc import Iterator
from contextlib import AbstractContextManager, nullcontext
from typing import Any

_MACOS_ONLY = "aw-watcher-ax is macOS-only (pyobjc not available)"


def autorelease_pool() -> AbstractContextManager[Any]:
    """Return a context manager that frees Cocoa objects autoreleased inside it.

    An app with a Cocoa event loop gets a fresh pool per event; a plain Python
    loop gets none, so everything pyobjc and the AX API autorelease stays in
    memory until the process exits. Any code that runs repeatedly for the life
    of the daemon and touches this module must run inside a pool. Without
    pyobjc there is nothing to free, so the pool is a no-op.
    """
    try:
        import objc  # type: ignore[import-not-found]
    except ImportError:
        return nullcontext()
    return objc.autorelease_pool()


def check_accessibility_permission(*, prompt: bool) -> bool:
    """Return True if this process has Accessibility permission.

    If `prompt` is True and permission is missing, macOS shows the system
    prompt asking the user to add this binary under
    System Settings → Privacy & Security → Accessibility. The result updates
    without a restart once the user grants permission.
    """
    try:
        from ApplicationServices import (  # type: ignore[import-not-found]
            AXIsProcessTrustedWithOptions,
            kAXTrustedCheckOptionPrompt,
        )
    except ImportError as e:
        raise RuntimeError(_MACOS_ONLY) from e
    with autorelease_pool():
        return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: prompt}))


def get_focused_app() -> tuple[int, str] | None:
    """Return (pid, bundle_id) of the frontmost app, or None if unavailable.

    NSWorkspace maintains its `frontmostApplication` value by listening to
    distributed notifications from the window server, and those notifications
    are only delivered when the current thread's runloop runs. In a long-lived
    daemon that never spins a runloop, the value latches to whatever was
    frontmost at process start — every subsequent call returns the same
    stale app regardless of actual focus changes. Pumping the runloop for a
    handful of milliseconds before each query drains any pending notifications
    so the query returns a fresh value.
    """
    try:
        from AppKit import NSWorkspace  # type: ignore[import-not-found]
        from Foundation import NSDate, NSRunLoop  # type: ignore[import-not-found]
    except ImportError as e:
        raise RuntimeError(_MACOS_ONLY) from e
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.02))
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return None
    bundle_id = app.bundleIdentifier()
    if bundle_id is None:
        return None
    return (int(app.processIdentifier()), str(bundle_id))


def create_app_element(pid: int) -> Any:
    try:
        from ApplicationServices import (  # type: ignore[import-not-found]
            AXUIElementCreateApplication,
        )
    except ImportError as e:
        raise RuntimeError(_MACOS_ONLY) from e
    return AXUIElementCreateApplication(pid)


def ax_get(elem: Any, attr: str) -> Any:
    """Read an AX attribute from `elem`. Returns None on any error.

    Goes through the multiple-attribute call on purpose: PyObjC (checked on
    12.1 and 13.1) never releases a string returned by the obvious
    AXUIElementCopyAttributeValue, which leaks every title the walk reads.
    """
    try:
        from ApplicationServices import (  # type: ignore[import-not-found]
            AXUIElementCopyMultipleAttributeValues,
            AXValueGetType,
            AXValueRef,
            kAXValueAXErrorType,
        )
    except ImportError as e:
        raise RuntimeError(_MACOS_ONLY) from e
    err, values = AXUIElementCopyMultipleAttributeValues(elem, [attr], 0, None)
    if err != 0:
        return None
    value = values[0]
    # A failure of one attribute comes back in its slot, as a boxed AXError.
    if isinstance(value, AXValueRef) and AXValueGetType(value) == kAXValueAXErrorType:
        return None
    return value


def ax_set(elem: Any, attr: str, value: Any) -> int:
    """Set an AX attribute on `elem`, returning the raw AXError code.

    This is used to flip `AXManualAccessibility=True` on Electron/Chromium
    apps so they build their accessibility tree on demand. Native macOS apps
    reject the attribute (non-zero error) and callers ignore the return
    value - the call is effectively a no-op on non-Chromium apps.
    """
    try:
        from ApplicationServices import (  # type: ignore[import-not-found]
            AXUIElementSetAttributeValue,
        )
    except ImportError as e:
        raise RuntimeError(_MACOS_ONLY) from e
    return AXUIElementSetAttributeValue(elem, attr, value)


def ax_walk(elem: Any, *, role: str | None = None, max_depth: int = 10) -> Iterator[Any]:
    """Depth-first walk over an AX element tree, yielding matching elements.

    If `role` is given, only elements whose AXRole equals `role` are yielded,
    but the walk still descends into non-matching elements to find nested
    matches.
    """

    def _walk(el: Any, depth: int) -> Iterator[Any]:
        if depth > max_depth:
            return
        if role is None or ax_get(el, "AXRole") == role:
            yield el
        children = ax_get(el, "AXChildren") or []
        for child in children:
            yield from _walk(child, depth + 1)

    yield from _walk(elem, 0)
