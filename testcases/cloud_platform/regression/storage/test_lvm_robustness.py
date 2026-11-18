import os

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import (
    validate_equals,
    validate_equals_with_retry,
    validate_greater_than,
    validate_greater_than_or_equal,
    validate_less_than_or_equal,
    validate_not_equals,
    validate_str_contains,
)
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.system_application_abort_keywords import SystemApplicationAbortKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.application.system_application_show_keywords import SystemApplicationShowKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_lvg_keywords import SystemHostLvgKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.cloud_platform.system.storage.system_storage_backend_keywords import SystemStorageBackendKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.files.kubectl_file_delete_keywords import KubectlFileDeleteKeywords
from keywords.k8s.pods.kubectl_apply_pods_keywords import KubectlApplyPodsKeywords
from keywords.k8s.pods.kubectl_delete_pods_keywords import KubectlDeletePodsKeywords
from keywords.k8s.pods.kubectl_exec_in_pods_keywords import KubectlExecInPodsKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pvc.kubectl_get_pvc_keywords import KubectlGetPvcKeywords
from keywords.linux.lvm.lvs_keywords import LvsKeywords

# Common constants, shared by all lvm-csi scenarios (cgts-vg and dedicated VG).
LVM_CSI_APP = "lvm-csi"
# Maximum time (seconds) for the lvm-csi application to reach 'applied'; the apply can start minutes after the volume group change.
APP_APPLY_TIMEOUT = 1200
LVM_CSI_POOL = "lvmcsi-pool"
TOPOLVM_NAMESPACE = "topolvm-system"
REMOTE_DIR = "/home/sysadmin"
# topolvm pod name prefixes. The scheduler is only deployed on multi-node systems.
TOPOLVM_POD_PREFIXES = ["lvm-csi-topolvm-controller", "lvm-csi-topolvm-lvmd", "lvm-csi-topolvm-node", "lvm-csi-topolvm-scheduler"]
# Constants specific to the cgts-vg (shared VG) scenario.
LVM_VG = "cgts-vg"
# PVC/Pod workload for the cgts-vg scenario (names, local resource manifests and remote paths).
CGTS_VG_WORKLOAD = {
    "pvc_name": "lvm-pvc-cgts-vg",
    "pvc_resource": "resources/cloud_platform/storage/lvm_csi/lvm-pvc-cgts-vg.yaml",
    "pvc_yaml_path": f"{REMOTE_DIR}/lvm-pvc-cgts-vg.yaml",
    "pod_name": "lvm-pod-cgts-vg",
    "pod_resource": "resources/cloud_platform/storage/lvm_csi/lvm-pod-cgts-vg.yaml",
    "pod_yaml_path": f"{REMOTE_DIR}/lvm-pod-cgts-vg.yaml",
}
# File written to the PVC before the host operation and checked after the pod is redeployed (mounted at '/mnt1').
NODE_LOCAL_MARKER_FILE = "/mnt1/node-local-marker.txt"
# Expected content of the data file.
NODE_LOCAL_MARKER_CONTENT = "node-local-marker"
# Reboot tests: pod template pinned to a node (TopoLVM volumes are node-local); reuses the CGTS_VG_WORKLOAD names.
CGTS_VG_PINNED_POD_TEMPLATE = "resources/cloud_platform/storage/lvm_csi/lvm-pod-cgts-vg-node-pinned.yaml"
# PVC + Pod created after the reboot to prove provisioning still works.
POST_REBOOT_WORKLOAD = {
    "pvc_name": "lvm-post-reboot-pvc-cgts-vg",
    "pod_name": "lvm-post-reboot-pod-cgts-vg",
    "template": "resources/cloud_platform/storage/lvm_csi/lvm-pvc-pod-cgts-vg-post-reboot.yaml",
    "yaml_path": f"{REMOTE_DIR}/lvm-pvc-pod-cgts-vg-post-reboot.yaml",
}
# The per-node topolvm pods that must rejoin after the host reboots (node plugin and lvmd).
TOPOLVM_NODE_POD_PREFIXES = ["lvm-csi-topolvm-node", "lvm-csi-topolvm-lvmd"]
# Maximum time (seconds) for the host to come back unlocked/enabled/available in the teardown.
HOST_REBOOT_TIMEOUT = 1800
# Maximum time (seconds) for the teardown to unlock a host left locked by a failed run.
HOST_UNLOCK_ACCEPTED_TIMEOUT = 900
# Maximum time (seconds) for the node-pinned pod to be Running and its PVC Bound.
POD_CREATE_TIMEOUT = 300
# Maximum time (seconds) for a redeployed or post-reboot pod to be Running and the new PVC Bound.
WORKLOAD_READY_TIMEOUT = 600
# Maximum time and poll interval (seconds) for the topolvm node plugin and lvmd pods to rejoin after a reboot.
TOPOLVM_NODE_PODS_TIMEOUT = 900
TOPOLVM_NODE_PODS_POLL_INTERVAL = 15
# Teardown: maximum time and poll interval (seconds) for the lvm-csi application to reach a state.
APP_STATE_TIMEOUT = 600
APP_STATE_POLL_INTERVAL = 15
# Teardown: maximum time and poll interval (seconds) for the 'lvm' storage backend to be deleted.
BACKEND_DELETE_TIMEOUT = 300
BACKEND_DELETE_POLL_INTERVAL = 10


