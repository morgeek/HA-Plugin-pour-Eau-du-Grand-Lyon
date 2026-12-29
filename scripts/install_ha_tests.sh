#!/usr/bin/env bash
# Installe de quoi lancer tests_ha/ dans un vrai Home Assistant.
#
#   scripts/install_ha_tests.sh            # version fixée dans .github/requirements/ha.txt
#   scripts/install_ha_tests.sh --latest   # dernière version publiée
set -euo pipefail

if [[ "${1:-}" == "--latest" ]]; then
  pip install --upgrade pytest-homeassistant-custom-component
else
  pip install -r "$(dirname "$0")/../.github/requirements/ha.txt"
fi

# pip installe sinon la dernière version de habluetooth, qui peut être
# incompatible : on reprend celle exigée par le Home Assistant installé.
constraints="$(python -c 'import importlib.util as u, pathlib; print(pathlib.Path(u.find_spec("homeassistant").origin).parent / "package_constraints.txt")')"
pip install "$(grep '^habluetooth==' "$constraints")"
python -c 'from homeassistant.const import __version__; print("Home Assistant", __version__)'
