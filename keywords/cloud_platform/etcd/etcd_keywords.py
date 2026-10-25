import json
import shlex
import time
from typing import Optional

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import fail, validate_greater_than, validate_greater_than_or_equal
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.etcd.objects.etcd_certificate_san_output import EtcdCertificateSanOutput
from keywords.cloud_platform.etcd.objects.etcd_delete_output import EtcdDeleteOutput
from keywords.cloud_platform.etcd.objects.etcd_endpoint_health_object import EtcdEndpointHealthObject
from keywords.cloud_platform.etcd.objects.etcd_get_output import EtcdGetOutput
from keywords.cloud_platform.etcd.objects.etcd_member_list_output import EtcdMemberListOutput

ETCD_CA_CERT_PATH = "/etc/etcd/ca.crt"
ETCD_CLIENT_CERT_PATH = "/etc/etcd/etcd-client.crt"
ETCD_CLIENT_KEY_PATH = "/etc/etcd/etcd-client.key"
ETCD_SERVER_CERT_PATH = "/etc/etcd/etcd-server.crt"
ETCD_CLIENT_PORT = 2379
ETCD_EXPECTED_MEMBER_COUNT = 3
# What etcdctl reports for a write that cannot be committed because the cluster has no quorum.
ETCD_QUORUM_LOSS_ERRORS = ("context deadline exceeded", "no leader", "timed out")


