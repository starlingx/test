"""Enroll a subcloud after the platform certificates have expired.

The flow runs as separate executions, with the same number of days (91, 364 or 720):
    1. test_cert_expiry_central_cloud_forward_<days>_days_and_recover: move the central cloud
       clock forward, then recover its expired certificates
    2. test_cert_expiry_subcloud_forward_<days>_days_and_enroll: move the factory subcloud
       clock forward, then enroll it
    3. test_cert_expiry_restore_real_time: set the central cloud and subcloud clocks back to the
       real time, when the lab is no longer needed in the forwarded state

The tests are destructive and each continues from the state the previous one leaves. None of
them restores the clocks in teardown. Each forward test sets the clock to <days> days after the
real time (the test runner's clock) in a single change, so a host left forward or back by an
earlier run does not need to be restored first.
"""

import time
from typing import Callable

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import fail, validate_equals, validate_equals_with_retry, validate_not_none
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_add_keywords import DcManagerSubcloudAddKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_manager_keywords import DcManagerSubcloudManagerKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_state_watcher_keywords import DcManagerSubcloudStateWatcherKeywords
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ntp.platform_ntp_keywords import PlatformNtpKeywords
from keywords.cloud_platform.security.kube_cert_rotation_keywords import APISERVER_CERT, KubeCertRotationKeywords
from keywords.cloud_platform.sm.sm_keywords import SMKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_power_keywords import SystemHostPowerKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.pods.kubectl_delete_pods_keywords import KubectlDeletePodsKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.linux.date.date_keywords import DateKeywords
from keywords.linux.hwclock.hwclock_keywords import HwClockKeywords
from keywords.linux.kernel.kernel_keywords import KernelKeywords
from keywords.linux.systemctl.systemctl_keywords import SystemCTLKeywords
from keywords.linux.user.password_expiry_keywords import PasswordExpiryKeywords
from keywords.openssl.openssl_keywords import OpenSSLKeywords

PASSWORD_MAX_DAYS = 99999
SECONDS_PER_DAY = 24 * 60 * 60
# The standby controller can take over 7 minutes to reach power-off, close to the 600 second default.
POWER_OFF_TIMEOUT_SECONDS = 900
# The clocks keep running between the set and the read-back, so allow this much drift (seconds) when verifying them.
CLOCK_TOLERANCE_SECONDS = 600
# How long to keep trying to log in after the reboot, and how often. The platform does not recover with
# expired certificates, so the login uses the controller's own IP, which does not depend on platform services.
REBOOT_LOGIN_TIMEOUT_SECONDS = 1800
REBOOT_LOGIN_POLL_SECONDS = 30
# The subcloud is not logged in to after its reboot (its account may have expired); the central cloud pings it.
SUBCLOUD_REBOOT_DOWN_TIMEOUT_SECONDS = 600
SUBCLOUD_REBOOT_UP_TIMEOUT_SECONDS = 1800
SUBCLOUD_REBOOT_POLL_SECONDS = 15

# Certificate recovery on the central cloud.
# Leaf certificates kube-cert-rotation.sh renews; each must be valid at the forwarded time afterwards.
RENEWED_LEAF_CERTS = [
    APISERVER_CERT,
    "/etc/kubernetes/pki/apiserver-etcd-client.crt",
    "/etc/kubernetes/pki/front-proxy-client.crt",
    "/etc/etcd/etcd-client.crt",
    "/etc/etcd/etcd-server.crt",
]
CERT_RECOVERY_WORK_DIR = "/tmp/kubelet-cert-recovery"
KUBELET_CERT_DAYS = 365
KUBELET_CERT_EXTENSIONS = "v3_req"
# How long to wait for kubectl to answer after the certificates are reloaded before rebooting instead.
KUBE_API_RECOVERY_TIMEOUT_SECONDS = 180
KUBE_API_RECOVERY_POLL_SECONDS = 15
KUBE_API_AFTER_REBOOT_TIMEOUT_SECONDS = 900
RESTARTED_POD_NAMESPACES = ["cert-manager", "flux-helm", "kube-system"]
POD_READY_STATUSES = ["Running", "Completed"]
POD_READY_TIMEOUT_SECONDS = 600
POD_READY_POLL_SECONDS = 20

# Enrollment of the subcloud after its clock was moved forward.
# NTP alarm raised on the subcloud, whose NTP was disabled to move its clock forward.
NTP_ALARM_ID = "100.114"
ENROLL_COMPLETE_TIMEOUT_SECONDS = 4800
ENROLL_ONLINE_TIMEOUT_SECONDS = 900
SUBCLOUD_MANAGE_TIMEOUT_SECONDS = 60


