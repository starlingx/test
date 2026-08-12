"""Unit tests for PtpMetricsExporterKeywords, run without a lab.

They cover the choice of the exporter pod on a lab with a PTP host per controller, the clearing of
the HelmRelease finalizers of a stuck namespace, and the recording and the check of the application
version around a test.
"""

import unittest
from typing import Optional
from unittest.mock import MagicMock, NonCallableMagicMock, patch

from keywords.cloud_platform.applications.object.ptp_metrics_exporter_snapshot_object import PtpMetricsExporterSnapshotObject
from keywords.cloud_platform.applications.ptp_metrics_exporter_keywords import NAMESPACE, PtpMetricsExporterKeywords
from keywords.k8s.namespace.object.kubectl_get_namespaces_output import KubectlGetNamespacesOutput
from keywords.k8s.pods.object.kubectl_get_pods_output import KubectlGetPodsOutput

MODULE = "keywords.cloud_platform.applications.ptp_metrics_exporter_keywords"

PODS_TABLE = [
    "NAME                         READY   STATUS    RESTARTS   AGE   IP              NODE           NOMINATED NODE   READINESS GATES\n",
    "ptp-metrics-exporter-aaaaa   1/1     Running   0          5m    192.0.2.10      controller-0   <none>           <none>\n",
    "ptp-metrics-exporter-bbbbb   1/1     Running   0          5m    192.0.2.20      controller-1   <none>           <none>\n",
    "other-pod-ccccc              1/1     Running   0          5m    192.0.2.30      controller-1   <none>           <none>\n",
]


def namespaces_output(status: str = None) -> KubectlGetNamespacesOutput:
    """Build a 'kubectl get ns' output.

    Args:
        status (str): Status of the exporter namespace, or None to leave the namespace out.

    Returns:
        KubectlGetNamespacesOutput: Parsed namespaces.
    """
    rows = [("NAME", "STATUS", "AGE"), ("default", "Active", "10d")]
    if status is not None:
        rows.append((NAMESPACE, status, "5m"))
    lines = [f"{name:<{len(NAMESPACE) + 3}}{state:<14}{age}\n" for name, state, age in rows]
    return KubectlGetNamespacesOutput(lines)


