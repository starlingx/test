from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword

APP_PLUGIN_PATH = "/var/stx_app/plugins"
APP_PTH_PREFIX = "stx_app-"
HELM_OVERRIDES_BASE_PATH = "/opt/platform/helm"


class SystemApplicationPluginKeywords(BaseKeyword):
    """Keywords to inspect the plugin infrastructure of platform applications.

    Platform applications ship Python plugins (helm, lifecycle and kustomize) that the
    sysinv PluginManager enables through a ``.pth`` file under ``/var/stx_app/plugins``.
    """

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Initialize SystemApplicationPluginKeywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        super().__init__()
        self.ssh_connection = ssh_connection

    def _run_as_sudo(self, command: str) -> str:
        """Run a shell command as root and return its output as a single string.

        Args:
            command (str): Shell command to run. It must not contain single quotes.

        Returns:
            str: Stripped command output.
        """
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c '{command}'")
        if isinstance(output, list):
            output = "\n".join(output)
        return output.strip()

    def get_pth_file_path(self, app_name: str, app_version: str) -> str:
        """Get the path of the .pth file that enables the plugins of an application version.

        Args:
            app_name (str): Application name.
            app_version (str): Application version.

        Returns:
            str: Absolute path of the .pth file.
        """
        return f"{APP_PLUGIN_PATH}/{APP_PTH_PREFIX}{app_name}-{app_version}.pth"

    def is_pth_file_present(self, app_name: str, app_version: str) -> bool:
        """Check whether the plugins of an application version are enabled.

        Args:
            app_name (str): Application name.
            app_version (str): Application version.

        Returns:
            bool: True if the .pth file exists.
        """
        pth_file_path = self.get_pth_file_path(app_name, app_version)
        return self._run_as_sudo(f"test -f {pth_file_path} && echo present || echo absent") == "present"

    def get_pth_file_content(self, app_name: str, app_version: str) -> str:
        """Get the plugin directory registered in the .pth file of an application version.

        Args:
            app_name (str): Application name.
            app_version (str): Application version.

        Returns:
            str: Content of the .pth file, or an empty string if the file does not exist.
        """
        pth_file_path = self.get_pth_file_path(app_name, app_version)
        return self._run_as_sudo(f"cat {pth_file_path} 2>/dev/null || true")

    def get_plugin_directories(self, app_name: str, app_version: str) -> list[str]:
        """Get the synced plugin directories of an application version.

        Args:
            app_name (str): Application name.
            app_version (str): Application version.

        Returns:
            list[str]: Plugin directories found, empty if the version has no plugin directory.
        """
        output = self._run_as_sudo(f"ls -d {HELM_OVERRIDES_BASE_PATH}/*/{app_name}/{app_version}/plugins 2>/dev/null || true")
        return [line.strip() for line in output.splitlines() if line.strip()]