def _move_central_cloud_time_forward(days_forward: int) -> None:
    """Prepare the central cloud, move the active controller's clock forward and reboot it.

    Args:
        days_forward (int): Number of days to move the clock forward.
    """
    system_controller_ssh = LabConnectionKeywords().get_active_controller_ssh()
    host_list_keywords = SystemHostListKeywords(system_controller_ssh)
    active_controller = host_list_keywords.get_active_controller().get_host_name()
    # The other controller, found by name rather than by the 'Controller-Standby' personality:
    # a controller that is already locked and powered off may no longer report that personality.
    other_controllers = [host.get_host_name() for host in host_list_keywords.get_system_host_list().get_controllers() if host.get_host_name() != active_controller]
    validate_equals(len(other_controllers), 1, f"The central cloud has exactly one controller besides {active_controller} (found: {other_controllers})")
    standby_controller = other_controllers[0]

    get_logger().log_test_case_step(f"Lock the standby controller {standby_controller}")
    # Check the administrative state only: SystemHostLockKeywords.is_host_locked() also requires the
    # host to be online, so it reports a locked, powered-off controller as not locked.
    standby_administrative = host_list_keywords.get_system_host_list().get_host(standby_controller).get_administrative()
    if standby_administrative == "locked":
        get_logger().log_info(f"{standby_controller} is already locked, not locking it again")
    else:
        SystemHostLockKeywords(system_controller_ssh).lock_host(standby_controller)
    validate_equals(host_list_keywords.get_system_host_list().get_host(standby_controller).get_administrative(), "locked", f"{standby_controller} administrative state")

    get_logger().log_test_case_step(f"Power off the standby controller {standby_controller}")
    power_keywords = SystemHostPowerKeywords(system_controller_ssh)
    if power_keywords.is_host_powered_off(standby_controller):
        get_logger().log_info(f"{standby_controller} is already powered off, not powering it off again")
    else:
        power_keywords.host_power_off(standby_controller, timeout=POWER_OFF_TIMEOUT_SECONDS)
    validate_equals(power_keywords.is_host_powered_off(standby_controller), True, f"{standby_controller} is powered off")

    lab_config = ConfigurationManager.get_lab_config()
    user_name = lab_config.get_admin_credentials().get_user_name()
    controller_ip = lab_config.get_node(active_controller).get_ip()
    _disable_ntp(system_controller_ssh, active_controller)
    _disable_password_expiry(system_controller_ssh, active_controller, user_name)
    target_time = _set_clock_forward(system_controller_ssh, active_controller, days_forward)

    get_logger().log_test_case_step(f"Reboot {active_controller} so it boots with the forwarded clock")
    logged_in_connection = _reboot_and_log_in(system_controller_ssh, active_controller, user_name, controller_ip, lambda: LabConnectionKeywords().get_ssh_for_hostname(active_controller))
    system_time_after_reboot = int(DateKeywords(logged_in_connection).get_current_epochtime())
    validate_equals(system_time_after_reboot >= target_time, True, f"System clock of {active_controller} is still forward after the reboot (epoch {system_time_after_reboot}, target {target_time})")


def _move_factory_subcloud_time_forward(days_forward: int) -> None:
    """Move the clock of controller-0 forward on the factory-installed subcloud in the lab config.

    As in the enrollment tests, the subcloud is chosen by the lab config: use a lab config that
    declares only the target subcloud (for example a per-subcloud config). The setup is destructive,
    so a config that declares more than one subcloud is rejected instead of changing all of them.

    The subcloud is reached at its factory IP with its factory credentials, because it is not
    enrolled yet. Subclouds are simplex, so there is no standby controller to lock or power off.

    Args:
        days_forward (int): Number of days to move the clock forward.
    """
    lab_config = ConfigurationManager.get_lab_config()
    subcloud_names = lab_config.get_subcloud_names()
    validate_equals(len(subcloud_names), 1, f"The lab config declares exactly one subcloud to set up (declared: {subcloud_names}); use a lab config that lists only the target subcloud")
    subcloud_name = subcloud_names[0]

    get_logger().log_test_case_step(f"Connect to {subcloud_name} at its factory IP")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_factory_ssh(subcloud_name, require_connected=True)
    host_label = f"{subcloud_name} controller-0"
    factory_ip = lab_config.get_subcloud(subcloud_name).get_factory_ip()
    _disable_ntp(subcloud_ssh, host_label)

    # The password and account expiry keep their factory settings: enrollment updates them. Once the
    # clock is forward, the account may already be expired and sudo refuses it, so the clock set,
    # the hardware clock sync and the reboot run in one sudo command, and the subcloud is not logged
    # in to again. The central cloud pings it instead, until it goes down for the reboot and comes back.
    get_logger().log_test_case_step(f"Set the system and hardware clock of {host_label} to {days_forward} days after the real time and schedule a reboot")
    target_time = _get_target_time(subcloud_ssh, host_label, days_forward)
    HwClockKeywords(subcloud_ssh).set_clock_and_schedule_reboot(target_time)
    system_time = int(DateKeywords(subcloud_ssh).get_current_epochtime())
    validate_equals(abs(system_time - target_time) <= CLOCK_TOLERANCE_SECONDS, True, f"System clock of {host_label} is at the target time (epoch {system_time}, target {target_time})")

    get_logger().log_test_case_step(f"Wait from the central cloud for {host_label} to reboot and come back")
    lab_connection_keywords = LabConnectionKeywords()
    validate_equals_with_retry(
        lambda: lab_connection_keywords.ping_host(factory_ip),
        False,
        f"{host_label} at {factory_ip} stops answering ping for the reboot",
        timeout=SUBCLOUD_REBOOT_DOWN_TIMEOUT_SECONDS,
        polling_sleep_time=SUBCLOUD_REBOOT_POLL_SECONDS,
    )
    validate_equals_with_retry(
        lambda: lab_connection_keywords.ping_host(factory_ip),
        True,
        f"{host_label} at {factory_ip} answers ping after the reboot",
        timeout=SUBCLOUD_REBOOT_UP_TIMEOUT_SECONDS,
        polling_sleep_time=SUBCLOUD_REBOOT_POLL_SECONDS,
    )


