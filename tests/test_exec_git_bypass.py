"""Unit tests for git option flag security fixes in S17Code exec runner."""

import pytest
from s17code.coding.exec import _check, CommandError


def test_exec_git_legitimate_commands_allowed():
    """Verify clean git subcommands pass validation."""
    _check(["git", "status"])
    _check(["git", "diff"])
    _check(["git", "log", "-n", "5"])
    _check(["git", "add", "README.md"])


def test_exec_git_dangerous_flag_bypasses_refused():
    """Verify git option flag overrides that can execute programs are refused."""
    # --exec-path option flag injection
    with pytest.raises(CommandError, match="refused"):
        _check(["git", "--exec-path=/tmp", "status"])

    # -C workspace directory escape flag
    with pytest.raises(CommandError, match="refused"):
        _check(["git", "-C", "/tmp", "status"])

    # --config override
    with pytest.raises(CommandError, match="refused"):
        _check(["git", "--config", "core.pager=id", "status"])

    # capitalized -C flag
    with pytest.raises(CommandError, match="refused"):
        _check(["git", "-C/tmp", "status"])

    # upload-pack / receive-pack attack
    with pytest.raises(CommandError, match="refused"):
        _check(["git", "--upload-pack=/bin/sh", "fetch"])
