#!/bin/bash
# Configuration de la rotation IPv6 pour le scraping de masse
# À exécuter en root sur le serveur Linux qui fait le scraping
#
# Prérequis :
# 1. Activer IPv6 sur la Livebox (interface admin > réseau > IPv6)
# 2. Le serveur doit recevoir une adresse IPv6 globale (vérifier : ip -6 addr show scope global)
# 3. Exécuter ce script en root
#
# Orange donne un préfixe /56 — soit 256 sous-réseaux /64, soit 2^72 adresses.
# Chaque requête HTTP sortira d'une adresse IPv6 différente.

set -euo pipefail

# --- Paramètres ---
# Détecter automatiquement le préfixe IPv6 global
INTERFACE="${1:-eth0}"

echo "=== Configuration rotation IPv6 pour Wisp ==="
echo "Interface : $INTERFACE"

# Trouver l'adresse IPv6 globale
IPV6_ADDR=$(ip -6 addr show "$INTERFACE" scope global | grep -oP 'inet6 \K[0-9a-f:]+/\d+' | head -1)
if [ -z "$IPV6_ADDR" ]; then
    echo "ERREUR : aucune adresse IPv6 globale sur $INTERFACE"
    echo "Vérifier que l'IPv6 est activé sur la Livebox et que le réseau est configuré."
    echo ""
    echo "Pour vérifier :"
    echo "  ip -6 addr show scope global"
    echo ""
    echo "Pour activer sur la Livebox :"
    echo "  1. http://192.168.1.1 > Réseau > IPv6"
    echo "  2. Activer 'Protocole IPv6'"
    echo "  3. Redémarrer la Livebox"
    echo "  4. Attendre que le serveur reçoive son adresse (dhcpcd ou networkd)"
    exit 1
fi

echo "Adresse IPv6 détectée : $IPV6_ADDR"

# Extraire le préfixe (network address / prefix length)
PREFIX=$(python3 -c "
import ipaddress
net = ipaddress.IPv6Network('$IPV6_ADDR', strict=False)
print(f'{net.network_address}/{net.prefixlen}')
")
echo "Préfixe : $PREFIX"

# 1. Permettre le bind sur des adresses non assignées
echo "Activation de ip_nonlocal_bind..."
sysctl -w net.ipv6.ip_nonlocal_bind=1
# Rendre persistant
if ! grep -q 'net.ipv6.ip_nonlocal_bind' /etc/sysctl.d/90-ipv6-rotation.conf 2>/dev/null; then
    echo 'net.ipv6.ip_nonlocal_bind=1' > /etc/sysctl.d/90-ipv6-rotation.conf
    echo "  Persisté dans /etc/sysctl.d/90-ipv6-rotation.conf"
fi

# 2. Ajouter une route locale pour tout le préfixe
echo "Ajout de la route locale pour $PREFIX..."
if ip -6 route show local "$PREFIX" dev lo 2>/dev/null | grep -q "$PREFIX"; then
    echo "  Route déjà présente"
else
    ip -6 route add local "$PREFIX" dev lo
    echo "  Route ajoutée"
fi

# 3. Vérification
echo ""
echo "=== Vérification ==="
TEST_ADDR=$(python3 -c "
from wisp.ipv6 import PrefixeIPv6
p = PrefixeIPv6('$PREFIX')
print(p.aleatoire())
" 2>/dev/null || python3 -c "
import ipaddress, random
net = ipaddress.IPv6Network('$PREFIX', strict=False)
base = int(net.network_address)
host = random.getrandbits(128 - net.prefixlen)
if host <= 1: host = 42
print(ipaddress.IPv6Address(base | host))
")

echo "Test de bind sur $TEST_ADDR..."
if python3 -c "
import socket
s = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
s.settimeout(5)
s.bind(('$TEST_ADDR', 0))
s.close()
print('OK')
"; then
    echo ""
    echo "=== SUCCÈS ==="
    echo "La rotation IPv6 est prête."
    echo ""
    echo "Usage dans Wisp :"
    echo "  from wisp.masse import ConfigMasse, OrchestraMasse"
    echo "  config = ConfigMasse("
    echo "      prefixe_ipv6='$PREFIX',"
    echo "      workers_simultanes=20,"
    echo "      debit_max_ipv6=500.0,"
    echo "  )"
    echo "  orchestra = OrchestraMasse(config)"
    echo ""
    echo "Estimation : 30 000 pages en ~1 minute"
else
    echo ""
    echo "ERREUR : le bind a échoué."
    echo "Vérifier que le script est exécuté en root et que la route est correcte."
    exit 1
fi
