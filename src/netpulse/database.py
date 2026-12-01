
"""Gestion de la base de données SQLite NetPulse."""

import logging
import sqlite3
import time
from typing import Any
logger = logging.getLogger(__name__)


class Database:
    """Gère la connexion et la structure de la base SQLite."""

    def __init__(self, db_path: str) -> None:
        self.connection = sqlite3.connect(
            db_path,
            timeout=5.0,
        )

        self.connection.row_factory = sqlite3.Row

        self.connection.execute("PRAGMA busy_timeout = 5000")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA foreign_keys = ON")

        self.initialize()

    def initialize(self) -> None:
        """Crée les tables et les index nécessaires."""

        with self.connection:

            self.connection.executescript("""
                CREATE TABLE IF NOT EXISTS interface_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    interface_name TEXT NOT NULL,
                    rx_bps REAL NOT NULL,
                    tx_bps REAL NOT NULL,
                    rx_pps REAL NOT NULL,
                    tx_pps REAL NOT NULL,
                    errors_total INTEGER NOT NULL,
                    drops_total INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS protocol_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    protocol TEXT NOT NULL,
                    bytes_volume INTEGER NOT NULL,
                    packet_count INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS probe_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    target_host TEXT NOT NULL,
                    probe_type TEXT NOT NULL,
                    rtt_avg_ms REAL,
                    rtt_max_ms REAL,
                    jitter_ms REAL,
                    packet_loss_pct REAL,
                    status TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS network_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    severity TEXT NOT NULL,
                    source TEXT NOT NULL,
                    message TEXT NOT NULL,
                    resolved INTEGER NOT NULL DEFAULT 0
                        CHECK (resolved IN (0, 1))
                );

                CREATE INDEX IF NOT EXISTS
                    idx_interface_metrics_timestamp
                    ON interface_metrics(timestamp, interface_name);

                CREATE INDEX IF NOT EXISTS
                    idx_protocol_stats_timestamp
                    ON protocol_stats(timestamp, protocol);

                CREATE INDEX IF NOT EXISTS
                    idx_probe_targets_timestamp
                    ON probe_targets(timestamp, target_host, probe_type);

                CREATE INDEX IF NOT EXISTS
                    idx_network_alerts_timestamp
                    ON network_alerts(timestamp, severity, resolved);
                    
                                  CREATE UNIQUE INDEX IF NOT EXISTS
                    ux_interface_metrics_event
                    ON interface_metrics(timestamp, interface_name);

                CREATE UNIQUE INDEX IF NOT EXISTS
                    ux_probe_targets_event
                    ON probe_targets(timestamp, target_host, probe_type);

                CREATE UNIQUE INDEX IF NOT EXISTS
                    ux_protocol_stats_event
                    ON protocol_stats(timestamp, protocol);  
            """)

        # Migration : ajout de la clé d'identification des alertes
        columns = self.connection.execute(
            "PRAGMA table_info(network_alerts)"
        ).fetchall()

        column_names = {column["name"] for column in columns}

        if "alert_key" not in column_names:
            with self.connection:
                self.connection.execute(
                    """
                    ALTER TABLE network_alerts
                    ADD COLUMN alert_key TEXT
                    """
                )

        # Une seule alerte active par incident
        with self.connection:
            self.connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS
                    ux_network_alerts_active_key
                ON network_alerts(alert_key)
                WHERE resolved = 0 AND alert_key IS NOT NULL
                """
            )

        logger.info("Structure SQLite NetPulse initialisée.")

    def purge_old_data(self, retention_days: int = 7) -> dict[str, int]:
        """Supprime les données dépassant la durée de rétention."""

        if retention_days <= 0:
            raise ValueError("La rétention doit être positive.")

        cutoff = time.time() - retention_days * 86400

        tables = (
            "interface_metrics",
            "protocol_stats",
            "probe_targets",
            "network_alerts",
        )

        deleted = {}

        with self.connection:
            for table in tables:
                cursor = self.connection.execute(
                    f"DELETE FROM {table} WHERE timestamp < ?",
                    (cutoff,),
                )
                deleted[table] = cursor.rowcount

        logger.info("Purge SQLite terminée : %s", deleted)

        return deleted


    def insert_interface_metric(
        self,
        measurement: dict[str, Any],
        errors_total: int = 0,
        drops_total: int = 0,
    ) -> int:
        """Enregistre les métriques d'une interface réseau."""

        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT INTO interface_metrics (
                    timestamp,
                    interface_name,
                    rx_bps,
                    tx_bps,
                    rx_pps,
                    tx_pps,
                    errors_total,
                    drops_total
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    measurement["timestamp"],
                    measurement["interface_name"],
                    measurement["rx_bps"],
                    measurement["tx_bps"],
                    measurement["rx_pps"],
                    measurement["tx_pps"],
                    errors_total,
                    drops_total,
                ),
            )

        return cursor.lastrowid

    def insert_protocol_stat(
        self,
        measurement: dict[str, Any],
    ) -> int:
        """Enregistre les statistiques d'un protocole réseau."""

        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT INTO protocol_stats (
                    timestamp,
                    protocol,
                    bytes_volume,
                    packet_count
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    measurement["timestamp"],
                    measurement["protocol"],
                    measurement["bytes_volume"],
                    measurement["packet_count"],
                ),
            )

        return cursor.lastrowid

    def insert_probe_result(
        self,
        measurement: dict[str, Any],
    ) -> int:
        """Enregistre le résultat d'une sonde active."""

        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT INTO probe_targets (
                    timestamp,
                    target_host,
                    probe_type,
                    rtt_avg_ms,
                    rtt_max_ms,
                    jitter_ms,
                    packet_loss_pct,
                    status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    measurement["timestamp"],
                    measurement["target_host"],
                    measurement["probe_type"],
                    measurement["rtt_avg_ms"],
                    measurement["rtt_max_ms"],
                    measurement["jitter_ms"],
                    measurement["packet_loss_pct"],
                    measurement["status"],
                ),
            )

        return cursor.lastrowid

    
    def insert_alert(
        self,
        timestamp: float,
        severity: str,
        source: str,
        message: str,
        alert_key: str,
    ) -> int | None:
        """Enregistre une nouvelle alerte si elle n'est pas déjà active."""

        if not alert_key:
            raise ValueError("La clé d'alerte est obligatoire.")

        with self.connection:
            cursor = self.connection.execute(
                """
                INSERT INTO network_alerts (
                    timestamp,
                    severity,
                    source,
                    message,
                    alert_key
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(alert_key)
                WHERE resolved = 0 AND alert_key IS NOT NULL
                DO NOTHING
                """,
                (
                    timestamp,
                    severity,
                    source,
                    message,
                    alert_key,
                ),
            )

        if cursor.rowcount == 0:
            return None

        return cursor.lastrowid

    
    def resolve_alert(self, alert_key: str) -> int:
        """Résout une alerte active."""

        if not alert_key:
            raise ValueError("La clé d'alerte est obligatoire.")

        with self.connection:
            cursor = self.connection.execute(
                """
                UPDATE network_alerts
                SET resolved = 1
                WHERE alert_key = ?
                AND resolved = 0
                """,
                (alert_key,),
            )

        return cursor.rowcount

    
    def insert_measurements(
        self,
        measurements: list[dict[str, Any]],
    ) -> int:
        """Enregistre un lot complet dans une seule transaction."""

        if not measurements:
            return 0

        processed_count = 0

        # Une seule transaction pour tout le lot
        with self.connection:

            for measurement in measurements:

                if "interface_name" in measurement:
                    self.connection.execute(
                        """
                        INSERT OR IGNORE INTO interface_metrics (
                            timestamp,
                            interface_name,
                            rx_bps,
                            tx_bps,
                            rx_pps,
                            tx_pps,
                            errors_total,
                            drops_total
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            measurement["timestamp"],
                            measurement["interface_name"],
                            measurement["rx_bps"],
                            measurement["tx_bps"],
                            measurement["rx_pps"],
                            measurement["tx_pps"],
                            measurement.get("errors_total", 0),
                            measurement.get("drops_total", 0),
                        ),
                    )

                elif "target_host" in measurement:
                    self.connection.execute(
                        """
                        INSERT OR IGNORE INTO probe_targets (
                            timestamp,
                            target_host,
                            probe_type,
                            rtt_avg_ms,
                            rtt_max_ms,
                            jitter_ms,
                            packet_loss_pct,
                            status
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            measurement["timestamp"],
                            measurement["target_host"],
                            measurement["probe_type"],
                            measurement["rtt_avg_ms"],
                            measurement["rtt_max_ms"],
                            measurement["jitter_ms"],
                            measurement["packet_loss_pct"],
                            measurement["status"],
                        ),
                    )

                elif "protocol" in measurement:
                    self.connection.execute(
                        """
                        INSERT OR IGNORE INTO protocol_stats (
                            timestamp,
                            protocol,
                            bytes_volume,
                            packet_count
                        )
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            measurement["timestamp"],
                            measurement["protocol"],
                            measurement["bytes_volume"],
                            measurement["packet_count"],
                        ),
                    )

                else:
                    raise ValueError("Type de mesure inconnu.")

                processed_count += 1

        # Si aucune exception n'est survenue,
        # la transaction est validée automatiquement.
        return processed_count

    def close(self) -> None:
        """Ferme proprement la connexion SQLite."""

        self.connection.close()
        logger.info("Connexion SQLite fermée.")
