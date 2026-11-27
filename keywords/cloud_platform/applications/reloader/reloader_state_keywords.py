"""Keywords that read the state of the installed reloader application."""

import json
from typing import List, Set, Tuple

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.applications.reloader.object.reloader_deployment_output import ReloaderDeploymentOutput
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword

AlarmKey = Tuple[str, str, str]


class ReloaderStateKeywords(K8sBaseKeyword):
    """Read the Deployment, nodes, leases, alarms and logs of the reloader application."""

    NAMESPACE = "reloader"
    DEPLOYMENT_NAME = "reloader"
    POD_LABEL = "app=reloader"
    # Alarms of the application audit that stay in the check. 750.004 and 750.005 are left out
    # because the audit clears them.
    BLOCKING_ALARM_IDS = ("750.001", "750.002", "750.003", "750.006")

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        super().__init__(ssh_connection)

    def _read_json(self, command: str) -> str:
        """Run a kubectl command that prints JSON and return the text.

        Args:
            command (str): the kubectl command.

        Returns:
            str: the output text.
        """
        output = self.ssh_connection.send(self.k8s_config.export(command))
        self.validate_success_return_code(self.ssh_connection)
        return "".join(output)

    def get_deployment(self) -> ReloaderDeploymentOutput:
        """Read the reloader Deployment.

        Returns:
            ReloaderDeploymentOutput: the parsed Deployment.
        """
        return ReloaderDeploymentOutput(self._read_json(f"kubectl get deployment {self.DEPLOYMENT_NAME} -n {self.NAMESPACE} -o json"))

    def get_event_reasons(self) -> List[str]:
        """Read the reasons of the events of the application namespace.

        Returns:
            List[str]: one reason per event.
        """
        document = json.loads(self._read_json(f"kubectl get events -n {self.NAMESPACE} -o json"))
        return [item.get("reason", "") for item in document.get("items", [])]

    def get_log_lines(self) -> List[str]:
        """Read the logs of every reloader pod.

        Returns:
            List[str]: the log lines, prefixed with the pod name.
        """
        output = self.ssh_connection.send(self.k8s_config.export(f"kubectl logs -n {self.NAMESPACE} -l {self.POD_LABEL} --all-containers --prefix --tail=-1"))
        self.validate_success_return_code(self.ssh_connection)
        return [line for line in output if line.strip()]

    @staticmethod
    def find_forbidden_lines(log_lines: List[str], resources: Tuple[str, ...] = ("leases", "secrets", "configmaps")) -> List[str]:
        """Pick the log lines that report a denied call on one of the given resources.

        Args:
            log_lines (List[str]): the log lines.
            resources (Tuple[str, ...]): the resource names that make a denial a finding.

        Returns:
            List[str]: the lines that contain ``forbidden`` and name one of the resources, case-insensitively.
        """
        return [line for line in log_lines if "forbidden" in line.lower() and any(resource in line.lower() for resource in resources)]

    def get_provisioned_controller_count(self) -> int:
        """Count the controllers that are unlocked, enabled and available.

        Returns:
            int: the number of such controllers.
        """
        controllers = SystemHostListKeywords(self.ssh_connection).get_controllers()
        return len([host for host in controllers if host.get_administrative() == "unlocked" and host.get_operational() == "enabled" and host.get_availability() == "available"])

    def get_alarm_keys(self) -> Set[AlarmKey]:
        """Read the active alarms as (id, entity, reason) triples.

        Returns:
            Set[AlarmKey]: one triple per active alarm.
        """
        alarms = AlarmListKeywords(self.ssh_connection).alarm_list()
        return {(alarm.get_alarm_id(), alarm.get_entity_id(), alarm.get_reason_text()) for alarm in alarms}

    @classmethod
    def find_new_reloader_alarms(cls, before: Set[AlarmKey], after: Set[AlarmKey]) -> Set[AlarmKey]:
        """Pick the alarms raised since a baseline that concern the application.

        Args:
            before (Set[AlarmKey]): the baseline alarms.
            after (Set[AlarmKey]): the alarms now.

        Returns:
            Set[AlarmKey]: new alarms with a blocking id, or whose entity or reason names reloader.
        """
        new_alarms = after - before
        return {alarm for alarm in new_alarms if alarm[0] in cls.BLOCKING_ALARM_IDS or "reloader" in alarm[1].lower() or "reloader" in alarm[2].lower()}

    def get_service_account_user(self, deployment: ReloaderDeploymentOutput) -> str:
        """Build the user string that ``kubectl auth can-i --as`` expects for the Deployment's service account.

        Args:
            deployment (ReloaderDeploymentOutput): the Deployment.

        Returns:
            str: ``system:serviceaccount:<namespace>:<service account>``.

        Raises:
            KeywordException: if the pod template names no service account.
        """
        service_account = deployment.get_service_account_name()
        if not service_account:
            raise KeywordException("The Deployment names no service account")
        return f"system:serviceaccount:{self.NAMESPACE}:{service_account}"
