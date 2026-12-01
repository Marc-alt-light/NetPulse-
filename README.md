# NetPulse – Supervision réseau

## 1. Présentation du projet

NetPulse est une application de supervision réseau développée en Python. Elle permet de collecter des métriques réseau, de surveiller la disponibilité des interfaces et de mesurer la qualité des communications à l'aide de sondes actives.

Les données collectées sont centralisées dans une base de données SQLite et exploitées dans Grafana afin de fournir une visualisation de l'état du réseau.

### Fonctionnalités principales

- Collecte passive des statistiques des interfaces réseau.
- Mesure des débits entrants (RX) et sortants (TX).
- Comptabilisation des paquets et des erreurs réseau.
- Sondes actives ICMP et autres types de sondes disponibles.
- Mesure de la latence, du jitter et des pertes de paquets.
- Détection des anomalies et génération d'alertes.
- Enregistrement des métriques dans SQLite.
- Visualisation des données dans Grafana.

## 2. Architecture logicielle

L'application repose sur une architecture composée de deux éléments principaux : un agent réseau et un collecteur central.

### 2.1 Agent réseau

Fichier : `src/netpulse/agent.py`

L'agent assure la collecte des informations réseau.

Il dispose de plusieurs mécanismes :

- Collecte passive des compteurs réseau à l'aide de la bibliothèque psutil.
- Calcul des débits et des statistiques des interfaces.
- Exécution périodique des sondes réseau configurées.
- Stockage temporaire des mesures dans un tampon mémoire.
- Transmission des mesures via un serveur TCP.

Le serveur TCP écoute sur le port 8765.

Le tampon mémoire possède une capacité maximale de 10 000 mesures.

### 2.2 Collecteur central

Fichier : `src/netpulse/collector.py`

Le collecteur communique avec l'agent par TCP.

Il assure les opérations suivantes :

1. Récupération des mesures disponibles.
2. Analyse des données collectées.
3. Détection des anomalies.
4. Enregistrement des mesures dans SQLite.
5. Gestion des événements d'alerte.
6. Confirmation de la réception des mesures auprès de l'agent.

La collecte est effectuée toutes les deux secondes.

### 2.3 Analyseur

Fichier : `src/netpulse/analyzer.py`

L'analyseur examine les mesures reçues et détecte différents événements :

- Saturation de bande passante.
- Changement d'état d'une interface réseau.
- Latence excessive.
- Pertes de paquets importantes.

Les événements peuvent provoquer la création ou la résolution d'une alerte.

### 2.4 Base de données

Fichier : `src/netpulse/database.py`

Les données sont stockées dans une base SQLite.

Les principales tables sont :

- `interface_metrics` : statistiques des interfaces réseau.
- `probe_targets` : résultats des sondes réseau.
- `protocol_stats` : statistiques de trafic par protocole.
- `network_alerts` : historique des alertes.

Les opérations d'enregistrement sont réalisées à l'aide de transactions SQLite.

## 3. Structure du projet

```text
NetPulse/
│
├── src/
│   └── netpulse/
│       ├── agent.py
│       ├── analyzer.py
│       ├── collector.py
│       └── database.py
│
├── tests/
│   ├── __init__.py
│   ├── test_analyzer.py
│   └── test_database.py
│
├── grafana/
│   └── dashboard.json
│
├── data/
│   └── netpulse.db
│
├── .env
├── .gitignore
├── pytest.ini
├── requirements.txt
└── README.md
```

## 4. Installation

### 4.1 Prérequis

- Python 3.
- pip.
- Grafana.
- Extension SQLite pour Grafana : `frser-sqlite-datasource`.

### 4.2 Environnement virtuel

Depuis la racine du projet :

```bash
python3 -m venv .venv
```

Activation sous macOS ou Linux :

```bash
source .venv/bin/activate
```

### 4.3 Installation des dépendances

```bash
pip install -r requirements.txt
```

## 5. Configuration

La configuration de NetPulse est réalisée dans un fichier `.env` placé à la racine du projet.

### 5.1 Paramètres disponibles