def _set_clock_to_real_time(ssh_connection: SSHConnection, host_label: str, real_time: int) -> None:
    """Set a host's system and hardware clock to the real time and verify the system clock.

    Args:
        ssh_connection (SSHConnection): Connection to the host.
        host_label (str): Name of the host, used in log messages.
        real_time (int): The real time, in epoch seconds.
    """
    HwClockKeywords(ssh_connection).set_clock_to_epochtime(real_time)
    system_time = int(DateKeywords(ssh_connection).get_current_epochtime())
    validate_equals(abs(system_time - real_time) <= CLOCK_TOLERANCE_SECONDS, True, f"System clock of {host_label} is back at the real time (epoch {system_time}, real time {real_time})")


def _get_target_time(ssh_connection: SSHConnection, host_label: str, days_forward: int) -> int:
    """Get the time to set on a host: the real time plus days_forward days.

    The target is computed from the real time (the test runner's clock), not from the host's
    clock, so a host left forward or back by an earlier run is set straight to the right date
    with a single clock change.

    Args:
        ssh_connection (SSHConnection): Connection to the host.
        host_label (str): Name of the host, used in log messages.
        days_forward (int): Number of days after the real time to set the clock to.

    Returns:
        int: The target time, in epoch seconds.
    """
    real_time = int(time.time())
    host_time = int(DateKeywords(ssh_connection).get_current_epochtime())
    target_time = real_time + days_forward * SECONDS_PER_DAY
    host_offset_days = round((host_time - real_time) / SECONDS_PER_DAY, 1)
    change_days = round((target_time - host_time) / SECONDS_PER_DAY, 1)
    direction = "forward" if change_days >= 0 else "back"
    get_logger().log_info(f"Clock of {host_label} is {host_offset_days} days from the real time (epoch {host_time}, real time {real_time}); moving it {direction} {abs(change_days)} days to {days_forward} days after the real time (epoch {target_time})")
    return target_time


def _disable_ntp(ssh_connection: SSHConnection, host_label: str) -> None:
    """Stop and disable NTP on a controller so a forwarded clock is not corrected.

    Args:
        ssh_connection (SSHConnection): Connection to the controller.
        host_label (str): Name of the controller, used in log messages.
    """
    get_logger().log_test_case_step(f"Disable NTP on {host_label} so the forwarded clock is not corrected")
    ntp_keywords = PlatformNtpKeywords(ssh_connection)
    ntp_keywords.disable_ntp()
    validate_equals(ntp_keywords.is_ntp_running(), False, f"NTP is stopped on {host_label}")
    validate_equals(ntp_keywords.is_ntp_enabled(), False, f"NTP is disabled at boot on {host_label}")
    validate_equals(ntp_keywords.is_puppet_ntp_server_included(), False, f"Puppet manifests on {host_label} no longer include the platform NTP server")


def _enable_ntp(ssh_connection: SSHConnection, host_label: str) -> None:
    """Enable and start NTP on a controller and let puppet configure the NTP server again.

    Args:
        ssh_connection (SSHConnection): Connection to the controller.
        host_label (str): Name of the controller, used in log messages.
    """
    get_logger().log_test_case_step(f"Enable NTP on {host_label} so its clock is corrected again")
    ntp_keywords = PlatformNtpKeywords(ssh_connection)
    ntp_keywords.enable_ntp()
    validate_equals(ntp_keywords.is_ntp_running(), True, f"NTP is running on {host_label}")
    validate_equals(ntp_keywords.is_ntp_enabled(), True, f"NTP is enabled at boot on {host_label}")
    validate_equals(ntp_keywords.is_puppet_ntp_server_included(), True, f"Puppet manifests on {host_label} include the platform NTP server")


def _disable_password_expiry(ssh_connection: SSHConnection, host_label: str, user_name: str) -> None:
    """Stop the login user's password and account from expiring on a central cloud controller.

    Only for the central cloud. On a subcloud, enrollment updates the password and account
    expiry, so the subcloud keeps its factory settings.

    Args:
        ssh_connection (SSHConnection): Connection to the controller.
        host_label (str): Name of the controller, used in log messages.
        user_name (str): The login user whose password and account must not expire.
    """
    get_logger().log_test_case_step(f"Stop the {user_name} password and account from expiring on {host_label}")
    password_expiry_keywords = PasswordExpiryKeywords(ssh_connection)
    # Each change is skipped if it is already in place, so a host set up by an earlier run is left as it is.
    if password_expiry_keywords.is_password_expiry_disabled(user_name, PASSWORD_MAX_DAYS):
        get_logger().log_info(f"{user_name} password and account already never expire")
    else:
        password_expiry_keywords.disable_password_expiry(user_name, PASSWORD_MAX_DAYS)
    if password_expiry_keywords.is_login_defs_pass_max_days(PASSWORD_MAX_DAYS):
        get_logger().log_info(f"{host_label} /etc/login.defs already sets PASS_MAX_DAYS {PASSWORD_MAX_DAYS}")
    else:
        password_expiry_keywords.set_login_defs_pass_max_days(PASSWORD_MAX_DAYS)

    password_aging = password_expiry_keywords.get_password_aging(user_name)
    get_logger().log_info(f"Password aging of {user_name}: {password_aging}")
    validate_equals(password_aging.get_password_expires(), "never", f"{user_name} password never expires")
    validate_equals(password_aging.get_password_inactive(), "never", f"{user_name} password never becomes inactive")
    validate_equals(password_aging.get_account_expires(), "never", f"{user_name} account never expires")
    validate_equals(password_aging.get_maximum_days(), PASSWORD_MAX_DAYS, f"{user_name} maximum password age is {PASSWORD_MAX_DAYS} days")


