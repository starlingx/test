"""Verify the cluster stays up while each standby controller is locked in turn."""

from typing import Dict, List

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than_or_equal, validate_str_contains
from keywords.ceph.ceph_status_keywords import CephStatusKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_show_keywords import SystemHostShowKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.cloud_platform.system.kubernetes.etcd_keywords import EtcdKeywords
from keywords.cloud_platform.system.registry.system_registry_image_delete_keywords import SystemRegistryImageDeleteKeywords
from keywords.cloud_platform.system.registry.system_registry_image_list_keywords import SystemRegistryImageListKeywords
from keywords.cloud_platform.system.registry.system_registry_image_tags_keywords import SystemRegistryImageTagsKeywords
from keywords.docker.images.docker_sync_images_keywords import DockerSyncImagesKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.files.kubectl_file_apply_keywords import KubectlFileApplyKeywords
from keywords.k8s.pods.kubectl_delete_pods_keywords import KubectlDeletePodsKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.secret.kubectl_create_secret_keywords import KubectlCreateSecretsKeywords
from keywords.k8s.secret.kubectl_delete_secret_keywords import KubectlDeleteSecretsKeywords

WORKLOAD_LABEL = "app=multiplex-workload"
WORKLOAD_SECRET = "multiplex-workload-secret"


def get_nodes_running_workload(ssh_connection: SSHConnection) -> List[str]:
    """Get the nodes that have a running workload pod.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.

    Returns:
        List[str]: Sorted node names.
    """
    pods = KubectlGetPodsKeywords(ssh_connection).get_pods(namespace="default", label=WORKLOAD_LABEL)
    return sorted(pod.get_node() for pod in pods.get_pods_with_status("Running"))


def deploy_workload(request: FixtureRequest, ssh_connection: SSHConnection) -> None:
    """Deploy one workload pod on every controller and register its removal.

    Args:
        request (FixtureRequest): Request used to register the finalizers.
        ssh_connection (SSHConnection): SSH connection to the active controller.
    """
    yaml_path = "/home/sysadmin/multiplex_workload.yaml"
    docker_sync_keywords = DockerSyncImagesKeywords(ssh_connection)
    file_keywords = FileKeywords(ssh_connection)
    registry_images = SystemRegistryImageListKeywords(ssh_connection).get_registry_image_list().get_image_names()
    image_was_in_registry = "busybox" in registry_images and "1.36.1" in SystemRegistryImageTagsKeywords(ssh_connection).get_image_tags("busybox").get_tag_names()

    def remove_workload_image() -> None:
        get_logger().log_teardown_step("Remove the workload image")
        docker_sync_keywords.remove_image_from_manifest("busybox", "1.36.1", "stx-sanity")
        if not image_was_in_registry:
            SystemRegistryImageDeleteKeywords(ssh_connection).delete_registry_image("busybox", "1.36.1")

    request.addfinalizer(remove_workload_image)

    def remove_workload_files() -> None:
        get_logger().log_teardown_step("Remove the workload registry secret and file")
        KubectlDeleteSecretsKeywords(ssh_connection).cleanup_secret(WORKLOAD_SECRET, "default")
        file_keywords.delete_file(yaml_path)

    request.addfinalizer(remove_workload_files)

    get_logger().log_setup_step("Copy the workload image to the local registry")
    local_registry = ConfigurationManager.get_docker_config().get_local_registry()
    KubectlCreateSecretsKeywords(ssh_connection).create_secret_for_registry(local_registry, WORKLOAD_SECRET)
    docker_sync_keywords.sync_image_from_manifest("busybox", "1.36.1", "stx-sanity")
    file_keywords.upload_file(get_stx_resource_path("resources/cloud_platform/multiplex/multiplex_workload.yaml"), yaml_path)

    def delete_workload() -> None:
        get_logger().log_teardown_step("Delete the workload")
        KubectlDeletePodsKeywords(ssh_connection).delete_from_yaml(yaml_path)

    request.addfinalizer(delete_workload)

    get_logger().log_setup_step("Deploy one workload pod on every controller")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(yaml_path)
    validate_equals_with_retry(lambda: get_nodes_running_workload(ssh_connection), ["controller-0", "controller-1", "controller-2"], "A workload pod runs on every controller", timeout=600)


def get_workload_restart_counts(ssh_connection: SSHConnection, excluded_host: str) -> Dict[str, int]:
    """Get the restart count of every workload pod outside one host.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        excluded_host (str): Host whose pods are ignored.

    Returns:
        Dict[str, int]: Restart count of each pod, keyed by pod name.
    """
    kubectl_get_pods_keywords = KubectlGetPodsKeywords(ssh_connection)
    pods = kubectl_get_pods_keywords.get_pods(namespace="default", label=WORKLOAD_LABEL).get_pods()
    return {pod.get_name(): kubectl_get_pods_keywords.get_pod_restart_count(pod.get_name(), "default") for pod in pods if pod.get_node() != excluded_host}


