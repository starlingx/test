import re


class EtcdCertificateSanOutput:
    """
    Class to parse the output of 'openssl x509 -noout -ext subjectAltName'

    Example of the output:
        X509v3 Subject Alternative Name:
            DNS:localhost, IP Address:192.168.206.1, IP Address:FD01:0:0:0:0:0:0:1, IP Address:127.0.0.1
    """

    # An IPv4 or IPv6 value written after 'IP Address:'. The value ends at a comma or whitespace.
    _IP_ADDRESS_PATTERN = re.compile(r"IP Address:([0-9A-Fa-f:.]+)")

    def __init__(self, output: str | list[str]):
        """
        Constructor

        Args:
            output (str | list[str]): the output of the openssl command, as text or as a list of lines
        """
        self.output = output if isinstance(output, str) else "\n".join(output)
        self.ip_addresses = self._IP_ADDRESS_PATTERN.findall(self.output)

    def get_ip_addresses(self) -> list[str]:
        """
        Getter for the IP addresses listed in the Subject Alternative Name extension

        Returns:
            list[str]: the IP addresses, as written in the certificate
        """
        return self.ip_addresses
