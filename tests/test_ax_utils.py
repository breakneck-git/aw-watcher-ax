"""ax_get against the real Accessibility API: macOS with permission granted only."""

import pytest

from aw_watcher_ax import ax_utils

objc = pytest.importorskip("objc")


@pytest.fixture
def finder():
    from AppKit import NSRunningApplication

    if not ax_utils.check_accessibility_permission(prompt=False):
        pytest.skip("Accessibility permission not granted")
    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.finder")
    if not apps:
        pytest.skip("Finder is not running")
    return ax_utils.create_app_element(int(apps[0].processIdentifier()))


def test_ax_get_frees_the_strings_it_returns(finder) -> None:
    # PyObjC (12.1 and 13.1) never releases a string that
    # AXUIElementCopyAttributeValue returns, pool or no pool.
    refs = []
    with objc.autorelease_pool():
        for el in ax_utils.ax_walk(ax_utils.ax_get(finder, "AXMenuBar"), max_depth=4):
            title = ax_utils.ax_get(el, "AXTitle")
            # Short strings are packed into the pointer and never allocated.
            if title and len(title) > 20:
                refs.append(objc.WeakRef(title.nsstring()))
                del title
                break

    assert refs, "no long menu title found in Finder"
    assert refs[0]() is None


def test_ax_get_reads_values_and_returns_none_on_error(finder) -> None:
    assert ax_utils.ax_get(finder, "AXRole") == "AXApplication"
    assert len(ax_utils.ax_get(finder, "AXChildren")) > 0
    assert ax_utils.ax_get(finder, "AXNoSuchAttribute") is None
    assert ax_utils.ax_get(ax_utils.create_app_element(999_999), "AXRole") is None
