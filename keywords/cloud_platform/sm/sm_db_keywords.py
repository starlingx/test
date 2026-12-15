from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.sm.object.sm_service_action_output import SMServiceActionOutput
from keywords.cloud_platform.sm.object.sm_table_rows_output import SMTableRowsOutput


class SMDbKeywords(BaseKeyword):
    """Keywords that read the SM database with sqlite3."""

    RUNTIME_DATABASE_PATH = "/var/run/sm/sm.db"
    PERSISTENT_DATABASE_DIRECTORY = "/etc/sm"

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection

    def get_persistent_database_path(self) -> str:
        """Find the persistent SM database under /etc/sm/<release>/.

        Returns:
            str: Path of the persistent SM database.

        Raises:
            KeywordException: If exactly one sm.db is not found.
        """
        output = self.ssh_connection.send_as_sudo(f"find {self.PERSISTENT_DATABASE_DIRECTORY} -maxdepth 2 -name sm.db")
        self.validate_success_return_code(self.ssh_connection)
        lines = output.splitlines() if isinstance(output, str) else output
        database_paths = [line.strip() for line in lines if line.strip().startswith("/")]
        if len(database_paths) != 1:
            raise KeywordException(f"Expected one sm.db under {self.PERSISTENT_DATABASE_DIRECTORY}, found: {database_paths}")
        return database_paths[0]

    def get_service_actions(self, service_names: list[str], database_path: str = RUNTIME_DATABASE_PATH) -> SMServiceActionOutput:
        """Read the SERVICE_ACTIONS rows of the given services.

        Args:
            service_names (list[str]): SM service names to read.
            database_path (str): SM database to read; defaults to the runtime database.

        Returns:
            SMServiceActionOutput: Parsed rows.
        """
        quoted_names = ",".join(f"'{service_name}'" for service_name in service_names)
        query = f"select SERVICE_NAME,ACTION,PLUGIN_TYPE,PLUGIN_NAME,PLUGIN_COMMAND,MAX_FAILURE_RETRIES,MAX_TIMEOUT_RETRIES,MAX_TOTAL_RETRIES,TIMEOUT_IN_SECS,INTERVAL_IN_SECS from SERVICE_ACTIONS where SERVICE_NAME in ({quoted_names}) order by SERVICE_NAME,ACTION"
        output = self.ssh_connection.send_as_sudo(f'sqlite3 -header -separator "|" {database_path} "{query}"')
        self.validate_success_return_code(self.ssh_connection)
        return SMServiceActionOutput(output)

    def get_provisioned_service_names(self, service_names: list[str]) -> list[str]:
        """Get the services that SM has provisioned.

        Args:
            service_names (list[str]): SM service names to look at.

        Returns:
            list[str]: Names of the services whose PROVISIONED column is 'yes'.
        """
        query = "select NAME,PROVISIONED from SERVICES where NAME in ({names}) order by 1"
        rows = self._get_rows(query, service_names).get_rows()
        return [row[0] for row in rows if row[1] == "yes"]

    def get_service_names_not_provisioned(self, service_names: list[str], optional_service_names: list[str]) -> list[str]:
        """Get the services that SM has not provisioned, leaving out the ones that are provisioned only on some labs.

        Args:
            service_names (list[str]): SM service names to look at.
            optional_service_names (list[str]): Services that may be not provisioned (for example ipsec-config).

        Returns:
            list[str]: Names of the services that are neither provisioned nor optional.
        """
        provisioned_service_names = self.get_provisioned_service_names(service_names)
        return [service_name for service_name in service_names if service_name not in provisioned_service_names and service_name not in optional_service_names]

    def get_dependency_rows_of_dependent(self, dependent_name: str) -> list[list[str]]:
        """Get the SERVICE_DEPENDENCY rows in which a service is the dependent.

        Args:
            dependent_name (str): SM service name that other services depend on (for example 'open-ldap').

        Returns:
            list[list[str]]: SERVICE_NAME, ACTION, DEPENDENT and DEPENDENT_STATE of each row, sorted by service and action.
        """
        query = "select SERVICE_NAME,ACTION,DEPENDENT,DEPENDENT_STATE from SERVICE_DEPENDENCY where DEPENDENT in ({names}) order by 1,2"
        return self._get_rows(query, [dependent_name]).get_rows()

    def _get_rows(self, query_template: str, service_names: list[str]) -> SMTableRowsOutput:
        """Run a query on the runtime SM database and parse the rows.

        Args:
            query_template (str): Query with a {names} placeholder for the quoted, comma separated service names.
            service_names (list[str]): SM service names that replace the placeholder.

        Returns:
            SMTableRowsOutput: Parsed rows.
        """
        quoted_names = ",".join(f"'{service_name}'" for service_name in service_names)
        query = query_template.format(names=quoted_names)
        output = self.ssh_connection.send_as_sudo(f'sqlite3 -separator "|" {self.RUNTIME_DATABASE_PATH} "{query}"')
        self.validate_success_return_code(self.ssh_connection)
        return SMTableRowsOutput(output)
