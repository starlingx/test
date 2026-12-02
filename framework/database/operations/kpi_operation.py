from typing import Dict, List, Optional, Tuple

from framework.database.connection.database_operation_manager import DatabaseOperationManager
from framework.database.objects.kpi import Kpi

# Columns that identify a KPI in the catalog, in lookup order.
KPI_KEY_COLUMNS = "product, kpi_category, kpi_name, kpi_node_role, kpi_detail"


class KpiOperation:
    """
    Database operations for the kpi catalog table.
    """

    def __init__(self):
        self.database_operation_manager = DatabaseOperationManager()

    def get_or_create_kpi(
        self,
        product: str,
        kpi_category: str,
        kpi_name: str,
        kpi_node_role: str,
        kpi_detail: str,
        kpi_group: str,
        kpi_unit: Optional[str] = None,
        kpi_owner_team: Optional[str] = None,
        kpi_description: Optional[str] = None,
    ) -> int:
        """
        Get an existing KPI by its unique attributes, or create it if it doesn't exist.

        Args:
            product (str): Product name (e.g. 'WRCP').
            kpi_category (str): Category (e.g. 'MTC', 'DC').
            kpi_name (str): KPI name (e.g. 'cyclictest_latency').
            kpi_node_role (str): Node role (e.g. 'controller-0').
            kpi_detail (str): Detail/stat (e.g. 'avg', 'max', 'p99_9999').
            kpi_group (str): Group (e.g. 'cyclictest', 'swact').
            kpi_unit (Optional[str]): Unit of measurement (e.g. 'ns', 's', '%').
            kpi_owner_team (Optional[str]): Owning team name.
            kpi_description (Optional[str]): Description of the KPI.

        Returns:
            int: The kpi_id.

        Raises:
            ValueError: If unable to find or create the KPI.
        """
        # Values are query parameters, so quotes in names or descriptions are stored as is.
        select_query = "SELECT kpi_id FROM kpi WHERE product = %s AND kpi_category = %s AND kpi_name = %s AND kpi_node_role = %s AND kpi_detail = %s LIMIT 1"

        results = self.database_operation_manager.execute_query(select_query, params=(product, kpi_category, kpi_name, kpi_node_role, kpi_detail))

        if results:
            return results[0][0]

        # KPI not found — create it
        insert_query = "INSERT INTO kpi (product, kpi_category, kpi_name, kpi_node_role, kpi_detail, kpi_group, kpi_unit, kpi_owner_team, kpi_description) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING kpi_id"

        results = self.database_operation_manager.execute_query(insert_query, params=(product, kpi_category, kpi_name, kpi_node_role, kpi_detail, kpi_group, kpi_unit, kpi_owner_team, kpi_description))

        if results:
            return results[0][0]

        raise ValueError("Unable to get or create KPI.")

    @staticmethod
    def get_kpi_key(kpi: Kpi) -> Tuple[str, str, str, str, str]:
        """Return the attributes that identify a KPI in the catalog.

        These are the same attributes get_or_create_kpi matches on.

        Args:
            kpi (Kpi): The KPI.

        Returns:
            Tuple[str, str, str, str, str]: Product, category, name, node role and detail.
        """
        return (kpi.get_product(), kpi.get_kpi_category(), kpi.get_kpi_name(), kpi.get_kpi_node_role(), kpi.get_kpi_detail())

    def get_or_create_kpis(self, kpis: List[Kpi]) -> Dict[Tuple[str, str, str, str, str], int]:
        """Get the ids of many KPIs, creating the missing ones, in at most two statements.

        One SELECT finds every existing KPI, and one multi-row INSERT creates the
        missing ones. KPIs are matched on the same attributes as get_or_create_kpi.
        When the catalog holds duplicates for a key, the lowest kpi_id is used.

        Args:
            kpis (List[Kpi]): The KPIs; duplicates are allowed.

        Returns:
            Dict[Tuple[str, str, str, str, str], int]: kpi_id for each KPI key.

        Raises:
            ValueError: If the lookup or insert fails, or a KPI could not be created.
        """
        unique = {}
        for kpi in kpis:
            unique.setdefault(self.get_kpi_key(kpi), kpi)
        if not unique:
            return {}

        found = self.database_operation_manager.execute_values(f"SELECT kpi_id, {KPI_KEY_COLUMNS} FROM kpi WHERE ({KPI_KEY_COLUMNS}) IN (VALUES %s)", list(unique), fetch=True)
        if found is None:
            raise ValueError("Unable to look up KPIs.")
        kpi_ids = {}
        for kpi_id, *key in sorted(found):
            kpi_ids.setdefault(tuple(key), kpi_id)

        missing = [kpi for key, kpi in unique.items() if key not in kpi_ids]
        if missing:
            rows = [(kpi.get_product(), kpi.get_kpi_category(), kpi.get_kpi_name(), kpi.get_kpi_node_role(), kpi.get_kpi_detail(), kpi.get_kpi_group(), kpi.get_kpi_unit(), kpi.get_kpi_owner_team(), kpi.get_kpi_description()) for kpi in missing]
            created = self.database_operation_manager.execute_values(f"INSERT INTO kpi ({KPI_KEY_COLUMNS}, kpi_group, kpi_unit, kpi_owner_team, kpi_description) VALUES %s RETURNING kpi_id, {KPI_KEY_COLUMNS}", rows, fetch=True)
            if created is None or len(created) != len(missing):
                raise ValueError("Unable to create KPIs.")
            for kpi_id, *key in created:
                kpi_ids[tuple(key)] = kpi_id

        return kpi_ids