| Variable | Valeur de configuration | Description |
|---|---:|---|
| BANDWIDTH_LIMIT_MBPS | 100 | Seuil maximal de bande passante |
| BANDWIDTH_WARNING_PERCENT | 80 | Pourcentage de déclenchement de l'avertissement |
| LATENCY_LIMIT_MS | 150 | Seuil maximal de latence |
| PACKET_LOSS_LIMIT_PCT | 10 | Seuil maximal de pertes de paquets |
| PROBE_TARGETS | Voir ci-dessous | Cibles des sondes réseau |
| NETPULSE_DB_PATH | data/netpulse.db | Chemin de la base SQLite |

### 5.2 Configuration des sondes

Les cibles sont définies au format JSON.

Configuration utilisée pour le projet :

```json
[
    ["127.0.0.1", "ICMP", null]
]
```

Cette configuration permet de tester la disponibilité de la machine locale par ICMP.

## 6. Démarrage de l'application

L'agent et le collecteur doivent être exécutés simultanément dans deux terminaux distincts.

### 6.1 Démarrage de l'agent

Dans le premier terminal :

```bash
source .venv/bin/activate
PYTHONPATH=src python -m netpulse.agent
```

L'agent démarre les collectes passives, les sondes actives et le serveur TCP sur le port 8765.

### 6.2 Démarrage du collecteur

Dans le deuxième terminal :

```bash
source .venv/bin/activate
PYTHONPATH=src python -m netpulse.collector
```

Le collecteur se connecte à l'agent local, récupère les mesures et les enregistre dans la base SQLite.

### 6.3 Arrêt

Pour arrêter chaque processus :

```text
CTRL + C
```

L'arrêt permet de fermer proprement les composants et la connexion à la base de données.

## 7. Configuration de Grafana

Grafana assure la visualisation des données enregistrées dans SQLite.

### 7.1 Source de données

La source de données utilisée est :

`frser-sqlite-datasource`

Elle doit être configurée pour accéder au fichier :

`data/netpulse.db`

Il est recommandé d'utiliser le chemin absolu de la base de données dans la configuration de la source.

### 7.2 Importation du tableau de bord

Le tableau de bord est exporté dans :

`grafana/dashboard.json`

Pour le réimporter :

1. Ouvrir Grafana.
2. Accéder à la section Dashboards.
3. Sélectionner Import.
4. Charger le fichier `grafana/dashboard.json`.
5. Associer la source de données SQLite.
6. Valider l'importation.

### 7.3 Présentation des panneaux

Le tableau de bord comporte six panneaux :

1. **Trafic réseau** : débits entrants et sortants de l'interface sélectionnée.
2. **Trafic par protocole** : visualisation de la répartition du trafic par protocole.
3. **Latence et jitter par cible** : évolution des temps de réponse et du jitter.
4. **Disponibilité globale** : pourcentage de disponibilité des cibles surveillées.
5. **Pertes de paquets** : taux de pertes mesuré par les sondes.
6. **Alertes actives** : suivi des événements détectés.

Des variables permettent de sélectionner l'interface réseau et la cible surveillée.

## 8. Tests unitaires

Les tests sont réalisés avec pytest.

Ils couvrent notamment :

- Les calculs et la détection des anomalies.
- La détection des changements d'état des interfaces.
- Les pertes de paquets et la latence.
- La création et la résolution des alertes.
- L'initialisation de la base SQLite.
- L'insertion des différentes catégories de mesures.
- La gestion des doublons.
- Le comportement transactionnel et le rollback.

### Exécution des tests

Depuis la racine du projet :

```bash
python -m pytest -v
```

### Résultat obtenu

**14 tests réussis sur 14.**

La suite de tests valide les fonctionnalités couvertes par les modules d'analyse et de base de données.

## 9. Choix techniques 

### Choix techniques

- **Python** : développement des composants de collecte et d'analyse.
- **psutil** : récupération des statistiques des interfaces réseau.
- **TCP** : communication entre l'agent et le collecteur.
- **JSON** : format d'échange des mesures.
- **SQLite** : stockage local des métriques et des événements.
- **Grafana** : visualisation et supervision.
- **pytest** : validation des fonctionnalités par tests unitaires.

L'architecture séparant l'agent du collecteur permet de distinguer la collecte réseau du traitement et du stockage des données.
