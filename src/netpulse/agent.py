from __future__ import annotations
from collections import deque
import threading
import re
import socket
import subprocess
"""Collecte passive des statistiques des interfaces réseau."""

import logging
import time
from dataclasses import asdict, dataclass, field
import json
import socketserver
import psutil
import os
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)


@dataclass
class InterfaceCounters:
    """Compteurs réseau bruts d'une interface."""

    interface_name: str
    timestamp: float
    bytes_sent: int
    bytes_recv: int
    packets_sent: int
    packets_recv: int
    errin: int
    errout: int
    dropin: int
    dropout: int
    is_up: bool = True

def collect_interface_counters() -> list[InterfaceCounters]:
    """Récupère les compteurs des interfaces réseau actives."""

    try:
        counters = psutil.net_io_counters(pernic=True)
        interface_stats = psutil.net_if_stats()

        if counters is None:
            raise RuntimeError("Compteurs réseau indisponibles.")

        timestamp = time.time()
        results = []

        for interface_name, values in counters.items():
            stats = interface_stats.get(interface_name)

            if stats is None:
                continue

            results.append(
                InterfaceCounters(
                    interface_name=interface_name,
                    timestamp=timestamp,
                    bytes_sent=values.bytes_sent,
                    bytes_recv=values.bytes_recv,
                    packets_sent=values.packets_sent,
                    packets_recv=values.packets_recv,
                    errin=values.errin,
                    errout=values.errout,
                    dropin=values.dropin,
                    dropout=values.dropout,
                    is_up=stats.isup,
                )
            )

        logger.debug(
            "Collecte terminée : %d interface(s) active(s).",
            len(results),
        )

        return results

    except (OSError, RuntimeError) as error:
        logger.exception("Erreur pendant la collecte réseau : %s", error)
        raise

@dataclass
class InterfaceRates:
    """Débits calculés pour une interface réseau."""

    interface_name: str
    timestamp: float
    rx_bps: float
    tx_bps: float
    rx_mbps: float
    tx_mbps: float
    rx_pps: float
    tx_pps: float
    errors_total: int
    drops_total: int
    is_up: bool = True
    

def calculate_interface_rates(
    previous: InterfaceCounters,
    current: InterfaceCounters,
) -> InterfaceRates:
    """Calcule les débits entre deux collectes successives."""

    if previous.interface_name != current.interface_name:
        raise ValueError("Les interfaces doivent être identiques.")

    elapsed = current.timestamp - previous.timestamp

    if elapsed <= 0:
        raise ValueError("L'intervalle de temps doit être positif.")

    def calculate_delta(old: int, new: int) -> int:
        """Gère les éventuels resets des compteurs."""
        if new < old:
            return 0
        return new - old

    rx_bytes = calculate_delta(
        previous.bytes_recv, current.bytes_recv
    )
    tx_bytes = calculate_delta(
        previous.bytes_sent, current.bytes_sent
    )

    rx_packets = calculate_delta(
        previous.packets_recv, current.packets_recv
    )
    tx_packets = calculate_delta(
        previous.packets_sent, current.packets_sent
    )

    rx_bps = (rx_bytes * 8) / elapsed
    tx_bps = (tx_bytes * 8) / elapsed

    return InterfaceRates(
        interface_name=current.interface_name,
        timestamp=current.timestamp,
        rx_bps=rx_bps,
        tx_bps=tx_bps,
        rx_mbps=rx_bps / 1_000_000,
        tx_mbps=tx_bps / 1_000_000,
        rx_pps=rx_packets / elapsed,
        tx_pps=tx_packets / elapsed,
        is_up=current.is_up,
        errors_total=current.errin + current.errout,
        drops_total=current.dropin + current.dropout,
      
    )


