class PtpMetricsExporterPodObject:
    """Address and settings of one ptp-metrics-exporter pod, resolved once from the pod itself."""

    def __init__(self, pod_name: str, pod_ip: str, metrics_port: int, collection_interval_seconds: int):
        """Initialize the object.

        Args:
            pod_name (str): Name of the exporter pod.
            pod_ip (str): IP address of the pod (the Service is headless, so this is the only way in).
            metrics_port (int): Port of the pod's ``metrics`` container port.
            collection_interval_seconds (int): Value of the ptp4l collection interval the pod runs with.
        """
        self.pod_name = pod_name
        self.pod_ip = pod_ip
        self.metrics_port = metrics_port
        self.collection_interval_seconds = collection_interval_seconds

    def get_pod_name(self) -> str:
        """Get the pod name.

        Returns:
            str: Name of the exporter pod.
        """
        return self.pod_name

    def get_pod_ip(self) -> str:
        """Get the pod IP.

        Returns:
            str: IP address of the exporter pod.
        """
        return self.pod_ip

    def get_url_host(self) -> str:
        """Get the pod IP in URL form (IPv6 addresses in brackets).

        Returns:
            str: The pod IP, bracketed when it is an IPv6 address.
        """
        return f"[{self.pod_ip}]" if ":" in self.pod_ip else self.pod_ip

    def get_metrics_port(self) -> int:
        """Get the metrics port.

        Returns:
            int: Port of the pod's ``metrics`` container port.
        """
        return self.metrics_port

    def get_collection_interval_seconds(self) -> int:
        """Get the ptp4l collection interval.

        Returns:
            int: Seconds between two ptp4l collections.
        """
        return self.collection_interval_seconds

    def __str__(self) -> str:
        """Get a readable representation.

        Returns:
            str: Pod name, address and collection interval.
        """
        return f"PtpMetricsExporterPodObject(pod={self.pod_name}, ip={self.pod_ip}, port={self.metrics_port}, collection_interval={self.collection_interval_seconds}s)"
