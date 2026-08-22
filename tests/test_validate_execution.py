"""Unit tests for validator unexecuted pass enforcement in S17Code validate module."""

import pytest
from s17code.coding.validate import summarise


def test_validator_summarise_executed_pass():
    """Verify validator that ran commands and found no blockers passes."""
    res = summarise({"passed": True, "executed": True, "findings": [], "summary": "Tested landing page online and offline."})
    assert res["passed"] is True
    assert res["blockers"] == 0


def test_validator_summarise_unexecuted_run_rejected():
    """Verify validator that ran 0 commands is refused pass status even if passed=True."""
    res = summarise({"passed": True, "executed": False, "commands_run": 0, "findings": [], "summary": "Did not run any commands."})
    assert res["passed"] is False