class MeasurementBuffer:
    """Tampon mémoire des mesures en attente de transmission."""

    def __init__(self, max_size: int) -> None:
        if max_size <= 0:
            raise ValueError("La capacité doit être positive.")

        self._measurements: deque[InterfaceRates | ProbeResult] = deque()
        self._max_size = max_size
        self._lock = threading.Lock()

    def add(
        self,
        measurement: InterfaceRates | ProbeResult,
    ) -> bool:
        """Ajoute une mesure sans supprimer les anciennes."""

        with self._lock:
            if len(self._measurements) >= self._max_size:
                logger.warning(
                    "Tampon plein : nouvelle mesure refusée."
                )
                return False

            self._measurements.append(measurement)
            return True

    def get_pending(self) -> list[InterfaceRates | ProbeResult]:
        """Retourne les mesures sans les supprimer."""

        with self._lock:
            return list(self._measurements)

    def acknowledge(self, count: int) -> None:
        """Supprime les mesures confirmées."""

        if (
            not isinstance(count, int)
            or isinstance(count, bool)
            or count < 0
        ):
            raise ValueError("Nombre de mesures invalide.")

        with self._lock:
            if count > len(self._measurements):
                raise ValueError("Nombre de mesures supérieur au tampon.")

            for _ in range(count):
                self._measurements.popleft()

    def __len__(self) -> int:
        """Retourne le nombre de mesures en attente."""

        with self._lock:
            return len(self._measurements)



def collect_periodically(
    buffer: MeasurementBuffer,
    stop_event: threading.Event,
    interval: float = 2.0,
) -> None:
    """Collecte les métriques réseau à intervalles réguliers."""

    if interval <= 0:
        raise ValueError("L'intervalle doit être positif.")

    previous_counters = {}

    logger.info(
        "Démarrage de la collecte périodique (%.1f secondes).",
        interval,
    )

    while not stop_event.is_set():
        try:
            current_counters = collect_interface_counters()

            current_by_interface = {
                counter.interface_name: counter
                for counter in current_counters
            }

            for interface_name, current in current_by_interface.items():
                previous = previous_counters.get(interface_name)

                if previous is not None:
                    rates = calculate_interface_rates(
                        previous,
                        current,
                    )
                    buffer.add(rates)

            previous_counters = current_by_interface

        except Exception:
            logger.exception("Erreur pendant la collecte périodique.")

        stop_event.wait(interval)

    logger.info("Arrêt de la collecte périodique.")

@dataclass
class ProbeResult:
    """Résultat d'une sonde réseau."""

    target_host: str
    probe_type: str
    rtt_avg_ms: float | None
    rtt_max_ms: float | None
    jitter_ms: float | None
    packet_loss_pct: float | None
    status: str
    timestamp: float = field(default_factory=time.time)


def calculate_probe_metrics(
    target_host: str,
    probe_type: str,
    rtts: list[float],
    attempts: int,
) -> ProbeResult:
    """Calcule les statistiques d'une série de sondes."""

    if attempts <= 0:
        raise ValueError("Le nombre de tentatives doit être positif.")

    if len(rtts) > attempts:
        raise ValueError("Nombre de réponses supérieur aux tentatives.")

    if not rtts:
        return ProbeResult(
            target_host=target_host,
            probe_type=probe_type,
            rtt_avg_ms=None,
            rtt_max_ms=None,
            jitter_ms=None,
            packet_loss_pct=100.0,
            status="DOWN",
        )

    average = sum(rtts) / len(rtts)
    maximum = max(rtts)

    jitter = None

    if len(rtts) >= 2:
        differences = [
            abs(rtts[i] - rtts[i - 1])
            for i in range(1, len(rtts))
        ]
        jitter = sum(differences) / len(differences)

    packet_loss = ((attempts - len(rtts)) / attempts) * 100

    return ProbeResult(
        target_host=target_host,
        probe_type=probe_type,
        rtt_avg_ms=average,
        rtt_max_ms=maximum,
        jitter_ms=jitter,
        packet_loss_pct=packet_loss,
        status="UP",
    )


