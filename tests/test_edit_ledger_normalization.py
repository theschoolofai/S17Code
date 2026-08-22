"""Unit tests for EditLedger path normalization in S17Code edit module."""

import pytest
from s17code.coding.edit import EditLedger, EditError


def test_edit_ledger_normalization_matching():
    """Verify reading ./calc.py permits editing calc.py."""
    ledger = EditLedger()
    ledger.record_read("./calc.py")

    # Should not raise EditError
    ledger.require_read("calc.py")
    ledger.require_read("./calc.py")
    ledger.require_read(".\\calc.py")


def test_edit_ledger_unread_file_refused():
    """Verify unread files are still strictly refused."""
    ledger = EditLedger()
    ledger.record_read("other.py")

    with pytest.raises(EditError, match="cannot edit calc.py before reading it"):
        ledger.require_read("calc.py")