def _setup_lvm() -> list:
    """
    Perform the lvm-csi test setup and capture the active alarms snapshot.

    - Validate that all hosts are healthy
    - Validate the 'lvm-csi' application is in the initial 'uploaded' state
    - Validate the 'lvm' storage backend is not already configured
    - Capture a snapshot of the active alarms

    Returns:
        list: the snapshot of active alarms captured before the test.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    health_keywords = HealthKeywords(ssh_connection)
    application_show_keywords = SystemApplicationShowKeywords(ssh_connection)
    system_storage_backend_keywords = SystemStorageBackendKeywords(ssh_connection)
    alarm_list_keywords = AlarmListKeywords(ssh_connection)

    get_logger().log_setup_step("Validating that all hosts are healthy")
    health_keywords.validate_hosts_health()

    get_logger().log_setup_step(f"Validate the '{LVM_CSI_APP}' application is in the initial 'uploaded' state")
    app_status = application_show_keywords.get_system_application_show(LVM_CSI_APP).get_system_application_object().get_status()
    validate_equals(app_status, "uploaded", f"'{LVM_CSI_APP}' application should be in the 'uploaded' state before the test.")

    get_logger().log_setup_step("Validate the 'lvm' storage backend is not already configured")
    is_lvm_configured = system_storage_backend_keywords.get_system_storage_backend_list().is_backend_configured("lvm")
    validate_equals(is_lvm_configured, False, "'lvm' backend should not be configured before the test.")

    get_logger().log_setup_step("Capture a snapshot of the active alarms")
    alarms_before = alarm_list_keywords.alarm_list()

    return alarms_before


def _apply_lvm_csi_cgts_vg(pool_size: int | None = None) -> None:
    """
    - Add the 'lvm' storage backend
    - Capture the cgts-vg total size before assigning the lvm-csi function
    - Add the 'lvm-csi' function to the cgts-vg local volume group (optionally setting the thin pool size)
    - Wait for the 'lvm-csi' application to be applied
    - Verify the 'lvmcsi-pool' thin pool exists
    - Verify the cgts-vg attributes (name, state, function, type, pool size)
    - Verify the cgts-vg available size dropped to ~50% after provisioning the thin pool (default pool size only)

    Args:
        pool_size (int | None): optional thin pool size in GiB to set while assigning the lvm-csi function
            ('-s' option, in the same host-lvg-modify call). When None, the thin pool defaults to
            ~50% of the VG; when set, the pool is provisioned at the requested size and that exact
            size is validated instead of the ~50% available-size drop.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    system_storage_backend_keywords = SystemStorageBackendKeywords(ssh_connection)
    system_host_lvg_keywords = SystemHostLvgKeywords(ssh_connection)
    application_show_keywords = SystemApplicationShowKeywords(ssh_connection)
    lvs_keywords = LvsKeywords(ssh_connection)
    active_controller = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()

    get_logger().log_test_case_step("Add 'lvm' as storage backend")
    if not system_storage_backend_keywords.get_system_storage_backend_list().is_backend_configured("lvm"):
        system_storage_backend_keywords.system_storage_backend_add(backend="lvm", confirmed=True)
    validate_equals(system_storage_backend_keywords.get_system_storage_backend_list().is_backend_configured("lvm"), True, "'lvm' backend should be configured.")

    get_logger().log_test_case_step(f"Capture the '{LVM_VG}' available size before assigning the lvm-csi function")
    avail_size_before = float(system_host_lvg_keywords.get_system_host_lvg_show(active_controller, LVM_VG).get_system_host_lvg().get_avail_size())

    if pool_size is not None:
        get_logger().log_test_case_step(f"Verify '{LVM_VG}' has at least {pool_size} GiB available before assigning the lvm-csi function (available {avail_size_before} GiB).")
        validate_greater_than_or_equal(avail_size_before, pool_size, f"'{LVM_VG}' available size (GiB) should be at least the requested pool size.")
        get_logger().log_test_case_step(f"Add the '{LVM_CSI_APP}' function to '{LVM_VG}' with a {pool_size} GiB thin pool size in a single operation on {active_controller}")
    else:
        get_logger().log_test_case_step(f"Add the '{LVM_CSI_APP}' function to '{LVM_VG}' on {active_controller}")
    system_host_lvg_keywords.system_host_lvg_modify(host_id=active_controller, lvg_name=LVM_VG, lvm_function="lvm-csi", lvm_pool_size=pool_size)

    get_logger().log_test_case_step(f"Wait for the '{LVM_CSI_APP}' application to be applied")
    application_show_keywords.validate_app_progress_contains(LVM_CSI_APP, "completed")
    application_show_keywords.validate_app_status(LVM_CSI_APP, "applied", timeout=APP_APPLY_TIMEOUT)

    get_logger().log_test_case_step(f"Verify the '{LVM_CSI_POOL}' thin pool exists")
    lvmcsi_pool = lvs_keywords.get_lvs().get_logical_volume(LVM_CSI_POOL)
    validate_equals(lvmcsi_pool.is_thin_pool(), True, f"'{LVM_CSI_POOL}' should be a thin pool.")

    get_logger().log_test_case_step(f"Verify the '{LVM_VG}' local volume group attributes on {active_controller}.")
    lvg = system_host_lvg_keywords.get_system_host_lvg_show(active_controller, LVM_VG).get_system_host_lvg()
    validate_equals(lvg.get_lvg_name(), LVM_VG, f"LVG Name should be '{LVM_VG}'.")
    validate_equals(lvg.get_state(), "provisioned", f"'{LVM_VG}' state should be 'provisioned'.")
    validate_equals(lvg.get_lvm_function(), "lvm-csi", f"'{LVM_VG}' function should be 'lvm-csi'.")
    validate_equals(lvg.get_lvm_type(), "thin", f"'{LVM_VG}' type should be 'thin'.")
    pool_size_after = lvg.get_lvm_pool_size()
    validate_greater_than(pool_size_after, 0, f"'{LVM_VG}' lvm_pool_size should be greater than 0.")

    if pool_size is not None:
        # The thin pool size is set synchronously by host-lvg-modify, so the lvg read above already
        # reflects it; validate the pool size captured in 'pool_size_after' directly.
        get_logger().log_test_case_step(f"Verify the '{LVM_VG}' lvm_pool_size reflects the requested {pool_size} GiB.")
        validate_equals(pool_size_after, pool_size, f"'{LVM_VG}' lvm_pool_size should be {pool_size} GiB, got {pool_size_after}.")

        get_logger().log_test_case_step(f"Verify the '{LVM_CSI_POOL}' actual size (lvs) reflects the requested {pool_size} GiB.")
        # The thin pool is provisioned together with the (synchronous) pool-size change, so read its
        # actual size once and validate it matches the requested size (within a 1 GiB tolerance).
        pool_lsize = lvs_keywords.get_lvs().get_logical_volume(LVM_CSI_POOL).get_lsize_gib()
        validate_greater_than_or_equal(pool_lsize, pool_size - 1, f"'{LVM_CSI_POOL}' actual size (GiB) should be at least {pool_size - 1} GiB (requested {pool_size} GiB).")
        validate_less_than_or_equal(pool_lsize, pool_size + 1, f"'{LVM_CSI_POOL}' actual size (GiB) should be at most {pool_size + 1} GiB (requested {pool_size} GiB).")
    else:
        get_logger().log_test_case_step(f"Verify the '{LVM_VG}' available size dropped to ~50% after provisioning the thin pool.")

        def is_avail_size_halved() -> bool:
            # sysinv updates the VG available size asynchronously, so poll until it drops to ~50% (with tolerance).
            current_avail_size = float(system_host_lvg_keywords.get_system_host_lvg_show(active_controller, LVM_VG).get_system_host_lvg().get_avail_size())
            remaining_ratio = (current_avail_size / avail_size_before) if avail_size_before else 0
            get_logger().log_info(f"'{LVM_VG}' available size is {current_avail_size} GiB (was {avail_size_before} GiB, ratio {remaining_ratio:.2%}).")
            return 0.45 <= remaining_ratio <= 0.55

        validate_equals_with_retry(is_avail_size_halved, True, f"'{LVM_VG}' available size to drop to ~50% of {avail_size_before} GiB", timeout=300, polling_sleep_time=10)