def probe_icmp(
    target_host: str,
    count: int = 5,
) -> ProbeResult:
    """Effectue une salve de Ping ICMP."""

    if count <= 0:
        raise ValueError("Le nombre de Ping doit être positif.")

    try:
        result = subprocess.run(
            ["ping", "-n", "-c", str(count), target_host],
            capture_output=True,
            text=True,
            timeout=count * 2 + 3,
            check=False,
        )

        output = result.stdout + result.stderr

        rtts = [
            float(value)
            for value in re.findall(
                r"time[=<]([\d.]+)\s*ms",
                output,
            )
        ]

        return calculate_probe_metrics(
            target_host,
            "ICMP",
            rtts,
            count,
        )

    except (OSError, subprocess.TimeoutExpired):
        logger.exception("Erreur de sonde ICMP vers %s", target_host)
        return calculate_probe_metrics(
            target_host, "ICMP", [], count
        )


def probe_tcp(
    target_host: str,
    port: int,
    count: int = 5,
    timeout: float = 2.0,
) -> ProbeResult:
    """Effectue cinq tentatives de connexion TCP."""

    if not 1 <= port <= 65535:
        raise ValueError("Port TCP invalide.")

    if count <= 0 or timeout <= 0:
        raise ValueError("Paramètres de sonde invalides.")

    rtts = []

    for _ in range(count):
        start = time.perf_counter()

        try:
            with socket.create_connection(
                (target_host, port),
                timeout=timeout,
            ):
                elapsed = time.perf_counter() - start
                rtts.append(elapsed * 1000)

        except OSError:
            logger.debug(
                "Échec de connexion TCP vers %s:%d",
                target_host,
                port,
            )

    return calculate_probe_metrics(
        target_host,
        "TCP",
        rtts,
        count,
    )


def probe_dns(target_host: str) -> ProbeResult:
    """Mesure le temps de résolution DNS d'un nom."""

    start = time.perf_counter()

    try:
        socket.getaddrinfo(
            target_host,
            None,
            type=socket.SOCK_STREAM,
        )

        elapsed = (time.perf_counter() - start) * 1000

        return ProbeResult(
            target_host=target_host,
            probe_type="DNS",
            rtt_avg_ms=elapsed,
            rtt_max_ms=elapsed,
            jitter_ms=None,
            packet_loss_pct=None,
            status="UP",
        )

    except socket.gaierror:
        logger.exception(
            "Échec de résolution DNS pour %s",
            target_host,
        )

        return ProbeResult(
            target_host=target_host,
            probe_type="DNS",
            rtt_avg_ms=None,
            rtt_max_ms=None,
            jitter_ms=None,
            packet_loss_pct=None,
            status="DOWN",
        )

def run_active_probes(
    buffer: MeasurementBuffer,
    targets: list[tuple[str, str, int | None]],
) -> None:
    """Exécute les sondes configurées et stocke leurs résultats."""

    for host, probe_type, port in targets:
        try:
            if probe_type == "ICMP":
                result = probe_icmp(host)

            elif probe_type == "TCP":
                if port is None:
                    raise ValueError("Port TCP manquant.")

                result = probe_tcp(host, port)

            elif probe_type == "DNS":
                result = probe_dns(host)

            else:
                raise ValueError(
                    f"Type de sonde inconnu : {probe_type}"
                )

            buffer.add(result)

        except (OSError, ValueError):
            logger.exception(
                "Erreur de sonde vers %s (%s).",
                host,
                probe_type,
            )


def probe_periodically(
    buffer: MeasurementBuffer,
    stop_event: threading.Event,
    targets: list[tuple[str, str, int | None]],
    interval: float = 10.0,
) -> None:
    """Exécute les sondes actives à intervalles réguliers."""

    if interval <= 0:
        raise ValueError("L'intervalle doit être positif.")

    logger.info(
        "Démarrage des sondes actives (%.1f secondes).",
        interval,
    )

    while not stop_event.is_set():
        run_active_probes(buffer, targets)

        stop_event.wait(interval)

    logger.info("Arrêt des sondes actives.")


