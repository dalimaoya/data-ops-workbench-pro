"""Resolve remote database context for data-scene operations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from app.models import DataSceneSnapshotItem, DatasourceConfig, TableConfig
from app.utils.crypto import decrypt_password
from app.utils.remote_db import _connect, ssh_config_from_ds
from app.i18n import t


@dataclass(frozen=True)
class DataSceneDbContext:
    database: Optional[str]
    schema: Optional[str]


def table_db_context(datasource: DatasourceConfig, table_config: TableConfig) -> DataSceneDbContext:
    return DataSceneDbContext(
        database=table_config.db_name or datasource.database_name or None,
        schema=table_config.schema_name or datasource.schema_name or None,
    )


def item_db_context(
    datasource: DatasourceConfig,
    item: DataSceneSnapshotItem,
    table_config: Optional[TableConfig] = None,
) -> DataSceneDbContext:
    return DataSceneDbContext(
        database=(table_config.db_name if table_config else None) or item.source_db_name or datasource.database_name or None,
        schema=(table_config.schema_name if table_config else None) or item.source_schema_name or datasource.schema_name or None,
    )


def require_single_context(contexts: Iterable[DataSceneDbContext], action_label: str) -> DataSceneDbContext:
    resolved = list(contexts)
    if not resolved:
        raise ValueError(t("data_scene.no_available_db_table_context"))

    keys = {(ctx.database or "", ctx.schema or "") for ctx in resolved}
    if len(keys) > 1:
        raise ValueError(t("data_scene.cross_db_schema_batch_not_supported", action_label=action_label))
    return resolved[0]


def connect_scene_datasource(datasource: DatasourceConfig, context: DataSceneDbContext):
    return _connect(
        datasource.db_type,
        datasource.host,
        datasource.port,
        datasource.username,
        decrypt_password(datasource.password_encrypted),
        context.database,
        context.schema,
        datasource.charset,
        datasource.connect_timeout_seconds or 10,
        ssh=ssh_config_from_ds(datasource),
    )
