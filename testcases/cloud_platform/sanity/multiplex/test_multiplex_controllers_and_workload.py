"""Verify a three controller multiplex system is healthy and runs workloads."""

from typing import List

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_show_keywords import SystemHostShowKeywords
from keywords.cloud_platform.system.registry.system_registry_image_delete_keywords import SystemRegistryImageDeleteKeywords
from keywords.cloud_platform.system.registry.system_registry_image_list_keywords import SystemRegistryImageListKeywords
from keywords.cloud_platform.system.registry.system_registry_image_tags_keywords import SystemRegistryImageTagsKeywords
from keywords.cloud_platform.system.show.system_show_keywords import SystemShowKeywords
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


@mark.p0
@mark.lab_is_multiplex
@mark.lab_is_aio
def test_multiplex_controllers_and_workload(request: FixtureRequest) -> None:
    """Verify a three controller multiplex system is healthy and runs workloads.

    Checks the system mode, the state and subfunctions of every controller, and
    that a workload pod runs on each of them.

    Preconditions:
        - Multiplex system with controller-0, controller-1 and controller-2 installed

    Setup:
        - Copy the workload image to the local registry
        - Deploy one workload pod on every controller

    Test Steps:
        1. Check the system mode is multiplex
        2. Check all three controllers are unlocked, enabled and available
        3. Check every controller has the controller and worker subfunctions
        4. Check a workload pod runs on every controller

    Teardown:
        - Delete the workload
        - Remove the workload registry secret and file
        - Remove the workload image

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    expected_controllers = ["controller-0", "controller-1", "controller-2"]

    deploy_workload(request, ssh_connection)

    get_logger().log_test_case_step("Check the system mode is multiplex")
    system_mode = SystemShowKeywords(ssh_connection).system_show().get_system_show_object().get_system_mode()
    validate_equals(system_mode, "multiplex", "System mode is multiplex")

    get_logger().log_test_case_step("Check all three controllers are unlocked, enabled and available")
    controllers = SystemHostListKeywords(ssh_connection).get_controllers()
    validate_equals(sorted(controller.get_host_name() for controller in controllers), expected_controllers, "The system has three controllers")
    for controller in controllers:
        validate_equals(controller.is_host_healthy(), True, f"{controller.get_host_name()} is healthy")

    get_logger().log_test_case_step("Check every controller has the controller and worker subfunctions")
    for host_name in expected_controllers:
        subfunctions = SystemHostShowKeywords(ssh_connection).get_system_host_show_output(host_name).get_system_host_show_object().get_subfunctions()
        validate_equals("controller" in subfunctions and "worker" in subfunctions, True, f"{host_name} has the controller and worker subfunctions")

    get_logger().log_test_case_step("Check a workload pod runs on every controller")
    validate_equals(get_nodes_running_workload(ssh_connection), expected_controllers, "A workload pod runs on every controller")
