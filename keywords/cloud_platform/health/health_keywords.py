from typing import Optional

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.security.ipsec_keywords import IPSecKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.health_query.system_health_query_keywords import SystemHealthQueryKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.storage.system_storage_backend_keywords import SystemStorageBackendKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.linux.systemctl.systemctl_is_active_keywords import SystemCTLIsActiveKeywords

# The ceph storage backend pulls in platform-integ-apps. When it is configured,
# platform-integ-apps is expected to be present and applied.
CEPH_STORAGE_BACKEND = "ceph"
PLATFORM_INTEG_APPS_NAME = "platform-integ-apps"

# Alarm raised when an IPSec connection between hosts cannot be established.
IPSEC_CONNECTION_FAILURE_ALARM_ID = "400.100"
# Name of the 'system health-query' check that fails while any alarm is raised.
HEALTH_QUERY_NO_ALARMS = "No alarms"
# systemd unit providing IPSec certificate authentication. Its unit description is
# "IPSec Authentication Service"; there is no separate authentication client unit.
IPSEC_AUTHENTICATION_SERVICE_NAME = "ipsec-server"
SERVICE_STATE_ACTIVE = "active"
SERVICE_STATE_INACTIVE = "inactive"


class HealthKeywords(BaseKeyword):
    """Class for health Keywords for Cloud Platform"""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor

        Args:
            ssh_connection (SSHConnection): ssh object

        """
        self.ssh_connection = ssh_connection

    def validate_healty_cluster(self, excluded_alarm_ids: Optional[list[str]] = None) -> None:
        """Function to validate the health of the cluster

        This function checks the health of the cluster which consists of
            1. validate all hosts are healty
            2. validate all apps are healty and applied
            3. validate all pods are healty
            4. validate no alarms are present, apart from the excluded alarm IDs
            5. validate system health-query reports all checks OK. When alarms are excluded,
               its 'No alarms' check is skipped, because step 4 already checked the alarms.

        Args:
            excluded_alarm_ids (Optional[list[str]]): Alarm IDs that are expected and do not fail the check,
                e.g. NTP alarms on a system whose clock was moved. Defaults to None (no alarm is expected).
        """
        # Validate all hosts are healthy first so pods are only evaluated after their hosts are ready
        self.validate_hosts_health()
        # Validate all apps are healthy and applied
        self.validate_apps_health_and_applied()
        # Validate all pods are healthy
        self.validate_pods_health()
        # Validate no alarms are present
        self.validate_no_alarms(excluded_alarm_ids)
        # Validate system health-query is fully OK last (e.g. host configurations are current). An
        # alarm can clear before health-query reports current configurations, so check this too.
        self.validate_system_health(ignored_check_names=[HEALTH_QUERY_NO_ALARMS] if excluded_alarm_ids else None)

    def validate_service_health(self, timeout: int = 300, polling_sleep_time: int = 15):
        """Validate the IPSec service stack on the system this connection points at.

        Complements validate_healty_cluster, which covers hosts, applications, pods, alarms and
        'system health-query' but does not inspect the IPSec services or their security
        associations. This is kept as a separate, explicitly invoked check rather than being
        folded into validate_healty_cluster, so that callers which have no reason to care about
        IPSec are unaffected.

        Intended to be called with a connection to the system whose IPSec stack is under test
        (for a subcloud, the subcloud's own connection) after an operation that tears down and
        re-establishes IPSec, such as a rehome.

        Validates:
            1. The IPSec IKE daemon is active ('strongswan' on Trixie, 'ipsec' on Bullseye).
            2. The IPSec authentication service is active.
            3. No IPSec connection failure alarm is present.
            4. On multi-host systems, every expected security association is established.

        Security associations are formed between hosts of the same system, two per host pair, so
        a single-host system legitimately has none. The association check is skipped there and
        the reason logged, rather than asserting an expected count of zero, which would pass
        without exercising anything.

        Args:
            timeout (int): Maximum time in seconds to wait for each check. Defaults to 300.
            polling_sleep_time (int): Seconds between polls. Defaults to 15.
        """
        ipsec_keywords = IPSecKeywords(self.ssh_connection)

        # The IKE daemon was renamed between releases, so resolve it rather than hardcoding it.
        ike_service_name = ipsec_keywords.get_ipsec_service_name()
        for service_name in (ike_service_name, IPSEC_AUTHENTICATION_SERVICE_NAME):
            self._validate_service_is_active(service_name, timeout, polling_sleep_time)

        validate_equals_with_retry(
            function_to_execute=lambda: AlarmListKeywords(self.ssh_connection).is_alarm_present(IPSEC_CONNECTION_FAILURE_ALARM_ID),
            expected_value=False,
            validation_description=f"No IPSec connection failure alarm ({IPSEC_CONNECTION_FAILURE_ALARM_ID}) is present",
            timeout=timeout,
            polling_sleep_time=polling_sleep_time,
        )

        expected_association_count = ipsec_keywords.get_expected_security_association_count()
        if expected_association_count <= 0:
            get_logger().log_info("Single-host system: no IPSec security associations are expected, so the association check is skipped.")
            return

        validate_equals_with_retry(
            function_to_execute=lambda: ipsec_keywords.are_all_security_associations_established(expected_association_count),
            expected_value=True,
            validation_description=f"All {expected_association_count} IPSec security associations are established",
            timeout=timeout,
            polling_sleep_time=polling_sleep_time,
        )

    def _validate_service_is_active(self, service_name: str, timeout: int, polling_sleep_time: int):
        """Wait for a systemd service to report 'active'.

        'systemctl is-active' exits non-zero for a unit that is not active, which
        SystemCTLIsActiveKeywords surfaces as a return-code failure rather than returning the
        state. The state is normalised to a string here so that an inactive or missing unit
        produces a readable validation failure naming the service, instead of an opaque
        return-code error. Polling is used because these services are restarted by the
        operations this check follows and may still be coming up.

        Args:
            service_name (str): Name of the systemd service to check.
            timeout (int): Maximum time in seconds to wait.
            polling_sleep_time (int): Seconds between polls.
        """
        is_active_keywords = SystemCTLIsActiveKeywords(self.ssh_connection)

        def get_service_state() -> str:
            try:
                return is_active_keywords.is_active(service_name)
            except Exception as exception:
                # Covers both a non-zero exit for an inactive unit and an unparsable response.
                get_logger().log_info(f"Could not read the state of service {service_name}, treating it as not active: {exception}")
                return SERVICE_STATE_INACTIVE

        validate_equals_with_retry(
            function_to_execute=get_service_state,
            expected_value=SERVICE_STATE_ACTIVE,
            validation_description=f"Service {service_name} is active",
            timeout=timeout,
            polling_sleep_time=polling_sleep_time,
        )

    def validate_system_health(self, timeout: int = 600, polling_sleep_time: int = 15, ignored_check_names: Optional[list[str]] = None) -> None:
        """Wait for 'system health-query' to report all checks OK.

        Polls 'system health-query' until every check passes. This catches conditions the alarm list
        does not reflect - notably "All hosts have current configurations" can still be Fail (host
        out-of-date config) after the corresponding alarm has already cleared, and can take several
        minutes to reconcile. No dwell is used; a single fully-OK result is sufficient.

        Args:
            timeout (int): Maximum time in seconds to wait for all checks to pass. Defaults to 600.
            polling_sleep_time (int): Seconds between polls. Defaults to 15.
            ignored_check_names (Optional[list[str]]): health-query check names whose failure is ignored. Defaults to None.
        """
        health_query_keywords = SystemHealthQueryKeywords(self.ssh_connection)
        ignored = ignored_check_names or []

        def is_system_health_all_ok() -> bool:
            failed_checks = [check for check in health_query_keywords.get_health_status().get_failed_checks() if check.get_check_name() not in ignored]
            if not failed_checks:
                return True
            failed = ", ".join(f"{check.get_check_name()} ({check.get_status()})" for check in failed_checks)
            get_logger().log_info(f"System health-query not fully OK yet. Failing checks: {failed}.")
            return False

        validate_equals_with_retry(
            function_to_execute=is_system_health_all_ok,
            expected_value=True,
            validation_description="System health-query reports all checks OK",
            timeout=timeout,
            polling_sleep_time=polling_sleep_time,
        )

    def validate_pods_health(self, namespace: str | None = None) -> bool:
        """Function to validate the health of all pods in the cluster

        Args:
           namespace (str | None): Namespace to check the pods in. If None, the default namespace will be used.

        Returns:
            bool: True if pod is in expected status else False.
        """
        healthy_status = ["Running", "Succeeded", "Completed"]
        return KubectlGetPodsKeywords(self.ssh_connection).wait_for_pods_to_reach_status(expected_status=healthy_status, namespace=namespace, timeout=300)

    def validate_no_alarms(self, excluded_alarm_ids: Optional[list[str]] = None) -> None:
        """Function to validate no alarms are present in the cluster

        Args:
            excluded_alarm_ids (Optional[list[str]]): Alarm IDs that are expected and do not fail the check. Defaults to None.
        """
        alarm_list_keywords = AlarmListKeywords(self.ssh_connection)
        # A rook-ceph (re)apply on a freshly deployed subcloud can hold alarm 750.004 for ~13 minutes.
        alarm_list_keywords.set_timeout_in_seconds(1800)
        alarm_list_keywords.wait_for_all_alarms_cleared(transient_alarm_ids=excluded_alarm_ids)

    def validate_apps_health_and_applied(self):
        """Function to validate all apps are healthy and applied.

        Validates that every application currently listed is in a healthy status. On systems with a
        ceph storage backend configured, also waits for platform-integ-apps to be present and
        'applied'. This closes a post-deploy race where the health check could pass before
        platform-integ-apps has been uploaded and applied (it is applied asynchronously after the
        rest of the platform settles).
        """
        healthy_status = ["applied", "uploaded"]
        app_list_keywords = SystemApplicationListKeywords(self.ssh_connection)

        # Wait for the asynchronously-applied platform-integ-apps FIRST. It re-applies after the
        # platform settles and can still be transitioning (e.g. 'applying') when the health check
        # runs, which is common right after a restore since the subcloud reaches deploy-complete
        # and is managed before the app finishes. Waiting here first prevents the blanket
        # validate_all_apps_status check below from failing on a transient 'applying' state.
        if self._is_platform_integ_apps_expected():
            get_logger().log_info(f"Storage backend configured; waiting for {PLATFORM_INTEG_APPS_NAME} to reach 'applied'")

            # platform-integ-apps is applied asynchronously after the platform settles and may not be
            # present yet, so wait for it to appear and reach 'applied' rather than reading it once.
            def get_platform_integ_apps_status() -> str:
                if not app_list_keywords.is_app_present(PLATFORM_INTEG_APPS_NAME):
                    return "not-present"
                return app_list_keywords.get_system_application_list().get_application(PLATFORM_INTEG_APPS_NAME).get_status()

            validate_equals_with_retry(
                function_to_execute=get_platform_integ_apps_status,
                expected_value="applied",
                validation_description=f"Application {PLATFORM_INTEG_APPS_NAME} is applied",
                timeout=1800,
                polling_sleep_time=15,
                failure_values=["apply-failed", "upload-failed"],
            )
        else:
            get_logger().log_info(f"No storage backend requiring {PLATFORM_INTEG_APPS_NAME} is configured; skipping its check")

        # Now validate every app is in a healthy end state. Poll rather than checking once so any
        # remaining app still finishing its transition is waited out instead of failing immediately.
        app_list_keywords.validate_all_apps_status(healthy_status, timeout=1800, polling_sleep_time=15)

    def _is_platform_integ_apps_expected(self) -> bool:
        """Determine whether platform-integ-apps should be present on this system.

        platform-integ-apps is pulled in by the ceph storage backend. On systems with no ceph backend
        (e.g. no storage), the application legitimately never appears and must not be waited on.

        Returns:
            bool: True if the ceph storage backend is configured; False otherwise.
        """
        storage_backends = SystemStorageBackendKeywords(self.ssh_connection).get_system_storage_backend_list()
        return storage_backends.is_backend_configured(CEPH_STORAGE_BACKEND)

    def validate_hosts_health(self, timeout: int = 1800, polling_sleep_time: int = 30):
        """Function to validate all hosts are deployed and healthy.

        Waits for every host to reach availability 'available', administrative 'unlocked', and
        operational 'enabled'. On a fresh deploy a second controller may still be coming up, so this
        polls rather than checking once. This must run before the pod health check so pods are only
        evaluated after their hosts are ready.

        Args:
            timeout (int): Maximum time in seconds to wait for each host attribute. Defaults to 1800.
            polling_sleep_time (int): Seconds between polls. Defaults to 30.
        """
        host_names = [host.get_host_name() for host in SystemHostListKeywords(self.ssh_connection).get_system_host_list().get_hosts()]

        for host_name in host_names:
            validate_equals_with_retry(
                function_to_execute=lambda hn=host_name: SystemHostListKeywords(self.ssh_connection).get_system_host_list().get_host(hn).get_availability(),
                expected_value="available",
                validation_description=f"Host {host_name} availability is available",
                timeout=timeout,
                polling_sleep_time=polling_sleep_time,
            )
            validate_equals_with_retry(
                function_to_execute=lambda hn=host_name: SystemHostListKeywords(self.ssh_connection).get_system_host_list().get_host(hn).get_administrative(),
                expected_value="unlocked",
                validation_description=f"Host {host_name} administrative is unlocked",
                timeout=timeout,
                polling_sleep_time=polling_sleep_time,
            )
            validate_equals_with_retry(
                function_to_execute=lambda hn=host_name: SystemHostListKeywords(self.ssh_connection).get_system_host_list().get_host(hn).get_operational(),
                expected_value="enabled",
                validation_description=f"Host {host_name} operational is enabled",
                timeout=timeout,
                polling_sleep_time=polling_sleep_time,
            )
