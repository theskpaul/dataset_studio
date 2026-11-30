
from _source import read_source


def test_zip_export_uses_background_task_and_reports_completion():
    dataset = read_source("app/windows/mixins/dataset.py")
    workers = read_source("app/workers.py")
    assert "DatasetZipExportTask" in dataset
    assert "QThreadPool.globalInstance().start(task)" in dataset
    assert "class DatasetZipExportTask(QRunnable):" in workers
    assert "archive.testzip()" in workers
