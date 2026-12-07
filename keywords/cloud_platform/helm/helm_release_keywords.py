from shlex import quote

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.helm.objects.helm_list_output import HelmListOutput
from keywords.k8s.k8s_command_wrapper import export_k8s_config

# Helm's own default for --timeout, used when no timeout is given
HELM_DEFAULT_TIMEOUT_SECONDS = 300

# Extra time the SSH command gets on top of the Helm timeout, so Helm always gives up first
HELM_COMMAND_MARGIN_SECONDS = 120

# 'helm ls' status filters that select every release that is not uninstalled, in Helm 3 and Helm 4
HELM_LIST_STATUS_FILTERS = "--deployed --failed --pending --superseded --uninstalling"


class HelmReleaseKeywords(BaseKeyword):
    """Keywords for Helm CLI release operations (helm ls, helm uninstall)."""

    def __init__(self, ssh_connection: SSHConnection):
        self.ssh_connection = ssh_connection

    def helm_ls(self, namespace: str = None, all_namespaces: bool = False) -> str:
        """Run 'helm ls' and return raw output.

        Args:
            namespace (str): Specific namespace to list releases from.
            all_namespaces (bool): If True, list releases across all namespaces.

        Returns:
            str: Raw output from helm ls.
        """
        cmd = "helm ls"
        if all_namespaces:
            cmd += " -A"
        elif namespace:
            cmd += f" -n {namespace}"

        output = self.ssh_connection.send_as_sudo(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)
        return "\n".join(output) if isinstance(output, list) else str(output)

    def is_release_present(self, release_name: str, namespace: str = None) -> bool:
        """Check if a helm release is present.

        Args:
            release_name (str): Name of the helm release.
            namespace (str): Namespace to check. If None, checks all namespaces.

        Returns:
            bool: True if the release exists.
        """
        output = self.helm_ls(namespace=namespace, all_namespaces=(namespace is None))
        return release_name in output

    def wait_for_release_present(self, release_name: str, namespace: str = None, timeout: int = 300) -> None:
        """Wait for a helm release to appear in 'helm ls'.

        Args:
            release_name (str): Name of the helm release.
            namespace (str): Namespace to check. If None, checks all namespaces.
            timeout (int): Timeout in seconds.
        """
        validate_equals_with_retry(
            lambda: self.is_release_present(release_name, namespace),
            True,
            f"Helm release '{release_name}' is present",
            timeout=timeout,
        )

    def helm_upgrade_install(
        self,
        release_name: str,
        chart_path: str,
        namespace: str,
        create_namespace: bool = False,
        version: str = None,
        set_values: dict = None,
        set_string_values: dict = None,
        wait: bool = False,
        timeout: int = None,
        as_sudo: bool = True,
    ) -> str:
        """Run 'helm upgrade --install <release_name> <chart_path> -n <namespace>'.

        The SSH command is given the Helm timeout plus a margin, so a long install is not cut off
        by the SSH layer's default 60 second timeout and is never sent a second time.

        Args:
            release_name (str): Name of the helm release.
            chart_path (str): Path to the chart archive or directory on the remote host, or an oci:// reference.
            namespace (str): Namespace to install the release into.
            create_namespace (bool): If True, adds --create-namespace flag. Defaults to False.
            version (str): Chart version (--version). Defaults to None (not passed).
            set_values (dict): Values passed as one '--set key=value' each. Defaults to None.
            set_string_values (dict): Values passed as one '--set-string key=value' each, so Helm never turns them
                into numbers or booleans (image tags, for example). Defaults to None.
            wait (bool): If True, adds --wait. Defaults to False.
            timeout (int): Helm timeout in whole seconds, passed as --timeout <n>s. Defaults to None (not passed;
                Helm uses 5 minutes). The SSH command is given this timeout plus a margin.
            as_sudo (bool): If True, run as root. If False, run as the SSH user with the configured KUBECONFIG
                and /usr/sbin (where helm lives) on the PATH.

        Returns:
            str: Output from helm upgrade --install.

        Raises:
            ValueError: If timeout is not a positive whole number of seconds.
        """
        cmd = f"helm upgrade --install {quote(release_name)} {quote(chart_path)} -n {quote(namespace)}"
        if create_namespace:
            cmd += " --create-namespace"
        if version:
            cmd += f" --version {quote(version)}"
        for key, value in (set_values or {}).items():
            cmd += f" --set {quote(f'{key}={value}')}"
        for key, value in (set_string_values or {}).items():
            cmd += f" --set-string {quote(f'{key}={value}')}"
        if wait:
            cmd += " --wait"
        if timeout is not None:
            if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
                raise ValueError("timeout must be a positive whole number of seconds")
            cmd += f" --timeout {timeout}s"
        command_timeout = (timeout or HELM_DEFAULT_TIMEOUT_SECONDS) + HELM_COMMAND_MARGIN_SECONDS
        return self._run(cmd, as_sudo, command_timeout=command_timeout)

    def helm_uninstall(self, release_name: str, namespace: str, as_sudo: bool = True) -> str:
        """Run 'helm uninstall <release_name> -n <namespace>'.

        Args:
            release_name (str): Name of the helm release to uninstall.
            namespace (str): Namespace of the release.
            as_sudo (bool): Same meaning as in helm_upgrade_install. Defaults to True (as root).

        Returns:
            str: Output from helm uninstall.
        """
        return self._run(f"helm uninstall {quote(release_name)} -n {quote(namespace)}", as_sudo)

    def get_helm_list(self, namespace: str, as_sudo: bool = True) -> HelmListOutput:
        """List the helm releases of a namespace in any active state, with 'helm ls -o json'.

        Passes every status filter except --uninstalled, so failed and pending releases are listed too.
        The status filters work in Helm 3 and Helm 4; Helm 4 has no --all flag, and Helm 3 without
        filters lists only deployed and failed releases.

        Args:
            namespace (str): Namespace to list.
            as_sudo (bool): Same meaning as in helm_upgrade_install.

        Returns:
            HelmListOutput: The parsed releases; use get_release(name) to pick one.
        """
        return HelmListOutput(self._run(f"helm ls -n {quote(namespace)} {HELM_LIST_STATUS_FILTERS} -o json", as_sudo))

    def _send(self, cmd: str, as_sudo: bool, command_timeout: int = None) -> list | None:
        """Send a helm command as root or as the SSH user, without checking the return code.

        Args:
            cmd (str): The helm command.
            as_sudo (bool): If True, run as root; otherwise as the SSH user with the configured KUBECONFIG and /usr/sbin (where helm lives) on the PATH.
            command_timeout (int): Seconds the command may run. None uses the SSH layer's defaults. When set,
                the reconnect window is the same, so a command that runs past its timeout is not sent again.

        Returns:
            list | None: Output lines, or None if the command did not finish.
        """
        if as_sudo:
            return self.ssh_connection.send_as_sudo(source_openrc(cmd), command_timeout=command_timeout, reconnect_timeout=command_timeout)
        return self.ssh_connection.send(source_openrc(export_k8s_config(f"export PATH=$PATH:/usr/sbin:/sbin; {cmd}")), command_timeout=command_timeout, reconnect_timeout=command_timeout)

    def _run(self, cmd: str, as_sudo: bool, command_timeout: int = None) -> str:
        """Run a helm command, validate the return code and return the output as one string.

        Args:
            cmd (str): The helm command.
            as_sudo (bool): Same meaning as in _send.
            command_timeout (int): Same meaning as in _send.

        Returns:
            str: Command output.

        Raises:
            KeywordException: If the command did not finish. The SSH layer then returns no output, and the
                return code it holds belongs to an earlier command, so it must not be checked.
        """
        output = self._send(cmd, as_sudo, command_timeout=command_timeout)
        if output is None:
            limit = f"{command_timeout} seconds" if command_timeout else "the SSH command timeout"
            raise KeywordException(f"Helm command did not finish within {limit}: {cmd}")
        self.validate_success_return_code(self.ssh_connection)
        return "\n".join(output) if isinstance(output, list) else str(output)
