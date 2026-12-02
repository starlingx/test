class HelmReleaseObject:
    """One release from the output of 'helm ls -o json'."""

    def __init__(self, name: str, namespace: str, chart: str, app_version: str, revision: str, status: str):
        """Constructor.

        Args:
            name (str): Release name.
            namespace (str): Namespace of the release.
            chart (str): Chart name and version, for example 'machine-operator-0.1.3'.
            app_version (str): Application version of the chart.
            revision (str): Release revision number.
            status (str): Release status, for example 'deployed' or 'pending-upgrade'.
        """
        self._name = name
        self._namespace = namespace
        self._chart = chart
        self._app_version = app_version
        self._revision = revision
        self._status = status

    def get_name(self) -> str:
        """Get the release name.

        Returns:
            str: The release name.
        """
        return self._name

    def get_namespace(self) -> str:
        """Get the namespace of the release.

        Returns:
            str: The namespace.
        """
        return self._namespace

    def get_chart(self) -> str:
        """Get the chart name and version.

        Returns:
            str: The chart, for example 'machine-operator-0.1.3'.
        """
        return self._chart

    def get_app_version(self) -> str:
        """Get the application version of the chart.

        Returns:
            str: The application version.
        """
        return self._app_version

    def get_revision(self) -> str:
        """Get the release revision number.

        Returns:
            str: The revision.
        """
        return self._revision

    def get_status(self) -> str:
        """Get the release status.

        Returns:
            str: The status, for example 'deployed'.
        """
        return self._status

    def __str__(self) -> str:
        """Describe the release for logs.

        Returns:
            str: Name, chart, app version, revision and status.
        """
        return f"{self._name} (chart {self._chart}, app version {self._app_version}, revision {self._revision}, status {self._status})"
