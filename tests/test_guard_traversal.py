"""Unit tests for path traversal guard security fixes in S17Code."""

import pytest
from s17code.coding.guard import guard_path, is_protected, GuardError


def test_guard_path_normal_protected_files():
    """Verify standard protected paths are refused."""
    assert is_protected("tests/test_calc.py") == "tests/**"
    assert is_protected("conftest.py") == "conftest.py"
    assert is_protected(".github/workflows/ci.yml") == ".github/**"


def test_guard_path_traversal_attempts_refused():
    """Verify relative path traversal attempts to protected files are caught and refused."""
    # Attempting to target conftest.py via parent navigation from a subfolder
    assert is_protected("s17code/../conftest.py") is not None
    with pytest.raises(GuardError):
        guard_path("s17code/../conftest.py")

    # Attempting to target protected test file via path traversal
    assert is_protected("s17code/../tests/test_calc.py") is not None
    with pytest.raises(GuardError):
        guard_path("s17code/../tests/test_calc.py")

    # Attempting to target github workflow via path traversal
    assert is_protected("docs/../.github/workflows/ci.yml") is not None
    with pytest.raises(GuardError):
        guard_path("docs/../.github/workflows/ci.yml")


def test_guard_path_escaping_workspace_root():
    """Verify parent traversal escaping the root is flagged."""
    assert is_protected("../../etc/passwd") == "path_traversal"
    with pytest.raises(GuardError):
        guard_path("../../etc/passwd")


def test_guard_path_legitimate_files_allowed():
    """Verify non-protected files are permitted."""
    assert is_protected("s17code/main.py") is None
    assert is_protected("README.md") is None
    assert is_protected("ui/index.html") is None