def validate_cluster_with_locked_controller(ssh_connection: SSHConnection, locked_host: str, restart_counts: Dict[str, int]) -> None:
    """Validate that the cluster services stay up while one controller is locked.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        locked_host (str): Name of the locked controller.
        restart_counts (Dict[str, int]): Restart counts of the other workload pods before the lock.
    """
    KubectlGetPodsKeywords(ssh_connection).wait_for_kubernetes_api_available()

    etcd_keywords = EtcdKeywords(ssh_connection)
    active_controller = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    member_list = etcd_keywords.get_member_list(etcd_keywords.get_controller_endpoint(active_controller))
    healthy_count = etcd_keywords.get_endpoint_health(member_list.get_client_urls()).get_healthy_count()
    validate_greater_than_or_equal(healthy_count, 2, f"etcd keeps quorum while {locked_host} is locked")

    monitor_count = CephStatusKeywords(ssh_connection).ceph_status().get_ceph_mon_count()
    validate_greater_than_or_equal(monitor_count, 2, f"Ceph monitors answer while {locked_host} is locked")

    validate_equals(get_workload_restart_counts(ssh_connection, locked_host), restart_counts, f"Workload pods outside {locked_host} are unchanged")


def get_unit_numbers(ssh_connection: SSHConnection) -> List[int]:
    """Get the unit number of each of the three controllers.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.

    Returns:
        List[int]: Unit numbers of controller-0, controller-1 and controller-2.
    """
    system_host_show_keywords = SystemHostShowKeywords(ssh_connection)
    return [system_host_show_keywords.get_system_host_show_output(f"controller-{index}").get_system_host_show_object().get_unit_number() for index in range(3)]


@mark.p0
@mark.lab_is_multiplex
@mark.lab_is_aio
@mark.lab_has_rook_ceph
def test_multiplex_lock_unlock_each_standby_controller(request: FixtureRequest) -> None:
    """Verify the cluster stays up while each standby controller is locked in turn.

    Preconditions:
        - All three controllers are unlocked, enabled and available
        - Ceph health is OK

    Setup:
        - Copy the workload image to the local registry
        - Deploy one workload pod on every controller

    Test Steps:
        1. Check a lock of the active controller is rejected
        2. Swact to the other Service Manager controller
        3. Lock the standby Service Manager controller and check the cluster stays up
        4. Unlock the standby Service Manager controller
        5. Lock controller-2 without a swact and check the cluster stays up
        6. Unlock controller-2
        7. Check every etcd member is healthy
        8. Check the controllers still have the unit numbers 0, 1 and 2

    Teardown:
        - Unlock any controller left locked
        - Restore the original active controller
        - Delete the workload
        - Remove the workload registry secret and file
        - Remove the workload image

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    system_host_swact_keywords = SystemHostSwactKeywords(ssh_connection)
    system_host_lock_keywords = SystemHostLockKeywords(ssh_connection)
    original_active = system_host_list_keywords.get_active_controller().get_host_name()
    mate = "controller-1" if original_active == "controller-0" else "controller-0"

    deploy_workload(request, ssh_connection)

    def restore_active_controller() -> None:
        get_logger().log_teardown_step("Restore the original active controller")
        system_host_swact_keywords.wait_for_services_settled()
        system_host_swact_keywords.ensure_controller_is_active(original_active)

    request.addfinalizer(restore_active_controller)

    def unlock_original_active() -> None:
        get_logger().log_teardown_step(f"Unlock {original_active} if it is locked")
        system_host_lock_keywords.ensure_host_unlocked(original_active)

    request.addfinalizer(unlock_original_active)

    def unlock_controller_2() -> None:
        get_logger().log_teardown_step("Unlock controller-2 if it is locked")
        system_host_lock_keywords.ensure_host_unlocked("controller-2")

    request.addfinalizer(unlock_controller_2)

    get_logger().log_test_case_step("Check a lock of the active controller is rejected")
    error = system_host_lock_keywords.lock_host_with_error(original_active)
    validate_str_contains(error, "Can not lock an active controller", "Lock of the active controller is rejected")

    get_logger().log_test_case_step("Swact to the other Service Manager controller")
    system_host_swact_keywords.host_swact()
    system_host_swact_keywords.wait_for_services_settled()
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), mate, f"{mate} is active")

    get_logger().log_test_case_step("Lock the standby Service Manager controller and check the cluster stays up")
    restart_counts = get_workload_restart_counts(ssh_connection, original_active)
    system_host_lock_keywords.lock_host(original_active)
    validate_cluster_with_locked_controller(ssh_connection, original_active, restart_counts)

    get_logger().log_test_case_step("Unlock the standby Service Manager controller")
    system_host_lock_keywords.unlock_host(original_active)
    validate_equals_with_retry(lambda: get_nodes_running_workload(ssh_connection), ["controller-0", "controller-1", "controller-2"], "A workload pod runs on every controller", timeout=600)

    get_logger().log_test_case_step("Lock controller-2 without a swact and check the cluster stays up")
    restart_counts = get_workload_restart_counts(ssh_connection, "controller-2")
    system_host_lock_keywords.lock_host("controller-2")
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), mate, "Locking controller-2 does not swact")
    validate_cluster_with_locked_controller(ssh_connection, "controller-2", restart_counts)

    get_logger().log_test_case_step("Unlock controller-2")
    system_host_lock_keywords.unlock_host("controller-2")

    get_logger().log_test_case_step("Check every etcd member is healthy")
    etcd_keywords = EtcdKeywords(ssh_connection)
    member_list = etcd_keywords.get_member_list(etcd_keywords.get_controller_endpoint(mate))
    validate_equals_with_retry(lambda: etcd_keywords.get_endpoint_health(member_list.get_client_urls()).get_healthy_count(), 3, "All etcd endpoints are healthy", timeout=300)

    get_logger().log_test_case_step("Check the controllers still have the unit numbers 0, 1 and 2")
    validate_equals(get_unit_numbers(ssh_connection), [0, 1, 2], "The controllers keep their unit numbers after lock and unlock")
