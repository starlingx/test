"""Output of a server-side dry run of 'kubectl label namespace'."""

import re
from typing import List, Union

from keywords.k8s.namespace.object.pod_security_violation_object import PodSecurityViolationObject

# kubectl prints this header before the per-pod warnings when the new Pod Security level would
# reject pods that already run in the namespace.
_HEADER = re.compile(r'existing pods in namespace "(?P<namespace>[^"]+)" violate the new PodSecurity (?P<mode>\w+) level "(?P<level>[^"]+)"')
# One warning per rejected pod: "Warning: <pod>: <reasons>".
_POD_WARNING = re.compile(r"Warning: (?P<pod>[a-z0-9]([-a-z0-9.]*[a-z0-9])?): (?P<reasons>.+)$")


class KubectlLabelNamespaceDryRunOutput:
    """
    Parses the warnings of a server-side dry run of 'kubectl label namespace'.

    Setting a Pod Security Admission level as a dry run makes the API server list, as warnings,
    the pods already in the namespace that the new level would reject. The SSH connection combines
    stderr with stdout, so the warnings are part of the command output.
    """

    def __init__(self, kubectl_output: Union[List[str], str]):
        """
        Initialize and parse the dry-run output.

        Args:
            kubectl_output (Union[List[str], str]): raw output of the dry-run label command.
        """
        lines = kubectl_output if isinstance(kubectl_output, list) else str(kubectl_output).splitlines()
        self.level = ""
        self.violations: List[PodSecurityViolationObject] = []
        for line in (line.strip() for line in lines):
            header = _HEADER.search(line)
            if header:
                self.level = header.group("level")
                continue
            pod_warning = _POD_WARNING.search(line)
            if pod_warning:
                self.violations.append(PodSecurityViolationObject(pod_warning.group("pod"), pod_warning.group("reasons")))

    def get_level(self) -> str:
        """
        Get the Pod Security level the warnings refer to, for example 'baseline:latest'.

        Returns:
            str: the level, or an empty string when no violation header was reported.
        """
        return self.level

    def get_violations(self) -> List[PodSecurityViolationObject]:
        """
        Get the pods the new level would reject.

        Returns:
            List[PodSecurityViolationObject]: one entry per rejected pod, in the order the API server reported them.
        """
        return self.violations

    def get_violations_for_pod_prefix(self, prefix: str) -> List[PodSecurityViolationObject]:
        """
        Get the rejected pods whose name starts with a prefix, for example a DaemonSet name.

        Args:
            prefix (str): the pod name prefix.

        Returns:
            List[PodSecurityViolationObject]: the matching violations.
        """
        return [violation for violation in self.violations if violation.get_pod_name().startswith(prefix)]

    def has_violation_for_pod_prefix(self, prefix: str) -> bool:
        """
        Tell whether the new level would reject a pod whose name starts with a prefix.

        Args:
            prefix (str): the pod name prefix.

        Returns:
            bool: True when at least one rejected pod matches.
        """
        return len(self.get_violations_for_pod_prefix(prefix)) > 0
