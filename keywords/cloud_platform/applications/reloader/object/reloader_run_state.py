"""What one test run knows about the reloader application, so its cleanup removes only what the run installed."""


class ReloaderRunState:
    """Whether the application existed before the run, whether the run installed it, and whether the lab is recovered."""

    def __init__(self, existed_before: bool):
        """Start a run that has installed nothing and has a recovered lab.

        Args:
            existed_before (bool): whether the application was present when the run started.
        """
        self.existed_before = existed_before
        self.installed_by_run = False
        self.recovered = True

    def did_exist_before(self) -> bool:
        """Return whether the application was present when the run started.

        Returns:
            bool: True when it was present.
        """
        return self.existed_before

    def is_installed_by_run(self) -> bool:
        """Return whether the run installed the application and has not removed it yet.

        Returns:
            bool: True when the cleanup must remove it.
        """
        return self.installed_by_run

    def set_installed_by_run(self, installed_by_run: bool) -> None:
        """Record whether the run installed the application and has not removed it yet.

        Args:
            installed_by_run (bool): True before an install starts, False once the application is removed.
        """
        self.installed_by_run = installed_by_run

    def is_recovered(self) -> bool:
        """Return whether the lab is recovered, so the cleanup may send commands to it.

        Returns:
            bool: False once a recovery failed.
        """
        return self.recovered

    def set_recovered(self, recovered: bool) -> None:
        """Record whether the lab is recovered.

        Args:
            recovered (bool): False when a recovery failed.
        """
        self.recovered = recovered
