from time import sleep
from typing import Any, Optional, Sequence

import psycopg2.extras

from framework.database.connection.database_connection_manager import DatabaseConnectionManager
from framework.logging.automation_logger import get_logger


class DatabaseOperationManager:
    """This class allows you to perform database operations."""

    def __init__(self, database_name: str = None):
        """Initializes the operation manager for a specific database.

        Args:
            database_name (str): The name of the database entry in the config. When ``None``, the default database is used.
        """
        self.database_connection_manager = DatabaseConnectionManager(database_name)

    def execute_query(self, query: str, cursor_factory: Optional[type] = None, expect_results: bool = True, params: Optional[Sequence[Any]] = None) -> Optional[list]:
        """Open a connection to the database and execute a query.

        Args:
            query (str): The query to execute, with %s placeholders when params is given.
            cursor_factory (Optional[type]): Cursor class, for example RealDictCursor to select columns by name.
            expect_results (bool): False when the query returns nothing, for example an UPDATE.
            params (Optional[Sequence[Any]]): Values for the %s placeholders. They are passed to the
                driver and never formatted into the SQL, so quotes in a value are stored as is.
                None runs the query as it is.

        Returns:
            Optional[list]: The rows of the query, or None when expect_results is False or the query failed.
        """
        # Loop until we get something or the error is not a DNS error
        while True:
            try:
                with self.database_connection_manager.open_conn_and_get_cur(cursor_factory=cursor_factory) as cursor:
                    cursor.execute(query, params)
                    if expect_results:
                        rows = cursor.fetchall()
                        return rows
                    else:
                        return None
            except Exception as e:
                get_logger().log_error(f"Failed to execute query: {query}")
                get_logger().log_error(e)
                if not str(e).__contains__("Name or service not known"):
                    # if not an operational error we just log and move on
                    return None
                else:
                    get_logger().log_error("DNS error: sleeping for 60 secs and will try again")
                    sleep(60)

    def execute_values(self, query: str, data: list, template: str = None, fetch: bool = False) -> Optional[list]:
        """Executes a batch statement using psycopg2 execute_values on one connection.

        All rows are sent in a single statement, so a RETURNING clause returns one
        result row per input row.

        Args:
            query (str): The query with a single VALUES placeholder (%s).
            data (list): The rows to send, one tuple per row.
            template (str): Optional per-row template, for example "(%s, %s::jsonb)".
            fetch (bool): Whether to return the rows produced by the statement.

        Returns:
            Optional[list]: The returned rows when fetch is True; None when fetch is
            False or the statement failed.
        """
        try:
            with self.database_connection_manager.open_conn_and_get_cur() as cursor:
                rows = psycopg2.extras.execute_values(cursor, query, data, template=template, page_size=max(len(data), 1), fetch=fetch)
                return rows if fetch else None
        except Exception as e:
            get_logger().log_error(f"Failed to execute query: {query}")
            get_logger().log_error(e)
            return None