def _verify_topolvm_pods_running(ssh_connection: SSHConnection) -> None:
    """
    Verify that the topolvm-system pods (including topolvm-scheduler) are Running.

    Args:
        ssh_connection (SSHConnection): the active controller SSH connection.
    """
    kubectl_get_pods_keywords = KubectlGetPodsKeywords(ssh_connection)

    get_logger().log_test_case_step(f"Verify the pods in '{TOPOLVM_NAMESPACE}' are Running.")
    kubectl_get_pods_keywords.wait_for_pods_to_reach_status("Running", pod_names=TOPOLVM_POD_PREFIXES, namespace=TOPOLVM_NAMESPACE, timeout=300)


def _create_and_verify_pvc_and_pod(ssh_connection: SSHConnection, workload: dict) -> None:
    """
    Create the PVC and Pod, then verify the Pod is Running and the PVC is Bound.

    Args:
        ssh_connection (SSHConnection): the active controller SSH connection.
        workload (dict): the PVC/Pod workload to apply, with keys 'pvc_name', 'pvc_resource',
            'pvc_yaml_path', 'pod_name', 'pod_resource' and 'pod_yaml_path' (e.g. CGTS_VG_WORKLOAD).
    """
    file_keywords = FileKeywords(ssh_connection)
    kubectl_apply_keywords = KubectlApplyPodsKeywords(ssh_connection)
    kubectl_get_pods_keywords = KubectlGetPodsKeywords(ssh_connection)
    kubectl_get_pvc_keywords = KubectlGetPvcKeywords(ssh_connection)

    get_logger().log_test_case_step("Create the LVM PVC.")
    file_keywords.upload_file(get_stx_resource_path(workload["pvc_resource"]), workload["pvc_yaml_path"])
    kubectl_apply_keywords.apply_from_yaml(workload["pvc_yaml_path"])

    get_logger().log_test_case_step("Create the Pod that writes to the PVC.")
    file_keywords.upload_file(get_stx_resource_path(workload["pod_resource"]), workload["pod_yaml_path"])
    kubectl_apply_keywords.apply_from_yaml(workload["pod_yaml_path"])

    get_logger().log_test_case_step("Verify the Pod is Running and the PVC is Bound.")
    kubectl_get_pods_keywords.wait_for_pods_to_reach_status("Running", pod_names=[workload["pod_name"]], namespace="default", timeout=300)
    kubectl_get_pvc_keywords.wait_for_pvcs_to_reach_status("Bound", pvc_names=[workload["pvc_name"]], namespace="default", timeout=300)


def _verify_no_new_alarms(ssh_connection: SSHConnection, alarms_before: list) -> None:
    """
    Verify that no new alarms appeared since the snapshot taken during setup.

    Args:
        ssh_connection (SSHConnection): the active controller SSH connection.
        alarms_before (list): the snapshot of active alarms captured during setup.
    """
    get_logger().log_test_case_step("Verify no new alarms appeared during the test.")
    alarm_list_keywords = AlarmListKeywords(ssh_connection)
    alarm_list_keywords.set_timeout_in_seconds(300)
    alarm_list_keywords.wait_for_all_alarms_cleared_excluding(excluded_alarms=alarms_before, stable_checks=3, tolerate_query_failure=True)


def _recover_host(host_name: str | None) -> None:
    """
    Unlock the operated-on host if a failed run left it locked, then wait for it to be unlocked/enabled/available.

    Args:
        host_name (str | None): the host the test locked, rebooted or swacted away from, or None if the test
            did not get far enough to record it (nothing to do).
    """
    if host_name is None:
        return

    system_host_lock_keywords = SystemHostLockKeywords(LabConnectionKeywords().get_active_controller_ssh())
    get_logger().log_teardown_step(f"Ensure '{host_name}' is unlocked (recovery if the test failed mid-lock).")
    system_host_lock_keywords.ensure_host_unlocked(host_name, unlock_accepted_timeout=HOST_UNLOCK_ACCEPTED_TIMEOUT)
    get_logger().log_teardown_step(f"Wait for '{host_name}' to be unlocked/enabled/available (it may still be rebooting).")
    is_available = system_host_lock_keywords.wait_for_host_unlocked_no_alarm_check(host_name, unlock_wait_timeout=HOST_REBOOT_TIMEOUT)
    validate_equals(is_available, True, f"'{host_name}' should be unlocked/enabled/available before the revert.")


def _swact_back_to(provisioned_host: str | None) -> None:
    """
    Swact back to the provisioned controller if it is no longer active.

    The workload manifests (/home/sysadmin is per controller) and the cgts-vg lvm-csi function are on it.

    Args:
        provisioned_host (str | None): the controller that was active during setup, or None to do nothing.
    """
    if provisioned_host is None:
        return

    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    if SystemHostListKeywords(active_ssh).get_active_controller().get_host_name() != provisioned_host:
        get_logger().log_teardown_step(f"Swact back so '{provisioned_host}' (the provisioned controller) is active again.")
        system_host_swact_keywords = SystemHostSwactKeywords(active_ssh)
        system_host_swact_keywords.wait_for_standby_available()
        system_host_swact_keywords.ensure_controller_is_active(provisioned_host)


def _graceful_reboot_host_and_wait(active_ssh: SSHConnection, host_name: str) -> None:
    """
    Gracefully reboot an unlocked host ('sudo reboot') and wait for it to be unlocked/enabled/available.

    Args:
        active_ssh (SSHConnection): SSH connection to the active controller, used to read the uptime and poll the host.
        host_name (str): the host to reboot.
    """
    prev_uptime = SystemHostListKeywords(active_ssh).get_uptime(host_name)
    get_logger().log_info(f"'{host_name}' pre-reboot uptime: {prev_uptime}s")

    # The reboot goes over a connection to the target host; polling uses the active controller connection.
    SystemHostRebootKeywords(LabConnectionKeywords().get_ssh_for_hostname(host_name)).host_graceful_reboot_no_wait()

    is_rebooted = SystemHostRebootKeywords(active_ssh).wait_for_force_reboot(host_name, prev_uptime, HOST_REBOOT_TIMEOUT)
    validate_equals(is_rebooted, True, f"'{host_name}' should reboot and come back unlocked/enabled/available within {HOST_REBOOT_TIMEOUT}s.")


