"""A pod that a new Pod Security Admission level would reject."""


class PodSecurityViolationObject:
    """One warning from a server-side dry run that sets a Pod Security level on a namespace."""

    def __init__(self, pod_name: str, reasons: str):
        """
        Constructor.

        Args:
            pod_name (str): name of the pod the new level would reject.
            reasons (str): the reasons the API server gives, as printed in the warning.
        """
        self.pod_name = pod_name
        self.reasons = reasons

    def get_pod_name(self) -> str:
        """
        Get the name of the rejected pod.

        Returns:
            str: the pod name.
        """
        return self.pod_name

    def get_reasons(self) -> str:
        """
        Get the reasons the API server gave for rejecting the pod.

        Returns:
            str: the reasons, for example "non-default capabilities, hostPath volumes".
        """
        return self.reasons
