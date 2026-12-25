"""Node drives the actual overlay listeners against a temporary Qt library."""

import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from iris.domain.library import Library
from iris.services import AssetService, FolderService, MetadataService
from iris.ui.main_window import MainWindow
from test_folder_drop_desktop import library, open_library, wait_for, window


@pytest.mark.skipif(not shutil.which("node"), reason="Requires Node.js for the extension logic")
@pytest.mark.parametrize("gesture", ["native", "pointer"])
def test_cancel_then_drop_to_one_of_two_identically_named_folders(
    window: MainWindow, library: Library, gesture: str,
) -> None:
    service = FolderService(library)
    first = service.create("甲")
    second = service.create("乙")
    service.create("同名", first.id)
    target = service.create("同名", second.id)
    window.chrome_drop.port = 0
    open_library(window, library)
    wait_for(lambda: bool(window.chrome_drop.code))
    port = int(window.chrome_drop.code.split(".")[0])
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(
            subprocess.run, [shutil.which("node"), "tests/chrome/desktop-fixture.mjs"],
            cwd=Path(__file__).resolve().parents[2], input=json.dumps({"port": port, "gesture": gesture}).encode(),
            capture_output=True, timeout=20,
        )
        wait_for(lambda: window.chrome_drop.prompt is not None or job.done())
        if window.chrome_drop.prompt:
            window.chrome_drop.prompt.allow.click()
        wait_for(job.done)
        result = job.result()
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert result.stdout == b"ok"
    wait_for(lambda: not window._busy and window.model.rowCount() == 1)
    assert AssetService(library).list_assets().total == 1
    assert window.model.folder_id == target.id
    assert window.model.asset(0).image.name == "@example_art 涟漪画师.png"
    uid = window.model.asset(0).id
    assert service.memberships(uid) == (target.id,)
    metadata = MetadataService(library).summary(uid)
    assert metadata.source_url == "https://x.com/example_art/status/87"
    assert metadata.note.splitlines()[:2] == ["画师主页  https://x.com/example_art", "图注  涟漪"]