def _set_clock_forward(ssh_connection: SSHConnection, host_label: str, days_forward: int) -> int:
    """Set a controller's system and hardware clock to days_forward days after the real time, and verify both.

    Args:
        ssh_connection (SSHConnection): Connection to the controller.
        host_label (str): Name of the controller, used in log messages.
        days_forward (int): Number of days after the real time to set the clock to.

    Returns:
        int: The target time, in epoch seconds.
    """
    get_logger().log_test_case_step(f"Set the system and hardware clock of {host_label} to {days_forward} days after the real time")
    target_time = _get_target_time(ssh_connection, host_label, days_forward)
    hwclock_keywords = HwClockKeywords(ssh_connection)
    hwclock_keywords.set_clock_to_epochtime(target_time)
    system_time = int(DateKeywords(ssh_connection).get_current_epochtime())
    hardware_time = hwclock_keywords.get_hardware_clock_epochtime()
    validate_equals(abs(system_time - target_time) <= CLOCK_TOLERANCE_SECONDS, True, f"System clock of {host_label} is at the target time (epoch {system_time}, target {target_time})")
    validate_equals(abs(hardware_time - target_time) <= CLOCK_TOLERANCE_SECONDS, True, f"Hardware clock of {host_label} is at the target time (epoch {hardware_time}, target {target_time})")
    return target_time


def _reboot_and_log_in(
    ssh_connection: SSHConnection,
    host_label: str,
    user_name: str,
    controller_ip: str,
    connect_to_controller: Callable[[], SSHConnection],
) -> SSHConnection:
    """Reboot a controller and wait until a new login reaches it after the reboot.

    The login uses the controller's own IP, which does not depend on platform services, and
    a changed boot ID proves the connection reached the rebooted system.

    Args:
        ssh_connection (SSHConnection): Connection to the controller to reboot.
        host_label (str): Name of the controller, used in log messages.
        user_name (str): The login user, used in log messages.
        controller_ip (str): The controller's own IP, used in log messages.
        connect_to_controller (Callable[[], SSHConnection]): Opens a new SSH connection to the controller's own IP.

    Returns:
        SSHConnection: A connection opened after the reboot.
    """
    boot_id_before_reboot = KernelKeywords(ssh_connection).get_boot_id()
    get_logger().log_info(f"Boot ID of {host_label} before the reboot: {boot_id_before_reboot}")
    SystemHostRebootKeywords(ssh_connection).host_graceful_reboot_no_wait()

    get_logger().log_info(f"Waiting to log in to {host_label} at {controller_ip} as {user_name} after the reboot")
    logged_in_connections = []

    def is_logged_in_after_reboot() -> bool:
        """Open a new connection and check that it reaches the controller after the reboot.

        Returns:
            bool: True if the login works and the boot ID has changed, False otherwise.
        """
        connection = connect_to_controller()
        if not connection.is_connected:
            return False
        if KernelKeywords(connection).get_boot_id() == boot_id_before_reboot:
            connection.close()
            return False
        logged_in_connections.append(connection)
        return True

    validate_equals_with_retry(
        is_logged_in_after_reboot,
        True,
        f"{user_name} can log in to {host_label} at {controller_ip} after the reboot (the login is refused if the account has expired; see the connection errors above)",
        timeout=REBOOT_LOGIN_TIMEOUT_SECONDS,
        polling_sleep_time=REBOOT_LOGIN_POLL_SECONDS,
    )
    return logged_in_connections[0]


def _find_forwarded_controller() -> str:
    """Find the central cloud controller left running by the clock setup.

    The setup powers off the standby controller and leaves the platform down, so the
    floating IP and 'system' commands are not used. Each controller in the lab config is
    tried at its own IP, and the first one that accepts a login is used.

    Returns:
        str: Host name of the controller. Connect to it with LabConnectionKeywords.get_ssh_for_hostname().
    """
    for controller in ConfigurationManager.get_lab_config().get_controllers():
        host_name = controller.get_name()
        connection = LabConnectionKeywords().get_ssh_for_hostname(host_name)
        if connection.is_connected:
            get_logger().log_info(f"{host_name} at {controller.get_ip()} accepts a login")
            connection.close()
            return host_name
        get_logger().log_info(f"{host_name} at {controller.get_ip()} does not accept a login, trying the next controller")
    fail("No central cloud controller accepts a login at its own IP")


def _cleanup_recovery_work_dir(ssh_connection: SSHConnection) -> None:
    """Delete the working directory, which holds a copy of the K8s Root CA private key.

    Args:
        ssh_connection (SSHConnection): Connection to the controller.
    """
    get_logger().log_teardown_step(f"Delete {CERT_RECOVERY_WORK_DIR}")
    FileKeywords(ssh_connection).delete_folder_with_sudo(CERT_RECOVERY_WORK_DIR)


