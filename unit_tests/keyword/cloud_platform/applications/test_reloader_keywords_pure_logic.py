"""Unit tests for the pure logic of the reloader application keywords.

Covers what needs no SSH: choosing the tarball by version, picking denied-call log lines and new
application alarms, comparing two cluster captures and finding the image in the static overrides.
"""

import unittest
from unittest.mock import patch

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.applications.reloader.object.reloader_cluster_state_output import (
    CLASS_CLUSTER_ROLE_BINDINGS,
    CLASS_CLUSTER_ROLES,
    CLASS_CRDS,
    CLASS_FLUX_OBJECTS,
    CLASS_NAMESPACE_PODS,
    CLASS_NAMESPACES,
    CLASS_PULL_SECRETS,
    ReloaderClusterStateOutput,
)
from keywords.cloud_platform.applications.reloader.object.reloader_run_state import ReloaderRunState
from keywords.cloud_platform.applications.reloader.object.reloader_static_overrides_output import ReloaderStaticOverridesOutput
from keywords.cloud_platform.applications.reloader.reloader_helm_package_keywords import ReloaderHelmPackageKeywords
from keywords.cloud_platform.applications.reloader.reloader_lifecycle_keywords import ReloaderLifecycleKeywords
from keywords.cloud_platform.applications.reloader.reloader_state_keywords import ReloaderStateKeywords

BASE = "/usr/local/share/applications/helm/"


