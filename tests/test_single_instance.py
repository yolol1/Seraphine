"""单实例锁与窗口激活通道的跨进程回归测试."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid

from app.common.single_instance import InstanceLock


def _wait_for_file(path, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.02)
    return False


def test_second_process_cannot_acquire_instance_lock():
    app_name = f"Seraphine.Test.{uuid.uuid4().hex}"
    lock = InstanceLock(app_name)
    assert lock.acquire() is True

    code = (
        "from app.common.single_instance import InstanceLock; "
        f"lock = InstanceLock({app_name!r}); "
        "print(int(lock.acquire())); lock.close()"
    )
    try:
        output = subprocess.check_output(
            [sys.executable, "-c", code],
            cwd=os.getcwd(),
            text=True,
            timeout=10,
        )
    finally:
        lock.close()

    assert output.strip() == "0"


def test_second_process_activates_primary_and_exits(tmp_path):
    app_name = f"Seraphine.Test.{uuid.uuid4().hex}"
    ready_path = tmp_path / "ready"
    activated_path = tmp_path / "activated"
    primary_code = """
import pathlib
import sys
from PyQt5.QtCore import QCoreApplication, QTimer
from app.common.single_instance import SingleInstance

app = QCoreApplication([])
instance = SingleInstance(sys.argv[1])
assert instance.is_primary

def activated():
    pathlib.Path(sys.argv[3]).write_text("activated", encoding="utf-8")
    app.quit()

assert instance.start_server(activated)
pathlib.Path(sys.argv[2]).write_text("ready", encoding="utf-8")
QTimer.singleShot(5000, app.quit)
app.exec_()
"""
    secondary_code = """
import sys
from PyQt5.QtCore import QCoreApplication
from app.common.single_instance import SingleInstance

app = QCoreApplication([])
instance = SingleInstance(sys.argv[1])
if instance.is_primary:
    raise SystemExit(2)
raise SystemExit(0 if instance.notify_existing() else 1)
"""

    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    primary = subprocess.Popen(
        [sys.executable, "-c", primary_code, app_name, str(ready_path), str(activated_path)],
        cwd=os.getcwd(),
        env=env,
    )
    try:
        assert _wait_for_file(ready_path), "primary instance did not start its server"
        secondary = subprocess.run(
            [sys.executable, "-c", secondary_code, app_name],
            cwd=os.getcwd(),
            env=env,
            timeout=10,
        )
        assert secondary.returncode == 0
        assert primary.wait(timeout=5) == 0
        assert activated_path.read_text(encoding="utf-8") == "activated"
    finally:
        if primary.poll() is None:
            primary.terminate()
            primary.wait(timeout=5)