def _recover_central_cloud_certificates(request: FixtureRequest) -> None:
    """Recover the expired Kubernetes certificates on the central cloud controller left running by the clock setup.

    The platform is down, so the controller is reached at its own IP. The kubelet client
    certificate is signed with the K8s Root CA, which is still valid. If kubectl does not
    answer after the certificates are reloaded, the controller is rebooted.

    Args:
        request (FixtureRequest): Pytest request used to register the teardown.
    """
    get_logger().log_test_case_step("Connect to the running central cloud controller at its own IP")
    host_name = _find_forwarded_controller()
    ssh_connection = LabConnectionKeywords().get_ssh_for_hostname(host_name)
    controller_ip = ConfigurationManager.get_lab_config().get_node(host_name).get_ip()
    user_name = ConfigurationManager.get_lab_config().get_admin_credentials().get_user_name()
    controller_time = int(DateKeywords(ssh_connection).get_current_epochtime())
    get_logger().log_info(f"Clock of {host_name}: epoch {controller_time}")
    request.addfinalizer(lambda: _cleanup_recovery_work_dir(ssh_connection))

    get_logger().log_test_case_step("Recover the Kubernetes leaf certificates with kube-cert-rotation.sh")
    cert_rotation_keywords = KubeCertRotationKeywords(ssh_connection)
    cert_rotation_keywords.run_rotation_script()
    openssl_keywords = OpenSSLKeywords(ssh_connection)
    # The script can renew some certificates and fail on others, so each one is checked.
    for leaf_cert in RENEWED_LEAF_CERTS:
        not_after = openssl_keywords.get_cert_info_from_file(leaf_cert)["not_after"]
        get_logger().log_info(f"{leaf_cert} is valid until {not_after}")
        validate_equals(not_after.timestamp() > controller_time, True, f"{leaf_cert} is valid at the forwarded time of {host_name}")

    get_logger().log_test_case_step(f"Create a kubelet client certificate for {host_name} signed by the K8s Root CA")
    file_keywords = FileKeywords(ssh_connection)
    # Private (mode 700): the directory briefly holds a copy of the K8s Root CA private key.
    file_keywords.create_private_directory(CERT_RECOVERY_WORK_DIR)
    key_path = f"{CERT_RECOVERY_WORK_DIR}/{host_name}.key"
    csr_path = f"{CERT_RECOVERY_WORK_DIR}/{host_name}.csr"
    cert_path = f"{CERT_RECOVERY_WORK_DIR}/{host_name}.crt"
    ext_path = f"{CERT_RECOVERY_WORK_DIR}/{host_name}_ext.conf"
    ca_cert_path = f"{CERT_RECOVERY_WORK_DIR}/ca.crt"
    ca_key_path = f"{CERT_RECOVERY_WORK_DIR}/ca.key"
    ext_content = f"[{KUBELET_CERT_EXTENSIONS}]\nbasicConstraints = critical, CA:FALSE\nkeyUsage = critical, digitalSignature, keyEncipherment\nextendedKeyUsage = clientAuth"
    validate_equals(file_keywords.create_file_with_heredoc(ext_path, ext_content), True, f"Extensions file {ext_path} is created")
    openssl_keywords.generate_rsa_key(key_path)
    openssl_keywords.create_certificate_signing_request(key_path, csr_path, f"/O=system:nodes/CN=system:node:{host_name}")
    cert_rotation_keywords.copy_k8s_ca_readable(ca_cert_path, ca_key_path)
    openssl_keywords.sign_certificate_with_extensions(
        {"csr": csr_path, "ca_cert": ca_cert_path, "ca_key": ca_key_path, "cert": cert_path},
        ext_path,
        days=KUBELET_CERT_DAYS,
        extensions=KUBELET_CERT_EXTENSIONS,
    )
    file_keywords.delete_file(ca_key_path)
    validate_equals(openssl_keywords.check_cert_expiry(cert_path, 0), True, f"Kubelet client certificate {cert_path} is valid at the forwarded time")
    validate_equals(openssl_keywords.does_certificate_verify_against_ca(ca_cert_path, cert_path), True, f"Kubelet client certificate {cert_path} is signed by the K8s Root CA")

    get_logger().log_test_case_step(f"Install the kubelet client certificate on {host_name}")
    cert_rotation_keywords.install_kubelet_client_certificate(key_path, cert_path)

    get_logger().log_test_case_step("Reload the control plane certificates and restart kubelet, sysinv-conductor and cert-mon")
    cert_rotation_keywords.reload_control_plane_certificates()
    SystemCTLKeywords(ssh_connection).systemctl_restart("kubelet")
    sm_keywords = SMKeywords(ssh_connection)
    sm_keywords.sm_restart_safe("sysinv-conductor")
    sm_keywords.sm_restart_safe("cert-mon")

    get_logger().log_test_case_step(f"Wait for kubectl to answer on {host_name}, rebooting it if it does not answer within {KUBE_API_RECOVERY_TIMEOUT_SECONDS} seconds")
    if KubectlGetPodsKeywords(ssh_connection).is_kubernetes_api_available_within(KUBE_API_RECOVERY_TIMEOUT_SECONDS, KUBE_API_RECOVERY_POLL_SECONDS):
        get_logger().log_info("kubectl answers without a reboot")
    else:
        get_logger().log_warning(f"kubectl does not answer after {KUBE_API_RECOVERY_TIMEOUT_SECONDS} seconds, rebooting {host_name}")
        ssh_connection = _reboot_and_log_in(ssh_connection, host_name, user_name, controller_ip, lambda: LabConnectionKeywords().get_ssh_for_hostname(host_name))
        KubectlGetPodsKeywords(ssh_connection).wait_for_kubernetes_api_available(timeout=KUBE_API_AFTER_REBOOT_TIMEOUT_SECONDS)

    get_pods_keywords = KubectlGetPodsKeywords(ssh_connection)
    delete_pods_keywords = KubectlDeletePodsKeywords(ssh_connection)
    for namespace in RESTARTED_POD_NAMESPACES:
        get_logger().log_test_case_step(f"Restart the {namespace} pods on {host_name}")
        pod_names = [pod.get_name() for pod in get_pods_keywords.get_pods(namespace=namespace).get_pods_on_node(host_name)]
        get_logger().log_info(f"{namespace} pods on {host_name}: {pod_names}")
        for pod_name in pod_names:
            delete_pods_keywords.delete_pod(pod_name, namespace=namespace, ignore_not_found=True)

    for namespace in RESTARTED_POD_NAMESPACES:
        get_logger().log_test_case_step(f"Verify the {namespace} pods on {host_name} are running")
        validate_equals_with_retry(
            lambda ns=namespace: [pod.get_name() for pod in get_pods_keywords.get_pods(namespace=ns).get_pods_on_node(host_name) if pod.get_status() not in POD_READY_STATUSES],
            [],
            f"All {namespace} pods on {host_name} are in {POD_READY_STATUSES}",
            timeout=POD_READY_TIMEOUT_SECONDS,
            polling_sleep_time=POD_READY_POLL_SECONDS,
        )


