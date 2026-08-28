"""Tests for the Oseries VCD database client."""

import os
from unittest.mock import MagicMock, patch

import pytest

from oseries.vcd.db_client import VcdDatabaseClient


# ---------------------------------------------------------------------------
# Construction / validation
# ---------------------------------------------------------------------------


def test_constructor_raises_when_server_missing():
    with pytest.raises(ValueError, match="server hostname is required"):
        VcdDatabaseClient(database="mydb")


def test_constructor_raises_when_database_missing():
    with pytest.raises(ValueError, match="database name is required"):
        VcdDatabaseClient(server="myserver.database.windows.net")


def test_constructor_reads_from_environment(monkeypatch):
    monkeypatch.setenv("OSERIES_DB_SERVER", "env-server.database.windows.net")
    monkeypatch.setenv("OSERIES_DB_NAME", "env-db")
    monkeypatch.setenv("OSERIES_DB_USER", "env-user")
    monkeypatch.setenv("OSERIES_DB_PASSWORD", "env-pass")

    client = VcdDatabaseClient()
    assert client._server == "env-server.database.windows.net"
    assert client._database == "env-db"
    assert client._username == "env-user"


def test_constructor_params_override_environment(monkeypatch):
    monkeypatch.setenv("OSERIES_DB_SERVER", "env-server.database.windows.net")
    monkeypatch.setenv("OSERIES_DB_NAME", "env-db")

    client = VcdDatabaseClient(server="explicit-server", database="explicit-db")
    assert client._server == "explicit-server"
    assert client._database == "explicit-db"


# ---------------------------------------------------------------------------
# connect / close
# ---------------------------------------------------------------------------


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_connect_creates_connection(mock_pyodbc_connect):
    mock_conn = MagicMock()
    mock_pyodbc_connect.return_value = mock_conn

    client = VcdDatabaseClient(server="srv", database="db")
    client.connect()

    mock_pyodbc_connect.assert_called_once()
    assert client._connection is mock_conn


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_connect_is_idempotent(mock_pyodbc_connect):
    mock_conn = MagicMock()
    mock_pyodbc_connect.return_value = mock_conn

    client = VcdDatabaseClient(server="srv", database="db")
    client.connect()
    client.connect()  # second call should be a no-op

    mock_pyodbc_connect.assert_called_once()


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_close_releases_connection(mock_pyodbc_connect):
    mock_conn = MagicMock()
    mock_pyodbc_connect.return_value = mock_conn

    client = VcdDatabaseClient(server="srv", database="db")
    client.connect()
    client.close()

    mock_conn.close.assert_called_once()
    assert client._connection is None


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_close_is_safe_when_not_connected(mock_pyodbc_connect):
    client = VcdDatabaseClient(server="srv", database="db")
    client.close()  # should not raise
    mock_pyodbc_connect.assert_not_called()


# ---------------------------------------------------------------------------
# Context manager
# ---------------------------------------------------------------------------


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_context_manager_connects_and_closes(mock_pyodbc_connect):
    mock_conn = MagicMock()
    mock_pyodbc_connect.return_value = mock_conn

    with VcdDatabaseClient(server="srv", database="db") as client:
        assert client._connection is mock_conn

    mock_conn.close.assert_called_once()
    assert client._connection is None


# ---------------------------------------------------------------------------
# execute_query
# ---------------------------------------------------------------------------


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_execute_query_returns_list_of_dicts(mock_pyodbc_connect):
    mock_cursor = MagicMock()
    mock_cursor.description = [("id",), ("name",)]
    mock_cursor.fetchall.return_value = [(1, "alpha"), (2, "beta")]

    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_pyodbc_connect.return_value = mock_conn

    client = VcdDatabaseClient(server="srv", database="db")
    client.connect()
    rows = client.execute_query("SELECT id, name FROM dbo.Test")

    assert rows == [{"id": 1, "name": "alpha"}, {"id": 2, "name": "beta"}]
    mock_cursor.execute.assert_called_once_with("SELECT id, name FROM dbo.Test", ())
    mock_cursor.close.assert_called_once()


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_execute_query_with_params(mock_pyodbc_connect):
    mock_cursor = MagicMock()
    mock_cursor.description = [("id",)]
    mock_cursor.fetchall.return_value = [(42,)]

    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_pyodbc_connect.return_value = mock_conn

    client = VcdDatabaseClient(server="srv", database="db")
    client.connect()
    rows = client.execute_query("SELECT id FROM dbo.Test WHERE name = ?", ("alpha",))

    mock_cursor.execute.assert_called_once_with(
        "SELECT id FROM dbo.Test WHERE name = ?", ("alpha",)
    )
    assert rows == [{"id": 42}]


def test_execute_query_raises_when_not_connected():
    client = VcdDatabaseClient(server="srv", database="db")
    with pytest.raises(RuntimeError, match="not connected"):
        client.execute_query("SELECT 1")


# ---------------------------------------------------------------------------
# execute_non_query
# ---------------------------------------------------------------------------


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_execute_non_query_returns_row_count(mock_pyodbc_connect):
    mock_cursor = MagicMock()
    mock_cursor.rowcount = 3

    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_pyodbc_connect.return_value = mock_conn

    client = VcdDatabaseClient(server="srv", database="db")
    client.connect()
    count = client.execute_non_query(
        "UPDATE dbo.Test SET name = ? WHERE id = ?", ("new_name", 1)
    )

    assert count == 3
    mock_conn.commit.assert_called_once()
    mock_cursor.close.assert_called_once()


def test_execute_non_query_raises_when_not_connected():
    client = VcdDatabaseClient(server="srv", database="db")
    with pytest.raises(RuntimeError, match="not connected"):
        client.execute_non_query("DELETE FROM dbo.Test WHERE id = ?", (1,))


@patch("oseries.vcd.db_client.pyodbc.connect")
def test_execute_non_query_rolls_back_on_error(mock_pyodbc_connect):
    mock_cursor = MagicMock()
    mock_cursor.execute.side_effect = Exception("DB error")

    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_pyodbc_connect.return_value = mock_conn

    client = VcdDatabaseClient(server="srv", database="db")
    client.connect()
    with pytest.raises(Exception, match="DB error"):
        client.execute_non_query("DELETE FROM dbo.Test WHERE id = ?", (1,))

    mock_conn.rollback.assert_called_once()
    mock_conn.commit.assert_not_called()
    mock_cursor.close.assert_called_once()