def _cleanup_workloads(extra_workloads: tuple = ()) -> None:
    """
    Delete the cgts-vg workload and any extra workloads, and wait for their Pods and PVCs to be gone.

    Manifests that were never uploaded are skipped.

    Args:
        extra_workloads (tuple): extra workloads created by the test, each a dict with the 'yaml_path',
            'pod_name' and 'pvc_name' keys (e.g. POST_REBOOT_WORKLOAD).
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    kubectl_file_delete_keywords = KubectlFileDeleteKeywords(ssh_connection)
    kubectl_get_pods_keywords = KubectlGetPodsKeywords(ssh_connection)
    kubectl_get_pvc_keywords = KubectlGetPvcKeywords(ssh_connection)

    manifest_paths = [CGTS_VG_WORKLOAD["pod_yaml_path"], CGTS_VG_WORKLOAD["pvc_yaml_path"]] + [workload["yaml_path"] for workload in extra_workloads]
    pod_names = [CGTS_VG_WORKLOAD["pod_name"]] + [workload["pod_name"] for workload in extra_workloads]
    pvc_names = [CGTS_VG_WORKLOAD["pvc_name"]] + [workload["pvc_name"] for workload in extra_workloads]

    get_logger().log_teardown_step("Delete the test Pods, PVCs and manifest files.")
    for manifest_path in manifest_paths:
        kubectl_file_delete_keywords.delete_resources_and_file(manifest_path)

    get_logger().log_teardown_step(f"Confirm the Pods {pod_names} and PVCs {pvc_names} are deleted.")
    kubectl_get_pods_keywords.wait_for_pods_to_be_deleted(namespace="default", pod_names=pod_names)
    for pvc_name in pvc_names:
        kubectl_get_pvc_keywords.wait_for_pvc_to_be_deleted(pvc_name, namespace="default")


def _revert_lvm_csi(alarms_before: list) -> None:
    """
    Revert the lvm-csi setup: reset the cgts-vg function, delete the 'lvm' backend, remove the app.

    Runs on the active controller, which must be the provisioned one (the cgts-vg function is set there).

    Args:
        alarms_before (list): the snapshot of active alarms captured during setup.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    system_host_lvg_keywords = SystemHostLvgKeywords(ssh_connection)
    system_storage_backend_keywords = SystemStorageBackendKeywords(ssh_connection)
    system_application_list_keywords = SystemApplicationListKeywords(ssh_connection)
    system_application_abort_keywords = SystemApplicationAbortKeywords(ssh_connection)
    system_application_remove_keywords = SystemApplicationRemoveKeywords(ssh_connection)
    alarm_list_keywords = AlarmListKeywords(ssh_connection)
    lvg_host = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()

    # 'host-lvg-modify -f none' is rejected while thin LVs exist.
    get_logger().log_teardown_step(f"Wait for '{LVM_VG}' thin_cur_lv to reach 0 on {lvg_host}.")
    system_host_lvg_keywords.wait_for_thin_cur_lv_zero(lvg_host, LVM_VG)

    # Only reset the function if it was actually set to 'lvm-csi' during the test.
    current_function = system_host_lvg_keywords.get_system_host_lvg_show(lvg_host, LVM_VG).get_system_host_lvg().get_lvm_function()
    if current_function == "lvm-csi":
        get_logger().log_teardown_step(f"Reset the '{LVM_VG}' function to 'none' on {lvg_host}.")
        system_host_lvg_keywords.system_host_lvg_modify(host_id=lvg_host, lvg_name=LVM_VG, lvm_function="none")
    else:
        get_logger().log_info(f"'{LVM_VG}' function is '{current_function}', no reset needed.")

    # The function reset triggers a re-apply; abort it, since 'storage-backend-delete' is rejected during an apply.
    app_status = system_application_list_keywords.get_system_application_list().get_application(LVM_CSI_APP).get_status()
    if app_status == "applying":
        get_logger().log_teardown_step(f"Abort the in-progress '{LVM_CSI_APP}' apply so the backend delete is not rejected.")
        system_application_abort_keywords.system_application_abort(LVM_CSI_APP)
        system_application_list_keywords.validate_app_status_in_list(LVM_CSI_APP, ["applied", "apply-failed"], timeout=APP_STATE_TIMEOUT, polling_sleep_time=APP_STATE_POLL_INTERVAL)

    # Delete the backend before the app: while it exists, sysinv re-applies the platform-managed app.
    get_logger().log_teardown_step("Delete the 'lvm' storage backend.")
    if system_storage_backend_keywords.get_system_storage_backend_list().is_backend_configured("lvm"):
        system_storage_backend_keywords.system_storage_backend_delete(backend="lvm")
    get_logger().log_teardown_step("Validate the 'lvm' storage backend is no longer configured.")
    validate_equals_with_retry(
        lambda: system_storage_backend_keywords.get_system_storage_backend_list().is_backend_configured("lvm"),
        False,
        "'lvm' storage backend should be deleted after teardown",
        timeout=BACKEND_DELETE_TIMEOUT,
        polling_sleep_time=BACKEND_DELETE_POLL_INTERVAL,
    )

    # With the backend gone, the app remove is not undone by a re-apply.
    app_status = system_application_list_keywords.get_system_application_list().get_application(LVM_CSI_APP).get_status()
    if app_status != "uploaded":
        get_logger().log_teardown_step(f"Remove the '{LVM_CSI_APP}' application (currently '{app_status}') back to 'uploaded'.")
        remove_input = SystemApplicationRemoveInput()
        remove_input.set_app_name(LVM_CSI_APP)
        remove_input.set_force_removal(True)
        system_application_remove_keywords.system_application_remove(remove_input)
    get_logger().log_teardown_step(f"Validate the '{LVM_CSI_APP}' application is back to 'uploaded'.")
    system_application_list_keywords.validate_app_status(LVM_CSI_APP, "uploaded", timeout=APP_STATE_TIMEOUT, polling_sleep_time=APP_STATE_POLL_INTERVAL)

    get_logger().log_teardown_step("Verify no new alarms remain after the revert.")
    alarm_list_keywords.wait_for_all_alarms_cleared_excluding(excluded_alarms=alarms_before, stable_checks=3, tolerate_query_failure=True)