def _enroll_subcloud_after_clock_forward() -> None:
    """Enroll the factory-installed subcloud after its clock was moved forward.

    Nothing logs in to the subcloud before enrollment: with its clock forward, its password
    or account may have expired, and enrollment recovers them. After enrollment the health
    check runs, except that the NTP alarm is expected because NTP was disabled for the clock
    change. The lab config must declare only the target subcloud.
    """
    get_logger().log_test_case_step("Read the subcloud deployment assets")
    subcloud_names = ConfigurationManager.get_lab_config().get_subcloud_names()
    validate_equals(len(subcloud_names), 1, f"The lab config declares exactly one subcloud to enroll (declared: {subcloud_names}); use a lab config that lists only the target subcloud")
    subcloud_name = subcloud_names[0]
    assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
    system_controller_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step(f"Enroll {subcloud_name}")
    DcManagerSubcloudAddKeywords(system_controller_ssh).dcmanager_subcloud_add_enroll(
        subcloud_name=subcloud_name,
        bootstrap_values=assets.get_bootstrap_file(),
        install_values=assets.get_install_file(),
        deploy_config_file=assets.get_deployment_config_file(),
    )

    get_logger().log_test_case_step(f"Wait for the enroll of {subcloud_name} to complete and the subcloud to be online")
    DcManagerSubcloudStateWatcherKeywords(system_controller_ssh).wait_for_enroll_complete_and_online(subcloud_name, ENROLL_COMPLETE_TIMEOUT_SECONDS, ENROLL_ONLINE_TIMEOUT_SECONDS)

    get_logger().log_test_case_step(f"Check the health of {subcloud_name}, ignoring the NTP alarm {NTP_ALARM_ID}")
    HealthKeywords(LabConnectionKeywords().get_subcloud_ssh(subcloud_name)).validate_healty_cluster(excluded_alarm_ids=[NTP_ALARM_ID])

    get_logger().log_test_case_step(f"Manage {subcloud_name}")
    manage_output = DcManagerSubcloudManagerKeywords(system_controller_ssh).get_dcmanager_subcloud_manage(subcloud_name, SUBCLOUD_MANAGE_TIMEOUT_SECONDS)
    validate_not_none(manage_output, f"{subcloud_name} is managed")


@mark.p2
@mark.lab_has_subcloud
@mark.lab_has_standby_controller
def test_cert_expiry_central_cloud_forward_91_days_and_recover(request: FixtureRequest):
    """Move the central cloud clock forward 91 days and recover its expired certificates.

    First execution of the expired certificate enroll flow. The second execution is
    test_cert_expiry_subcloud_forward_91_days_and_enroll. The clock is not set back in
    teardown; test_cert_expiry_restore_real_time does that.

    Preconditions:
        - The central cloud has a standby controller and is healthy
        - The test runner's clock is at the real time

    Setup:
        - None

    Test Steps:
        1. Lock the standby controller
        2. Power off the standby controller
        3. Disable NTP on the active controller and stop puppet from configuring the NTP server
        4. Stop the admin user's password and account from expiring
        5. Set the active controller's system and hardware clock to 91 days after the real time, in one change
        6. Reboot the active controller, log in at its own IP and verify the clock is still forward
        7. Connect to the running central cloud controller at its own IP
        8. Recover the Kubernetes leaf certificates with kube-cert-rotation.sh and verify each is valid
        9. Create a kubelet client certificate signed by the K8s Root CA
        10. Install the kubelet client certificate
        11. Reload the control plane certificates and restart kubelet, sysinv-conductor and cert-mon
        12. Wait for kubectl to answer, rebooting the controller if it does not
        13. Restart the cert-manager pods on the controller
        14. Restart the flux-helm pods on the controller
        15. Restart the kube-system pods on the controller
        16. Verify the cert-manager pods on the controller are running
        17. Verify the flux-helm pods on the controller are running
        18. Verify the kube-system pods on the controller are running

    Teardown:
        - Delete the certificate working directory, which holds a copy of the K8s Root CA
    """
    _move_central_cloud_time_forward(91)
    _recover_central_cloud_certificates(request)