class TestPtpMetricsExporterKeywords(unittest.TestCase):
    """Test suite for the exporter keywords."""

    def setUp(self) -> None:
        """Silence the loggers and build the keywords with a mocked SSH connection."""
        for target in ("keywords.base_keyword.get_logger", "framework.validation.validation.get_logger", f"{MODULE}.get_logger"):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.keywords = PtpMetricsExporterKeywords(NonCallableMagicMock())

    def _get_exporter_pod(self, active_controller: Optional[str] = None) -> tuple:
        """Resolve the exporter pod with two exporter pods on two nodes.

        Args:
            active_controller (Optional[str]): Name of the active controller, or None to resolve the first pod of any host.

        Returns:
            tuple: The resolved pod object and the jsonpath keywords mock.
        """
        with patch(f"{MODULE}.SystemHostListKeywords") as host_list_class, patch(f"{MODULE}.KubectlGetPodsKeywords") as pods_class, patch(f"{MODULE}.KubectlGetPodJsonpathKeywords") as jsonpath_class:
            host_list_class.return_value.get_active_controller.return_value.get_host_name.return_value = active_controller
            pods_class.return_value.get_pods.return_value = KubectlGetPodsOutput(PODS_TABLE)
            jsonpath_class.return_value.get_pod_jsonpath_value.side_effect = lambda pod_name, jsonpath, namespace: "9110" if "ports" in jsonpath else "60"
            pod = self.keywords.get_exporter_pod() if active_controller is None else self.keywords.get_exporter_pod_on_active_controller()
        return pod, jsonpath_class.return_value

    def test_exporter_pod_is_the_one_on_the_active_controller(self) -> None:
        """With a pod per controller, the pod scheduled on the active controller is picked, whichever it is."""
        for active_controller, pod_name, pod_ip in (("controller-0", "ptp-metrics-exporter-aaaaa", "192.0.2.10"), ("controller-1", "ptp-metrics-exporter-bbbbb", "192.0.2.20")):
            with self.subTest(active_controller=active_controller):
                pod, jsonpath_keywords = self._get_exporter_pod(active_controller)
                self.assertEqual(pod.get_pod_name(), pod_name)
                self.assertEqual(pod.get_pod_ip(), pod_ip)
                self.assertEqual(pod.get_metrics_port(), 9110)
                self.assertEqual(pod.get_collection_interval_seconds(), 60)
                self.assertEqual({call_arguments.args[0] for call_arguments in jsonpath_keywords.get_pod_jsonpath_value.call_args_list}, {pod_name})

    def test_no_exporter_pod_on_the_active_controller_fails_clearly(self) -> None:
        """A pod on another host only is not a fallback: the resolution fails instead of scraping the wrong host."""
        with self.assertRaisesRegex(Exception, "Validation Failed"):
            self._get_exporter_pod("compute-0")

    def test_socket_match_uses_the_exact_instance_name(self) -> None:
        """An instance matches the sockets of its own name and service, not those of a longer name or another service."""
        instance = MagicMock()
        instance.get_service.return_value = "ptp4l"
        instance.get_name.return_value = "ptp1"
        for socket_names, expected in ((["ptp4l-ptp1"], True), (["ptp4l-ptp1.conf"], True), (["ptp4l-ptp10"], False), (["ptp4l-myptp1"], False), (["phc2sys-ptp1"], False)):
            with self.subTest(socket_names=socket_names):
                self.assertEqual(self.keywords._has_socket(socket_names, instance), expected)

    def test_namespace_that_is_not_terminating_keeps_its_helm_releases_untouched(self) -> None:
        """No finalizer is cleared when the namespace is absent or active."""
        for status in (None, "Active"):
            with self.subTest(status=status):
                with patch(f"{MODULE}.KubectlGetNamespacesKeywords") as namespaces_class, patch(f"{MODULE}.KubectlGetHelmReleaseKeywords") as helm_class, patch(f"{MODULE}.KubectlApplyPatchKeywords") as patch_class:
                    namespaces_class.return_value.get_namespaces.return_value = namespaces_output(status)
                    self.keywords.clear_orphan_helmrelease_finalizers()
                namespaces_class.return_value.wait_for_namespace_deleted.assert_not_called()
                helm_class.assert_not_called()
                patch_class.return_value.patch_resource.assert_not_called()

    def test_stuck_namespace_gets_the_finalizers_of_each_helm_release_cleared_and_logged(self) -> None:
        """Each HelmRelease of a namespace still Terminating after the grace period is patched and its name logged."""
        helm_releases = [MagicMock(), MagicMock()]
        helm_releases[0].get_name.return_value = "release-one"
        helm_releases[1].get_name.return_value = "release-two"
        with patch(f"{MODULE}.KubectlGetNamespacesKeywords") as namespaces_class, patch(f"{MODULE}.KubectlGetHelmReleaseKeywords") as helm_class, patch(f"{MODULE}.KubectlApplyPatchKeywords") as patch_class, patch(f"{MODULE}.get_logger") as logger:
            namespaces_class.return_value.get_namespaces.return_value = namespaces_output("Terminating")
            namespaces_class.return_value.wait_for_namespace_deleted.return_value = False
            helm_class.return_value.get_helm_releases_by_namespace.return_value.get_helm_releases.return_value = helm_releases
            self.keywords.clear_orphan_helmrelease_finalizers()
        patched = [call_arguments.kwargs["resource_name"] for call_arguments in patch_class.return_value.patch_resource.call_args_list]
        self.assertEqual(patched, ["release-one", "release-two"])
        for call_arguments in patch_class.return_value.patch_resource.call_args_list:
            self.assertEqual(call_arguments.kwargs["namespace"], NAMESPACE)
            self.assertEqual(call_arguments.kwargs["patch_json"], '[{"op":"add","path":"/metadata/finalizers","value":[]}]')
        logged = " ".join(str(logged_call.args[0]) for logged_call in logger.return_value.log_warning.call_args_list)
        self.assertIn("release-one", logged)
        self.assertIn("release-two", logged)

    def _restore_applied_app(self, version_now: str) -> None:
        """Restore a snapshot of an applied application that no test step changed except, possibly, its version.

        Args:
            version_now (str): Version of the application row when the restore ends.
        """
        snapshot = PtpMetricsExporterSnapshotObject("applied", "1.2-3", ["controller-0"], {}, ["ptp1"])
        with patch(f"{MODULE}.SystemApplicationRemoveKeywords") as remove_class, patch.object(self.keywords, "get_app_status", return_value="applied"), patch.object(self.keywords, "get_app_version", return_value=version_now), patch.object(self.keywords, "get_labelled_hosts", return_value=["controller-0"]), patch.object(self.keywords, "get_user_overrides", return_value={}), patch.object(self.keywords, "get_ptp_instance_names", return_value=["ptp1"]):
            remove_class.return_value.settle_app_status.return_value = "applied"
            self.keywords.restore_snapshot("ptp-metrics-exporter", "/home/sysadmin/", ["controller-0"], snapshot)

    def test_snapshot_is_taken_and_one_finalizer_restores_it(self) -> None:
        """The snapshot is taken first and the one finalizer registered restores exactly that snapshot."""
        request = MagicMock()
        with patch.object(self.keywords, "take_snapshot", return_value="snapshot") as take_snapshot, patch.object(self.keywords, "restore_snapshot") as restore_snapshot:
            self.keywords.take_snapshot_and_register_restore(request, "ptp-metrics-exporter", "/home/sysadmin/", ["controller-0"])
            take_snapshot.assert_called_once_with("ptp-metrics-exporter", ["controller-0"])
            restore_snapshot.assert_not_called()
            request.addfinalizer.assert_called_once()
            request.addfinalizer.call_args.args[0]()
            restore_snapshot.assert_called_once_with("ptp-metrics-exporter", "/home/sysadmin/", ["controller-0"], "snapshot")

    def test_restore_of_an_absent_app_accepts_no_row_or_the_shipped_uploaded_row_only(self) -> None:
        """After the delete the app may be absent or re-created as ``uploaded`` with a shipped version; anything else fails."""
        snapshot = PtpMetricsExporterSnapshotObject(None, None, [], None, ["ptp1"])
        for row, passes in ((None, True), (("uploaded", "1.2-3"), True), (("uploaded", "9.9-9"), False), (("applied", "1.2-3"), False)):
            with self.subTest(row=row), patch(f"{MODULE}.SystemApplicationRemoveKeywords"), patch(f"{MODULE}.SystemApplicationListKeywords") as list_class, patch(f"{MODULE}.FileKeywords") as file_class, patch.object(self.keywords, "clear_orphan_helmrelease_finalizers"), patch.object(self.keywords, "_restore_labels"), patch.object(self.keywords, "get_labelled_hosts", return_value=[]), patch.object(self.keywords, "get_ptp_instance_names", return_value=["ptp1"]):
                application_list = list_class.return_value.get_system_application_list.return_value
                application_list.is_in_application_list.return_value = row is not None
                if row is not None:
                    application_list.get_application.return_value.get_status.return_value, application_list.get_application.return_value.get_version.return_value = row
                file_class.return_value.get_files_in_dir.return_value = ["ptp-metrics-exporter-1.2-3.tgz", "other-app-9.9-9.tgz"]
                if passes:
                    self.keywords.restore_snapshot("ptp-metrics-exporter", "/home/sysadmin/", [], snapshot)
                else:
                    with self.assertRaisesRegex(Exception, "Validation Failed"):
                        self.keywords.restore_snapshot("ptp-metrics-exporter", "/home/sysadmin/", [], snapshot)

    def test_restore_accepts_the_recorded_version(self) -> None:
        """A restore that ends on the recorded version passes."""
        self._restore_applied_app("1.2-3")

    def test_restore_rejects_a_different_version(self) -> None:
        """A different version after the restore fails it, so it cannot come back silently."""
        with self.assertRaisesRegex(Exception, "Validation Failed"):
            self._restore_applied_app("9.9-9")
