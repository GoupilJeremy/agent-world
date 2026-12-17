"""Tests for the CompressionService (Épic 8 - US-059)."""

import gzip
import zipfile

import pytest

from backend.services.compression_service import (
    CompressionService,
    UnsupportedCompressionFormatError,
)


@pytest.fixture
def service():
    return CompressionService()


@pytest.fixture
def sample_file(tmp_path):
    path = tmp_path / "sample.txt"
    path.write_text("Hello Agent World! " * 100)
    return path


class TestCompressionService:
    def test_validate_level(self, service):
        assert service._validate_compression_level(6) == 6

    def test_invalid_format_rejected(self):
        with pytest.raises(UnsupportedCompressionFormatError):
            CompressionService(default_format="rar")

    def test_validate_format(self, service):
        assert service._validate_format("gzip") == "gzip"
        assert service._validate_format("gz") == "gz"
        assert service._validate_format("zip") == "zip"
        with pytest.raises(UnsupportedCompressionFormatError):
            service._validate_format("rar")

    def test_disabled_service_is_passthrough(self, tmp_path, sample_file):
        service = CompressionService(enabled=False)
        result = service.compress_file(sample_file)
        assert result == sample_file

    def test_compress_missing_file(self, service):
        with pytest.raises(FileNotFoundError):
            service.compress_file("/nonexistent/file.txt")

    def test_compress_gzip(self, service, sample_file):
        compressed = service.compress_file(sample_file, fmt="gzip")
        assert compressed.exists()
        assert compressed.suffix == ".gz"
        assert sample_file.exists()  # keep_original default True

        with gzip.open(compressed, "rt") as f:
            assert f.read() == "Hello Agent World! " * 100

    def test_compress_zip(self, service, sample_file):
        compressed = service.compress_file(sample_file, fmt="zip")
        assert compressed.exists()
        with zipfile.ZipFile(compressed) as zf:
            assert len(zf.namelist()) == 1

    def test_compress_removes_original_when_configured(self, tmp_path, sample_file):
        service = CompressionService(keep_original=False)
        compressed = service.compress_file(sample_file, fmt="gzip")
        assert compressed.exists()
        assert not sample_file.exists()

    def test_decompress_gzip(self, service, sample_file):
        compressed = service.compress_file(sample_file, fmt="gzip")
        decompressed = service.decompress_file(compressed)
        assert decompressed.read_text() == "Hello Agent World! " * 100

    def test_decompress_zip(self, service, sample_file):
        compressed = service.compress_file(sample_file, fmt="zip")
        decompressed = service.decompress_file(compressed)
        assert decompressed.is_file() or decompressed.is_dir()

    def test_compress_directory(self, service, tmp_path):
        directory = tmp_path / "folder"
        directory.mkdir()
        (directory / "a.txt").write_text("AAA")
        (directory / "b.txt").write_text("BBB")

        compressed = service.compress_directory(directory)
        assert compressed.exists()
        with zipfile.ZipFile(compressed) as zf:
            names = zf.namelist()
            assert any("a.txt" in name for name in names)
            assert any("b.txt" in name for name in names)

    def test_decompress_missing_file(self, service):
        with pytest.raises(FileNotFoundError):
            service.decompress_file("/nonexistent/file.gz")