@mark.p2
@mark.lab_has_subcloud
@mark.lab_has_standby_controller
def test_cert_expiry_central_cloud_forward_364_days_and_recover(request: FixtureRequest):
    """Move the central cloud clock forward 364 days and recover its expired certificates.

    First execution of the expired certificate enroll flow. The second execution is
    test_cert_expiry_subcloud_forward_364_days_and_enroll. The clock is not set back in
    teardown; test_cert_expiry_restore_real_time does that.

    Preconditions:
        - The central cloud has a standby controller and is healthy
        - The test runner's clock is at the real time

    Setup:
        - None

    Test Steps:
        1. Lock the standby controller
        2. Power off the standby controller
        3. Disable NTP on the active controller and stop puppet from configuring the NTP server
        4. Stop the admin user's password and account from expiring
        5. Set the active controller's system and hardware clock to 364 days after the real time, in one change
        6. Reboot the active controller, log in at its own IP and verify the clock is still forward
        7. Connect to the running central cloud controller at its own IP
        8. Recover the Kubernetes leaf certificates with kube-cert-rotation.sh and verify each is valid
        9. Create a kubelet client certificate signed by the K8s Root CA
        10. Install the kubelet client certificate
        11. Reload the control plane certificates and restart kubelet, sysinv-conductor and cert-mon
        12. Wait for kubectl to answer, rebooting the controller if it does not
        13. Restart the cert-manager pods on the controller
        14. Restart the flux-helm pods on the controller
        15. Restart the kube-system pods on the controller
        16. Verify the cert-manager pods on the controller are running
        17. Verify the flux-helm pods on the controller are running
        18. Verify the kube-system pods on the controller are running

    Teardown:
        - Delete the certificate working directory, which holds a copy of the K8s Root CA
    """
    _move_central_cloud_time_forward(364)
    _recover_central_cloud_certificates(request)


@mark.p2
@mark.lab_has_subcloud
@mark.lab_has_standby_controller
def test_cert_expiry_central_cloud_forward_720_days_and_recover(request: FixtureRequest):
    """Move the central cloud clock forward 720 days and recover its expired certificates.

    First execution of the expired certificate enroll flow. The second execution is
    test_cert_expiry_subcloud_forward_720_days_and_enroll. The clock is not set back in
    teardown; test_cert_expiry_restore_real_time does that.

    Preconditions:
        - The central cloud has a standby controller and is healthy
        - The test runner's clock is at the real time

    Setup:
        - None

    Test Steps:
        1. Lock the standby controller
        2. Power off the standby controller
        3. Disable NTP on the active controller and stop puppet from configuring the NTP server
        4. Stop the admin user's password and account from expiring
        5. Set the active controller's system and hardware clock to 720 days after the real time, in one change
        6. Reboot the active controller, log in at its own IP and verify the clock is still forward
        7. Connect to the running central cloud controller at its own IP
        8. Recover the Kubernetes leaf certificates with kube-cert-rotation.sh and verify each is valid
        9. Create a kubelet client certificate signed by the K8s Root CA
        10. Install the kubelet client certificate
        11. Reload the control plane certificates and restart kubelet, sysinv-conductor and cert-mon
        12. Wait for kubectl to answer, rebooting the controller if it does not
        13. Restart the cert-manager pods on the controller
        14. Restart the flux-helm pods on the controller
        15. Restart the kube-system pods on the controller
        16. Verify the cert-manager pods on the controller are running
        17. Verify the flux-helm pods on the controller are running
        18. Verify the kube-system pods on the controller are running

    Teardown:
        - Delete the certificate working directory, which holds a copy of the K8s Root CA
    """
    _move_central_cloud_time_forward(720)
    _recover_central_cloud_certificates(request)


@mark.p2
@mark.lab_has_subcloud
def test_cert_expiry_subcloud_forward_91_days_and_enroll():
    """Move the factory subcloud clock forward 91 days and enroll it.

    Second execution of the expired certificate enroll flow, after
    test_cert_expiry_central_cloud_forward_91_days_and_recover. The lab config must
    declare only the target subcloud. It is reached at its factory IP for the clock change and
    not logged in to again until it is enrolled. Its password and account expiry are not changed,
    because enrollment updates them. The clocks are not set back in teardown;
    test_cert_expiry_restore_real_time does that.

    Preconditions:
        - The central cloud certificates were recovered by test_cert_expiry_central_cloud_forward_91_days_and_recover
        - The subcloud is factory-installed
        - The test runner's clock is at the real time

    Setup:
        - None

    Test Steps:
        1. Connect to the subcloud at its factory IP
        2. Disable NTP on controller-0 and stop puppet from configuring the NTP server
        3. Set controller-0's system and hardware clock to 91 days after the real time and schedule a reboot, in one sudo command
        4. Wait, by ping from the central cloud, for controller-0 to go down and come back
        5. Read the subcloud deployment assets
        6. Enroll the subcloud from the system controller
        7. Wait for the enroll to complete and the subcloud to be online
        8. Check the subcloud health, ignoring the NTP alarm
        9. Manage the subcloud

    Teardown:
        - None
    """
    _move_factory_subcloud_time_forward(91)
    _enroll_subcloud_after_clock_forward()