def _create_workload_write_data_delete_pod(ssh_connection: SSHConnection, node_name: str | None = None) -> str:
    """
    Create the cgts-vg PVC/Pod, write data into the PVC, then delete the pod leaving the PVC behind.

    The pod is deleted after the write, so only the PVC must survive the host operation;
    _redeploy_pod_and_verify_data recreates the pod.

    Args:
        ssh_connection (SSHConnection): the active controller SSH connection.
        node_name (str | None): if set, the pod (and so its node-local logical volume) is pinned to this node
            from the node-pinned template; if None, the unpinned static manifest is used.

    Returns:
        str: the node name the cgts-vg workload pod ran on before it was deleted.
    """
    pod_name = CGTS_VG_WORKLOAD["pod_name"]
    pvc_name = CGTS_VG_WORKLOAD["pvc_name"]
    kubectl_exec_keywords = KubectlExecInPodsKeywords(ssh_connection)
    kubectl_delete_pods_keywords = KubectlDeletePodsKeywords(ssh_connection)
    kubectl_get_pods_keywords = KubectlGetPodsKeywords(ssh_connection)

    if node_name is None:
        _create_and_verify_pvc_and_pod(ssh_connection, CGTS_VG_WORKLOAD)
    else:
        file_keywords = FileKeywords(ssh_connection)
        kubectl_apply_keywords = KubectlApplyPodsKeywords(ssh_connection)
        kubectl_get_pvc_keywords = KubectlGetPvcKeywords(ssh_connection)

        get_logger().log_test_case_step("Create the LVM PVC.")
        file_keywords.upload_file(get_stx_resource_path(CGTS_VG_WORKLOAD["pvc_resource"]), CGTS_VG_WORKLOAD["pvc_yaml_path"])
        kubectl_apply_keywords.apply_from_yaml(CGTS_VG_WORKLOAD["pvc_yaml_path"])

        get_logger().log_test_case_step(f"Create the '{pod_name}' pod pinned to '{node_name}' (TopoLVM volumes are node-local).")
        template_variables = {"node_name": node_name, "pod_name": pod_name, "pvc_name": pvc_name}
        pod_yaml_path = file_keywords.generate_file_from_template(get_stx_resource_path(CGTS_VG_PINNED_POD_TEMPLATE), template_variables, os.path.basename(CGTS_VG_WORKLOAD["pod_yaml_path"]), REMOTE_DIR)
        kubectl_apply_keywords.apply_from_yaml(pod_yaml_path)

        get_logger().log_test_case_step("Verify the Pod is Running and the PVC is Bound.")
        kubectl_get_pods_keywords.wait_for_pods_to_reach_status("Running", pod_names=[pod_name], namespace="default", timeout=POD_CREATE_TIMEOUT)
        kubectl_get_pvc_keywords.wait_for_pvcs_to_reach_status("Bound", pvc_names=[pvc_name], namespace="default", timeout=POD_CREATE_TIMEOUT)

    get_logger().log_test_case_step(f"Record the node the '{pod_name}' pod (and its logical volume) is on.")
    node_before = kubectl_get_pods_keywords.get_pods(namespace="default").get_pod(pod_name).get_node()
    get_logger().log_info(f"'{pod_name}' is scheduled on '{node_before}'; its lvm-csi logical volume is node-local to it.")
    if node_name is not None:
        validate_equals(node_before, node_name, f"'{pod_name}' should be scheduled on '{node_name}', the node it was pinned to.")

    get_logger().log_test_case_step(f"Write data to '{NODE_LOCAL_MARKER_FILE}' in the PVC and sync it.")
    kubectl_exec_keywords.write_file_in_pod(pod_name, NODE_LOCAL_MARKER_FILE, NODE_LOCAL_MARKER_CONTENT)

    get_logger().log_test_case_step(f"Delete the '{pod_name}' pod, keeping the '{pvc_name}' PVC (the pod does not survive the host operation).")
    kubectl_delete_pods_keywords.delete_pod(pod_name, namespace="default")
    kubectl_get_pods_keywords.wait_for_pods_to_be_deleted(namespace="default", pod_names=[pod_name])

    return node_before


def _redeploy_pod_and_verify_data(node_before: str) -> None:
    """
    Redeploy the cgts-vg pod onto the surviving PVC and verify the data written before the operation is intact.

    Uses the current active controller SSH and uploads the pod manifest again if it is missing (after a
    swact). The 'lvmcsi-pool' is not checked: TopoLVM only shows it in 'lvs' while an LV uses it.

    Args:
        node_before (str): the node the workload pod ran on before the operation (used only for logging).
    """
    pod_name = CGTS_VG_WORKLOAD["pod_name"]

    # The active role may have changed.
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    file_keywords = FileKeywords(ssh_connection)
    kubectl_apply_keywords = KubectlApplyPodsKeywords(ssh_connection)
    kubectl_get_pods_keywords = KubectlGetPodsKeywords(ssh_connection)
    kubectl_exec_keywords = KubectlExecInPodsKeywords(ssh_connection)

    # /home/sysadmin is per controller: after a swact the manifest is missing, so upload it again.
    if not file_keywords.file_exists(CGTS_VG_WORKLOAD["pod_yaml_path"]):
        get_logger().log_info(f"'{CGTS_VG_WORKLOAD['pod_yaml_path']}' is not on the current active controller (swact); uploading it again.")
        file_keywords.upload_file(get_stx_resource_path(CGTS_VG_WORKLOAD["pod_resource"]), CGTS_VG_WORKLOAD["pod_yaml_path"])

    get_logger().log_test_case_step(f"Redeploy the '{pod_name}' pod onto the surviving PVC (it ran on '{node_before}' before the operation).")
    kubectl_apply_keywords.apply_from_yaml(CGTS_VG_WORKLOAD["pod_yaml_path"])
    kubectl_get_pods_keywords.wait_for_pods_to_reach_status("Running", pod_names=[pod_name], namespace="default", timeout=WORKLOAD_READY_TIMEOUT)

    get_logger().log_test_case_step(f"Verify the data file '{NODE_LOCAL_MARKER_FILE}' survived in the PVC with its original content.")
    read_content = kubectl_exec_keywords.read_file_in_pod(pod_name, NODE_LOCAL_MARKER_FILE)
    validate_str_contains(read_content, NODE_LOCAL_MARKER_CONTENT, f"'{NODE_LOCAL_MARKER_FILE}' content should match the data written before the host operation")


def _verify_topolvm_node_pods_running() -> None:
    """Verify the topolvm node plugin and lvmd pods (including the recovered host's) are Running again."""
    get_logger().log_test_case_step("Verify the topolvm node plugin and lvmd pods are Running again.")
    KubectlGetPodsKeywords(LabConnectionKeywords().get_active_controller_ssh()).wait_for_pods_to_reach_status("Running", pod_names=TOPOLVM_NODE_POD_PREFIXES, namespace=TOPOLVM_NAMESPACE, poll_interval=TOPOLVM_NODE_PODS_POLL_INTERVAL, timeout=TOPOLVM_NODE_PODS_TIMEOUT)


def _verify_cgts_vg_thin_pool_recovered(host_name: str) -> None:
    """
    Verify the 'lvmcsi-pool' thin pool and the cgts-vg volume group are re-detected on a host after a reboot.

    - Verify the 'lvmcsi-pool' thin pool exists on the host (lvs)
    - Verify 'system host-lvg-show' reports cgts-vg as provisioned, function lvm-csi, type thin

    Args:
        host_name (str): the host that was rebooted (it must carry the cgts-vg lvm-csi function).
    """
    get_logger().log_test_case_step(f"Verify the '{LVM_CSI_POOL}' thin pool is re-detected on '{host_name}'.")
    LvsKeywords(LabConnectionKeywords().get_ssh_for_hostname(host_name)).wait_for_logical_volume(LVM_CSI_POOL, vg_name=LVM_VG, thin_pool=True)

    get_logger().log_test_case_step(f"Verify the '{LVM_VG}' local volume group is re-detected on '{host_name}'.")
    lvg = SystemHostLvgKeywords(LabConnectionKeywords().get_active_controller_ssh()).get_system_host_lvg_show(host_name, LVM_VG).get_system_host_lvg()
    validate_equals(lvg.get_lvg_name(), LVM_VG, f"LVG Name should be '{LVM_VG}'.")
    validate_equals(lvg.get_state(), "provisioned", f"'{LVM_VG}' state should be 'provisioned' on '{host_name}'.")
    validate_equals(lvg.get_lvm_function(), "lvm-csi", f"'{LVM_VG}' function should be 'lvm-csi' on '{host_name}'.")
    validate_equals(lvg.get_lvm_type(), "thin", f"'{LVM_VG}' type should be 'thin' on '{host_name}'.")