class TestReloaderKeywordsPureLogic(unittest.TestCase):
    """Each negative case changes one thing, so each clause of a predicate is pinned."""

    def test_highest_version_is_chosen_by_number_not_text(self):
        """Release 10 is higher than release 9, and a larger build number wins a tie of the release."""
        paths = [f"{BASE}reloader-26.9-1.tgz", f"{BASE}reloader-26.10-4.tgz", f"{BASE}reloader-26.10-12.tgz"]
        self.assertEqual(ReloaderHelmPackageKeywords.select_highest_version(paths), paths[2])

    def test_fingerprint_is_read_from_the_checksum_line_and_the_size_line(self):
        """The checksum is the first word of the first line and the size the second line, with or without line ends."""
        for output in (["abc123  /x/reloader-1.tgz\n", "4096\n"], ["abc123  /x/reloader-1.tgz", "4096"]):
            self.assertEqual(ReloaderHelmPackageKeywords.parse_checksum_and_size(output), "abc123 4096")
        for output in ([], ["abc123  /x/reloader-1.tgz"], ["abc123  /x/reloader-1.tgz", "not-a-size"]):
            with self.assertRaises(KeywordException):
                ReloaderHelmPackageKeywords.parse_checksum_and_size(output)

    def test_a_blocked_case_fails_with_a_message_that_starts_with_blocked(self):
        """The failure carries the BLOCKED prefix followed by the cause."""
        with patch("framework.validation.validation.get_logger"), self.assertRaisesRegex(AssertionError, "BLOCKED: the lab is not clean"):
            ReloaderLifecycleKeywords.fail_blocked("the lab is not clean")

    def test_no_candidate_or_wrong_file_name_is_rejected(self):
        """An empty list and a file that is not reloader-<version>.tgz raise."""
        with self.assertRaises(KeywordException):
            ReloaderHelmPackageKeywords.select_highest_version([])
        with self.assertRaises(KeywordException):
            ReloaderHelmPackageKeywords.get_version_from_path(f"{BASE}other-1.0.tgz")

    def test_only_a_forbidden_line_naming_a_watched_resource_is_found(self):
        """A denial on leases, secrets or configmaps counts in any case; other denials and plain mentions do not."""
        lines = ['[pod] E0101 Forbidden: cannot list resource "Secrets"', "[pod] forbidden: cannot list resource pods", "[pod] watching secrets"]
        self.assertEqual(ReloaderStateKeywords.find_forbidden_lines(lines), lines[:1])

    def test_only_new_blocking_or_named_alarms_count(self):
        """Old alarms, unrelated new alarms and cleared ones are ignored; blocking ids and the app name count."""
        before = {("100.119", "host=a", "baseline"), ("750.001", "k8s_application=x", "r")}
        after = before | {("750.006", "k8s_application=x", "reapply"), ("750.004", "k8s_application=x", "applying"), ("200.001", "host=a", "unrelated"), ("300.002", "host=a", "Reloader failed")}
        found = ReloaderStateKeywords.find_new_reloader_alarms(before, after)
        self.assertEqual({alarm[0] for alarm in found}, {"750.006", "300.002"})

    def test_capture_differences_fail_only_when_attributable_to_the_application(self):
        """A lost pull secret or a new object named after the application fails; other lab activity does not."""
        secret = ["Secret other default-registry-key"]
        expected = ReloaderClusterStateOutput({CLASS_PULL_SECRETS: secret, CLASS_CRDS: ["a.example.org"]})
        self.assertEqual(expected.find_attributable_differences(expected, expected), [])
        lab_activity = ReloaderClusterStateOutput({CLASS_PULL_SECRETS: secret, CLASS_CRDS: ["a.example.org", "b.example.org"]})
        self.assertEqual(expected.find_attributable_differences(expected, lab_activity), [])
        foreign_crd_removed = ReloaderClusterStateOutput({CLASS_PULL_SECRETS: secret, CLASS_CRDS: []})
        self.assertEqual(len(expected.find_attributable_differences(expected, foreign_crd_removed)), 1)
        broken = ReloaderClusterStateOutput({CLASS_PULL_SECRETS: [], CLASS_CRDS: ["a.example.org"], CLASS_CLUSTER_ROLES: ["reloader-role"]})
        self.assertEqual(len(expected.find_attributable_differences(expected, broken)), 2)

    def test_an_object_created_by_the_install_fails_under_any_name(self):
        """A CRD, a ClusterRole and a binding that appeared with the install and remain fail; objects that appeared on their own do not."""
        before = ReloaderClusterStateOutput({CLASS_CRDS: ["a.example.org"], CLASS_CLUSTER_ROLES: ["admin"], CLASS_CLUSTER_ROLE_BINDINGS: ["admin-binding"], CLASS_NAMESPACES: []})
        installed = ReloaderClusterStateOutput({CLASS_CRDS: ["a.example.org", "widgets.chart.io"], CLASS_CLUSTER_ROLES: ["admin", "chart-viewer"], CLASS_CLUSTER_ROLE_BINDINGS: ["admin-binding", "chart-viewer-binding"], CLASS_NAMESPACES: ["stxtest-reloader-core"]})
        after_clean = ReloaderClusterStateOutput({CLASS_CRDS: ["a.example.org", "other.example.org"], CLASS_CLUSTER_ROLES: ["admin"], CLASS_CLUSTER_ROLE_BINDINGS: ["admin-binding"], CLASS_NAMESPACES: ["stxtest-reloader-core"]})
        self.assertEqual(before.find_attributable_differences(installed, after_clean), [])
        failures = before.find_attributable_differences(installed, installed)
        self.assertEqual(len(failures), 3)
        self.assertTrue(all("widgets.chart.io" in failure or "chart-viewer" in failure for failure in failures))

    def test_leaks_are_the_objects_named_after_or_inside_the_application(self):
        """A match by name or by namespace is a leak; an object of another application and a scratch namespace are not."""
        state = ReloaderClusterStateOutput({CLASS_CLUSTER_ROLES: ["reloader-role", "other-role"], CLASS_PULL_SECRETS: ["Secret reloader default-registry-key"], CLASS_CRDS: ["a.example.org"], CLASS_NAMESPACES: ["reloader", "stxtest-reloader-core"]})
        self.assertEqual(state.find_leaks(), {CLASS_CLUSTER_ROLES: {"reloader-role"}, CLASS_PULL_SECRETS: {"reloader/default-registry-key (Secret)"}, CLASS_NAMESPACES: {"reloader"}})

    def test_lines_are_parsed_and_what_a_removal_leaves_and_what_is_new_is_read_from_them(self):
        """Columns become identifiers; after a remove the named roles, bindings, Flux releases and namespace secret remain; new objects are listed."""
        state = ReloaderClusterStateOutput(
            {
                CLASS_PULL_SECRETS: ["Secret reloader default-registry-key", "Secret other default-registry-key", "Secret reloader"],
                CLASS_CLUSTER_ROLES: ["reloader-role", "other-role"],
                CLASS_FLUX_OBJECTS: ["HelmRepository reloader reloader", "HelmRelease reloader reloader"],
                CLASS_NAMESPACE_PODS: ["reloader-abc"],
            }
        )
        self.assertEqual(state.get_namespace_pods(), ["reloader/reloader-abc"])
        self.assertEqual(state.find_remaining_after_remove(), {CLASS_PULL_SECRETS: ["reloader/default-registry-key (Secret)"], CLASS_CLUSTER_ROLES: ["reloader-role"], CLASS_FLUX_OBJECTS: ["reloader/reloader (HelmRelease)"]})
        self.assertEqual(state.find_new_since(ReloaderClusterStateOutput({CLASS_CLUSTER_ROLES: ["other-role"]}))[CLASS_CLUSTER_ROLES], ["reloader-role"])

    def test_a_new_run_has_installed_nothing_and_is_recovered(self):
        """A run starts with nothing to clean up and a recovered lab, and each setter changes only its own field."""
        run = ReloaderRunState(True)
        self.assertEqual((run.did_exist_before(), run.is_installed_by_run(), run.is_recovered()), (True, False, True))
        run.set_installed_by_run(True)
        run.set_recovered(False)
        self.assertEqual((run.is_installed_by_run(), run.is_recovered()), (True, False))

    def test_image_block_is_found_at_any_depth_and_needs_a_tag(self):
        """A nested image block is read, a numeric tag stays text, and a block without a tag is rejected."""
        nested = ReloaderStaticOverridesOutput("reloader:\n  deployment:\n    image:\n      repository: path/reloader\n      tag: 1234\n")
        self.assertEqual(str(nested), "path/reloader:1234")
        with self.assertRaises(KeywordException):
            ReloaderStaticOverridesOutput("image:\n  repository: path/reloader\n")


if __name__ == "__main__":
    unittest.main()