@mark.p2
@mark.lab_has_subcloud
def test_cert_expiry_subcloud_forward_364_days_and_enroll():
    """Move the factory subcloud clock forward 364 days and enroll it.

    Second execution of the expired certificate enroll flow, after
    test_cert_expiry_central_cloud_forward_364_days_and_recover. The lab config must
    declare only the target subcloud. It is reached at its factory IP for the clock change and
    not logged in to again until it is enrolled. Its password and account expiry are not changed,
    because enrollment updates them. The clocks are not set back in teardown;
    test_cert_expiry_restore_real_time does that.

    Preconditions:
        - The central cloud certificates were recovered by test_cert_expiry_central_cloud_forward_364_days_and_recover
        - The subcloud is factory-installed
        - The test runner's clock is at the real time

    Setup:
        - None

    Test Steps:
        1. Connect to the subcloud at its factory IP
        2. Disable NTP on controller-0 and stop puppet from configuring the NTP server
        3. Set controller-0's system and hardware clock to 364 days after the real time and schedule a reboot, in one sudo command
        4. Wait, by ping from the central cloud, for controller-0 to go down and come back
        5. Read the subcloud deployment assets
        6. Enroll the subcloud from the system controller
        7. Wait for the enroll to complete and the subcloud to be online
        8. Check the subcloud health, ignoring the NTP alarm
        9. Manage the subcloud

    Teardown:
        - None
    """
    _move_factory_subcloud_time_forward(364)
    _enroll_subcloud_after_clock_forward()


@mark.p2
@mark.lab_has_subcloud
def test_cert_expiry_subcloud_forward_720_days_and_enroll():
    """Move the factory subcloud clock forward 720 days and enroll it.

    Second execution of the expired certificate enroll flow, after
    test_cert_expiry_central_cloud_forward_720_days_and_recover. The lab config must
    declare only the target subcloud. It is reached at its factory IP for the clock change and
    not logged in to again until it is enrolled. Its password and account expiry are not changed,
    because enrollment updates them. The clocks are not set back in teardown;
    test_cert_expiry_restore_real_time does that.

    Preconditions:
        - The central cloud certificates were recovered by test_cert_expiry_central_cloud_forward_720_days_and_recover
        - The subcloud is factory-installed
        - The test runner's clock is at the real time

    Setup:
        - None

    Test Steps:
        1. Connect to the subcloud at its factory IP
        2. Disable NTP on controller-0 and stop puppet from configuring the NTP server
        3. Set controller-0's system and hardware clock to 720 days after the real time and schedule a reboot, in one sudo command
        4. Wait, by ping from the central cloud, for controller-0 to go down and come back
        5. Read the subcloud deployment assets
        6. Enroll the subcloud from the system controller
        7. Wait for the enroll to complete and the subcloud to be online
        8. Check the subcloud health, ignoring the NTP alarm
        9. Manage the subcloud

    Teardown:
        - None
    """
    _move_factory_subcloud_time_forward(720)
    _enroll_subcloud_after_clock_forward()


@mark.p2
@mark.lab_has_subcloud
def test_cert_expiry_restore_real_time():
    """Set the central cloud and subcloud clocks back to the real time.

    Third execution of the expired certificate enroll flow, run when the lab is no longer
    needed in the forwarded state. The system and hardware clocks are set back, then NTP is
    enabled again on each controller. The standby controller and the certificates are left
    as they are. The test runner's clock is the real time. The central cloud is set back first, so a subcloud that cannot be
    reached does not leave the central cloud forward. The lab config must declare only the
    target subcloud.

    Preconditions:
        - The test runner's clock is at the real time

    Setup:
        - None

    Test Steps:
        1. Set the central cloud controller clock back to the real time
        2. Enable NTP on the central cloud controller
        3. Set the subcloud clock back to the real time
        4. Enable NTP on the subcloud

    Teardown:
        - None
    """
    subcloud_names = ConfigurationManager.get_lab_config().get_subcloud_names()
    validate_equals(len(subcloud_names), 1, f"The lab config declares exactly one subcloud to restore (declared: {subcloud_names}); use a lab config that lists only the target subcloud")
    subcloud_name = subcloud_names[0]

    get_logger().log_test_case_step("Set the central cloud controller clock back to the real time")
    host_name = _find_forwarded_controller()
    central_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
    _set_clock_to_real_time(central_ssh, host_name, int(time.time()))
    _enable_ntp(central_ssh, host_name)

    get_logger().log_test_case_step(f"Set the {subcloud_name} clock back to the real time")
    # The enrolled credentials work if the enroll completed; otherwise the subcloud is still at its factory IP.
    lab_connection_keywords = LabConnectionKeywords()
    subcloud_ssh = lab_connection_keywords.get_subcloud_ssh(subcloud_name)
    if not subcloud_ssh.is_connected:
        get_logger().log_info(f"{subcloud_name} does not accept the enrolled credentials, connecting at its factory IP")
        subcloud_ssh = lab_connection_keywords.get_subcloud_factory_ssh(subcloud_name, require_connected=True)
    _set_clock_to_real_time(subcloud_ssh, f"{subcloud_name} controller-0", int(time.time()))
    _enable_ntp(subcloud_ssh, f"{subcloud_name} controller-0")