def _create_and_verify_post_reboot_workload(node_name: str) -> None:
    """
    Create a new PVC and Pod on the cgts-vg thin storage class and verify the PVC binds.

    Proves provisioning still works after the reboot. The pod is pinned to node_name.

    Args:
        node_name (str): the node carrying the cgts-vg lvm-csi function, where the new volume must be provisioned.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    file_keywords = FileKeywords(ssh_connection)
    kubectl_apply_keywords = KubectlApplyPodsKeywords(ssh_connection)
    kubectl_get_pods_keywords = KubectlGetPodsKeywords(ssh_connection)
    kubectl_get_pvc_keywords = KubectlGetPvcKeywords(ssh_connection)
    yaml_path = POST_REBOOT_WORKLOAD["yaml_path"]

    get_logger().log_test_case_step(f"Create a new PVC '{POST_REBOOT_WORKLOAD['pvc_name']}' and Pod on the '{LVM_VG}' storage class pinned to '{node_name}'.")
    generated_yaml_path = file_keywords.generate_file_from_template(get_stx_resource_path(POST_REBOOT_WORKLOAD["template"]), {"node_name": node_name}, os.path.basename(yaml_path), os.path.dirname(yaml_path))
    kubectl_apply_keywords.apply_from_yaml(generated_yaml_path)

    get_logger().log_test_case_step("Verify the new Pod is Running and the new PVC is Bound.")
    kubectl_get_pods_keywords.wait_for_pods_to_reach_status("Running", pod_names=[POST_REBOOT_WORKLOAD["pod_name"]], namespace="default", timeout=WORKLOAD_READY_TIMEOUT)
    kubectl_get_pvc_keywords.wait_for_pvcs_to_reach_status("Bound", pvc_names=[POST_REBOOT_WORKLOAD["pvc_name"]], namespace="default", timeout=WORKLOAD_READY_TIMEOUT)


def _register_finalizers(request: FixtureRequest, alarms_before: list, extra_workloads: tuple = ()) -> None:
    """
    Register the lvm-csi revert and the workload cleanup finalizers (pytest runs finalizers last-in first-out).

    Call it right after _setup_lvm passes. A test then registers its host recovery and swact-back finalizers
    after this, so the teardown order is: host recovery, swact back, workload cleanup, lvm-csi revert. The
    manifests and the lvm-csi function live on the provisioned controller, so the revert runs last.

    Args:
        request (FixtureRequest): the pytest request fixture.
        alarms_before (list): the snapshot of active alarms captured during setup.
        extra_workloads (tuple): extra workloads created by the test (e.g. POST_REBOOT_WORKLOAD).
    """
    request.addfinalizer(lambda: _revert_lvm_csi(alarms_before))
    request.addfinalizer(lambda: _cleanup_workloads(extra_workloads))


@mark.p2
@mark.lab_is_simplex
def test_lvm_csi_host_lock_unlock_node_local_sx(request: FixtureRequest) -> None:
    """
    Validate lvm-csi data survives a host lock/unlock on AIO-SX (single-node reboot, data intact).

    Provisions lvm-csi thin on cgts-vg and reverts it in the teardown. Writes data to the PVC, deletes the
    pod, locks/unlocks controller-0 (the node reboots), then redeploys the pod and checks the data.

    Setup:
        - Validate that all hosts are healthy
        - Validate the 'lvm-csi' application is in the initial 'uploaded' state
        - Validate the 'lvm' storage backend is not already configured
        - Capture a snapshot of the active alarms

    Test Steps:
        - Add the 'lvm' storage backend and the 'lvm-csi' function to the cgts-vg local volume group
        - Wait for the 'lvm-csi' application to be applied, verify the 'lvmcsi-pool' thin pool and cgts-vg attributes
        - Create the cgts-vg PVC/Pod and record the node the pod (and its logical volume) is on
        - Write data into the PVC via the pod and sync it
        - Delete the pod (the PVC persists; the pod does not survive the lock/unlock)
        - Lock and unlock controller-0 via the lock_unlock_hosts keyword (the single node reboots)
        - Redeploy the pod onto the surviving PVC and wait for it to be Running
        - Verify the data written before the lock is still present in the PVC with its original content
        - Verify no new alarms appeared during the test

    Teardown:
        - Ensure the operated-on host is unlocked (recovery if the test failed mid-lock)
        - Delete the Pod/PVC and manifest files and confirm they are gone
        - Reset the cgts-vg function to 'none'
        - Delete the 'lvm' storage backend
        - Remove the 'lvm-csi' application (back to 'uploaded')
        - Verify no new alarms remain after the revert
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    alarms_before = _setup_lvm()

    # Register the finalizers only after setup passed. LIFO order at teardown: host recovery, swact back, workload cleanup, revert.
    _register_finalizers(request, alarms_before)
    recovery_host = None
    provisioned_host = None
    request.addfinalizer(lambda: _swact_back_to(provisioned_host))
    request.addfinalizer(lambda: _recover_host(recovery_host))

    get_logger().log_test_case_step("Record the controller that gets the lvm-csi function (the revert resets it there).")
    provisioned_host = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    _apply_lvm_csi_cgts_vg()

    node_before = _create_workload_write_data_delete_pod(ssh_connection)
    # Simplex: lock_unlock_hosts operates on the only controller, the one that carries the lvm-csi function.
    recovery_host = provisioned_host

    get_logger().log_test_case_step(f"Lock and unlock '{recovery_host}' (single-node simplex: the node reboots).")
    SystemHostLockKeywords(ssh_connection).lock_unlock_hosts()

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    _redeploy_pod_and_verify_data(node_before)
    _verify_no_new_alarms(ssh_connection, alarms_before)


