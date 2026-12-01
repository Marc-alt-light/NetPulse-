
"""Client de communication avec les agents NetPulse."""

from __future__ import annotations
from netpulse.database import Database
import json
import socket
from typing import Any
from netpulse.analyzer import analyze_measurements
from dotenv import load_dotenv
import os
import time
import logging

load_dotenv()

class AgentClient:
    """Client TCP permettant d'interroger un agent NetPulse."""

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float = 5.0,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout

    def _send_request(
        self,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        """Envoie une requête JSON et récupère la réponse."""

        with socket.create_connection(
            (self.host, self.port),
            timeout=self.timeout,
        ) as connection:

            connection.settimeout(self.timeout)

            message = json.dumps(request).encode("utf-8") + b"\n"
            connection.sendall(message)

            with connection.makefile(
                "r",
                encoding="utf-8",
            ) as reader:
                line = reader.readline()

        if not line:
            raise ConnectionError("Réponse vide de l'agent.")

        response = json.loads(line)

        if not isinstance(response, dict):
            raise ValueError("Réponse JSON invalide.")

        if response.get("status") != "ok":
            raise RuntimeError(
                response.get("message", "Erreur de communication.")
            )

        return response

    def pull(self, limit: int = 100) -> list[dict[str, Any]]:
        """Demande les mesures disponibles à l'agent."""

        if not 1 <= limit <= 1000:
            raise ValueError("Limite de récupération invalide.")

        response = self._send_request({
            "action": "pull",
            "limit": limit,
        })

        measurements = response.get("measurements")
        count = response.get("count")

        if (
            not isinstance(measurements, list)
            or not isinstance(count, int)
            or count != len(measurements)
            or not all(isinstance(item, dict) for item in measurements)
        ):
            raise ValueError("Mesures reçues invalides.")

        return measurements

    def acknowledge(self, count: int) -> bool:
        """Confirme la réception des mesures auprès de l'agent."""

        if count < 0:
            raise ValueError("Nombre de mesures invalide.")

        response = self._send_request({
            "action": "ack",
            "count": count,
        })

        return response.get("acknowledged") == count


def collect_and_store(
    client: AgentClient,
    database: Database,
    interface_states: dict[str, bool],
    limit: int = 100,
) -> int:
    """Récupère, analyse, enregistre et confirme les mesures."""

    measurements = client.pull(limit)

    if not measurements:
        return 0

    # Copie des états pour ne pas modifier la mémoire
    # avant la confirmation du traitement.
    next_states = interface_states.copy()

    # Analyse des mesures
    alerts = analyze_measurements(
        measurements,
        bandwidth_limit_mbps=float(
            os.getenv("BANDWIDTH_LIMIT_MBPS", "100")
        ),
        bandwidth_warning_percent=float(
            os.getenv("BANDWIDTH_WARNING_PERCENT", "80")
        ),
        latency_limit_ms=float(
            os.getenv("LATENCY_LIMIT_MS", "150")
        ),
        packet_loss_limit_pct=float(
            os.getenv("PACKET_LOSS_LIMIT_PCT", "10")
        ),
        interface_states=next_states,
    )

    # Enregistrement transactionnel des mesures
    stored_count = database.insert_measurements(measurements)


    # Traitement des événements détectés
    for event in alerts:

        if event["action"] == "raise":

            database.insert_alert(
                timestamp=event["timestamp"],
                severity=event["severity"],
                source=event["source"],
                message=event["message"],
                alert_key=event["alert_key"],
            )

        elif event["action"] == "resolve":

            database.resolve_alert(
                event["alert_key"]
            )

        else:
            raise ValueError(
                f"Action d'alerte inconnue : {event['action']}"
            )


    # Confirmation après les enregistrements
    confirmed = client.acknowledge(stored_count)

    if not confirmed:
        raise RuntimeError("Confirmation ACK non reçue.")

    # Mise à jour des états après confirmation
    interface_states.update(next_states)

    return stored_count


def main() -> None:
    """Démarre le collecteur NetPulse."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    logger = logging.getLogger(__name__)

    # Chemin de la base SQLite
    project_root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..")
    )

    database_path = os.getenv(
        "NETPULSE_DB_PATH",
        "data/netpulse.db",
    )

    if not os.path.isabs(database_path):
        database_path = os.path.join(
            project_root,
            database_path,
        )

    os.makedirs(
        os.path.dirname(database_path),
        exist_ok=True,
    )

    # Initialisation SQLite
    database = Database(database_path)

    # Connexion à l'agent
    client = AgentClient(
        host="127.0.0.1",
        port=8765,
    )

    interface_states: dict[str, bool] = {}

    logger.info("Démarrage du collecteur NetPulse.")
    logger.info("Base SQLite : %s", database_path)

    try:
        while True:
            try:
                count = collect_and_store(
                    client,
                    database,
                    interface_states,
                    limit=100,
                )

                if count:
                    logger.info(
                        "%s mesures traitées et confirmées.",
                        count,
                    )

            except (OSError, RuntimeError, ValueError):
                logger.exception(
                    "Erreur pendant la collecte NetPulse."
                )

            time.sleep(2)

    except KeyboardInterrupt:
        logger.info("Arrêt demandé par l'utilisateur.")

    finally:
        database.close()
        logger.info("Collecteur NetPulse arrêté.")


if __name__ == "__main__":
    main()
