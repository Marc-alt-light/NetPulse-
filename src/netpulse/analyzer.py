
"""Analyse des métriques et détection des anomalies NetPulse."""

from __future__ import annotations

from typing import Any



def analyze_measurements(
    measurements: list[dict[str, Any]],
    *,
    bandwidth_limit_mbps: float,
    latency_limit_ms: float,
    packet_loss_limit_pct: float,
    interface_states: dict[str, bool] | None = None,
    bandwidth_warning_percent: float = 80.0,
) -> list[dict[str, Any]]:
    """Analyse les mesures et signale les incidents et résolutions."""

    if bandwidth_limit_mbps <= 0:
        raise ValueError("Le seuil de bande passante doit être positif.")

    if latency_limit_ms <= 0 or packet_loss_limit_pct < 0:
        raise ValueError("Seuil de qualité invalide.")

    if not 0 < bandwidth_warning_percent <= 100:
        raise ValueError(
            "Le pourcentage de saturation doit être compris entre 0 et 100."
        )

    if interface_states is None:
        interface_states = {}

    events = []

    saturation_limit = (
        bandwidth_limit_mbps * bandwidth_warning_percent / 100
    )

    for measurement in measurements:

        timestamp = measurement["timestamp"]

        # Analyse des interfaces réseau
        if "interface_name" in measurement:

            interface = measurement["interface_name"]
            current_state = measurement.get("is_up")

            # Détection des changements d'état
            if isinstance(current_state, bool):

                previous_state = interface_states.get(interface)

                alert_key = f"INTERFACE_DOWN_{interface}"

                if previous_state is True and current_state is False:

                    events.append({
                        "action": "raise",
                        "alert_key": alert_key,
                        "timestamp": timestamp,
                        "severity": "CRITICAL",
                        "source": interface,
                        "message": (
                            f"Interface {interface} passée de UP à DOWN."
                        ),
                    })

                elif previous_state is False and current_state is True:

                    events.append({
                        "action": "resolve",
                        "alert_key": alert_key,
                        "timestamp": timestamp,
                    })

                interface_states[interface] = current_state

            # Détection de saturation
            for direction in ("rx", "tx"):

                speed = measurement.get(f"{direction}_mbps")

                if speed is not None:

                    alert_key = f"SATURATION_{direction.upper()}_{interface}"

                    if speed > saturation_limit:

                        events.append({
                            "action": "raise",
                            "alert_key": alert_key,
                            "timestamp": timestamp,
                            "severity": "WARNING",
                            "source": interface,
                            "message": (
                                f"Saturation {direction.upper()} : "
                                f"{speed:.2f} Mbps "
                                f"(seuil : {saturation_limit:.2f} Mbps)"
                            ),
                        })

                    else:

                        events.append({
                            "action": "resolve",
                            "alert_key": alert_key,
                            "timestamp": timestamp,
                        })

        # Analyse des sondes actives
        elif "target_host" in measurement:

            target = measurement["target_host"]

            # Détection des pertes de paquets
            packet_loss = measurement.get("packet_loss_pct")

            if packet_loss is not None:

                alert_key = f"PACKET_LOSS_{target}"

                if packet_loss > packet_loss_limit_pct:

                    events.append({
                        "action": "raise",
                        "alert_key": alert_key,
                        "timestamp": timestamp,
                        "severity": "WARNING",
                        "source": target,
                        "message": (
                            f"Perte de paquets élevée : "
                            f"{packet_loss:.2f} %"
                        ),
                    })

                else:

                    events.append({
                        "action": "resolve",
                        "alert_key": alert_key,
                        "timestamp": timestamp,
                    })

            # Détection de latence
            latency = measurement.get("rtt_avg_ms")

            if latency is not None:

                alert_key = f"LATENCY_{target}"

                if latency > latency_limit_ms:

                    events.append({
                        "action": "raise",
                        "alert_key": alert_key,
                        "timestamp": timestamp,
                        "severity": "WARNING",
                        "source": target,
                        "message": (
                            f"Latence élevée : {latency:.2f} ms"
                        ),
                    })

                else:

                    events.append({
                        "action": "resolve",
                        "alert_key": alert_key,
                        "timestamp": timestamp,
                    })

    return events