class EtcdKeywords(BaseKeyword):
    """
    Class for etcdctl keywords

    Every command is run through sudo because the client certificates under /etc/etcd are only
    readable by root.
    """

    def __init__(self, ssh_connection: SSHConnection, endpoints: list[str] = None):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): the ssh connection to a controller of the system
            endpoints (list[str]): the etcd client urls to talk to. When it is not given, the
                local endpoint of the host is used, which is the one that is always available
                regardless of which controller is active.
        """
        self.ssh_connection = ssh_connection
        self.endpoints = endpoints if endpoints else [f"https://127.0.0.1:{ETCD_CLIENT_PORT}"]

    @staticmethod
    def build_endpoints(addresses: list[str]) -> list[str]:
        """
        Builds the etcd client urls of the given addresses

        Args:
            addresses (list[str]): the addresses of the etcd members

        Returns:
            list[str]: the client url of each address
        """
        # An IPv6 address is wrapped in brackets, because otherwise its colons cannot be told apart from the port.
        return [f"https://[{address}]:{ETCD_CLIENT_PORT}" if ":" in address else f"https://{address}:{ETCD_CLIENT_PORT}" for address in addresses]

    def _run_etcdctl(self, arguments: str, endpoints: list[str] = None, allow_failure: bool = False) -> str:
        """
        Runs an etcdctl command and returns its output

        The command runs through the non interactive sudo path. The interactive one stops reading at the first '@'
        it sees, and etcdctl prints a client warning that contains one ('v3@v3.6.9') when an endpoint does not
        answer, so the output that follows the warning would be lost. etcdctl writes its errors to stderr, which
        is redirected into the output inside the sudo shell, so a caller that reads the error message still gets it.

        Args:
            arguments (str): the etcdctl arguments to run, for example 'member list -w json'
            endpoints (list[str]): the endpoints to talk to, defaults to the ones of this instance
            allow_failure (bool): when True a non zero return code is not an error, because the caller reads the
                outcome from the output. Defaults to False, which validates a successful return code.

        Returns:
            str: the output of the command, with what etcdctl wrote to stderr included
        """
        endpoint_argument = ",".join(endpoints if endpoints else self.endpoints)
        command = f"etcdctl --cacert {ETCD_CA_CERT_PATH} --cert {ETCD_CLIENT_CERT_PATH} --key {ETCD_CLIENT_KEY_PATH} --endpoints {endpoint_argument} {arguments} 2>&1"
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(command)}")
        if not allow_failure:
            self.validate_success_return_code(self.ssh_connection)
        return output if isinstance(output, str) else "".join(output)

    def get_member_list(self) -> EtcdMemberListOutput:
        """
        Gets the members of the etcd cluster

        Returns:
            EtcdMemberListOutput: the parsed output of 'etcdctl member list'
        """
        output = self._run_etcdctl("member list -w json")
        member_list_output = EtcdMemberListOutput(output)
        for member in member_list_output.get_members():
            get_logger().log_info(f"etcd member - {member.to_log_string()}")

        return member_list_output

    def get_endpoint_health(self, endpoints: list[str] = None) -> list[EtcdEndpointHealthObject]:
        """
        Gets the health of each of the given endpoints

        The etcdctl command exits with a non zero code when any endpoint is unhealthy, which is a
        valid outcome for this keyword rather than an error, so the return code is not validated.

        Args:
            endpoints (list[str]): the endpoints to check, defaults to the ones of this instance

        Returns:
            list[EtcdEndpointHealthObject]: the health of each endpoint
        """
        output = self._run_etcdctl("endpoint health -w json", endpoints=endpoints, allow_failure=True)
        # The client warnings that etcdctl prints for an endpoint that does not answer come before the document and
        # can contain a '[' of their own, for example around an IPv6 address, so the start of the document is matched.
        json_start = output.find('[{"endpoint"')
        if json_start == -1:
            raise KeywordException(f"Could not find the endpoint health json document in the etcdctl output: {output}")

        # raw_decode stops at the end of the json document rather than requiring it to be the
        # whole string, because the ssh layer appends the shell prompt after the command output.
        try:
            health_entries, _ = json.JSONDecoder().raw_decode(output[json_start:])
        except json.JSONDecodeError as exception:
            raise KeywordException(f"Could not parse the etcdctl endpoint health output: {exception}")

        endpoint_health_objects = []
        for health_entry in health_entries:
            endpoint_health_object = EtcdEndpointHealthObject(
                endpoint=health_entry.get("endpoint", ""),
                health=health_entry.get("health", False),
                took=health_entry.get("took", ""),
                error=health_entry.get("error", ""),
            )
            endpoint_health_objects.append(endpoint_health_object)
            get_logger().log_info(f"etcd endpoint health - {endpoint_health_object.to_log_string()}")

        return endpoint_health_objects

    def get_healthy_endpoint_count(self, endpoints: list[str] = None) -> int:
        """
        Counts how many of the given endpoints are healthy

        Args:
            endpoints (list[str]): the endpoints to check, defaults to the ones of this instance

        Returns:
            int: the number of healthy endpoints

        Raises:
            KeywordException: if the endpoint health output cannot be read
        """
        endpoint_health_objects = self.get_endpoint_health(endpoints=endpoints)
        return len(list(filter(lambda health: health.is_healthy(), endpoint_health_objects)))

    def put(self, key: str, value: str) -> None:
        """
        Writes a key into etcd

        Args:
            key (str): the key to write
            value (str): the value to write
        """
        output = self._run_etcdctl(f"put {shlex.quote(key)} {shlex.quote(value)}").strip()
        get_logger().log_info(f"etcd put {key} -> {output}")

    def put_allow_errors(self, key: str, value: str) -> str:
        """
        Writes a key into etcd and returns the etcdctl output, which holds the error message when the write fails

        A failed write is a valid outcome for a negative test, for example when the etcd cluster has lost its quorum, so the
        return code is not validated and the caller checks the returned text.

        Args:
            key (str): the key to write
            value (str): the value to write

        Returns:
            str: the output of etcdctl, 'OK' when etcd confirmed the write and the error message otherwise
        """
        output = self._run_etcdctl(f"put {shlex.quote(key)} {shlex.quote(value)}", allow_failure=True).strip()
        get_logger().log_info(f"etcd put {key} -> {output}")
        return output

    def put_expecting_quorum_loss(self, key: str, value: str) -> str:
        """
        Writes a key into etcd and validates that the write was rejected because the cluster lost its quorum

        Without quorum etcd cannot commit the write, so etcdctl reports a timeout or a lost leader instead of 'OK'.
        The message is checked, so a write that failed for an unrelated reason does not pass.

        Args:
            key (str): the key to write
            value (str): the value to write

        Returns:
            str: the error reported by etcdctl
        """
        output = self.put_allow_errors(key, value)
        matched_errors = [error for error in ETCD_QUORUM_LOSS_ERRORS if error in output.lower()]
        validate_greater_than(len(matched_errors), 0, f"Validate that the write of {key} failed because quorum is lost, etcdctl reported: {output}")
        return output

    def get(self, key: str) -> Optional[str]:
        """
        Reads a key from etcd

        Args:
            key (str): the key to read

        Returns:
            Optional[str]: the value stored under the key, or None when the key does not exist
        """
        output = self._run_etcdctl(f"get {shlex.quote(key)} -w json")
        value = EtcdGetOutput(output).get_value()
        get_logger().log_info(f"etcd get {key} -> {value!r}")
        return value

    def delete(self, key: str) -> int:
        """
        Deletes a key from etcd

        Args:
            key (str): the key to delete

        Returns:
            int: the number of deleted keys, 0 when the key did not exist
        """
        output = self._run_etcdctl(f"del {shlex.quote(key)} -w json")
        deleted_count = EtcdDeleteOutput(output).get_deleted_count()
        get_logger().log_info(f"etcd del {key} -> {deleted_count} deleted")
        return deleted_count

    def wait_for_healthy_endpoints(self, expected_count: int, endpoints: list[str] = None, timeout: int = 300, polling_interval: int = 10) -> int:
        """
        Waits until at least the expected number of endpoints is healthy

        A failure to read the endpoint health, for example while a controller is down, counts as no
        healthy endpoint for that attempt and the check is retried until the timeout.

        Args:
            expected_count (int): the number of healthy endpoints to wait for
            endpoints (list[str]): the endpoints to check, defaults to the ones of this instance
            timeout (int): the maximum time in seconds to wait
            polling_interval (int): the time in seconds between two checks

        Returns:
            int: the number of healthy endpoints once it reached the expected count

        Raises:
            AssertionError: if the expected number of endpoints is not healthy within the timeout
        """
        end_time = time.time() + timeout
        healthy_count = 0
        last_error = ""
        while True:
            try:
                healthy_count = self.get_healthy_endpoint_count(endpoints=endpoints)
                last_error = ""
            except (KeywordException, OSError) as exception:
                healthy_count = 0
                last_error = str(exception)
                get_logger().log_info(f"Could not read the etcd endpoint health, retrying: {last_error}")

            if healthy_count >= expected_count:
                validate_greater_than_or_equal(healthy_count, expected_count, f"Validate that at least {expected_count} etcd endpoints are healthy")
                return healthy_count

            if time.time() >= end_time:
                fail(f"Expected at least {expected_count} healthy etcd endpoints within {timeout} seconds, but {healthy_count} were healthy. Last error: {last_error or 'none'}")

            time.sleep(polling_interval)

    def get_etcd_server_certificate_sans(self, server_cert_path: str = ETCD_SERVER_CERT_PATH) -> EtcdCertificateSanOutput:
        """
        Reads the Subject Alternative Name extension of the etcd server certificate

        The certificate is read through sudo, because the server certificate under /etc/etcd is only
        readable by root.

        Args:
            server_cert_path (str): the path of the etcd server certificate to read

        Returns:
            EtcdCertificateSanOutput: the parsed Subject Alternative Name extension
        """
        output = self.ssh_connection.send_as_sudo(f"openssl x509 -in {shlex.quote(server_cert_path)} -noout -ext subjectAltName")
        self.validate_success_return_code(self.ssh_connection)
        return EtcdCertificateSanOutput(output)
