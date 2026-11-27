class PlaybookTimeoutBaselineObject:
    """Snapshot of the system controller taken right before an operation that is expected to hit a playbook timeout.

    Comparing the system controller against this snapshot afterwards shows whether
    dcmanager-manager kept running (same process IDs), no swact happened (same active
    controller) and which lines were appended to the subcloud ansible log meanwhile.
    """

    def __init__(self, subcloud_name: str):
        """Constructor for the PlaybookTimeoutBaselineObject class.

        Args:
            subcloud_name (str): Name of the subcloud the operation runs against.
        """
        self.subcloud_name: str = subcloud_name
        self.dcmanager_manager_pids: list = []
        self.active_controller_name: str = ""
        self.ansible_log_path: str = ""
        self.ansible_log_line_count: int = 0

    def get_subcloud_name(self) -> str:
        """Getter for the subcloud name.

        Returns:
            str: Name of the subcloud.
        """
        return self.subcloud_name

    def get_dcmanager_manager_pids(self) -> list:
        """Getter for the dcmanager-manager process IDs.

        Returns:
            list: Sorted PID strings of the dcmanager-manager processes.
        """
        return self.dcmanager_manager_pids

    def set_dcmanager_manager_pids(self, dcmanager_manager_pids: list) -> None:
        """Setter for the dcmanager-manager process IDs.

        Args:
            dcmanager_manager_pids (list): PID strings of the dcmanager-manager processes.
        """
        self.dcmanager_manager_pids = sorted(dcmanager_manager_pids)

    def get_active_controller_name(self) -> str:
        """Getter for the active controller name.

        Returns:
            str: Host name of the active system controller.
        """
        return self.active_controller_name

    def set_active_controller_name(self, active_controller_name: str) -> None:
        """Setter for the active controller name.

        Args:
            active_controller_name (str): Host name of the active system controller.
        """
        self.active_controller_name = active_controller_name

    def get_ansible_log_path(self) -> str:
        """Getter for the subcloud ansible log path.

        Returns:
            str: Absolute path of the subcloud ansible playbook output log.
        """
        return self.ansible_log_path

    def set_ansible_log_path(self, ansible_log_path: str) -> None:
        """Setter for the subcloud ansible log path.

        Args:
            ansible_log_path (str): Absolute path of the subcloud ansible playbook output log.
        """
        self.ansible_log_path = ansible_log_path

    def get_ansible_log_line_count(self) -> int:
        """Getter for the ansible log line count at snapshot time.

        Returns:
            int: Number of lines the ansible log had when the snapshot was taken.
        """
        return self.ansible_log_line_count

    def set_ansible_log_line_count(self, ansible_log_line_count: int) -> None:
        """Setter for the ansible log line count.

        Args:
            ansible_log_line_count (int): Number of lines the ansible log had when the snapshot was taken.
        """
        self.ansible_log_line_count = ansible_log_line_count

    def __str__(self) -> str:
        """Human-readable representation.

        Returns:
            str: Summary of the snapshot.
        """
        return f"PlaybookTimeoutBaselineObject(subcloud={self.subcloud_name}, manager_pids={self.dcmanager_manager_pids}, active_controller={self.active_controller_name}, ansible_log_lines={self.ansible_log_line_count})"
