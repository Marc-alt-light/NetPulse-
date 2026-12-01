
import pytest

from netpulse.database import Database


@pytest.fixture
def db():
    database = Database(":memory:")
    yield database
    database.close()


def test_database_initialization(db):
    tables = db.connection.execute(
        """
        SELECT name FROM sqlite_master
        WHERE type = 'table'
        """
    ).fetchall()

    names = {row["name"] for row in tables}

    assert "interface_metrics" in names
    assert "protocol_stats" in names
    assert "probe_targets" in names
    assert "network_alerts" in names


def test_insert_interface_metric(db):
    measurement = {
        "timestamp": 1000,
        "interface_name": "en0",
        "rx_bps": 1000,
        "tx_bps": 2000,
        "rx_pps": 10,
        "tx_pps": 20,
    }

    result = db.insert_interface_metric(measurement)

    assert result > 0

    row = db.connection.execute(
        "SELECT * FROM interface_metrics"
    ).fetchone()

    assert row["interface_name"] == "en0"
    assert row["errors_total"] == 0


def test_insert_protocol_stat(db):
    measurement = {
        "timestamp": 1000,
        "protocol": "TCP",
        "bytes_volume": 5000,
        "packet_count": 50,
    }

    result = db.insert_protocol_stat(measurement)

    assert result > 0


def test_insert_probe_result(db):
    measurement = {
        "timestamp": 1000,
        "target_host": "1.1.1.1",
        "probe_type": "ICMP",
        "rtt_avg_ms": 15.5,
        "rtt_max_ms": 20.0,
        "jitter_ms": 2.0,
        "packet_loss_pct": 0,
        "status": "UP",
    }

    result = db.insert_probe_result(measurement)

    assert result > 0


def test_alert_insert_and_duplicate(db):
    first = db.insert_alert(
        1000, "WARNING", "en0",
        "Saturation réseau", "SATURATION_en0"
    )

    second = db.insert_alert(
        1001, "WARNING", "en0",
        "Saturation réseau", "SATURATION_en0"
    )

    assert first is not None
    assert second is None


def test_alert_resolution(db):
    db.insert_alert(
        1000, "WARNING", "en0",
        "Saturation réseau", "SATURATION_en0"
    )

    result = db.resolve_alert("SATURATION_en0")

    assert result == 1

    row = db.connection.execute(
        "SELECT resolved FROM network_alerts"
    ).fetchone()

    assert row["resolved"] == 1


def test_empty_measurements(db):
    assert db.insert_measurements([]) == 0


def test_transaction_rollback(db):
    valid_measurement = {
        "timestamp": 1000,
        "interface_name": "en0",
        "rx_bps": 1000,
        "tx_bps": 2000,
        "rx_pps": 10,
        "tx_pps": 20,
    }

    invalid_measurement = {
        "timestamp": 1000,
        "unknown_type": True,
    }

    with pytest.raises(ValueError):
        db.insert_measurements([
            valid_measurement,
            invalid_measurement,
        ])

    count = db.connection.execute(
        "SELECT COUNT(*) FROM interface_metrics"
    ).fetchone()[0]

    assert count == 0

