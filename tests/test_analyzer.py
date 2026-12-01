
import pytest

from netpulse.analyzer import analyze_measurements


def test_bandwidth_saturation():
    measurements = [{
        "timestamp": 1000,
        "interface_name": "en0",
        "rx_mbps": 90,
        "tx_mbps": 10,
    }]

    events = analyze_measurements(
        measurements,
        bandwidth_limit_mbps=100,
        latency_limit_ms=150,
        packet_loss_limit_pct=10,
    )

    assert any(
        event["action"] == "raise"
        and event["alert_key"] == "SATURATION_RX_en0"
        for event in events
    )


def test_interface_down_detection():
    measurements = [{
        "timestamp": 1000,
        "interface_name": "en0",
        "is_up": False,
    }]

    events = analyze_measurements(
        measurements,
        bandwidth_limit_mbps=100,
        latency_limit_ms=150,
        packet_loss_limit_pct=10,
        interface_states={"en0": True},
    )

    assert events[0]["severity"] == "CRITICAL"
    assert events[0]["action"] == "raise"


def test_packet_loss_detection():
    measurements = [{
        "timestamp": 1000,
        "target_host": "1.1.1.1",
        "packet_loss_pct": 20,
    }]

    events = analyze_measurements(
        measurements,
        bandwidth_limit_mbps=100,
        latency_limit_ms=150,
        packet_loss_limit_pct=10,
    )

    assert any(
        event["alert_key"] == "PACKET_LOSS_1.1.1.1"
        and event["action"] == "raise"
        for event in events
    )


def test_latency_detection():
    measurements = [{
        "timestamp": 1000,
        "target_host": "1.1.1.1",
        "rtt_avg_ms": 200,
    }]

    events = analyze_measurements(
        measurements,
        bandwidth_limit_mbps=100,
        latency_limit_ms=150,
        packet_loss_limit_pct=10,
    )

    assert any(
        event["alert_key"] == "LATENCY_1.1.1.1"
        and event["action"] == "raise"
        for event in events
    )


def test_alert_resolution():
    measurements = [{
        "timestamp": 1000,
        "target_host": "1.1.1.1",
        "rtt_avg_ms": 20,
    }]

    events = analyze_measurements(
        measurements,
        bandwidth_limit_mbps=100,
        latency_limit_ms=150,
        packet_loss_limit_pct=10,
    )

    assert any(
        event["action"] == "resolve"
        and event["alert_key"] == "LATENCY_1.1.1.1"
        for event in events
    )


def test_invalid_bandwidth_threshold():
    with pytest.raises(ValueError):
        analyze_measurements(
            [],
            bandwidth_limit_mbps=0,
            latency_limit_ms=150,
            packet_loss_limit_pct=10,
        )
