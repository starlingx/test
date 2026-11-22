class EtcdEndpointHealthObject:
    """
    Class to hold the health of a single etcd endpoint
    """

    def __init__(self, endpoint: str, health: bool, took: str = "", error: str = ""):
        """
        Constructor

        Args:
            endpoint (str): the client url of the endpoint, for example 'https://192.0.2.10:2379'
            health (bool): True when the endpoint answered the health check
            took (str): the time that the health check took
            error (str): the error reported when the endpoint is not healthy
        """
        self.endpoint = endpoint
        self.health = health
        self.took = took
        self.error = error

    def get_endpoint(self) -> str:
        """
        Getter for the endpoint

        Returns:
            str: the client url of the endpoint
        """
        return self.endpoint

    def is_healthy(self) -> bool:
        """
        Getter for the health of the endpoint

        Returns:
            bool: True when the endpoint answered the health check
        """
        return self.health

    def get_took(self) -> str:
        """
        Getter for the time that the health check took

        Returns:
            str: the time that the health check took
        """
        return self.took

    def get_error(self) -> str:
        """
        Getter for the error reported by the health check

        Returns:
            str: the error reported when the endpoint is not healthy
        """
        return self.error

    def to_log_string(self) -> str:
        """
        Builds a single line representation of the endpoint health for logging

        Returns:
            str: the loggable representation of the endpoint health
        """
        return f"endpoint={self.endpoint} healthy={self.health} took={self.took} error={self.error}"

    def __str__(self) -> str:
        """
        Returns the human-readable representation of the endpoint health

        Returns:
            str: the loggable representation of the endpoint health
        """
        return self.to_log_string()
