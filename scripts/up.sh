#!/usr/bin/env bash
# EnergyMind: start the whole platform in one step (Linux / macOS).
#   scripts/up.sh [path/to/energymind_v3_dataset]
# Needs Python 3.14 and Docker running. Asks for your Groq API key once (stored in .env, never printed).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
py="$root/.venv/bin/python"
if [ ! -x "$py" ]; then
  echo "1/6 installing the packages (first run only)"
  python3.14 -m venv .venv
  "$py" -m pip install -q --upgrade pip
  "$py" -m pip install -q -r detector/bundle/requirements.txt
  "$py" -m pip install -q -e "contracts[dev]" -e "physics[dev]" -e "knowledge[dev]" -e "services[dev,ml]" -e "agent[dev,postgres]"
  "$py" -m pip install -q "neo4j==6.4.1" "qdrant-client==1.20.0" "fastembed==0.9.1"
else echo "1/6 packages: installed"; fi

[ -f .env ] || cp .env.example .env
set_env() { "$py" - "$1" "$2" <<'PY'
import re, sys, pathlib
p = pathlib.Path(".env"); s = p.read_text(encoding="utf-8")
p.write_text(re.sub(rf"(?m)^{sys.argv[1]}=.*$", f"{sys.argv[1]}={sys.argv[2]}", s), encoding="utf-8")
PY
}
if grep -qE '^GROQ_API_KEY=\s*$' .env; then
  read -r -s -p "2/6 your Groq API key (https://console.groq.com/keys; Enter to run without the model): " key; echo
  [ -n "$key" ] && set_env GROQ_API_KEY "$key"
else echo "2/6 Groq key: set in .env"; fi
for name in NEO4J_PASSWORD POSTGRES_PASSWORD; do
  grep -qE "^$name=\s*$" .env && set_env "$name" "$("$py" -c 'import secrets;print(secrets.token_hex(10))')" && echo "   generated a local $name"
done

if [ ! -f services/data/v3/house_inventory.csv ]; then
  dataset="${1:-${EM_V3_DATASET:-}}"
  [ -n "$dataset" ] || read -r -p "3/6 path to the energymind_v3_dataset folder: " dataset
  (cd services && "$py" -m energymind_services.data.v3_setup --from "$dataset")
else echo "3/6 dataset: in services/data/v3"; fi

if [ ! -f services/data/work/calibration-v3/laws.json ]; then
  echo "4/6 learning this site's calibration on clean data (about 10 minutes, once)"
  (cd services && EMS_DATASET_CONFIG=configs/dataset_v3_clean.yaml "$py" -m energymind_services.lawdata.calibrate \
     --from 2018-01-01T00:00+01:00 --to 2018-08-07T00:00+01:00 --out data/work/calibration-v3/laws.json \
   && EMS_DATASET_CONFIG=configs/dataset_v3_clean.yaml "$py" -m energymind_services.feeder.calibrate)
else echo "4/6 calibration: learned"; fi

echo "5/6 starting Neo4j, Qdrant and PostgreSQL"
docker compose --env-file .env up -d
echo "6/6 starting the platform: http://127.0.0.1:8000/platform (sign in with OPERATOR_KEY from agent/.stack.env)"
"$py" agent/scripts/run_stack.py --platform
