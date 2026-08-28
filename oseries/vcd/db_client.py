"""Azure database client for the Oseries VCD component.

This module provides a client class for connecting to and querying an
Azure SQL database from within the Oseries vCloud Director (VCD) component.
"""

import logging
import os
from typing import Any

import pyodbc

logger = logging.getLogger(__name__)

_DEFAULT_DRIVER = "{ODBC Driver 18 for SQL Server}"
_DEFAULT_TIMEOUT = 30


class VcdDatabaseClient:
    """Client for querying an Azure SQL database from the Oseries VCD component.

    Connection parameters are resolved in the following priority order:
    1. Values passed directly to the constructor.
    2. Environment variables (``OSERIES_DB_SERVER``, ``OSERIES_DB_NAME``,
       ``OSERIES_DB_USER``, ``OSERIES_DB_PASSWORD``).

    Example usage::

        client = VcdDatabaseClient(
            server="my-server.database.windows.net",
            database="oseries",
            username="dbuser",
            ******,
        )
        with client:
            rows = client.execute_query("SELECT TOP 10 * FROM dbo.Timeseries")
            for row in rows:
                print(row)
    """

    def __init__(
        self,
        server: str | None = None,
        database: str | None = None,
        username: str | None = None,
        password: str | None = None,
        driver: str = _DEFAULT_DRIVER,
        timeout: int = _DEFAULT_TIMEOUT,
        encrypt: bool = True,
        trust_server_certificate: bool = False,
    ) -> None:
        self._server = server or os.environ.get("OSERIES_DB_SERVER")
        self._database = database or os.environ.get("OSERIES_DB_NAME")
        self._username = username or os.environ.get("OSERIES_DB_USER")
        self._password = password or os.environ.get("OSERIES_DB_PASSWORD")
        self._driver = driver
        self._timeout = timeout
        self._encrypt = encrypt
        self._trust_server_certificate = trust_server_certificate
        self._connection: pyodbc.Connection | None = None

        if not self._server:
            raise ValueError(
                "Azure SQL server hostname is required. "
                "Pass 'server' or set the OSERIES_DB_SERVER environment variable."
            )
        if not self._database:
            raise ValueError(
                "Azure SQL database name is required. "
                "Pass 'database' or set the OSERIES_DB_NAME environment variable."
            )

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """Open a connection to the Azure SQL database."""
        if self._connection is not None:
            logger.debug("Connection already open – skipping reconnect.")
            return

        connection_string = (
            f"DRIVER={self._driver};"
            f"SERVER={self._server};"
            f"DATABASE={self._database};"
            f"Encrypt={'yes' if self._encrypt else 'no'};"
            f"TrustServerCertificate={'yes' if self._trust_server_certificate else 'no'};"
            f"Connection Timeout={self._timeout};"
        )
        if self._username:
            connection_string += f"UID={self._username};"
        if self._password:
            connection_string += f"******;"

        logger.info(
            "Connecting to Azure SQL: server=%s database=%s",
            self._server,
            self._database,
        )
        self._connection = pyodbc.connect(connection_string)
        logger.info("Connection established.")

    def close(self) -> None:
        """Close the database connection if it is open."""
        if self._connection is not None:
            self._connection.close()
            self._connection = None
            logger.info("Connection closed.")

    def __enter__(self) -> "VcdDatabaseClient":
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Query execution
    # ------------------------------------------------------------------

    def execute_query(self, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """Execute a SQL query and return the results as a list of dicts.

        Args:
            query: Parameterised SQL query string (use ``?`` as placeholder).
            params: Tuple of parameter values for the query placeholders.

        Returns:
            A list of row dictionaries keyed by column name.

        Raises:
            RuntimeError: If the client is not connected.
            pyodbc.Error: On database or query errors.
        """
        if self._connection is None:
            raise RuntimeError(
                "Database client is not connected. Call connect() or use the context manager."
            )

        logger.debug("Executing query: %s | params: %s", query, params)
        cursor = self._connection.cursor()
        try:
            cursor.execute(query, params)
            columns = [column[0] for column in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
        finally:
            cursor.close()

    def execute_non_query(self, statement: str, params: tuple[Any, ...] = ()) -> int:
        """Execute a non-SELECT statement (INSERT / UPDATE / DELETE).

        Args:
            statement: SQL statement with optional ``?`` placeholders.
            params: Tuple of parameter values.

        Returns:
            The number of rows affected.

        Raises:
            RuntimeError: If the client is not connected.
            pyodbc.Error: On database errors.
        """
        if self._connection is None:
            raise RuntimeError(
                "Database client is not connected. Call connect() or use the context manager."
            )

        logger.debug("Executing statement: %s | params: %s", statement, params)
        cursor = self._connection.cursor()
        try:
            cursor.execute(statement, params)
            self._connection.commit()
            return cursor.rowcount
        except Exception:
            self._connection.rollback()
            raise
        finally:
            cursor.close()