@mark.p2
@mark.lab_has_standby_controller
def test_lvm_csi_host_lock_unlock_node_local_standby(request: FixtureRequest) -> None:
    """
    Validate lvm-csi is unaffected when the standby controller is locked/unlocked (data persists).

    Provisions lvm-csi thin on cgts-vg and reverts it in the teardown. Writes data to the PVC on the
    active controller, locks/unlocks the standby (no swact), then redeploys the pod and checks the data.

    Setup:
        - Validate that all hosts are healthy
        - Validate the 'lvm-csi' application is in the initial 'uploaded' state
        - Validate the 'lvm' storage backend is not already configured
        - Capture a snapshot of the active alarms

    Test Steps:
        - Add the 'lvm' storage backend and the 'lvm-csi' function to the cgts-vg local volume group
        - Wait for the 'lvm-csi' application to be applied, verify the 'lvmcsi-pool' thin pool and cgts-vg attributes
        - Verify the topolvm-system pods are Running (including topolvm-scheduler)
        - Create the cgts-vg PVC/Pod and record the node the pod (and its logical volume) is on
        - Write data into the PVC via the pod and sync it
        - Delete the pod (the PVC persists; the pod does not survive the lock/unlock)
        - Identify the standby controller and lock it (no swact; workload PVC on the active node)
        - Unlock the standby controller and wait for it to come back available
        - Verify the topolvm node plugin and lvmd pods are Running again
        - Redeploy the pod onto the surviving PVC and wait for it to be Running
        - Verify the data written before the lock is still present in the PVC with its original content
        - Verify no new alarms appeared during the test

    Teardown:
        - Ensure the operated-on host (standby) is unlocked (recovery if the test failed mid-lock)
        - Delete the Pod/PVC and manifest files and confirm they are gone
        - Reset the cgts-vg function to 'none'
        - Delete the 'lvm' storage backend
        - Remove the 'lvm-csi' application (back to 'uploaded')
        - Verify no new alarms remain after the revert
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    alarms_before = _setup_lvm()

    # Register the finalizers only after setup passed. LIFO order at teardown: host recovery, swact back, workload cleanup, revert.
    _register_finalizers(request, alarms_before)
    recovery_host = None
    provisioned_host = None
    request.addfinalizer(lambda: _swact_back_to(provisioned_host))
    request.addfinalizer(lambda: _recover_host(recovery_host))

    get_logger().log_test_case_step("Record the controller that gets the lvm-csi function (the revert resets it there).")
    provisioned_host = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    _apply_lvm_csi_cgts_vg()
    _verify_topolvm_pods_running(ssh_connection)

    node_before = _create_workload_write_data_delete_pod(ssh_connection)

    get_logger().log_test_case_step("Identify the standby controller to lock/unlock (the workload PVC is on the active controller).")
    standby_controller = SystemHostListKeywords(ssh_connection).get_standby_controller().get_host_name()
    recovery_host = standby_controller
    get_logger().log_info(f"Standby controller is '{standby_controller}'; the cgts-vg workload PVC is on '{node_before}'.")
    validate_not_equals(node_before, standby_controller, f"The cgts-vg workload PVC must not be on the standby controller '{standby_controller}' that is locked: its data would go with it.")

    system_host_lock_keywords = SystemHostLockKeywords(ssh_connection)
    get_logger().log_test_case_step(f"Lock the standby controller '{standby_controller}' (no swact; the workload PVC stays on the active node).")
    system_host_lock_keywords.lock_host(standby_controller)

    get_logger().log_test_case_step(f"Unlock the standby controller '{standby_controller}' and wait for it to come back.")
    system_host_lock_keywords.unlock_host(standby_controller)

    _verify_topolvm_node_pods_running()

    _redeploy_pod_and_verify_data(node_before)
    _verify_no_new_alarms(ssh_connection, alarms_before)


@mark.p2
@mark.lab_has_standby_controller
def test_lvm_csi_controller_swact(request: FixtureRequest) -> None:
    """
    Validate lvm-csi PVC data persists across a controller swact (topolvm-controller HA).

    Provisions lvm-csi thin on cgts-vg and reverts it in the teardown. Writes data to the PVC, deletes the
    pod, swacts to the standby, then redeploys the pod and checks the data. The teardown swacts back to
    the provisioned controller. Requires a standby controller (AIO-DX or Standard).

    Setup:
        - Validate that all hosts are healthy
        - Validate the 'lvm-csi' application is in the initial 'uploaded' state
        - Validate the 'lvm' storage backend is not already configured
        - Capture a snapshot of the active alarms

    Test Steps:
        - Add the 'lvm' storage backend and the 'lvm-csi' function to the cgts-vg local volume group
        - Wait for the 'lvm-csi' application to be applied, verify the 'lvmcsi-pool' thin pool and cgts-vg attributes
        - Verify the topolvm-system pods are Running (including topolvm-scheduler)
        - Create the cgts-vg PVC/Pod and record the node the pod (and its logical volume) is on
        - Write data into the PVC via the pod and sync it
        - Delete the pod (the PVC persists; the pod does not survive the swact)
        - Wait for the standby controller to be available, then swact the active controller
        - Redeploy the pod onto the surviving PVC and wait for it to be Running
        - Verify the data written before the swact is still present with its original content
        - Verify no new alarms appeared during the test

    Teardown:
        - Ensure the operated-on host is unlocked (recovery; a swact leaves both controllers unlocked)
        - Swact back so the provisioned controller is active again
        - Delete the Pod/PVC and manifest files and confirm they are gone
        - Reset the cgts-vg function to 'none'
        - Delete the 'lvm' storage backend
        - Remove the 'lvm-csi' application (back to 'uploaded')
        - Verify no new alarms remain after the revert
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    alarms_before = _setup_lvm()

    # Register the finalizers only after setup passed. LIFO order at teardown: host recovery, swact back, workload cleanup, revert.
    _register_finalizers(request, alarms_before)
    recovery_host = None
    # The teardown swacts back to this controller before the revert.
    provisioned_host = None
    request.addfinalizer(lambda: _swact_back_to(provisioned_host))
    request.addfinalizer(lambda: _recover_host(recovery_host))

    get_logger().log_test_case_step("Record the controller that gets the lvm-csi function (the revert resets it there).")
    provisioned_host = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    _apply_lvm_csi_cgts_vg()
    _verify_topolvm_pods_running(ssh_connection)

    node_before = _create_workload_write_data_delete_pod(ssh_connection)
    # The controller swacted away from (it becomes the standby) is the one the teardown must find unlocked.
    recovery_host = provisioned_host

    swact_keywords = SystemHostSwactKeywords(ssh_connection)

    get_logger().log_test_case_step("Wait for the standby controller to be available before the swact.")
    swact_keywords.wait_for_standby_available()

    get_logger().log_test_case_step("Swact the active controller to the standby.")
    swact_keywords.host_swact()

    _redeploy_pod_and_verify_data(node_before)
    # The old SSH session points to the standby now.
    _verify_no_new_alarms(LabConnectionKeywords().get_active_controller_ssh(), alarms_before)


