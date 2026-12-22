from keywords.k8s.daemonsets.objects.kubectl_get_daemonsets_output import KubectlGetDaemonsetsOutput

DAEMONSETS_OUTPUT = [
    "NAME                    DESIRED   CURRENT   READY   UP-TO-DATE   AVAILABLE   NODE SELECTOR              AGE\n",
    "libvirt-libvirt-default 2         2         2       2            2           openstack-compute-node=enabled   3d\n",
    "masakari-host-monitor   2         2         1       2            1           openstack-compute-node=enabled   1h\n",
]


def test_has_daemonset_returns_true_for_listed_daemonset():
    """Verify has_daemonset finds a daemonset listed in the output."""
    output = KubectlGetDaemonsetsOutput(DAEMONSETS_OUTPUT)
    assert output.has_daemonset("masakari-host-monitor")
    assert output.get_daemonset("masakari-host-monitor").get_ready() == 1


def test_has_daemonset_returns_false_for_missing_daemonset():
    """Verify has_daemonset is False for a name that is not listed."""
    output = KubectlGetDaemonsetsOutput(DAEMONSETS_OUTPUT)
    assert not output.has_daemonset("masakari")


def test_has_daemonset_returns_false_for_empty_namespace():
    """Verify has_daemonset is False when kubectl finds no resources."""
    output = KubectlGetDaemonsetsOutput(["No resources found in openstack namespace.\n"])
    assert not output.has_daemonset("masakari-host-monitor")
