"""Cluster objects of the object classes a removal of the reloader application must leave clean."""

from typing import Dict, List, Set

# The reload check's own scratch namespaces are named <prefix>-<phase>; they are not objects of the application.
SCRATCH_NAMESPACE_PREFIX = "stxtest-reloader"
CLASS_NAMESPACES = "namespaces"
CLASS_PULL_SECRETS = "default-registry-key secrets"
CLASS_CLUSTER_ROLES = "clusterroles"
CLASS_CLUSTER_ROLE_BINDINGS = "clusterrolebindings"
CLASS_CRDS = "crds"
CLASS_FLUX_OBJECTS = "flux helm repositories and helmreleases"
CLASS_NAMESPACE_PODS = "pods of the application namespace"
ALL_CLASSES = (CLASS_NAMESPACES, CLASS_PULL_SECRETS, CLASS_CLUSTER_ROLES, CLASS_CLUSTER_ROLE_BINDINGS, CLASS_CRDS, CLASS_FLUX_OBJECTS, CLASS_NAMESPACE_PODS)


class ReloaderClusterStateOutput:
    """The objects found at one moment in each of the seven classes, as ``<namespace>/<name> (<kind>)`` or by name.

    The classes are the namespaces, the ``default-registry-key`` secrets, the ClusterRoles, the ClusterRoleBindings,
    the CRDs, the Flux helm repositories and releases, and the pods of the application namespace.
    """

    NAMESPACE = "reloader"
    NAMESPACED_CLASSES = (CLASS_PULL_SECRETS, CLASS_FLUX_OBJECTS)

    def __init__(self, lines_by_class: Dict[str, List[str]]):
        """Parse the kubectl output lines of every class.

        Args:
            lines_by_class (Dict[str, List[str]]): per class, the non-empty output lines. The namespaced classes carry
                ``KIND NAMESPACE NAME`` columns, the pods and the cluster-scoped classes carry one name per line.
        """
        self.items: Dict[str, Set[str]] = {}
        for object_class, lines in lines_by_class.items():
            if object_class in self.NAMESPACED_CLASSES:
                self.items[object_class] = {f"{columns[1]}/{columns[2]} ({columns[0]})" for columns in (line.split() for line in lines) if len(columns) >= 3}
            elif object_class == CLASS_NAMESPACE_PODS:
                self.items[object_class] = {f"{self.NAMESPACE}/{line}" for line in lines}
            else:
                self.items[object_class] = set(lines)

    def get_items(self, object_class: str) -> Set[str]:
        """Return the objects of one class.

        Args:
            object_class (str): one of the CLASS_* names.

        Returns:
            Set[str]: the identifiers, empty when the class holds none.
        """
        return self.items.get(object_class, set())

    def get_namespace_pods(self) -> List[str]:
        """Return the pods of the application namespace.

        Returns:
            List[str]: the sorted identifiers.
        """
        return sorted(self.get_items(CLASS_NAMESPACE_PODS))

    @classmethod
    def _is_named_after_application(cls, item: str) -> bool:
        """Return whether an object is named after the application, apart from the reload check's own scratch namespaces.

        Args:
            item (str): the identifier.

        Returns:
            bool: True when the name contains the application name and not the scratch namespace prefix.
        """
        return cls.NAMESPACE in item.lower() and SCRATCH_NAMESPACE_PREFIX not in item.lower()

    def find_leaks(self) -> Dict[str, Set[str]]:
        """Pick the objects that belong to the application: named after it or in its namespace.

        Returns:
            Dict[str, Set[str]]: the matches per class, only classes with a match.
        """
        leaks = {object_class: {item for item in self.get_items(object_class) if self._is_named_after_application(item) or item.startswith(f"{self.NAMESPACE}/")} for object_class in ALL_CLASSES}
        return {object_class: items for object_class, items in leaks.items() if items}

    def find_remaining_after_remove(self) -> Dict[str, List[str]]:
        """Pick what a removal must have taken: the pull secret of the namespace and the named ClusterRoles, bindings and Flux releases.

        Returns:
            Dict[str, List[str]]: the sorted remaining identifiers per class, only classes with a match.
        """
        named = {object_class: {item for item in self.get_items(object_class) if self.NAMESPACE in item.lower()} for object_class in (CLASS_CLUSTER_ROLES, CLASS_CLUSTER_ROLE_BINDINGS, CLASS_FLUX_OBJECTS)}
        named[CLASS_FLUX_OBJECTS] = {item for item in named[CLASS_FLUX_OBJECTS] if item.endswith("(HelmRelease)")}
        named[CLASS_PULL_SECRETS] = {item for item in self.get_items(CLASS_PULL_SECRETS) if item.startswith(f"{self.NAMESPACE}/")}
        return {object_class: sorted(items) for object_class, items in named.items() if items}

    def find_new_since(self, baseline: "ReloaderClusterStateOutput") -> Dict[str, List[str]]:
        """Pick the objects that the baseline did not hold.

        Args:
            baseline (ReloaderClusterStateOutput): the earlier state.

        Returns:
            Dict[str, List[str]]: the sorted new identifiers per class, only classes with a new object.
        """
        new_objects = {object_class: sorted(self.get_items(object_class) - baseline.get_items(object_class)) for object_class in ALL_CLASSES}
        return {object_class: items for object_class, items in new_objects.items() if items}

    def find_attributable_differences(self, installed: "ReloaderClusterStateOutput", captured: "ReloaderClusterStateOutput") -> List[str]:
        """Compare the state after the delete with this one, taken before the install, in both directions and return the failures.

        Every object of this state must still be there, so an object of another application that the
        delete took fails. A new object fails when its name contains the application name or when it
        appeared between this state and the one after the install, whatever its class and name: the
        install created it. An object that a platform-managed application creates inside that window
        also fails the check. Other new objects are lab activity.

        Args:
            installed (ReloaderClusterStateOutput): the state taken after the install.
            captured (ReloaderClusterStateOutput): the state taken after the delete.

        Returns:
            List[str]: one text per failure, empty when the state is as expected.
        """
        failures = []
        for object_class in ALL_CLASSES:
            before, after = self.get_items(object_class), captured.get_items(object_class)
            created_by_install = installed.get_items(object_class) - before
            failures += [f"missing after the delete: {object_class}: {item}" for item in sorted(before - after)]
            failures += [f"new after the delete: {object_class}: {item}" for item in sorted(after - before) if self._is_named_after_application(item) or (item in created_by_install and SCRATCH_NAMESPACE_PREFIX not in item.lower())]
        return failures
