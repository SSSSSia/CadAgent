"""A cancellable, time-bounded FreeCAD kernel process for external geometry."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

from PySide6 import QtCore as C, QtWidgets as W

from core.contract_files import InputError
from core.contract_runner import CheckJob
from ui.strings import t


def _python(home):
    exe = "python.exe" if os.name == "nt" else "python3"
    choices = [Path(home)/"bin"/exe, Path(sys.prefix)/"bin"/exe, Path(sys.prefix)/exe]
    if Path(sys.executable).stem.lower().startswith("python"):
        choices.insert(0, Path(sys.executable))
    for path in choices:
        if path.is_absolute() and path.is_file():
            return path
    raise InputError("kernel_unavailable")


def _invoke(parent, directory, python, script, job, *, timeout=30000):
    # No shell, no external file names in arguments, no inherited model settings.
    process = C.QProcess()
    env = C.QProcessEnvironment()
    for key in ("SystemRoot", "WINDIR", "SystemDrive", "PATH", "LANG", "LC_CTYPE",
                "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        if value := os.environ.get(key):
            env.insert(key, value)
    for key in ("HOME", "USERPROFILE", "TMPDIR", "TMP", "TEMP", "APPDATA", "LOCALAPPDATA"):
        env.insert(key, str(directory))
    process.setProcessEnvironment(env)
    process.setWorkingDirectory(str(directory))
    process.setStandardErrorFile(C.QProcess.nullDevice())
    reply = Path(directory)/"reply.json"
    process.setStandardOutputFile(str(reply))
    wait = C.QEventLoop()
    timer = C.QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(wait.quit)
    progress = W.QProgressDialog(t("contract_running"), t("contract_cancel"), 0, 0, parent)
    progress.setWindowModality(C.Qt.WindowModal)
    progress.setWindowTitle(t("contract_title"))
    progress.setMinimumDuration(350)
    progress.setValue(0)
    progress.canceled.connect(wait.quit)
    process.errorOccurred.connect(wait.quit)
    process.finished.connect(wait.quit)

    def send():
        if job.stdin:
            process.write(job.stdin)
        process.closeWriteChannel()

    process.started.connect(send)
    try:
        timer.start(timeout)
        process.start(str(python), ["-I", "-B", "-X", "utf8", str(script), *job.arguments])
        if process.state() != C.QProcess.NotRunning:
            wait.exec()
        if not timer.isActive():
            raise InputError("timeout")
        if progress.wasCanceled():
            raise InputError("cancelled")
        if (process.state() != C.QProcess.NotRunning or process.exitStatus() != C.QProcess.NormalExit
                or not reply.is_file() or not 0 < reply.stat().st_size <= 2 * 1024 * 1024):
            raise InputError("invalid_reply")
        return reply.read_bytes(), process.exitCode()
    finally:
        timer.stop()
        if process.state() != C.QProcess.NotRunning:
            process.kill()
            process.waitForFinished(2000)
        progress.reset()
        progress.deleteLater()


def verify_external(parent, snapshot, source, before):
    import FreeCAD

    python = _python(FreeCAD.getHomePath())
    script = Path(__file__).resolve().parents[1]/"scripts"/"check_cad_contract.py"
    if not script.is_file():
        raise InputError("kernel_unavailable")
    with tempfile.TemporaryDirectory(prefix="cadagent_workbench_", ignore_cleanup_errors=True) as directory:
        job = CheckJob.prepare(directory, snapshot, source, before)
        data, code = _invoke(parent, directory, python, script, job)
        return job.checked(data, code, FreeCAD.Version()[:3])