@mark.p2
@mark.lab_is_simplex
def test_lvm_csi_host_graceful_reboot_sx(request: FixtureRequest) -> None:
    """
    Validate lvm-csi recovers from a graceful host reboot on AIO-SX (node plugin rejoins, VG/thin pool re-detected).

    Provisions lvm-csi thin on cgts-vg and reverts it in the teardown. Writes data to the PVC, deletes the
    pod, reboots the controller ('sudo reboot', no lock), verifies lvm-csi recovered, redeploys the pod,
    checks the data and creates a new PVC.

    Setup:
        - Validate that all hosts are healthy
        - Validate the 'lvm-csi' application is in the initial 'uploaded' state
        - Validate the 'lvm' storage backend is not already configured
        - Capture a snapshot of the active alarms

    Test Steps:
        - Add the 'lvm' storage backend and the 'lvm-csi' function to the cgts-vg local volume group
        - Wait for the 'lvm-csi' application to be applied, verify the 'lvmcsi-pool' thin pool and cgts-vg attributes
        - Create the cgts-vg PVC/Pod pinned to the controller and verify the Pod is Running and the PVC is Bound
        - Write data into the PVC via the pod and sync it, then delete the pod (the PVC persists)
        - Gracefully reboot the controller ('sudo reboot') and wait for it to be unlocked/enabled/available
        - Verify the topolvm node plugin and lvmd pods are Running again
        - Verify 'lvmcsi-pool' exists as a thin pool and cgts-vg is provisioned, function lvm-csi, type thin
        - Redeploy the pod onto the surviving PVC and verify the data written before the reboot is intact
        - Create a new PVC/Pod on the cgts-vg storage class and verify the PVC is Bound
        - Verify no new alarms appeared during the test

    Teardown:
        - Wait for the controller to be unlocked/enabled/available again
        - Delete the Pods, PVCs and manifest files
        - Reset the cgts-vg function to 'none'
        - Delete the 'lvm' storage backend
        - Remove the 'lvm-csi' application (back to 'uploaded')
        - Verify no new alarms remain after the revert
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    alarms_before = _setup_lvm()

    # Register the finalizers only after setup passed. LIFO order at teardown: host recovery, workload cleanup, revert.
    _register_finalizers(request, alarms_before, extra_workloads=(POST_REBOOT_WORKLOAD,))
    recovery_host = None
    request.addfinalizer(lambda: _recover_host(recovery_host))

    _apply_lvm_csi_cgts_vg()

    get_logger().log_test_case_step("Identify the controller to reboot (the only node on a simplex system).")
    target_host = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    recovery_host = target_host

    _create_workload_write_data_delete_pod(ssh_connection, node_name=target_host)

    get_logger().log_test_case_step(f"Gracefully reboot '{target_host}' ('sudo reboot') and wait for it to be unlocked/enabled/available.")
    _graceful_reboot_host_and_wait(LabConnectionKeywords().get_active_controller_ssh(), target_host)

    # Simplex: check the node pods and the VG on this host, but not topolvm-scheduler (not deployed).
    _verify_topolvm_node_pods_running()
    _verify_cgts_vg_thin_pool_recovered(target_host)

    _redeploy_pod_and_verify_data(target_host)

    _create_and_verify_post_reboot_workload(target_host)

    _verify_no_new_alarms(LabConnectionKeywords().get_active_controller_ssh(), alarms_before)


@mark.p2
@mark.lab_has_standby_controller
def test_lvm_csi_host_graceful_reboot_standby(request: FixtureRequest) -> None:
    """
    Validate lvm-csi is unaffected when the standby controller is gracefully rebooted (node plugin rejoins, data persists).

    Provisions lvm-csi thin on cgts-vg and reverts it in the teardown. The lvm-csi function is only on the
    active controller, so the PVC is pinned there and only the topolvm pods are checked on the rebooted
    standby. Reboots the standby ('sudo reboot', no lock), redeploys the pod, checks the data and creates
    a new PVC. Requires a standby controller (AIO-DX or Standard).

    Setup:
        - Validate that all hosts are healthy
        - Validate the 'lvm-csi' application is in the initial 'uploaded' state
        - Validate the 'lvm' storage backend is not already configured
        - Capture a snapshot of the active alarms

    Test Steps:
        - Add the 'lvm' storage backend and the 'lvm-csi' function to the cgts-vg local volume group
        - Wait for the 'lvm-csi' application to be applied, verify the 'lvmcsi-pool' thin pool and cgts-vg attributes
        - Verify the topolvm-system pods are Running (including topolvm-scheduler)
        - Identify the active and standby controllers
        - Create the cgts-vg PVC/Pod pinned to the active controller; verify the Pod is Running and the PVC is Bound
        - Write data into the PVC via the pod and sync it, then delete the pod (the PVC persists)
        - Gracefully reboot the standby controller ('sudo reboot') and wait for it to be unlocked/enabled/available
        - Verify the topolvm node plugin and lvmd pods are Running again on the standby
        - Redeploy the pod onto the surviving PVC and verify the data written before the reboot is intact
        - Create a new PVC/Pod on the cgts-vg storage class on the active controller and verify the PVC is Bound
        - Verify no new alarms appeared during the test

    Teardown:
        - Wait for the standby controller to be unlocked/enabled/available again
        - Delete the Pods, PVCs and manifest files
        - Reset the cgts-vg function to 'none'
        - Delete the 'lvm' storage backend
        - Remove the 'lvm-csi' application (back to 'uploaded')
        - Verify no new alarms remain after the revert
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    alarms_before = _setup_lvm()

    # Register the finalizers only after setup passed. LIFO order at teardown: host recovery, workload cleanup, revert.
    _register_finalizers(request, alarms_before, extra_workloads=(POST_REBOOT_WORKLOAD,))
    recovery_host = None
    request.addfinalizer(lambda: _recover_host(recovery_host))

    _apply_lvm_csi_cgts_vg()
    _verify_topolvm_pods_running(ssh_connection)

    get_logger().log_test_case_step("Identify the active controller (carries the cgts-vg lvm-csi function) and the standby controller to reboot.")
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    active_controller = system_host_list_keywords.get_active_controller().get_host_name()
    standby_controller = system_host_list_keywords.get_standby_controller().get_host_name()
    recovery_host = standby_controller
    get_logger().log_info(f"Standby controller '{standby_controller}' will be rebooted; the cgts-vg workload PVC is placed on the active controller '{active_controller}'.")

    _create_workload_write_data_delete_pod(ssh_connection, node_name=active_controller)

    get_logger().log_test_case_step(f"Gracefully reboot the standby controller '{standby_controller}' ('sudo reboot') and wait for it to be unlocked/enabled/available.")
    _graceful_reboot_host_and_wait(ssh_connection, standby_controller)

    # The standby has no cgts-vg lvm-csi function: only its topolvm pods are checked.
    _verify_topolvm_node_pods_running()
    _verify_topolvm_pods_running(LabConnectionKeywords().get_active_controller_ssh())

    _redeploy_pod_and_verify_data(active_controller)

    _create_and_verify_post_reboot_workload(active_controller)

    _verify_no_new_alarms(ssh_connection, alarms_before)
