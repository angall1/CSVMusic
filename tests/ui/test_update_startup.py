from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from csvmusic.core.update_check import UpdateInfo
from csvmusic.ui import library_mode, main_window, workers


@pytest.mark.parametrize("result", [None, UpdateInfo("9.0.0", "https://github.com/angall1/CSVMusic/releases/tag/v9.0.0")])
def test_worker_reports_success_even_when_no_update(monkeypatch, result):
	monkeypatch.setattr(workers, "fetch_available_update", lambda version: result)
	worker = workers.UpdateCheckWorker("1.7.11")
	received = []
	worker.sig_done.connect(lambda success, update: received.append((success, update)))
	worker.run()
	assert received == [(True, result)]


@pytest.mark.parametrize("error", [requests.Timeout("timeout"), requests.HTTPError("503"), ValueError("invalid JSON")])
def test_worker_distinguishes_failed_check(monkeypatch, error):
	def fail(version):
		raise error
	monkeypatch.setattr(workers, "fetch_available_update", fail)
	monkeypatch.setattr(workers, "log", lambda message: None)
	worker = workers.UpdateCheckWorker("1.7.11")
	received = []
	worker.sig_done.connect(lambda success, update: received.append((success, update)))
	worker.run()
	assert received == [(False, None)]


@pytest.mark.parametrize("module, window_class", [(library_mode, library_mode.LibraryModeDialog), (main_window, main_window.MainWindow)])
def test_every_launch_checks_despite_recent_timestamp(monkeypatch, module, window_class):
	monkeypatch.setattr(module, "load_settings", lambda: {"last_update_check_at": "2099-01-01T00:00:00+00:00"})
	save = Mock()
	monkeypatch.setattr(module, "save_settings", save)
	created = []
	def make_worker(*args):
		worker = Mock()
		created.append(worker)
		return worker
	monkeypatch.setattr(module, "UpdateCheckWorker", make_worker)
	for _ in range(2):
		window = SimpleNamespace(update_check_worker=None, _on_update_check_finished=Mock())
		window_class._start_update_check(window)
	assert len(created) == 2
	for worker in created:
		worker.start.assert_called_once()
	save.assert_not_called()


@pytest.mark.parametrize("module, window_class", [(library_mode, library_mode.LibraryModeDialog), (main_window, main_window.MainWindow)])
@pytest.mark.parametrize("success", [True, False])
def test_timestamp_changes_only_after_success(monkeypatch, module, window_class, success):
	save = Mock()
	monkeypatch.setattr(module, "save_settings", save)
	monkeypatch.setattr(module, "update_check_timestamp", lambda: "successful-check-time")
	window = SimpleNamespace(update_check_worker=Mock())
	window_class._on_update_check_finished(window, success, None)
	assert window.update_check_worker is None
	if success:
		save.assert_called_once_with({"last_update_check_at": "successful-check-time"})
	else:
		save.assert_not_called()