class NetPulseTCPHandler(socketserver.StreamRequestHandler):
    """Traite les demandes TCP du collecteur central."""

    def handle(self) -> None:
        """Traite les requêtes JSON reçues."""

        logger.info(
            "Connexion du collecteur : %s",
            self.client_address[0],
        )

        while True:
            line = self.rfile.readline()

            if not line:
                break

            try:
                request = json.loads(line.decode("utf-8"))

                action = request.get("action")

                if action == "pull":
                    limit = request.get("limit", 100)

                    if (
                        not isinstance(limit, int)
                        or isinstance(limit, bool)
                        or not 1 <= limit <= 1000
                    ):
                        raise ValueError("Limite invalide.")

                    measurements = (
                        self.server.buffer.get_pending()[:limit]
                    )

                    response = {
                        "status": "ok",
                        "count": len(measurements),
                        "measurements": [
                            asdict(measurement)
                            for measurement in measurements
                        ],
                    }

                elif action == "ack":
                    count = request.get("count")

                    if (
                        not isinstance(count, int)
                        or isinstance(count, bool)
                    ):
                        raise ValueError("Confirmation invalide.")

                    self.server.buffer.acknowledge(count)

                    response = {
                        "status": "ok",
                        "acknowledged": count,
                    }

                else:
                    raise ValueError("Action inconnue.")

            except (ValueError, TypeError, json.JSONDecodeError) as error:
                response = {
                    "status": "error",
                    "message": str(error),
                }

            encoded = json.dumps(response).encode("utf-8") + b"\n"

            self.wfile.write(encoded)
            self.wfile.flush()

        logger.info("Déconnexion du collecteur.")


class NetPulseTCPServer(socketserver.ThreadingTCPServer):
    """Serveur TCP de l'agent NetPulse."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        buffer: MeasurementBuffer,
    ) -> None:
        self.buffer = buffer

        super().__init__(
            server_address,
            NetPulseTCPHandler,
        )


def start_tcp_server(
    buffer: MeasurementBuffer,
    host: str = "0.0.0.0",
    port: int = 8765,
) -> None:
    """Démarre le serveur TCP de l'agent."""

    with NetPulseTCPServer((host, port), buffer) as server:
        logger.info(
            "Serveur NetPulse en écoute sur %s:%d",
            host,
            port,
        )

        try:
            server.serve_forever()

        except KeyboardInterrupt:
            logger.info("Arrêt du serveur TCP NetPulse.")


def main() -> None:
    """Démarre et supervise tous les composants de l'agent NetPulse."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )



    # Configuration de l'agent
    buffer = MeasurementBuffer(max_size=10000)
    stop_event = threading.Event()

    # Cibles des sondes actives configurées dans .env
    targets = json.loads(
        os.getenv("PROBE_TARGETS", "[]")
    )

    targets = [
        (host, probe_type, port)
        for host, probe_type, port in targets
    ]

    # Création des tâches de collecte
    passive_thread = threading.Thread(
        target=collect_periodically,
        args=(buffer, stop_event),
        name="PassiveCollector",
    )

    active_thread = threading.Thread(
        target=probe_periodically,
        args=(buffer, stop_event, targets),
        name="ActiveProbes",
    )

    logger.info("Démarrage de l'agent NetPulse.")

    try:
        # Démarrage des collectes
        passive_thread.start()
        active_thread.start()

        # Démarrage du serveur TCP
        with NetPulseTCPServer(
            ("0.0.0.0", 8765),
            buffer,
        ) as server:

            logger.info(
                "Agent NetPulse opérationnel sur le port 8765."
            )

            server.serve_forever(poll_interval=0.5)

    except KeyboardInterrupt:
        logger.info("Arrêt demandé par l'utilisateur.")

    except OSError:
        logger.exception("Erreur de démarrage de l'agent.")

    finally:
        # Arrêt des collectes
        stop_event.set()

        if passive_thread.is_alive():
            passive_thread.join()

        if active_thread.is_alive():
            active_thread.join()

        logger.info("Agent NetPulse arrêté proprement.")


if __name__ == "__main__":
    main()
