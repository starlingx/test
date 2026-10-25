class EtcdMtlsProbeResultObject:
    """
    Class to hold the outcome of one curl probe of an etcd client endpoint
    """

    # curl exit statuses that clearly come from the TLS layer: 35 is a failed TLS handshake and 58 is a problem with
    # the client certificate that was presented.
    TLS_FAILURE_EXIT_CODES = (35, 58)
    # 56 is a failure to receive network data. After a TLS handshake started it is how curl reports the alert that a
    # TLS 1.3 server sends when it requires or rejects a client certificate, but on its own it is also what a network
    # problem looks like.
    RECEIVE_FAILURE_EXIT_CODE = 56
    # 52 is an empty reply from the server, which is how a TLS only port answers a plain HTTP request.
    EMPTY_REPLY_EXIT_CODE = 52
    HTTP_REFUSAL_CODES = ("400", "401", "403")

    def __init__(self, http_code: str, curl_exit_code: int, uses_tls: bool = True):
        """
        Constructor

        Args:
            http_code (str): the HTTP status code printed by curl, '000' when no HTTP response was received
            curl_exit_code (int): the exit status of curl, 0 when the request completed
            uses_tls (bool): True when the probed url used https, False for plain http
        """
        self.http_code = http_code
        self.curl_exit_code = curl_exit_code
        self.uses_tls = uses_tls

    def get_http_code(self) -> str:
        """
        Gets the HTTP status code

        Returns:
            str: the HTTP status code printed by curl, '000' when no HTTP response was received
        """
        return self.http_code

    def get_curl_exit_code(self) -> int:
        """
        Gets the curl exit status

        Returns:
            int: the exit status of curl, 0 when the request completed
        """
        return self.curl_exit_code

    def is_rejected_by_server(self) -> bool:
        """
        Tells whether the server rejected the TLS connection or the request

        A rejection is a curl exit status that clearly indicates a TLS failure (35 or 58), a receive failure (56)
        of a probe that used TLS, or an HTTP level refusal (400, 401 or 403) of a completed request. The other curl
        exit statuses, such as a refused connection, a timeout, an empty reply or a send failure, can come from a
        network problem that is unrelated to mTLS enforcement, so they are not reported as a rejection.

        Returns:
            bool: True when the server rejected the request, False otherwise
        """
        if self.curl_exit_code == 0:
            return self.http_code in self.HTTP_REFUSAL_CODES
        if self.curl_exit_code in self.TLS_FAILURE_EXIT_CODES:
            return True
        return self.curl_exit_code == self.RECEIVE_FAILURE_EXIT_CODE and self.uses_tls

    def is_plain_http_refused(self) -> bool:
        """
        Tells whether the server refused a plain HTTP request that was sent to its TLS port

        The server either closes the connection without a reply (curl exit status 52), resets it (56), or answers
        with an HTTP refusal (400, 401 or 403). Those exit statuses can also come from a network problem, so the
        result only proves a refusal when the endpoint is known to be reachable, which a successful mTLS probe of
        the same endpoint shows.

        Returns:
            bool: True when the plain HTTP request was refused, False when it was served, failed to connect or used TLS
        """
        if self.uses_tls:
            return False
        if self.curl_exit_code == 0:
            return self.http_code in self.HTTP_REFUSAL_CODES
        return self.curl_exit_code in (self.EMPTY_REPLY_EXIT_CODE, self.RECEIVE_FAILURE_EXIT_CODE)

    def __str__(self) -> str:
        """
        Gets a human readable representation of the probe outcome

        Returns:
            str: the HTTP status code, the curl exit status and whether TLS was used
        """
        return f"http_code={self.http_code}, curl_exit_code={self.curl_exit_code}, uses_tls={self.uses_tls}"
